"""5.3.0: agenda personalizável da coleta automática."""

import tempfile
import unittest
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from printers44.app_config import load_settings, validate_settings
from printers44.chatseguro_notifications import (
    default_config, notify_transitions, save_config, validate_config)
from printers44.collection_schedule import (
    brazil_holidays, is_active, next_window_start, normalize_schedule,
    schedule_status)
from printers44.worker import request_collection, should_collect

TZ = timezone(timedelta(hours=-3))


def at(year, month, day, hour=10, minute=0):
    return datetime(year, month, day, hour, minute, tzinfo=TZ)


def agenda(**overrides):
    base = {"enabled": True, "weekdays": [0, 1, 2, 3, 4],
            "startTime": "08:00", "endTime": "18:00", "holidays": [],
            "useBrazilHolidays": False, "collectOnWindowStart": True}
    base.update(overrides)
    return base


class ScheduleTests(unittest.TestCase):
    def test_default_disabled_is_always_active(self):
        schedule = normalize_schedule(None)
        self.assertFalse(schedule["enabled"])
        self.assertTrue(is_active(schedule, at(2027, 1, 3, 3)))  # domingo 3h

    def test_weekday_and_window(self):
        # 2027-01-04 é segunda; 2027-01-09 é sábado.
        self.assertTrue(is_active(agenda(), at(2027, 1, 4, 10)))
        self.assertFalse(is_active(agenda(), at(2027, 1, 4, 7, 59)))
        self.assertFalse(is_active(agenda(), at(2027, 1, 4, 18)))
        self.assertFalse(is_active(agenda(), at(2027, 1, 9, 10)))
        self.assertEqual(next_window_start(agenda(), at(2027, 1, 9, 10)),
                         at(2027, 1, 11, 8))

    def test_overnight_window_belongs_to_start_day(self):
        night = agenda(weekdays=[4], startTime="22:00", endTime="06:00")
        self.assertTrue(is_active(night, at(2027, 1, 8, 23)))   # sexta
        self.assertTrue(is_active(night, at(2027, 1, 9, 3)))    # madr. de sexta
        self.assertFalse(is_active(night, at(2027, 1, 9, 23)))  # sábado
        self.assertFalse(is_active(night, at(2027, 1, 10, 3)))

    def test_custom_and_brazil_holidays(self):
        self.assertFalse(is_active(
            agenda(holidays=["2027-01-04"]), at(2027, 1, 4, 10)))
        br = agenda(useBrazilHolidays=True)
        self.assertFalse(is_active(br, at(2027, 1, 1, 10)))   # sexta, Ano Novo
        self.assertIn(date(2027, 2, 9), brazil_holidays(2027))   # Carnaval ter
        self.assertIn(date(2027, 3, 26), brazil_holidays(2027))  # Sexta Santa
        self.assertIn(date(2027, 5, 27), brazil_holidays(2027))  # Corpus Christi
        self.assertIn(date(2027, 11, 20), brazil_holidays(2027))
        self.assertNotIn(date(2023, 11, 20), brazil_holidays(2023))

    def test_status_reports_pause_and_next_window(self):
        status = schedule_status(agenda(), at(2027, 1, 9, 10))
        self.assertFalse(status["activeNow"])
        self.assertEqual(status["nextWindowStart"],
                         at(2027, 1, 11, 8).isoformat())

    def test_validation_rejects_bad_input(self):
        for raw in ({"enabled": True, "weekdays": []},
                    {"enabled": True, "weekdays": [7]},
                    {"enabled": True, "startTime": "25:00"},
                    {"enabled": True, "holidays": ["04/01/2027"]},
                    {"enabled": "sim"}):
            with self.assertRaises(ValueError):
                normalize_schedule(raw, strict=True)


class WorkerDecisionTests(unittest.TestCase):
    def test_disabled_keeps_interval_behavior(self):
        now = at(2027, 1, 3, 3)
        self.assertTrue(should_collect({}, now, None, False, now, 15))
        self.assertFalse(should_collect(
            {}, now, now - timedelta(minutes=10), True, now, 15))
        self.assertTrue(should_collect(
            {}, now, now - timedelta(minutes=15), True, now, 15))

    def test_outside_window_never_collects(self):
        now = at(2027, 1, 9, 10)  # sábado
        self.assertFalse(should_collect(agenda(), now, None, False, now, 15))

    def test_window_start_immediate_or_interval(self):
        start = at(2027, 1, 4, 8)
        last = at(2027, 1, 1, 17, 45)
        self.assertTrue(should_collect(
            agenda(), start, last, False, start, 15))
        waiting = agenda(collectOnWindowStart=False)
        self.assertFalse(should_collect(
            waiting, start, None, False, start, 15))
        self.assertTrue(should_collect(
            waiting, start + timedelta(minutes=15), None, True, start, 15))

    def test_manual_collection_ignores_schedule(self):
        ran = []
        result = request_collection(
            collector=lambda sink: ran.append(True))
        self.assertTrue(result["started"])
        for _ in range(100):
            if ran:
                break
            import time
            time.sleep(0.02)
        self.assertEqual(ran, [True])


class SettingsIntegrationTests(unittest.TestCase):
    def test_schedule_roundtrip_and_default(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.assertFalse(
                load_settings(root)["service"]["collectionSchedule"]["enabled"])
            validated = validate_settings(
                {"service": {"collectionSchedule": agenda()}}, root)
            saved = validated["service"]["collectionSchedule"]
            self.assertEqual(saved["weekdays"], [0, 1, 2, 3, 4])
            self.assertEqual(saved["startTime"], "08:00")
            with self.assertRaises(ValueError):
                validate_settings(
                    {"service": {"collectionSchedule":
                                 agenda(holidays=["feriado"])}}, root)


class ResumeNotificationTests(unittest.TestCase):
    class FakeClient:
        def __init__(self):
            self.sent = []

        def send(self, recipient, message):
            self.sent.append((recipient, message))
            return "1"

    def test_resume_notifies_once_without_flood(self):
        """Pausa (noite/fim de semana) não renotifica nem perde transição."""
        def snap(status):
            return {"serial": "S1", "name": "PCP", "location": "Produção",
                    "status": status,
                    "toners": [{"name": "Black", "level": 80}]}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            save_config(root, validate_config({
                **default_config(), "enabled": True,
                "senderJid": "printers@empresa.com",
                "recipients": ["ti@empresa.com"],
                "events": {"critico": True, "error": True,
                           "offline": True, "recovery": True},
                "offlineAfterCollections": 2}))
            fake = self.FakeClient()
            notify_transitions(root, [snap("online")], client=fake)
            # Caiu durante a pausa: retomada conta coletas, dispara 1x.
            notify_transitions(root, [snap("offline")], client=fake)
            self.assertEqual(fake.sent, [])
            notify_transitions(root, [snap("offline")], client=fake)
            self.assertEqual(len(fake.sent), 1)
            # Continua offline nas coletas seguintes: sem repetição.
            notify_transitions(root, [snap("offline")], client=fake)
            notify_transitions(root, [snap("offline")], client=fake)
            self.assertEqual(len(fake.sent), 1)
            # Voltou durante outra pausa: recuperação 1x na retomada.
            notify_transitions(root, [snap("online")], client=fake)
            self.assertEqual(len(fake.sent), 2)
            notify_transitions(root, [snap("online")], client=fake)
            self.assertEqual(len(fake.sent), 2)


if __name__ == "__main__":
    unittest.main()
