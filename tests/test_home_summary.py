import unittest
import json
import tempfile
from datetime import date, datetime
from pathlib import Path

from printers44.home_summary import build_summary, daily_page_total, page_delta_since_previous_reading, _printer_dashboard_state, _recent_replacements, _fleet_status, _last_toner_cycle


def assert_same_instant(case, actual_iso, expected_iso):
    """Compara instantes, nao a representacao: baselineAt/measuredAt saem
    no fuso local da maquina (astimezone()), entao o offset varia conforme
    o ambiente (America/Sao_Paulo, UTC, ...). O instante e o contrato."""
    case.assertEqual(datetime.fromisoformat(actual_iso), datetime.fromisoformat(expected_iso))


class DailyPageTotalTests(unittest.TestCase):
    def test_requires_a_valid_pair_of_distinct_counters(self):
        observations = [
            {"collectedAt": "2026-10-19T08:00:00-03:00", "pageCounter": 1200},
            {"collectedAt": "2026-10-19T08:00:00-03:00", "pageCounter": 1200},
        ]
        self.assertIsNone(daily_page_total(observations, date(2026, 10, 19)))

    def test_includes_prior_day_baseline_and_sums_deltas_ending_today(self):
        observations = [
            {"collectedAt": "2026-10-19T08:00:00-03:00", "pageCounter": 1200},
            {"collectedAt": "2026-10-19T12:00:00-03:00", "pageCounter": 1255},
            {"collectedAt": "2026-10-18T18:00:00-03:00", "pageCounter": 1100},
        ]
        self.assertEqual(daily_page_total(observations, date(2026, 10, 19)), 155)

    def test_matches_report_sum_across_multiple_readings_today(self):
        observations = [
            {"collectedAt": "2026-10-18T18:00:00-03:00", "pageCounter": 1000},
            {"collectedAt": "2026-10-19T08:00:00-03:00", "pageCounter": 1080},
            {"collectedAt": "2026-10-19T12:00:00-03:00", "pageCounter": 1150},
            {"collectedAt": "2026-10-19T16:00:00-03:00", "pageCounter": 1199},
        ]
        self.assertEqual(daily_page_total(observations, date(2026, 10, 19)), 199)

    def test_single_reading_today_without_a_baseline_is_unknown(self):
        observations = [{"collectedAt": "2026-10-19T08:00:00-03:00", "pageCounter": 1200}]
        self.assertIsNone(daily_page_total(observations, date(2026, 10, 19)))

    def test_conflicting_counter_at_today_or_its_baseline_is_unknown(self):
        conflicting_today = [
            {"collectedAt": "2026-10-18T18:00:00-03:00", "pageCounter": 1100},
            {"collectedAt": "2026-10-19T08:00:00-03:00", "pageCounter": 1200},
            {"collectedAt": "2026-10-19T08:00:00-03:00", "pageCounter": 1201},
        ]
        conflicting_baseline = [
            {"collectedAt": "2026-10-18T18:00:00-03:00", "pageCounter": 1100},
            {"collectedAt": "2026-10-18T18:00:00-03:00", "pageCounter": 1101},
            {"collectedAt": "2026-10-19T08:00:00-03:00", "pageCounter": 1200},
        ]
        self.assertIsNone(daily_page_total(conflicting_today, date(2026, 10, 19)))
        self.assertIsNone(daily_page_total(conflicting_baseline, date(2026, 10, 19)))

    def test_does_not_report_delta_across_a_counter_reset(self):
        observations = [
            {"collectedAt": "2026-10-19T08:00:00-03:00", "pageCounter": 1255},
            {"collectedAt": "2026-10-19T12:00:00-03:00", "pageCounter": 12},
        ]
        self.assertIsNone(daily_page_total(observations, date(2026, 10, 19)))


