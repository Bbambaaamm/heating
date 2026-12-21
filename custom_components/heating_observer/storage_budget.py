"""Conservative active SQLite budget and verified archival, no actuator code.

Single owner only: call between transactions from the serial observer worker.
Archived segments never get modified or automatically deleted.
"""
from pathlib import Path
from contextlib import closing
import hashlib
import os
import shutil
import sqlite3
from uuid import uuid4

LIMIT = 1_000_000_000
# DELETE journal may contain another copy of pages plus record overhead.
PAGE_BUDGET = 450_000_000
ROTATE_AT = 350_000_000


class DiagnosticBudgetExceeded(RuntimeError):
    """Stop diagnostic SQLite writes without impacting heating."""


def active_bytes(path: Path) -> int:
    return sum(p.stat().st_size for p in (path, *(Path(str(path) + s)
        for s in ("-wal", "-shm", "-journal"))) if p.exists())


def check_existing(path: Path) -> None:
    if active_bytes(path) >= PAGE_BUDGET:
        raise DiagnosticBudgetExceeded("Existing diagnostic database requires offline archival")


def configure_connection(db: sqlite3.Connection) -> None:
    # Rollback journal bounds are easier to budget than a growing WAL.
    mode = db.execute("PRAGMA journal_mode=DELETE").fetchone()[0]
    if mode.lower() != "delete":
        raise DiagnosticBudgetExceeded("Cannot establish bounded journal mode")
    pagesize = db.execute("PRAGMA page_size").fetchone()[0]
    maxpages = PAGE_BUDGET // pagesize
    actual = db.execute(f"PRAGMA max_page_count={maxpages}").fetchone()[0]
    if actual > maxpages:
        raise DiagnosticBudgetExceeded("Existing diagnostic database exceeds page budget")


def _digest(path: Path) -> str:
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def _external(source: Path, destination: Path) -> bool:
    return source.parent.stat().st_dev != destination.stat().st_dev


def _sync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def rotate_if_needed(path: Path, archive: Path | None) -> Path | None:
    if active_bytes(path) < ROTATE_AT:
        return None
    if not archive or not archive.is_absolute() or not archive.is_dir() or not _external(path, archive):
        raise DiagnosticBudgetExceeded("Diagnostic archive is not configured on a separate mounted filesystem")
    if any(Path(str(path) + s).exists() for s in ("-wal", "-shm", "-journal")):
        raise DiagnosticBudgetExceeded("Diagnostic database is not sealed; preserve all files")
    if shutil.disk_usage(archive).free < path.stat().st_size + 10_000_000:
        raise DiagnosticBudgetExceeded("Diagnostic archive has insufficient free space")
    target = archive / f"{path.stem}-{uuid4().hex}.sqlite3"
    pending = target.with_suffix(".partial")
    # Unique file, no overwrite. A failed transfer preserves the source.
    try:
        with path.open("rb") as src, pending.open("xb") as dst:
            shutil.copyfileobj(src, dst, length=1024 * 1024)
            dst.flush()
            os.fsync(dst.fileno())
        if _digest(path) != _digest(pending):
            raise DiagnosticBudgetExceeded("Archive verification failed")
        with closing(sqlite3.connect(pending.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise DiagnosticBudgetExceeded("Archive SQLite integrity check failed")
        os.replace(pending, target)
        _sync_dir(archive)
        path.unlink()
        _sync_dir(path.parent)
        return target
    finally:
        pending.unlink(missing_ok=True)
