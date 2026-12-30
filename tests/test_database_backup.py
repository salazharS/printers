"""Backup do banco: arquivo íntegro, retenção, agenda e validação."""

import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from printers44.database_backup import (
    BackupError, backup_due, backup_status, load_config,
    maybe_run_scheduled_backup, run_backup, save_config, validate_config,
)
from printers44.history_storage import ensure_history_structure, record_collection
from printers44.storage import ensure_storage

NOW = datetime(2026, 12, 30, 16, 0, tzinfo=timezone(timedelta(hours=-3)))


def sample(level=80, counter=1000):
    return {
        "id": 1, "serial": "SYN-BKP", "name": "Sintética Backup",
        "model": "Modelo Sintético", "location": "Lab",
        "status": "online", "errorMessage": None,
        "toners": [{"name": "Black", "level": level}],
        "maintenance": {"sections": [{
            "title": "Node Information", "kind": "counters",
            "items": [{"label": "Page Counter", "value": str(counter),
                       "dataType": "page_counter"}]}]},
    }


class DatabaseBackupTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        ensure_history_structure(
            printers=[{"id": 1, "serial": "SYN-BKP",
                       "name": "Sintética Backup"}],
            root=str(self.root))
        record_collection([sample()], root=str(self.root), run_id="bkp-1",
                          collected_at="2026-12-30T15:00:00-03:00")

    def tearDown(self):
        self.temp.cleanup()

    def test_default_enabled_daily_retention_7(self):
        config = load_config(self.root)
        self.assertTrue(config["enabled"])
        self.assertEqual(24, config["intervalHours"])
        self.assertEqual(7, config["retention"])
        status = backup_status(self.root)
        self.assertTrue(status["effectiveDestination"].endswith(
            str(Path("data") / "backups")))

    def test_manual_backup_creates_openable_copy_with_counts(self):
        state = run_backup(self.root, trigger="manual", now=NOW)
        backup = self.root / "data" / "backups" / state["lastFile"]
        self.assertTrue(backup.is_file())
        self.assertGreater(state["lastSizeBytes"], 0)
        connection = sqlite3.connect(f"file:{backup}?mode=ro", uri=True)
        try:
            self.assertEqual("ok", connection.execute(
                "PRAGMA integrity_check").fetchone()[0])
            self.assertEqual(1, connection.execute(
                "SELECT COUNT(*) FROM printer").fetchone()[0])
            self.assertEqual(1, connection.execute(
                "SELECT COUNT(*) FROM observation").fetchone()[0])
        finally:
            connection.close()

    def test_retention_keeps_only_own_pattern(self):
        destination = self.root / "destino"
        destination.mkdir()
        keep = destination / "arquivo-do-usuario.sqlite3"
        keep.write_bytes(b"nao apagar")
        save_config(self.root, {"destination": str(destination),
                                "retention": 2})
        for offset in range(3):
            run_backup(self.root, now=NOW + timedelta(hours=offset))
        backups = sorted(destination.glob("printers-backup-*.sqlite3"))
        self.assertEqual(2, len(backups))
        self.assertTrue(keep.exists())

    def test_invalid_destination_records_error(self):
        blocker = self.root / "arquivo"
        blocker.write_text("x", encoding="utf-8")
        save_config(self.root, {"destination": str(blocker / "sub")})
        with self.assertRaises(BackupError):
            run_backup(self.root, now=NOW)
        self.assertTrue(backup_status(self.root)["state"]["lastError"])

    def test_schedule_due_logic(self):
        self.assertTrue(backup_due(self.root, now=NOW))
        run_backup(self.root, trigger="agendado", now=NOW)
        self.assertFalse(backup_due(self.root, now=NOW + timedelta(hours=23)))
        self.assertTrue(backup_due(self.root, now=NOW + timedelta(hours=24)))
        save_config(self.root, {"enabled": False})
        self.assertFalse(backup_due(self.root, now=NOW + timedelta(days=30)))

    def test_scheduled_runner_never_raises(self):
        blocker = self.root / "bloqueio"
        blocker.write_text("x", encoding="utf-8")
        save_config(self.root, {"destination": str(blocker / "sub")})
        self.assertIsNone(maybe_run_scheduled_backup(self.root, now=NOW))

    def test_invalid_config_refused(self):
        for payload in ({"intervalHours": 0}, {"intervalHours": 721},
                        {"retention": 0}, {"retention": "muitos"},
                        {"enabled": "sim"}, {"destination": "a\nb"}):
            with self.assertRaises(ValueError):
                validate_config(payload)

    def test_settings_page_and_route_exist(self):
        web = Path(__file__).resolve().parent.parent / "web"
        page = (web / "settings_backup.html").read_text(encoding="utf-8")
        self.assertIn('data-settings-page="backup"', page)
        self.assertIn("Fazer backup agora", page)
        index = (web / "settings.html").read_text(encoding="utf-8")
        self.assertIn("settings_backup.html", index)


if __name__ == "__main__":
    unittest.main()


class MissingDatabaseGuardTests(unittest.TestCase):
    def test_missing_db_with_archive_fails_closed(self):
        from printers44.storage import StorageMigrationError, ensure_storage
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            archive = root / "data" / "archive" / "legacy-json-backup-x"
            archive.mkdir(parents=True)
            (archive / "printer_data.json").write_text("[]", encoding="utf-8")
            with self.assertRaises(StorageMigrationError):
                ensure_storage(root)

    def test_fresh_empty_db_with_backup_fails_closed(self):
        from printers44.storage import StorageMigrationError, ensure_storage
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ensure_storage(root)  # instalação nova legítima
            backups = root / "data" / "backups"
            backups.mkdir(parents=True)
            (backups / "printers-backup-20261230-160000.sqlite3").write_bytes(b"x")
            with self.assertRaises(StorageMigrationError):
                ensure_storage(root)


class PerformanceCacheTests(unittest.TestCase):
    def test_counter_points_cache_invalidates_on_write(self):
        from printers44.storage import open_store
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ensure_history_structure(
                printers=[{"id": 1, "serial": "SYN-BKP",
                           "name": "Sintética Backup"}],
                root=str(root))
            record_collection([sample()], root=str(root), run_id="p1",
                              collected_at="2026-12-30T15:00:00-03:00")
            with open_store(root) as store:
                first = store.counter_points()
            with open_store(root) as store:
                self.assertEqual(first, store.counter_points())
            record_collection([sample(level=70, counter=1100)],
                              root=str(root), run_id="p2",
                              collected_at="2026-12-30T16:00:00-03:00")
            with open_store(root) as store:
                self.assertGreater(len(store.counter_points()), len(first))
