import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from printers44.history_storage import ensure_history_structure, record_collection
from printers44.inventory_storage import add_purchase_units, consume_manual_units, discard_manual_units, load_pools, migrate_legacy_purchases, purchases_for_printer, rebuild_inventory_index
from printers44.register_toner import register_bulk, remove_from_stock


def printer(serial, name, model="Brother Demo"):
    return {"id": serial, "serial": serial, "name": name, "model": model, "location": "Teste"}


def sample(serial, name, model, level, counter, run_id):
    return {
        "id": serial,
        "serial": serial,
        "name": name,
        "model": model,
        "location": "Teste",
        "status": "online",
        "errorMessage": None,
        "toners": [{"name": "Black", "level": level}],
        "maintenance": {"sections": [{"title": "Node Information", "items": [{"label": "Page Counter", "value": str(counter)}]}]},
    }


class SharedInventoryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "config").mkdir(parents=True, exist_ok=True)
        (self.root / "config" / "printer_data.json").write_text("[]", encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def test_migration_is_idempotent_and_unifies_same_sku_from_printer_ledgers(self):
        reference = printer("SERIAL-A", "A")
        (self.root / "config" / "printer_data.json").write_text(json.dumps([reference]), encoding="utf-8")
        folder = self.root / "data/history/printers/SERIAL-A"
        folder.mkdir(parents=True)
        (folder / "consumable_purchases.json").write_text(json.dumps({"purchases": [
            {"id": "unit-1", "consumableKey": "black", "consumableName": "Black", "brand": "Brother", "model": "TN-B021", "amountPaid": 89, "purchaseDate": "2026-01-01", "stockStatus": "available"},
        ]}), encoding="utf-8")
        # The matching legacy row is a duplicate and must not create another unit.
        (folder / "toner_purchases.json").write_text(json.dumps({"purchases": [
            {"id": "unit-1", "brand": "Brother", "model": "TN-B021", "amountPaid": 89, "purchaseDate": "2026-01-01", "stockStatus": "available"},
        ]}), encoding="utf-8")

        ensure_history_structure(printers=[reference], root=str(self.root))
        first = {"purchasesImported": 1}  # migração única v5 na subida
        second = migrate_legacy_purchases(str(self.root))
        pools = load_pools(str(self.root), "black")

        self.assertEqual(first["purchasesImported"], 1)
        self.assertEqual(second["purchasesImported"], 0)
        self.assertEqual(sum(len(pool["purchases"]) for pool in pools), 1)
        self.assertEqual(pools[0]["compatiblePrinterModels"], ["Brother Demo"])
        self.assertFalse((folder / "consumable_purchases.json").exists())
        self.assertTrue(list((self.root / "data/archive").rglob("consumable_purchases.json")))

    def test_pool_is_visible_only_to_compatible_printer_models(self):
        compatible = printer("SERIAL-A", "A", "Brother Demo")
        other = printer("SERIAL-B", "B", "Brother Other")
        ensure_history_structure(printers=[compatible, other], root=str(self.root))
        add_purchase_units(
            str(self.root), compatible, {"key": "black", "name": "Black"},
            "Brother", "TN-B021", 89, 2, ["Brother Demo"], purchase_date="2026-01-01",
        )

        visible = purchases_for_printer(str(self.root), compatible, [{"key": "black"}])
        invisible = purchases_for_printer(str(self.root), other, [{"key": "black"}])

        self.assertEqual(len(visible), 2)
        self.assertEqual(len(invisible), 0)

    def test_printer_group_pool_is_visible_only_to_members_even_for_same_model(self):
        member = {**printer("SERIAL-A", "A"), "printerPoolId": "pequeno-porte", "printerPoolName": "Pequeno porte"}
        outsider = {**printer("SERIAL-B", "B"), "printerPoolId": "grande-porte", "printerPoolName": "Grande porte"}
        ensure_history_structure(printers=[member, outsider], root=str(self.root))
        add_purchase_units(
            str(self.root), member, {"key": "black", "name": "Black"},
            "Brother", "TN-B021", 89, 2, ["Brother Demo"],
            stock_scope_type="printer_pool", target_printer_pool_id="pequeno-porte",
            target_printer_pool_name="Pequeno porte",
        )

        visible = purchases_for_printer(str(self.root), member, [{"key": "black"}])
        invisible = purchases_for_printer(str(self.root), outsider, [{"key": "black"}])

        self.assertEqual(2, len(visible))
        self.assertEqual("Pequeno porte", visible[0]["targetPrinterPoolName"])
        self.assertEqual([], invisible)

    def test_named_printer_pool_refuses_manual_consumption_by_nonmember(self):
        member = {**printer("SERIAL-A", "A"), "printerPoolId": "shared"}
        outsider = {**printer("SERIAL-B", "B"), "printerPoolId": "other"}
        ensure_history_structure(printers=[member, outsider], root=str(self.root))
        add_purchase_units(
            str(self.root), member, {"key": "black", "name": "Black"},
            "Brother", "TN-B021", 89, 1, ["Brother Demo"],
            stock_scope_type="printer_pool", target_printer_pool_id="shared",
        )
        pool = load_pools(str(self.root), "black")[0]
        unit = {**pool["purchases"][0], "path": pool["path"]}

        with self.assertRaisesRegex(ValueError, "compatível com o pool"):
            consume_manual_units(str(self.root), [unit], outsider)
        self.assertEqual("available", load_pools(str(self.root), "black")[0]["purchases"][0]["stockStatus"])

    def test_model_specific_purchase_is_separate_from_shared_pool(self):
        target = printer("SERIAL-A", "A", "Brother Demo")
        other = printer("SERIAL-B", "B", "Brother Other")
        ensure_history_structure(printers=[target, other], root=str(self.root))
        consumable = {"key": "black", "name": "Black"}
        add_purchase_units(
            str(self.root), target, consumable,
            "Brother", "TN-B021", 89, 1, ["Brother Demo"],
            purchase_date="2026-01-01", allocation_type="model_specific",
        )
        add_purchase_units(
            str(self.root), target, consumable,
            "Brother", "TN-B021", 89, 1, ["Brother Demo", "Brother Other"],
            purchase_date="2026-01-02",
        )

        pools = load_pools(str(self.root), "black")
        target_units = purchases_for_printer(str(self.root), target, [{"key": "black"}])
        other_units = purchases_for_printer(str(self.root), other, [{"key": "black"}])

        self.assertEqual(len(pools), 2)
        self.assertEqual(sum(item["stockStatus"] == "available" for item in target_units), 2)
        self.assertEqual(sum(item["stockStatus"] == "available" for item in other_units), 1)
        self.assertEqual([item["allocationType"] for item in target_units].count("model_specific"), 1)
        self.assertEqual(other_units[0]["allocationType"], "shared")
        self.assertEqual(other_units[0]["compatiblePrinterModels"], ["Brother Demo", "Brother Other"])

    def test_model_specific_pool_rejects_more_than_one_target_model(self):
        target = printer("SERIAL-A", "A", "Brother Demo")
        ensure_history_structure(printers=[target], root=str(self.root))

        with self.assertRaisesRegex(ValueError, "exatamente um modelo"):
            add_purchase_units(
                str(self.root), target, {"key": "black", "name": "Black"},
                "Brother", "TN-B021", 89, 1, ["Brother Demo", "Brother Other"],
                allocation_type="model_specific",
            )

    def test_registration_flow_passes_selected_named_pool_to_stock(self):
        reference = printer("SERIAL-A", "A", "Brother Demo")
        option = {
            "printer": reference,
            "consumable": {"key": "black", "name": "Black"},
            "model": "Brother Demo",
            "referenceName": "A",
        }
        with patch("printers44.register_toner._reference_options", return_value=[option]), \
                patch("printers44.register_toner._stock_scope_options", return_value=[{"type": "printer_pool", "id": "grupo", "name": "Grupo", "members": [reference]}]), \
                patch("printers44.register_toner.add_purchase_units", return_value=1) as add_units, \
                patch("builtins.input", side_effect=["1", "Brother", "TN-B021", "89,00", "1", "2"]):
            register_bulk(str(self.root), [reference])

        self.assertEqual(add_units.call_args.args[7], ["Brother Demo"])
        self.assertEqual(add_units.call_args.kwargs["stock_scope_type"], "printer_pool")
        self.assertEqual(add_units.call_args.kwargs["target_printer_pool_id"], "grupo")

    def test_manual_discard_removes_unit_from_stock_without_printer_attribution(self):
        target = printer("SERIAL-A", "A", "Brother Demo")
        ensure_history_structure(printers=[target], root=str(self.root))
        add_purchase_units(
            str(self.root), target, {"key": "black", "name": "Black"},
            "Brother", "TN-B021", 89, 1, ["Brother Demo"], purchase_date="2026-01-01",
        )
        unit = load_pools(str(self.root), "black")[0]["purchases"][0]
        unit["path"] = load_pools(str(self.root), "black")[0]["path"]

        self.assertEqual(discard_manual_units(str(self.root), [unit]), 1)
        discarded = load_pools(str(self.root), "black")[0]["purchases"][0]
        index_entry = next(row for row in rebuild_inventory_index(str(self.root))["pools"] if row["key"] == "black")

        self.assertEqual(discarded["stockStatus"], "discarded")
        self.assertTrue(discarded["discardedAt"])
        self.assertEqual(discarded["stockMovementSource"], "manual_discard")
        self.assertNotIn("usedByPrinterSerial", discarded)
        self.assertEqual(discarded["amountPaid"], 89)
        self.assertEqual(index_entry["stockAvailable"], 0)
        self.assertEqual(discard_manual_units(str(self.root), [unit]), 0)

    def test_manual_stock_menu_routes_zero_to_discard(self):
        target = printer("SERIAL-A", "A", "Brother Demo")
        ensure_history_structure(printers=[target], root=str(self.root))
        from printers44.storage import open_store
        with open_store(str(self.root)) as store:
            row = store.get_printer_by_serial("SERIAL-A")
            store.insert_observation_dict(row.id, {"serial": "SERIAL-A", "key": "black", "name": "Black", "level": 50, "collectedAt": "2026-01-01T00:00:00-03:00", "runId": "seed-menu"})
        add_purchase_units(
            str(self.root), target, {"key": "black", "name": "Black"},
            "Brother", "TN-B021", 89, 1, ["Brother Demo"], purchase_date="2026-01-01",
        )

        with patch("builtins.input", side_effect=["1", "0"]):
            remove_from_stock(str(self.root), [target])

        self.assertEqual(load_pools(str(self.root), "black")[0]["purchases"][0]["stockStatus"], "discarded")

    def test_sku_punctuation_variants_share_one_canonical_pool(self):
        reference = printer("SERIAL-A", "A")
        ensure_history_structure(printers=[reference], root=str(self.root))
        consumable = {"key": "black", "name": "Black"}
        add_purchase_units(
            str(self.root), reference, consumable,
            "Brother", "TN-B021", 89, 1, ["Brother Demo"], purchase_date="2026-01-01",
        )
        add_purchase_units(
            str(self.root), reference, consumable,
            "Brother", "TNB021", 89, 1, ["Brother Demo"], purchase_date="2026-01-02",
        )

        pools = load_pools(str(self.root), "black")

        self.assertEqual(len(pools), 1)
        self.assertEqual(len(pools[0]["purchases"]), 2)

    def test_confirmed_swap_consumes_shared_pool_and_attributes_actual_printer(self):
        reference = printer("SERIAL-A", "Referência")
        consumer = printer("SERIAL-B", "Consumidora")
        ensure_history_structure(printers=[reference, consumer], root=str(self.root))
        add_purchase_units(
            str(self.root), reference, {"key": "black", "name": "Black"},
            "Brother", "TN-B021", 89, 1, ["Brother Demo"], purchase_date="2026-01-01",
        )
        record_collection(
            [sample("SERIAL-B", "Consumidora", "Brother Demo", 40, 100, "baseline")],
            root=str(self.root), run_id="before", collected_at="2026-01-02T00:00:00+00:00",
        )
        result = record_collection(
            [sample("SERIAL-B", "Consumidora", "Brother Demo", 100, 200, "replacement")],
            root=str(self.root), run_id="replacement", collected_at="2026-01-03T00:00:00+00:00",
        )
        unit = load_pools(str(self.root), "black")[0]["purchases"][0]

        self.assertEqual(result["stockUnitsConsumed"], 1)
        self.assertEqual(unit["stockStatus"], "used")
        self.assertEqual(unit["usedByPrinterSerial"], "SERIAL-B")
        self.assertEqual(unit["usedByPrinterName"], "Consumidora")
        self.assertEqual(unit["stockMovementSource"], "confirmed_replacement")
        self.assertEqual(unit["replacementEventId"], "replacement|SERIAL-B|black")


if __name__ == "__main__":
    unittest.main()