class HomeSummaryDailyProductionTests(unittest.TestCase):
    def test_kpi_and_chart_share_the_report_style_total(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            history = root / "data" / "history"
            observations = [
                {"collectedAt": "2026-12-17T18:00:00-03:00", "pageCounter": 1000},
                {"collectedAt": "2026-12-18T08:00:00-03:00", "pageCounter": 1080},
                {"collectedAt": "2026-12-18T12:00:00-03:00", "pageCounter": 1150},
                {"collectedAt": "2026-12-18T16:00:00-03:00", "pageCounter": 1199},
            ]
            printer = {
                "name": "Impressora sintética",
                "serial": "SYN-001",
                "snapshotFile": "printers/SYN-001/latest.json",
                "consumables": [{"file": "printers/SYN-001/consumables/black.json"}],
            }
            index_path = history / "index.json"
            observations_path = history / "printers" / "SYN-001" / "consumables" / "black.json"
            index_path.parent.mkdir(parents=True)
            observations_path.parent.mkdir(parents=True)
            index_path.write_text(json.dumps({"printers": [printer]}), encoding="utf-8")
            observations_path.write_text(json.dumps({"observations": observations}), encoding="utf-8")

            summary = build_summary(root, date(2026, 12, 18))

            self.assertEqual(summary["pagesPrintedToday"], 199)
            self.assertEqual(summary["pagesByPrinter"][0]["pages"], 199)
            self.assertEqual(summary["productionByPrinter"][0]["pages"], 199)
            assert_same_instant(self, summary["productionByPrinter"][0]["baselineAt"], "2026-12-17T18:00:00-03:00")

    def test_partial_daily_total_keeps_known_subtotal_and_unknown_printer(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            history = root / "data" / "history"
            printers = []
            for name, serial in (("Impressora sintética A", "SYN-101"), ("Impressora sintética B", "SYN-102")):
                printers.append({
                    "name": name,
                    "serial": serial,
                    "snapshotFile": f"printers/{serial}/latest.json",
                    "consumables": [{"file": f"printers/{serial}/consumables/black.json"}],
                })
            index_path = history / "index.json"
            index_path.parent.mkdir(parents=True)
            index_path.write_text(json.dumps({"printers": printers}), encoding="utf-8")

            observations_by_serial = {
                "SYN-101": [
                    {"collectedAt": "2026-12-17T18:00:00-03:00", "pageCounter": 1000},
                    {"collectedAt": "2026-12-18T08:00:00-03:00", "pageCounter": 1080},
                    {"collectedAt": "2026-12-18T12:00:00-03:00", "pageCounter": 1150},
                    {"collectedAt": "2026-12-18T16:00:00-03:00", "pageCounter": 1199},
                ],
                "SYN-102": [
                    {"collectedAt": "2026-12-18T08:00:00-03:00", "pageCounter": 500},
                ],
            }
            for serial, observations in observations_by_serial.items():
                path = history / "printers" / serial / "consumables" / "black.json"
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps({"observations": observations}), encoding="utf-8")

            summary = build_summary(root, date(2026, 12, 18))

            self.assertIsNone(summary["pagesPrintedToday"])
            self.assertEqual(summary["pagesTodayKnownSubtotal"], 199)
            self.assertEqual(summary["pagesTodayCoverage"], 1)
            self.assertEqual([row["pages"] for row in summary["productionByPrinter"]], [199, None])


class PrinterDashboardStateTests(unittest.TestCase):
    def test_error_is_critical_and_offline_is_its_own_state(self):
        self.assertEqual(_printer_dashboard_state({"name": "Impressora"}, {"status": "error"})[0], "critical")
        kind, detail = _printer_dashboard_state({"name": "Impressora"}, {"status": "offline"})
        self.assertEqual(kind, "offline")
        self.assertIn("Offline", detail)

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


class FleetStatusTests(unittest.TestCase):
    def test_counts_each_printer_once_by_its_last_collection_state(self):
        printers = [{}, {}, {}, {}, {}]
        snapshots = [
            {"status": "online", "monitorStatus": "Em espera", "toners": [{"name": "Black", "level": 80}], "lastUpdate": "2026-12-19T09:00:00-03:00"},
            {"status": "online", "monitorStatus": "  Pronta ", "toners": [{"name": "Black", "level": 70}], "lastUpdate": "2026-12-20T09:00:00-03:00"},
            {"status": "online", "monitorStatus": "Em espera", "toners": [{"name": "Black", "level": 8}]},
            {"status": "error", "errorMessage": "Falha na coleta"},
            None,
        ]
        status = _fleet_status(printers, snapshots)
        self.assertEqual(status["operating"], 2)
        self.assertEqual(status["alert"], 1)
        self.assertEqual(status["critical"], 1)
        self.assertEqual(status["noResponse"], 1)
        self.assertEqual(status["monitorStatuses"], [{"status": "Em espera", "count": 1}, {"status": "Pronta", "count": 1}])
        self.assertEqual(status["lastCollectionAt"], "2026-12-20T09:00:00-03:00")

    def test_empty_fleet_reports_no_collection_time(self):
        status = _fleet_status([], [])
        self.assertEqual(status["operating"], 0)
        self.assertIsNone(status["lastCollectionAt"])
        self.assertEqual(status["monitorStatuses"], [])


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
        assert_same_instant(self, result["baselineAt"], "2026-12-17T08:00:00-03:00")
        assert_same_instant(self, result["measuredAt"], "2026-12-18T08:00:00-03:00")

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
        assert_same_instant(self, result["baselineAt"], "2026-12-18T08:00:00-03:00")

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

    def test_same_day_readings_form_an_interval_without_prior_day_baseline(self):
        one_reading = [observation("2026-12-18T08:00:00-03:00", 1275)]
        two_readings = [
            observation("2026-12-18T08:00:00-03:00", 1275),
            observation("2026-12-18T10:00:00-03:00", 1300),
        ]

        self.assertIsNone(daily_page_total(one_reading, TODAY))
        self.assertEqual(daily_page_total(two_readings, TODAY), 25)

if __name__ == "__main__":
    unittest.main()
