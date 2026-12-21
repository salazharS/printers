import unittest
from datetime import date

from printers44.home_summary import daily_page_total, page_delta_since_previous_reading, _printer_dashboard_state, _recent_replacements, _last_toner_cycle


class DailyPageTotalTests(unittest.TestCase):
    def test_requires_two_distinct_same_day_counters(self):
        observations = [
            {"collectedAt": "2026-10-19T08:00:00-03:00", "pageCounter": 1200},
            {"collectedAt": "2026-10-19T08:00:00-03:00", "pageCounter": 1200},
        ]
        self.assertIsNone(daily_page_total(observations, date(2026, 10, 19)))

    def test_calculates_delta_from_first_to_last_same_day_reading(self):
        observations = [
            {"collectedAt": "2026-10-19T08:00:00-03:00", "pageCounter": 1200},
            {"collectedAt": "2026-10-19T12:00:00-03:00", "pageCounter": 1255},
            {"collectedAt": "2026-10-18T18:00:00-03:00", "pageCounter": 1100},
        ]
        self.assertEqual(daily_page_total(observations, date(2026, 10, 19)), 55)

    def test_does_not_report_delta_across_a_counter_reset(self):
        observations = [
            {"collectedAt": "2026-10-19T08:00:00-03:00", "pageCounter": 1255},
            {"collectedAt": "2026-10-19T12:00:00-03:00", "pageCounter": 12},
        ]
        self.assertIsNone(daily_page_total(observations, date(2026, 10, 19)))


class PrinterDashboardStateTests(unittest.TestCase):
    def test_errors_and_unavailable_printers_are_critical(self):
        for status in ("error", "offline"):
            with self.subTest(status=status):
                self.assertEqual(_printer_dashboard_state({"name": "Impressora"}, {"status": status})[0], "critical")

    def test_empty_supply_is_critical(self):
        snapshot = {"status": "alerta", "toners": [{"name": "Black", "level": 0}]}
        kind, detail = _printer_dashboard_state({"name": "Impressora"}, snapshot)
        self.assertEqual(kind, "critical")
        self.assertIn("esgotado", detail)

    def test_low_supply_or_monitor_warning_is_an_alert(self):
        snapshot = {"status": "online", "toners": [{"name": "Black", "level": 8}]}
        self.assertEqual(_printer_dashboard_state({}, snapshot)[0], "alert")
        monitor = {"status": "online", "monitorStatus": "Papel preso"}
        self.assertEqual(_printer_dashboard_state({}, monitor)[0], "alert")

    def test_normal_printer_is_not_listed(self):
        self.assertEqual(_printer_dashboard_state({}, {"status": "online", "toners": [{"name": "Black", "level": 80}]}), (None, ""))


class RecentReplacementTests(unittest.TestCase):
    def test_keeps_five_latest_manual_and_automatic_events(self):
        records = [
            {"eventId": "auto-oldest", "kind": "replacement", "date": "2026-12-17T10:00:00-03:00", "manualEntry": False},
            {"eventId": "auto-older", "kind": "replacement", "date": "2026-12-17T10:05:00-03:00", "manualEntry": False},
            {"eventId": "auto-middle", "kind": "replacement", "date": "2026-12-17T10:10:00-03:00", "manualEntry": False},
            {"eventId": "manual-known", "kind": "replacement", "date": "2026-12-17T10:20:00-03:00", "manualEntry": True},
            {"eventId": "auto-new", "kind": "replacement", "date": "2026-12-17T10:15:00-03:00", "manualEntry": False},
            {"eventId": "manual-unknown", "kind": "replacement", "date": "", "registeredAt": "2026-12-17T10:25:00-03:00", "dateStatus": "unknown", "manualEntry": True},
            {"eventId": "reading", "kind": "reading", "date": "2026-12-17T10:30:00-03:00"},
        ]

        latest = _recent_replacements(records)

        self.assertEqual([item["eventId"] for item in latest], ["manual-unknown", "manual-known", "auto-new", "auto-middle", "auto-older"])
        self.assertEqual(latest[0]["date"], "2026-12-17T10:25:00-03:00")
        self.assertEqual(len(latest), 5)


