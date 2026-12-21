"""Standalone storage budget checks without Home Assistant dependencies."""
from contextlib import closing
import importlib.util
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

SOURCE = Path(__file__).resolve().parents[1] / "custom_components/heating_observer/storage_budget.py"
spec = importlib.util.spec_from_file_location("storage_budget", SOURCE)
budget = importlib.util.module_from_spec(spec)
spec.loader.exec_module(budget)


class StorageBudgetTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.db = self.root / "agent.sqlite3"
        self.archive = self.root / "external"
        self.archive.mkdir()
        with closing(sqlite3.connect(self.db)) as db:
            db.execute("CREATE TABLE evidence (id INTEGER PRIMARY KEY, payload TEXT)")
            db.execute("INSERT INTO evidence VALUES (1, 'keep')")
            db.commit()

    def test_existing_large_is_never_modified(self):
        original = self.db.read_bytes()
        with patch.object(budget, "PAGE_BUDGET", 1):
            with self.assertRaises(budget.DiagnosticBudgetExceeded):
                budget.check_existing(self.db)
        self.assertEqual(original, self.db.read_bytes())

    def test_no_external_mount_pauses_and_preserves(self):
        with patch.object(budget, "ROTATE_AT", 1):
            with self.assertRaises(budget.DiagnosticBudgetExceeded):
                budget.rotate_if_needed(self.db, self.archive)
        self.assertTrue(self.db.exists())

    def test_seal_keeps_evidence_and_removes_source_only_after_verification(self):
        with patch.object(budget, "ROTATE_AT", 1), patch.object(budget, "_external", return_value=True):
            target = budget.rotate_if_needed(self.db, self.archive)
        self.assertFalse(self.db.exists())
        with closing(sqlite3.connect(target)) as db:
            self.assertEqual(db.execute("SELECT payload FROM evidence").fetchall(), [("keep",)])

    def test_bad_copy_preserves_source(self):
        with patch.object(budget, "ROTATE_AT", 1), patch.object(budget, "_external", return_value=True), patch.object(budget, "_digest", side_effect=["a", "b"]):
            with self.assertRaises(budget.DiagnosticBudgetExceeded):
                budget.rotate_if_needed(self.db, self.archive)
        self.assertTrue(self.db.exists())
        self.assertEqual(list(self.archive.iterdir()), [])

    def test_sidecar_is_never_discarded(self):
        sidecar = Path(str(self.db) + "-wal")
        sidecar.write_bytes(b"evidence")
        with patch.object(budget, "ROTATE_AT", 1), patch.object(budget, "_external", return_value=True):
            with self.assertRaises(budget.DiagnosticBudgetExceeded):
                budget.rotate_if_needed(self.db, self.archive)
        self.assertTrue(self.db.exists())
        self.assertTrue(sidecar.exists())

    def test_page_limit_rejects_growth(self):
        with closing(sqlite3.connect(self.db)) as db, patch.object(budget, "PAGE_BUDGET", 65536):
            budget.configure_connection(db)
            self.assertEqual(db.execute("PRAGMA journal_mode").fetchone()[0], "delete")
            with self.assertRaises(sqlite3.DatabaseError):
                db.execute("INSERT INTO evidence VALUES (2, ?)", ("x" * 1000000,))
            self.assertLessEqual(self.db.stat().st_size, 65536)


class ObserverDiscardTests(unittest.TestCase):
    def test_discards_only_known_files_in_observer_directory(self):
        storage_spec = importlib.util.spec_from_file_location("observer_storage", SOURCE.with_name("storage.py"))
        storage = importlib.util.module_from_spec(storage_spec)
        storage_spec.loader.exec_module(storage)
        with tempfile.TemporaryDirectory() as directory:
            config = Path(directory)
            root = config / "heating_observer_data"
            root.mkdir()
            recorder = config / "home-assistant_v2.db"
            recorder.write_bytes(b"keep")
            for name in ("agent-platform.sqlite3", "agent-platform.sqlite3-wal",
                         "agent-platform.sqlite3-shm", "samples.jsonl.2",
                         "episodes.jsonl", "model-test-rev.json", "report.json.tmp"):
                (root / name).write_bytes(b"old")
            (root / "unknown.txt").write_bytes(b"keep")
            (root / "report.json").symlink_to(recorder)
            result = storage.discard_observer_data(root)
            self.assertEqual(result["files"], 7)
            self.assertEqual(result["bytes"], 21)
            self.assertEqual(result["skipped"], ["report.json", "unknown.txt"])
            self.assertEqual(recorder.read_bytes(), b"keep")
            self.assertTrue((root / "report.json").is_symlink())
            self.assertEqual(storage.discard_observer_data(root)["files"], 0)

    def test_refuses_unrelated_directory(self):
        storage_spec = importlib.util.spec_from_file_location("observer_storage", SOURCE.with_name("storage.py"))
        storage = importlib.util.module_from_spec(storage_spec)
        storage_spec.loader.exec_module(storage)
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(ValueError):
                storage.discard_observer_data(Path(directory))

if __name__ == "__main__":
    unittest.main()
