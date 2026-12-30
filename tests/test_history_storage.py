import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from printers44.history_storage import ensure_history_structure, read_all_history, record_collection
from printers44.inventory_storage import load_pools, save_pools
from printers44.storage import open_store
from printers44.register_printer import register_printer


def sample(level, counter, serial="SERIAL-1", run_name="Demo"):
    return {
        "id": 1,
        "serial": serial,
        "name": run_name,
        "model": "Brother Demo",
        "location": "Teste",
        "status": "online",
        "errorMessage": None,
        "toners": [{"name": "Black", "level": level}],
        "maintenance": {"sections": [{"title": "Node Information", "kind": "counters", "items": [{"label": "Page Counter", "value": str(counter), "dataType": "page_counter"}]}]},
    }


def seed_event(root, serial, event):
    with open_store(str(root)) as store:
        printer = store.get_printer_by_serial(serial)
        store.insert_event_dict(printer.id, {"serial": serial, **event})

def seed_observation(root, serial, observation):
    with open_store(str(root)) as store:
        printer = store.get_printer_by_serial(serial)
        store.insert_observation_dict(printer.id, {"serial": serial, **observation})

def seed_purchases(root, serial, purchases):
    pools = []
    for purchase in purchases:
        key = purchase.get("consumableKey") or "black"
        pools.append({
            "poolId": f"seed-{serial}-{key}-{purchase['id']}",
            "consumableKey": key,
            "consumableName": purchase.get("consumableName") or key,
            "brand": purchase.get("brand") or "Seed",
            "model": purchase.get("model") or "Seed",
            "stockScopeType": "printer_specific",
            "targetPrinterSerial": serial,
            "compatiblePrinterModels": ["Brother Demo"],
            "purchases": [{**purchase, "consumableKey": key,
                           "migration": {"sourceId": purchase["id"]}}],
        })
    save_pools(str(root), pools)


class PartitionedHistoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_counter_observation_without_consumables(self):
        # Tanque sem nível: nenhuma leitura de consumível, mas o
        # contador coletado entra no histórico (produção mensal).
        ensure_history_structure(
            printers=[{"id": 1, "serial": "SERIAL-1", "name": "Demo"}],
            root=str(self.root))
        tank = sample(0, 1000)
        tank["toners"] = []
        record_collection([tank], root=str(self.root), run_id="c1",
                          collected_at="2026-11-01T10:00:00+00:00")
        tank2 = sample(0, 1600)
        tank2["toners"] = []
        record_collection([tank2], root=str(self.root), run_id="c2",
                          collected_at="2026-12-01T10:00:00+00:00")
        with open_store(str(self.root)) as store:
            printer = store.get_printer_by_serial("SERIAL-1")
            data = store.counter_observations_for(printer.id)
        self.assertEqual([1000, 1600], [o["pageCounter"] for o in data])
        self.assertFalse((self.root / "data/history/index.json").exists())
        # Repetir a mesma execução não duplica observação.
        record_collection([tank2], root=str(self.root), run_id="c2",
                          collected_at="2026-12-01T10:00:00+00:00")
        with open_store(str(self.root)) as store:
            printer = store.get_printer_by_serial("SERIAL-1")
            self.assertEqual(2, len(store.counter_observations_for(printer.id)))

    def test_confirmed_replacement_automatically_consumes_matching_consumable_stock(self):
        ensure_history_structure(printers=[{"id": 1, "serial": "SERIAL-1", "name": "Demo"}], root=str(self.root))
        seed_purchases(self.root, "SERIAL-1", [
            {"id": "drum-old", "consumableKey": "drum unit", "consumableName": "Drum Unit", "purchaseDate": "2025-12-01", "stockStatus": "available"},
            {"id": "drum-later", "consumableKey": "drum unit", "consumableName": "Drum Unit", "purchaseDate": "2026-01-03", "stockStatus": "available"},
            {"id": "fuser", "consumableKey": "fuser", "consumableName": "Fuser", "purchaseDate": "2025-12-01", "stockStatus": "available"},
        ])

        def maintenance_sample(level, counter):
            record = sample(level, counter)
            record["toners"] = []
            record["maintenance"] = {"sections": [{"title": "Remaining Life", "kind": "consumables", "items": [
                {"label": "Drum Unit", "percentage": level},
            ]}]}
            return record

        record_collection([maintenance_sample(40, 100)], root=str(self.root), run_id="drum-before", collected_at="2026-01-01T00:00:00+00:00")
        result = record_collection([maintenance_sample(100, 200)], root=str(self.root), run_id="drum-replaced", collected_at="2026-01-02T00:00:00+00:00")
        repeated = record_collection([maintenance_sample(100, 201)], root=str(self.root), run_id="drum-steady", collected_at="2026-01-04T00:00:00+00:00")
        purchases = [item for pool in load_pools(str(self.root)) for item in pool["purchases"]]
        by_id = {item["migration"]["sourceId"]: item for item in purchases}

        self.assertEqual(result["eventsAdded"], 1)
        self.assertEqual(result["stockUnitsConsumed"], 1)
        self.assertEqual(repeated["stockUnitsConsumed"], 0)
        self.assertEqual(by_id["drum-old"]["stockStatus"], "used")
        self.assertEqual(by_id["drum-old"]["usedAt"], "2026-01-02")
        self.assertEqual(by_id["drum-old"]["usedByPrinterSerial"], "SERIAL-1")
        self.assertEqual(by_id["drum-old"]["stockMovementSource"], "confirmed_replacement")
        self.assertEqual(by_id["drum-old"]["replacementEventId"], "drum-replaced|SERIAL-1|drum unit")
        self.assertEqual(by_id["drum-later"]["stockStatus"], "available")
        self.assertEqual(by_id["fuser"]["stockStatus"], "available")

    def test_confirmed_toner_replacement_consumes_legacy_stock_and_migrates_it(self):
        ensure_history_structure(printers=[{"id": 1, "serial": "SERIAL-1", "name": "Demo"}], root=str(self.root))
        seed_purchases(self.root, "SERIAL-1", [
            {"id": "legacy-toner", "purchaseDate": "2025-12-01", "stockStatus": "available"},
        ])

        record_collection([sample(20, 100)], root=str(self.root), run_id="toner-before", collected_at="2026-01-01T00:00:00+00:00")
        result = record_collection([sample(100, 200)], root=str(self.root), run_id="toner-replaced", collected_at="2026-01-02T00:00:00+00:00")
        migrated = next(
            item for pool in load_pools(str(self.root)) for item in pool["purchases"]
            if (item.get("migration") or {}).get("sourceId") == "legacy-toner"
        )

        self.assertEqual(result["stockUnitsConsumed"], 1)
        self.assertEqual(migrated["consumableKey"], "black")
        self.assertEqual(migrated["stockStatus"], "used")
        self.assertEqual(migrated["replacementEventId"], "toner-replaced|SERIAL-1|black")
        self.assertEqual(migrated["usedByPrinterSerial"], "SERIAL-1")

    def test_stock_reconciliation_runs_when_repeated_observation_is_throttled(self):
        printer = {"id": 1, "serial": "SERIAL-1", "name": "Demo"}
        ensure_history_structure(printers=[printer], root=str(self.root))
        record_collection([sample(98, 200)], root=str(self.root), run_id="same-level-before", collected_at="2026-01-02T01:00:00+00:00")
        seed_event(self.root, "SERIAL-1", {
            "eventId": "confirmed-before-retry|SERIAL-1|black",
            "type": "replacement_detected",
            "detectedAt": "2026-01-02T00:55:00+00:00",
            "serial": "SERIAL-1",
            "consumableKey": "black",
            "consumableName": "Black",
        })
        seed_purchases(self.root, "SERIAL-1", [
            {"id": "eligible", "consumableKey": "black", "purchaseDate": "2026-01-01", "stockStatus": "available"},
        ])

        result = record_collection(
            [sample(98, 201)], root=str(self.root), run_id="same-level-after", collected_at="2026-01-02T01:15:00+00:00",
            min_observation_interval_seconds=3600,
        )
        purchase = next(
            item for pool in load_pools(str(self.root)) for item in pool["purchases"]
            if (item.get("migration") or {}).get("sourceId") == "eligible"
        )

        self.assertEqual(result["observationsAdded"], 0)
        self.assertEqual(result["stockUnitsConsumed"], 1)
        self.assertEqual(purchase["stockStatus"], "used")
        self.assertEqual(purchase["replacementEventId"], "confirmed-before-retry|SERIAL-1|black")

    def test_legacy_migration_preserves_duplicate_rows_and_archives_source(self):
        obs = {
            "runId": "same-run", "collectedAt": "2026-01-01T00:00:00+00:00",
            "serial": "SERIAL-1", "printerId": 1, "printerName": "Demo",
            "key": "black", "name": "Black", "level": 20, "pageCounter": 100,
        }
        event = {"eventId": "event-1", "serial": "SERIAL-1", "printerId": 1, "consumableKey": "black", "detectedAt": "2026-01-02T00:00:00+00:00"}
        (self.root / "consumable_history.json").write_text(json.dumps({"observations": [obs, obs], "events": [event]}), encoding="utf-8")

        ensure_history_structure(printers=[{"id": 1, "name": "Demo", "serial": "SERIAL-1"}], root=str(self.root))
        migrated = read_all_history(str(self.root))
        ensure_history_structure(printers=[{"id": 1, "name": "Demo", "serial": "SERIAL-1"}], root=str(self.root))

        self.assertEqual(len(migrated["observations"]), 1)  # mesmo runId deduplicado no banco
        self.assertEqual(len(migrated["events"]), 1)
        self.assertFalse((self.root / "consumable_history.json").exists())
        self.assertTrue(list((self.root / "data/archive").rglob("consumable_history.json")))

    def test_new_printer_is_provisioned_and_replacement_is_recorded_once(self):
        printer = {"id": 1, "serial": "SERIAL-1", "name": "Demo"}
        ensure_history_structure(printers=[printer], root=str(self.root))
        first = sample(20, 100)
        second = sample(100, 200)
        record_collection([first], root=str(self.root), run_id="r1", collected_at="2026-01-01T00:00:00+00:00")
        result = record_collection([second], root=str(self.root), run_id="r2", collected_at="2026-01-01T01:00:00+00:00")
        duplicate = record_collection([second], root=str(self.root), run_id="r2", collected_at="2026-01-01T01:00:00+00:00")
        history = read_all_history(str(self.root))

        self.assertEqual(result["eventsAdded"], 1)
        self.assertEqual(duplicate["observationsAdded"], 0)
        self.assertEqual(len(history["observations"]), 2)
        self.assertEqual(len(history["events"]), 1)
        self.assertIsNone(history["events"][0]["pagesSincePreviousReplacement"])
        self.assertNotIn("pagesSinceFirstKnownReading", history["events"][0])
        self.assertEqual(history["events"][0]["pagesCycleStatus"], "unknown")
        self.assertFalse((self.root / "data/history/printers/SERIAL-1/readings/black.json").exists())

    def test_cycle_pages_subtract_absolute_counter_at_previous_replacement(self):
        printers = [
            {"id": 1, "serial": "SERIAL-1", "name": "Demo 1"},
            {"id": 2, "serial": "SERIAL-2", "name": "Demo 2"},
        ]
        ensure_history_structure(printers=printers, root=str(self.root))
        before_samples = []
        at_swap_samples = []
        expected_pages = {"SERIAL-1": 250, "SERIAL-2": 450}
        for printer, baseline in zip(printers, (1000, 4000)):
            serial = printer["serial"]
            seed_event(self.root, serial, {
                "eventId": f"manual:2025-12-01|{serial}|black", "type": "replacement_registered",
                "detectedAt": "2025-12-01T00:00:00+00:00", "consumableKey": "black",
                "pageCounter": baseline,
            })
            before = sample(20, baseline + 100, serial=serial, run_name=printer["name"])
            before["id"] = printer["id"]
            at_swap = sample(100, baseline + expected_pages[serial], serial=serial, run_name=printer["name"])
            at_swap["id"] = printer["id"]
            before_samples.append(before)
            at_swap_samples.append(at_swap)

        record_collection(before_samples, root=str(self.root), run_id="before-swap", collected_at="2026-01-01T00:00:00+00:00")
        result = record_collection(at_swap_samples, root=str(self.root), run_id="at-swap", collected_at="2026-01-02T00:00:00+00:00")
        history = read_all_history(str(self.root))
        detected = {event["serial"]: event for event in history["events"] if event.get("type") == "replacement_detected"}

        self.assertEqual(result["eventsAdded"], 2)
        self.assertEqual(set(detected), set(expected_pages))
        for serial, pages in expected_pages.items():
            self.assertEqual(detected[serial]["pagesBaseline"], 1000 if serial == "SERIAL-1" else 4000)
            self.assertEqual(detected[serial]["pageCounter"] - detected[serial]["pagesBaseline"], pages)
            self.assertEqual(detected[serial]["pagesSincePreviousReplacement"], pages)
            self.assertEqual(detected[serial]["pagesBaselineKind"], "desde_troca_anterior")
            self.assertEqual(detected[serial]["pagesCycleStatus"], "complete")
            self.assertEqual(detected[serial]["previousReplacementPageCounter"], 1000 if serial == "SERIAL-1" else 4000)

    def test_toner_replacement_is_detected_below_100_percent(self):
        ensure_history_structure(printers=[{"id": 1, "serial": "SERIAL-1", "name": "Demo"}], root=str(self.root))
        record_collection([sample(0, 100)], root=str(self.root), run_id="low", collected_at="2026-01-01T00:00:00+00:00")
        result = record_collection([sample(98, 200)], root=str(self.root), run_id="refilled", collected_at="2026-01-01T01:00:00+00:00")
        history = read_all_history(str(self.root))

        self.assertEqual(result["eventsAdded"], 1)
        self.assertEqual(history["events"][0]["previousLevel"], 0.0)
        self.assertEqual(history["events"][0]["currentLevel"], 98.0)

    def test_small_toner_increase_does_not_count_as_replacement(self):
        ensure_history_structure(printers=[{"id": 1, "serial": "SERIAL-1", "name": "Demo"}], root=str(self.root))
        record_collection([sample(68, 100)], root=str(self.root), run_id="first", collected_at="2026-01-01T00:00:00+00:00")
        result = record_collection([sample(88, 200)], root=str(self.root), run_id="small-increase", collected_at="2026-01-01T01:00:00+00:00")

        self.assertEqual(result["eventsAdded"], 0)

    def test_next_collection_backfills_a_missed_toner_transition(self):
        ensure_history_structure(printers=[{"id": 1, "serial": "SERIAL-1", "name": "Demo"}], root=str(self.root))
        record_collection([sample(0, 100)], root=str(self.root), run_id="low", collected_at="2026-01-01T00:00:00+00:00")
        seed_observation(self.root, "SERIAL-1", {
            "runId": "old-detector-run", "collectedAt": "2026-01-01T00:30:00+00:00",
            "printerId": 1, "serial": "SERIAL-1", "printerName": "Demo",
            "model": "Brother Demo", "location": "Teste", "pageCounter": 150,
            "key": "black", "name": "Black", "level": 98.0, "source": "toner",
        })
        seed_event(self.root, "SERIAL-1", {
            "eventId": "manual:2025-12-30|SERIAL-1|black", "type": "replacement_registered",
            "detectedAt": "2025-12-30T00:00:00", "consumableKey": "black",
            "pageCounter": None,
        })

        result = record_collection([sample(97, 200)], root=str(self.root), run_id="next-run", collected_at="2026-01-01T01:00:00+00:00")
        history = read_all_history(str(self.root))
        detected_events = [event for event in history["events"] if event.get("type") == "replacement_detected"]

        self.assertEqual(result["eventsAdded"], 1)
        self.assertEqual(len(detected_events), 1)
        self.assertEqual(detected_events[0]["detectedAt"], "2026-01-01T00:30:00+00:00")
        self.assertEqual(detected_events[0]["currentLevel"], 98.0)
        self.assertIsNone(detected_events[0]["pagesSincePreviousReplacement"])
        self.assertNotIn("pagesSinceFirstKnownReading", detected_events[0])
        self.assertEqual(detected_events[0]["pagesCycleStatus"], "unknown")
        self.assertEqual(detected_events[0]["pagesBaselineKind"], "sem_referencia")
        self.assertEqual(detected_events[0]["previousReplacementEventId"], "manual:2025-12-30|SERIAL-1|black")

    def test_legacy_cycle_count_is_not_used_as_page_counter_baseline(self):
        ensure_history_structure(printers=[{"id": 1, "serial": "SERIAL-1", "name": "Demo"}], root=str(self.root))
        seed_event(self.root, "SERIAL-1", {
            "eventId": "manual:2026-03-24|SERIAL-1|black",
            "type": "replacement_registered",
            "detectedAt": "2026-03-24T00:00:00+00:00",
            "consumableKey": "black",
            "pageCounter": None,
            "pagesSincePreviousReplacement": 35056,
            "pagesBaselineKind": "desde_troca_anterior",
        })

        record_collection([sample(9, 68997)], root=str(self.root), run_id="before-new-toner", collected_at="2026-09-28T15:18:29+00:00")
        record_collection([sample(98, 70833)], root=str(self.root), run_id="new-toner", collected_at="2026-10-09T10:32:17+00:00")
        history = read_all_history(str(self.root))
        detected = next(event for event in history["events"] if event.get("type") == "replacement_detected")
        self.assertEqual(detected["previousReplacementEventId"], "manual:2026-03-24|SERIAL-1|black")
        self.assertIsNone(detected["previousReplacementPageCounter"])
        self.assertIsNone(detected["pagesSincePreviousReplacement"])
        self.assertNotIn("pagesSinceFirstKnownReading", detected)
        self.assertIsNone(detected["pagesBaseline"])
        self.assertEqual(detected["pagesCycleStatus"], "unknown")

        record_collection([sample(10, 70900)], root=str(self.root), run_id="after-next-use", collected_at="2026-10-10T09:00:00+00:00")
        record_collection([sample(98, 71000)], root=str(self.root), run_id="following-toner", collected_at="2026-10-10T10:00:00+00:00")
        history = read_all_history(str(self.root))
        detections = [event for event in history["events"] if event.get("type") == "replacement_detected"]
        next_cycle = max(detections, key=lambda event: event["detectedAt"])
        self.assertEqual(next_cycle["previousReplacementPageCounter"], 70833)
        self.assertEqual(next_cycle["pagesSincePreviousReplacement"], 167)
        self.assertEqual(next_cycle["pagesCycleStatus"], "complete")

    def test_legacy_partial_page_counts_are_removed_during_migration(self):
        ensure_history_structure(printers=[{"id": 1, "serial": "SERIAL-1", "name": "Demo"}], root=str(self.root))
        seed_event(self.root, "SERIAL-1", {
            "eventId": "detected:2026-10-09|SERIAL-1|black",
            "type": "replacement_detected",
            "detectedAt": "2026-10-09T10:00:00+00:00",
            "consumableKey": "black",
            "pageCounter": 70833,
            "pagesSincePreviousReplacement": None,
            "pagesSinceFirstKnownReading": 1836,
            "pagesCycleStatus": "partial",
            "pagesCalculationSource": "first_known_counter",
            "pagesBaseline": 68997,
            "pagesBaselineKind": "desde_inicio_do_historico",
        })

        ensure_history_structure(printers=[{"id": 1, "serial": "SERIAL-1", "name": "Demo"}], root=str(self.root))
        migrated = read_all_history(str(self.root))["events"][-1]

        self.assertIsNone(migrated["pagesSincePreviousReplacement"])
        self.assertNotIn("pagesSinceFirstKnownReading", migrated)
        self.assertEqual(migrated["pagesCycleStatus"], "unknown")
        self.assertEqual(migrated["pagesCalculationSource"], "no_counter_baseline")
        self.assertIsNone(migrated["pagesBaseline"])
        self.assertEqual(migrated["pagesBaselineKind"], "sem_referencia")

    def test_registration_updates_inventory_partitioned_snapshot_and_history(self):
        (self.root / "config").mkdir(parents=True, exist_ok=True)
        (self.root / "config" / "printer_data.json").write_text("[]", encoding="utf-8")
        source_profiles = Path(__file__).resolve().parent / "fixtures" / "printer_selectors.json"
        (self.root / "config" / "printer_selectors.json").write_bytes(source_profiles.read_bytes())
        (self.root / "collected_data.json").write_text("[]", encoding="utf-8")
        values = {"name": "Nova", "serial": "S-NEW", "model": "M", "manufacturer": "brother", "location": "Sala", "ip": "192.0.2.10"}

        record = register_printer(values, root=str(self.root))
        with open_store(str(self.root)) as store:
            inventory = store.list_printer_records(active_only=True)
            snapshot = store.get_derived_state("printer_snapshot", "S-NEW").payload
        index = ensure_history_structure(root=str(self.root))

        self.assertEqual(record["id"], 1)
        self.assertEqual(len(inventory), 1)
        self.assertEqual(snapshot["monitorStatus"], "Aguardando primeira coleta")
        self.assertEqual(index["printers"][0]["serial"], "S-NEW")
        with self.assertRaises(ValueError):
            register_printer(values, root=str(self.root))
        with open_store(str(self.root)) as store:
            self.assertEqual(len(store.list_printer_records(active_only=True)), 1)

    def test_concurrent_collectors_do_not_overwrite_each_other(self):
        ensure_history_structure(printers=[{"id": 1, "serial": "SERIAL-1", "name": "Demo"}], root=str(self.root))
        samples = [sample(55, 100), sample(54, 101)]
        def write(index):
            return record_collection(
                [samples[index]], root=str(self.root), run_id=f"parallel-{index}",
                collected_at=f"2026-02-01T0{index}:00:00+00:00",
            )
        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(write, range(2)))
        self.assertEqual(len(read_all_history(str(self.root))["observations"]), 2)


if __name__ == "__main__":
    unittest.main()