class TonerCycleAutonomyTests(unittest.TestCase):
    def setUp(self):
        self.printer = {
            "name": "Impressora sintética",
            "serial": "SYN-TONER",
            "consumables": [
                {"key": "black", "name": "Toner preto"},
                {"key": "drum", "name": "Unidade de imagem"},
            ],
        }

    def test_uses_latest_complete_toner_cycle_and_ignores_other_supplies(self):
        events = [
            {
                "type": "replacement_detected",
                "consumableKey": "black",
                "consumableName": "Toner preto",
                "detectedAt": "2026-12-18T09:00:00-03:00",
                "pagesCycleStatus": "complete",
                "pagesSincePreviousReplacement": 12500,
            },
            {
                "type": "replacement_detected",
                "consumableKey": "drum",
                "consumableName": "Unidade de imagem",
                "detectedAt": "2026-12-19T09:00:00-03:00",
                "pagesCycleStatus": "complete",
                "pagesSincePreviousReplacement": 40000,
            },
        ]

        result = _last_toner_cycle(self.printer, events)

        self.assertEqual(result["consumable"], "Toner preto")
        self.assertEqual(result["pages"], 12500)
        self.assertEqual(result["cycleStatus"], "complete")

    def test_latest_manual_unknown_cycle_does_not_fall_back_to_older_measurement(self):
        events = [
            {
                "type": "replacement_detected",
                "consumableKey": "black",
                "consumableName": "Toner preto",
                "detectedAt": "2026-12-18T09:00:00-03:00",
                "pagesCycleStatus": "complete",
                "pagesSincePreviousReplacement": 12500,
            },
            {
                "type": "replacement_registered",
                "consumableKey": "black",
                "consumableName": "Toner preto",
                "detectedAt": "",
                "registeredAt": "2026-12-19T09:00:00-03:00",
                "dateStatus": "unknown",
                "pagesCycleStatus": "unknown",
                "pagesSincePreviousReplacement": None,
            },
        ]

        result = _last_toner_cycle(self.printer, events)

        self.assertIsNone(result["pages"])
        self.assertEqual(result["cycleStatus"], "unknown")
        self.assertEqual(result["dateStatus"], "unknown")

    def test_missing_toner_replacement_is_explicitly_unknown(self):
        result = _last_toner_cycle(self.printer, [])

        self.assertIsNone(result["pages"])
        self.assertEqual(result["cycleStatus"], "no_cycle")


TODAY = date(2026, 12, 18)


def observation(collected_at, page_counter):
    return {"collectedAt": collected_at, "pageCounter": page_counter}


class PageDeltaSincePreviousReadingTests(unittest.TestCase):
    def test_single_reading_today_uses_previous_day_baseline(self):
        result = page_delta_since_previous_reading(
            [
                observation("2026-12-17T08:00:00-03:00", 1200),
                observation("2026-12-18T08:00:00-03:00", 1275),
            ],
            TODAY,
        )

        self.assertEqual(result["pages"], 75)
        self.assertEqual(result["baselineAt"], "2026-12-17T08:00:00-03:00")
        self.assertEqual(result["measuredAt"], "2026-12-18T08:00:00-03:00")

    def test_uses_immediately_previous_reading_when_multiple_exist_today(self):
        result = page_delta_since_previous_reading(
            [
                observation("2026-12-17T08:00:00-03:00", 1200),
                observation("2026-12-18T08:00:00-03:00", 1275),
                observation("2026-12-18T10:00:00-03:00", 1300),
            ],
            TODAY,
        )

        self.assertEqual(result["pages"], 25)
        self.assertEqual(result["baselineAt"], "2026-12-18T08:00:00-03:00")

    def test_duplicate_partition_rows_at_same_time_are_deduplicated(self):
        result = page_delta_since_previous_reading(
            [
                observation("2026-12-17T08:00:00-03:00", 1200),
                observation("2026-12-17T08:00:00-03:00", 1200),
                observation("2026-12-18T08:00:00-03:00", 1275),
                observation("2026-12-18T08:00:00-03:00", 1275),
            ],
            TODAY,
        )

        self.assertEqual(result["pages"], 75)

    def test_conflicting_current_or_baseline_counter_is_unknown(self):
        conflicting_current = [
            observation("2026-12-17T08:00:00-03:00", 1200),
            observation("2026-12-18T08:00:00-03:00", 1275),
            observation("2026-12-18T08:00:00-03:00", 1276),
        ]
        conflicting_baseline = [
            observation("2026-12-17T08:00:00-03:00", 1200),
            observation("2026-12-17T08:00:00-03:00", 1201),
            observation("2026-12-18T08:00:00-03:00", 1275),
        ]

        self.assertIsNone(page_delta_since_previous_reading(conflicting_current, TODAY))
        self.assertIsNone(page_delta_since_previous_reading(conflicting_baseline, TODAY))

    def test_missing_baseline_or_counter_reset_is_unknown(self):
        no_baseline = [observation("2026-12-18T08:00:00-03:00", 1275)]
        counter_reset = [
            observation("2026-12-17T08:00:00-03:00", 1300),
            observation("2026-12-18T08:00:00-03:00", 1275),
        ]

        self.assertIsNone(page_delta_since_previous_reading(no_baseline, TODAY))
        self.assertIsNone(page_delta_since_previous_reading(counter_reset, TODAY))

    def test_same_day_total_remains_strictly_confirmed_by_two_readings(self):
        one_reading = [observation("2026-12-18T08:00:00-03:00", 1275)]
        two_readings = [
            observation("2026-12-18T08:00:00-03:00", 1275),
            observation("2026-12-18T10:00:00-03:00", 1300),
        ]

        self.assertIsNone(daily_page_total(one_reading, TODAY))
        self.assertEqual(daily_page_total(two_readings, TODAY), 25)

if __name__ == "__main__":
    unittest.main()
