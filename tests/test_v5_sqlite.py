"""v5: SQLite fonte única, migração, paginação e gravação enxuta."""

import json
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from printers44.app_services import (
    consumables_export_csv, get_consumables_observations,
    get_consumables_report, get_eco_payload, get_stock_detail,
    monthly_production_series,
)
from printers44.history_storage import (
    ensure_history_structure, read_all_history, record_collection,
)
from printers44.storage import (
    StorageMigrationError, ensure_storage, legacy_json_paths, open_store,
    storage_status,
)
from printers44.version import APP_VERSION


def write_json(root, relative, payload):
    path = Path(root) / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def sample(level, counter, serial="SYN-V5"):
    return {
        "id": 1, "serial": serial, "name": "Sintética V5",
        "model": "Modelo Sintético", "location": "Lab",
        "status": "online", "errorMessage": None,
        "toners": [{"name": "Black", "level": level}],
        "maintenance": {"sections": [{
            "title": "Node Information", "kind": "counters",
            "items": [{"label": "Page Counter", "value": str(counter),
                       "dataType": "page_counter"}]}]},
    }


class V5MigrationTests(unittest.TestCase):
    def test_large_legacy_migration_archives_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            printers = []
            total = 0
            for printer_index in range(10):
                serial = f"SYN-{printer_index:03d}"
                printers.append({
                    "id": printer_index + 1, "serial": serial,
                    "name": f"Sintética {printer_index}",
                    "model": "Modelo Sintético", "manufacturer": "brother",
                })
                for key in ("black", "drum"):
                    observations = []
                    for index in range(1000):
                        moment = datetime(2026, 1, 1, tzinfo=None) + timedelta(hours=index)
                        observations.append({
                            "runId": f"run-{index}", "serial": serial,
                            "key": key, "name": key.title(),
                            "level": 100 - (index % 90),
                            "pageCounter": 1000 + index * 10,
                            "collectedAt": moment.isoformat() + "-03:00",
                        })
                        total += 1
                    write_json(
                        root,
                        f"data/history/printers/{serial}/readings/{key}.json",
                        {"consumable": {"key": key, "name": key.title()},
                         "observations": observations})
            write_json(root, "config/printer_data.json", printers)
            write_json(root, "config/service_config.json",
                       {"collectionIntervalMinutes": 60})
            write_json(root, "config/notifications_config.json",
                       {"chatseguro": {"enabled": False}})
            started = time.perf_counter()
            status = ensure_storage(root)
            elapsed = time.perf_counter() - started
            self.assertEqual(20000, total)
            self.assertEqual(20000, status["counts"]["observation"])
            self.assertLess(elapsed, 30)
            self.assertEqual([], legacy_json_paths(root))
            self.assertTrue(list((root / "data/archive").rglob("printer_data.json")))
            again = ensure_storage(root)
            self.assertEqual(status["counts"], again["counts"])
            report = get_consumables_report(root)
            self.assertEqual(20000, report["observationCount"])
            page = get_consumables_observations(
                {"page": 2, "pageSize": 20, "serial": "SYN-000",
                 "supply": "black"}, root)
            self.assertEqual(1000, page["total"])
            self.assertEqual(20, len(page["items"]))
            self.assertEqual(2, page["page"])

    def test_quarantine_fails_closed_and_preserves_legacy(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_json(root, "config/printer_data.json", [{
                "id": 1, "serial": "SYN-Q", "name": "Quarentena",
                "model": "Modelo", "manufacturer": "brother"}])
            path = root / "data/history/printers/SYN-Q/readings/black.json"
            path.parent.mkdir(parents=True)
            path.write_text("{quebrado", encoding="utf-8")
            with self.assertRaises(StorageMigrationError):
                ensure_storage(root)
            self.assertTrue(path.exists())
            self.assertTrue((root / "config/printer_data.json").exists())

    def test_runtime_works_without_legacy_json(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ensure_history_structure(
                printers=[{"id": 1, "serial": "SYN-V5", "name": "Sintética V5"}],
                root=str(root))
            result = record_collection(
                [sample(80, 1000)], root=str(root), run_id="v5-1",
                collected_at="2026-12-01T10:00:00-03:00")
            self.assertEqual(1, result["observationsAdded"])
            self.assertEqual([], legacy_json_paths(root))
            self.assertEqual(1, len(read_all_history(str(root))["observations"]))
            self.assertEqual("sqlite", storage_status(root)["backend"])
            self.assertEqual("5.1.1", APP_VERSION)


class V5RecordingAndAggregatesTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        ensure_history_structure(
            printers=[{"id": 1, "serial": "SYN-V5", "name": "Sintética V5"}],
            root=str(self.root))

    def tearDown(self):
        self.temp.cleanup()

    def test_heartbeat_and_level_change_only(self):
        first = record_collection(
            [sample(80, 1000)], root=str(self.root), run_id="h1",
            collected_at="2026-12-01T10:00:00-03:00")
        same = record_collection(
            [sample(80, 1010)], root=str(self.root), run_id="h2",
            collected_at="2026-12-01T11:00:00-03:00")
        changed = record_collection(
            [sample(79, 1020)], root=str(self.root), run_id="h3",
            collected_at="2026-12-01T12:00:00-03:00")
        heartbeat = record_collection(
            [sample(79, 1030)], root=str(self.root), run_id="h4",
            collected_at="2026-12-02T10:00:00-03:00")
        self.assertEqual(1, first["observationsAdded"])
        self.assertEqual(0, same["observationsAdded"])
        self.assertEqual(1, changed["observationsAdded"])
        self.assertEqual(1, heartbeat["observationsAdded"])
        with open_store(str(self.root)) as store:
            printer = store.get_printer_by_serial("SYN-V5")
            counters = store.counter_observations_for(printer.id)
        self.assertEqual([1000, 1010, 1020, 1030],
                         [item["pageCounter"] for item in counters])

    def test_monthly_aggregate_matches_legacy_delta_rule(self):
        points = [
            ("2026-11-01T10:00:00-03:00", 1000, 90),
            ("2026-11-20T10:00:00-03:00", 1500, 80),
            ("2026-12-01T10:00:00-03:00", 1900, 70),
            ("2026-12-20T10:00:00-03:00", 2400, 60),
        ]
        for index, (when, counter, level) in enumerate(points):
            record_collection(
                [sample(level, counter)], root=str(self.root),
                run_id=f"m{index}", collected_at=when)
        summary = {"productionByPrinter": [{
            "printer": "Sintética V5", "serial": "SYN-V5", "pages": 500}]}
        series = monthly_production_series(str(self.root), summary)
        self.assertEqual(["2026-11", "2026-12"], series["months"])
        self.assertEqual({"2026-11": 500, "2026-12": 900},
                         series["valuesBySerial"]["SYN-V5"])
        report = get_consumables_report(str(self.root))
        self.assertEqual(900, report["monthlyPagesByPrinter"]["SYN-V5"]["2026-12"])
        self.assertEqual(1, len(get_eco_payload(str(self.root))["printers"]))
        self.assertEqual([], get_stock_detail(str(self.root))["purchases"])
        csv_text = consumables_export_csv(
            {"metric": "observations", "printers": "SYN-V5",
             "supplies": "black"}, str(self.root))
        self.assertIn("SYN-V5", csv_text)


if __name__ == "__main__":
    unittest.main()
