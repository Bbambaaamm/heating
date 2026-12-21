"""Bounded local journal and atomic model checkpoint; invoke in an executor."""
from __future__ import annotations

import json
import os
import re
import stat
from pathlib import Path


class Journal:
    def __init__(self, root: Path, revision: str, *, max_bytes: int = 16 * 1024 * 1024,
                 backups: int = 3):
        self.root = root
        self.revision = revision
        self.max_bytes = max_bytes
        self.backups = backups
        self.model_path = root / f"model-{revision}.json"

    def load(self) -> dict | None:
        self.root.mkdir(parents=True, exist_ok=True)
        if not self.model_path.exists():
            return None
        with self.model_path.open(encoding="utf-8") as stream:
            data = json.load(stream)
        if not isinstance(data, dict):
            raise ValueError("Observer checkpoint is not an object")
        return data

    def _append(self, name: str, record: dict):
        path = self.root / name
        encoded = (json.dumps(record, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode()
        if len(encoded) > self.max_bytes:
            raise ValueError("Observer record exceeds the journal size limit")
        if path.exists() and path.stat().st_size + len(encoded) > self.max_bytes:
            oldest = self.root / f"{name}.{self.backups}"
            oldest.unlink(missing_ok=True)
            for i in range(self.backups - 1, 0, -1):
                old = self.root / f"{name}.{i}"
                if old.exists():
                    old.replace(self.root / f"{name}.{i + 1}")
            path.replace(self.root / f"{name}.1")
        with path.open("ab") as stream:
            stream.write(encoded)

    def _atomic(self, path: Path, value: dict):
        tmp = path.with_suffix(path.suffix + ".tmp")
        with tmp.open("w", encoding="utf-8") as stream:
            json.dump(value, stream, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
            stream.flush()
            os.fsync(stream.fileno())
        tmp.replace(path)

    def write(self, snapshot: dict | None, events: list[dict], model: dict, report: dict,
              checkpoint: bool):
        self.root.mkdir(parents=True, exist_ok=True)
        if snapshot is not None:
            self._append("samples.jsonl", snapshot)
        for event in events:
            self._append("episodes.jsonl", event)
        if checkpoint:
            self._atomic(self.model_path, model)
            self._atomic(self.root / "report.json", report)


def discard_observer_data(root: Path) -> dict:
    """Discard only known observer-owned files after the observer is disabled.

    Called during HA setup before any observer writer is created. Never follows
    symlinks, never recurses, and never touches HA Recorder or configuration.
    """
    if root.name != "heating_observer_data" or root.is_symlink():
        raise ValueError("Unexpected observer data directory")
    if not root.exists():
        return {"files": 0, "bytes": 0, "skipped": []}
    if not root.is_dir():
        raise ValueError("Observer data path is not a directory")
    pattern = re.compile(
        r"(?:agent-platform\.sqlite3(?:-wal|-shm|-journal)?"
        r"|(?:samples|episodes)\.jsonl(?:\.[1-9][0-9]*)?"
        r"|model-[A-Za-z0-9_-]{1,64}\.json(?:\.tmp)?"
        r"|report\.json(?:\.tmp)?)"
    )
    files = 0
    size = 0
    skipped = []
    for path in root.iterdir():
        info = path.lstat()
        if not pattern.fullmatch(path.name) or not stat.S_ISREG(info.st_mode):
            skipped.append(path.name)
            continue
        path.unlink()
        size += info.st_size
        files += 1
    return {"files": files, "bytes": size, "skipped": sorted(skipped)}
