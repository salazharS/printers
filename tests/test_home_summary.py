import unittest
from datetime import date

from printers44.home_summary import daily_page_total, _printer_dashboard_state, _recent_replacements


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

if __name__ == "__main__":
    unittest.main()
