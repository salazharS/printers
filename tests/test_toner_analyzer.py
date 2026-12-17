import json
import tempfile
import unittest
from pathlib import Path

from printers44.toner_analyzer import calculate_consumable, classify_procurement_status


class ProcurementPolicyTests(unittest.TestCase):
    def test_toner_without_stock_requires_purchase_except_at_critical_level(self):
        toner = {"key": "black", "name": "Black"}
        self.assertEqual(classify_procurement_status(toner, 49, 0, None), "purchase_recommended")
        self.assertEqual(classify_procurement_status(toner, 10, 0, None), "critical_no_stock")
        self.assertEqual(classify_procurement_status(toner, 0, 0, None), "critical_no_stock")

    def test_toner_with_stock_uses_strict_twenty_workday_cutoff(self):
        toner = {"key": "black", "name": "Black"}
        self.assertEqual(classify_procurement_status(toner, 49, 1, 19), "purchase_recommended")
        self.assertEqual(classify_procurement_status(toner, 49, 1, 20), "ok")
        self.assertEqual(classify_procurement_status(toner, 9, 1, 3), "purchase_recommended")
        self.assertEqual(classify_procurement_status(toner, 49, 1, None), "insufficient")

    def test_other_consumables_recommend_purchase_at_twenty_percent_regardless_of_stock(self):
        drum = {"key": "drum unit", "name": "Drum Unit"}
        self.assertEqual(classify_procurement_status(drum, 21, 0, None), "ok")
        self.assertEqual(classify_procurement_status(drum, 20, 0, None), "purchase_recommended")
        self.assertEqual(classify_procurement_status(drum, 11, 1, 20), "purchase_recommended")
        self.assertEqual(classify_procurement_status(drum, 10, 0, None), "critical_no_stock")

    def test_calculation_stores_status_and_immediate_purchase_date(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            printer = {"serial": "TEST-1"}
            folder = root / "data" / "history" / "printers" / "TEST-1" / "readings"
            folder.mkdir(parents=True)
            (folder / "black.json").write_text(json.dumps({
                "observations": [
                    {"collectedAt": "2026-10-14T10:00:00-03:00", "pageCounter": 1000, "level": 55},
                    {"collectedAt": "2026-10-15T10:00:00-03:00", "pageCounter": 1100, "level": 49},
                ]
            }), encoding="utf-8")
            replacements = [
                {"consumableKey": "black", "pagesCycleStatus": "complete", "pagesSincePreviousReplacement": 10000},
                {"consumableKey": "black", "pagesCycleStatus": "complete", "pagesSincePreviousReplacement": 10000},
            ]
            purchases = [{"consumableKey": "black", "stockStatus": "available", "amountPaid": 100}]

            result = calculate_consumable(
                str(root), printer, {"key": "black", "name": "Black"}, replacements, purchases
            )

            self.assertEqual(result["dataStatus"], "ok")
            self.assertEqual(result["procurementStatus"], "ok")
            self.assertEqual(result["recommendedPurchaseDate"], None)
            self.assertIn("20 dias úteis ou mais", result["procurementStatusReason"])

    def test_critical_no_stock_is_visible_even_when_forecast_samples_are_insufficient(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            printer = {"serial": "TEST-2"}
            folder = root / "data" / "history" / "printers" / "TEST-2" / "readings"
            folder.mkdir(parents=True)
            (folder / "black.json").write_text(json.dumps({
                "observations": [{"collectedAt": "2026-10-15T10:00:00-03:00", "level": 10}]
            }), encoding="utf-8")

            result = calculate_consumable(
                str(root), printer, {"key": "black", "name": "Black"}, [], []
            )

            self.assertEqual(result["dataStatus"], "insufficient")
            self.assertEqual(result["procurementStatus"], "critical_no_stock")
            self.assertEqual(result["recommendedPurchaseDate"], "2026-10-15")


if __name__ == "__main__":
    unittest.main()
