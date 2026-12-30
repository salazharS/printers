"""Fase 4: pipeline, deadline/concorrência, online exige dado, HTTPS,
validação de perfil e idempotência — tudo com fakes, sem rede real."""

import copy
import json
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import requests
from bs4 import BeautifulSoup

from printers44 import printer_collector
from printers44.collection_pipeline import (
    CollectionSettings, ResponseTooLarge, apply_retention, collect_fleet,
    deterministic_run_id, fetch, pending_stages, run_pipeline,
)
from printers44.printer_connection import printer_base_url, resolve_tls_verify
from printers44.printer_profiles import (
    extract_profile, load_profiles_isolated, save_profiles, validate_profiles,
)
from printers44.seeds import initial_profile_seed as brother_profile

MONITOR_HTML = '<div id="moni_data"><span class="moni">Pronta</span></div>'


class FakeResponse:
    def __init__(self, text, url="http://printer/", status_code=200):
        self.text = text
        self.url = url
        self.status_code = status_code
        self.closed = False

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(str(self.status_code))

    def close(self):
        self.closed = True


def profile_no_maintenance():
    profile = brother_profile()
    profile["consumablesSource"] = "home"
    profile["selectors"]["maintenance"] = {"enabled": False}
    profile["selectors"]["login"] = {"enabled": False}
    return profile


class PipelineTests(unittest.TestCase):
    def test_run_id_deterministic_per_window(self):
        when = datetime(2026, 12, 21, 10, 37).astimezone()
        same = datetime(2026, 12, 21, 10, 59).astimezone()
        later = datetime(2026, 12, 21, 11, 1).astimezone()
        self.assertEqual(deterministic_run_id(when, 60), deterministic_run_id(same, 60))
        self.assertNotEqual(deterministic_run_id(when, 60), deterministic_run_id(later, 60))

    def test_pipeline_records_pendency_and_resumes(self):
        with tempfile.TemporaryDirectory() as root:
            def boom(context):
                raise RuntimeError("falha simulada")

            stages = {"collect": lambda c: [{"serial": "S1"}],
                      "record": lambda c: {"observationsAdded": 1},
                      "reconcile": boom, "analyze": boom,
                      "summarize": lambda c: {"summaryPath": "x"}}
            result = run_pipeline(root, "cycle:test", stages)
            self.assertEqual("partial", result.status)
            self.assertEqual(["reconcile", "analyze"], result.pendencies)
            self.assertEqual(["reconcile", "analyze"], pending_stages(root)["pendencies"])
            by_name = {s.name: s.status for s in result.stages}
            self.assertEqual("ok", by_name["summarize"])  # não esconde, mas continua

            # Retomada do mesmo ciclo: etapas ok puladas, pendentes tentam de novo.
            def forbidden(context):
                raise AssertionError("etapa concluída não deve repetir")

            resumed = run_pipeline(
                root, "cycle:test",
                {"collect": forbidden, "record": forbidden,
                 "reconcile": lambda c: {"stockUnitsConsumed": 0},
                 "analyze": lambda c: {"analysisUpdated": True},
                 "summarize": forbidden},
                context={"collect": [{"serial": "S1"}],
                         "record": {"observationsAdded": 1},
                         "summarize": {"summaryPath": "x"}})
            self.assertEqual("ok", resumed.status)
            self.assertEqual([], pending_stages(root)["pendencies"])

    def test_pipeline_record_failure_is_failed_not_partial(self):
        with tempfile.TemporaryDirectory() as root:
            result = run_pipeline(root, "cycle:x", {
                "collect": lambda c: [],
                "record": lambda c: (_ for _ in ()).throw(OSError("disco")),
                "analyze": lambda c: {"analysisUpdated": True}})
            self.assertEqual("failed", result.status)
            self.assertEqual(["collect", "record"], [s.name for s in result.stages])


class ConcurrencyTests(unittest.TestCase):
    def test_dead_printer_does_not_delay_fleet(self):
        printers = [{"name": f"P{i}"} for i in range(6)]
        active = {"now": 0, "max": 0}
        lock = threading.Lock()

        def collect_one(printer, deadline):
            with lock:
                active["now"] += 1
                active["max"] = max(active["max"], active["now"])
            try:
                time.sleep(0.4 if printer["name"] == "P0" else 0.05)
                return {"name": printer["name"], "status": "online"}
            finally:
                with lock:
                    active["now"] -= 1

        settings = CollectionSettings(workers=3, printer_budget_seconds=0.15)
        started = time.monotonic()
        results = collect_fleet(printers, collect_one, settings=settings)
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 0.35)
        self.assertLessEqual(active["max"], 3)
        self.assertEqual("timeout", results[0][0])
        self.assertEqual([f"P{i}" for i in range(1, 6)],
                         [r["name"] for r in results[1:]])


class FetchTests(unittest.TestCase):
    def settings(self, **kwargs):
        return CollectionSettings(retry_backoff_seconds=0, **kwargs)

    def test_retry_only_transient(self):
        calls = {"n": 0}

        class Session:
            def get(self, url, **kwargs):
                calls["n"] += 1
                if calls["n"] == 1:
                    raise requests.exceptions.ConnectionError("transitório")
                return FakeResponse("ok", url)

        page = fetch(Session(), "http://p/", settings=self.settings(attempts=2))
        self.assertEqual("ok", page.text)
        self.assertEqual(2, calls["n"])

        class SslSession:
            def get(self, url, **kwargs):
                calls["n"] += 1
                raise requests.exceptions.SSLError("certificado")

        calls["n"] = 0
        with self.assertRaises(requests.exceptions.SSLError):
            fetch(SslSession(), "https://p/", settings=self.settings(attempts=3))
        self.assertEqual(1, calls["n"])  # TLS não é transitório

    def test_byte_cap_and_response_closed(self):
        response = FakeResponse("x" * 5000)

        class Session:
            def get(self, url, **kwargs):
                return response

        with self.assertRaises(ResponseTooLarge):
            fetch(Session(), "http://p/", settings=self.settings(max_response_bytes=1024))
        self.assertTrue(response.closed)

    def test_verify_and_auth_are_passed(self):
        seen = {}

        class Session:
            def get(self, url, **kwargs):
                seen.update(kwargs)
                return FakeResponse("ok", url)

        fetch(Session(), "https://p/", settings=self.settings(),
              verify="/ca/empresa.pem", auth=("u", "p"))
        self.assertEqual("/ca/empresa.pem", seen["verify"])
        self.assertEqual(("u", "p"), seen["auth"])
        self.assertEqual((5.0, 15.0), seen["timeout"])  # defaults pos-regressao 2026-12-21


class OnlineRequiresDataTests(unittest.TestCase):
    def collect(self, session, profile=None, printer_extra=None, config=None):
        profile = profile or profile_no_maintenance()
        printer = {"id": 1, "name": "Teste", "ip": "127.0.0.1",
                   "manufacturer": "brother", **(printer_extra or {})}
        with tempfile.TemporaryDirectory() as root, \
                patch.object(printer_collector, "get_app_path", return_value=root), \
                patch("printers44.printer_profiles.load_profiles", return_value=[profile]), \
                patch.object(printer_collector, "create_printer_session", return_value=session):
            return printer_collector.collect_printer_data(
                [printer], config or {"auth": {}}, collect_maintenance=False)[0]

    def test_200_without_extraction_is_profile_error(self):
        class Session:
            closed = False

            def get(self, url, timeout=None, **kwargs):
                return FakeResponse("<html><body>nada</body></html>", url)

            def close(self):
                self.closed = True

        session = Session()
        result = self.collect(session)
        self.assertEqual("error", result["status"])
        self.assertEqual("profile", result["errorKind"])
        self.assertIn("perfil não extraiu", result["errorMessage"])
        self.assertTrue(session.closed)

    def test_connection_error_is_distinct(self):
        class Session:
            def get(self, url, timeout=None, **kwargs):
                raise requests.exceptions.ConnectionError("morta")

            def close(self):
                pass

        result = self.collect(Session())
        # Web nao conectou = offline (mesmo respondendo ping).
        self.assertEqual("offline", result["status"])
        self.assertEqual("offline", result["errorKind"])

    def test_https_not_downgraded_and_verify_exception(self):
        seen = {}

        class Session:
            def get(self, url, timeout=None, **kwargs):
                seen["url"] = url
                seen.update(kwargs)
                return FakeResponse(MONITOR_HTML, url)

            def close(self):
                pass

        result = self.collect(Session(), printer_extra={
            "baseUrl": "https://127.0.0.1/", "tlsVerify": False})
        self.assertEqual("online", result["status"])
        self.assertTrue(seen["url"].startswith("https://"))
        self.assertIs(False, seen["verify"])
        self.assertEqual("https://127.0.0.1",
                         printer_base_url({"ip": "127.0.0.1",
                                           "baseUrl": "https://127.0.0.1/"}))

    def test_basic_auth_from_profile_data(self):
        seen = {}
        profile = profile_no_maintenance()
        profile["connection"] = {"authScheme": "basic"}

        class Session:
            def get(self, url, timeout=None, **kwargs):
                seen.update(kwargs)
                return FakeResponse(MONITOR_HTML, url)

            def close(self):
                pass

        result = self.collect(
            Session(), profile=profile,
            printer_extra={"maintenanceAuthRequired": True},
            config={"auth": {"username": "op", "password": "segredo"}})
        self.assertEqual("online", result["status"])
        self.assertEqual(("op", "segredo"), seen["auth"])

    def test_tls_verify_precedence(self):
        settings = CollectionSettings(tls_ca_path="/ca/settings.pem")
        profile = {"connection": {"tlsCaPath": "/ca/perfil.pem"}}
        self.assertEqual("/ca/settings.pem", resolve_tls_verify({}, {}, settings))
        self.assertEqual("/ca/perfil.pem", resolve_tls_verify({}, profile, settings))
        self.assertIs(False, resolve_tls_verify({"tlsVerify": False}, profile, settings))
        self.assertIs(True, resolve_tls_verify({}, {}, CollectionSettings()))


class ProfileValidationTests(unittest.TestCase):
    def payload(self, mutate):
        profile = brother_profile()
        profile["consumablesSource"] = "home"  # validações da fonte home
        mutate(profile)
        return {"schemaVersion": 1, "manufacturers": [profile]}

    def test_capture_group_required(self):
        with self.assertRaisesRegex(ValueError, "grupo de captura"):
            validate_profiles(self.payload(
                lambda p: p["selectors"]["home"].update(levelStylePattern=r"height:\d+")))
        with self.assertRaisesRegex(ValueError, "grupo de captura"):
            validate_profiles(self.payload(
                lambda p: p["selectors"]["maintenance"].update(percentagePattern=r"\d+%")))

    def test_field_types(self):
        for mutate in (
                lambda p: p["selectors"]["home"].update(levelMaximum="57"),
                lambda p: p["selectors"]["home"].update(tonerItems=123),
                lambda p: p["selectors"]["login"].update(enabled="sim"),
                lambda p: p["selectors"]["home"].update(nameAttributes="alt"),
                lambda p: p.update(connection={"authScheme": "kerberos"})):
            with self.assertRaises(ValueError):
                validate_profiles(self.payload(mutate))

    def test_duplicate_consumable_names_and_keys(self):
        with self.assertRaisesRegex(ValueError, "duplicad"):
            validate_profiles(self.payload(lambda p: p.update(consumables=[
                {"key": "a", "name": "Toner"}, {"key": "b", "name": "toner"}])))
        with self.assertRaisesRegex(ValueError, "duplicad"):
            validate_profiles(self.payload(lambda p: p.update(consumables=[
                {"key": "a", "name": "Um"}, {"key": "A", "name": "Dois"}])))

    def test_clamp_flag_anomaly_keeps_raw(self):
        profile = brother_profile()
        profile["consumablesSource"] = "home"
        html = ('<div class="tonerremain"><img alt="Toner preto" height="80"></div>'
                '<div id="moni_data"><span class="moni">Pronta</span></div>')
        result = extract_profile(profile, BeautifulSoup(html, "html.parser"))
        toner = result["toners"][0]
        self.assertEqual(100, toner["level"])
        self.assertEqual(80.0, toner["rawLevel"])
        self.assertTrue(toner["levelAnomaly"])

    def test_invalid_profile_isolated_and_save_preserves_last_valid(self):
        valid = profile_no_maintenance()
        invalid = copy.deepcopy(valid)
        invalid.update(id="quebrado", name="Quebrado")
        invalid["selectors"]["home"]["levelStylePattern"] = r"height:\d+"  # sem grupo
        with tempfile.TemporaryDirectory() as root:
            from printers44.storage import open_store
            with open_store(root) as store:
                store.replace_profile_records([valid, invalid])
            profiles, errors = load_profiles_isolated(root)
            self.assertEqual(["brother"], [p["id"] for p in profiles])
            self.assertIn("quebrado", errors)

            # Frota: brother coleta, fabricante inválido erra isolado.
            class Session:
                def get(self, url, timeout=None, **kwargs):
                    return FakeResponse(MONITOR_HTML, url)

                def close(self):
                    pass

            printers = [
                {"id": 1, "name": "Boa", "ip": "127.0.0.1", "manufacturer": "brother"},
                {"id": 2, "name": "Ruim", "ip": "127.0.0.2", "manufacturer": "quebrado"},
            ]
            with patch.object(printer_collector, "get_app_path", return_value=root), \
                    patch.object(printer_collector, "create_printer_session",
                                 side_effect=lambda: Session()):
                results = printer_collector.collect_printer_data(
                    printers, {"auth": {}}, collect_maintenance=False)
            self.assertEqual("online", results[0]["status"])
            self.assertEqual("error", results[1]["status"])
            self.assertEqual("profile", results[1]["errorKind"])

            # Save inválido não sobrescreve o último válido.
            save_profiles({"schemaVersion": 1, "manufacturers": [valid]}, root)
            from printers44.printer_profiles import load_profiles
            before = load_profiles(root)
            with self.assertRaises(ValueError):
                save_profiles({"schemaVersion": 1, "manufacturers": [invalid]}, root)
            self.assertEqual(before, load_profiles(root))


class IdempotencyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "config").mkdir(parents=True)
        fixtures = Path(__file__).resolve().parent / "fixtures" / "printer_selectors.json"
        (self.root / "config" / "printer_selectors.json").write_bytes(fixtures.read_bytes())
        (self.root / "config" / "printer_data.json").write_text(json.dumps([{
            "id": 1, "name": "Teste", "serial": "SERIAL-F4", "model": "Brother Teste",
            "manufacturer": "brother", "ip": "127.0.0.1",
        }]), encoding="utf-8")
        from printers44.history_storage import ensure_history_structure
        from printers44.storage import open_store
        ensure_history_structure(root=str(self.root))
        with open_store(str(self.root)) as store:
            printer = store.get_printer_by_serial("SERIAL-F4")
            store.insert_observation_dict(printer.id, {
                "serial": "SERIAL-F4", "key": "toner_black",
                "name": "Toner preto", "level": 50,
                "collectedAt": "2026-01-01T00:00:00-03:00", "runId": "seed-f4"})

    def tearDown(self):
        self.temp.cleanup()

    def test_purchase_replay_does_not_duplicate(self):
        from printers44.printers_app import register_consumable_purchase
        payload = {"printerSerial": "SERIAL-F4", "consumableKey": "toner_black",
                   "stockScope": "printer:SERIAL-F4", "brand": "Marca",
                   "model": "SKU", "amountPaid": "100", "quantity": 1,
                   "idempotencyKey": "compra-1"}
        first = register_consumable_purchase(dict(payload), str(self.root))
        second = register_consumable_purchase(dict(payload), str(self.root))
        self.assertEqual(1, first["added"])
        self.assertTrue(first["committed"])
        self.assertIn("analysisUpdated", first)
        self.assertTrue(second["idempotentReplay"])
        from printers44.printers_app import available_stock
        self.assertEqual(1, len(available_stock(str(self.root))))
        with self.assertRaises(ValueError):
            register_consumable_purchase({**payload, "quantity": 2}, str(self.root))

    def test_manual_replacement_replay_does_not_duplicate(self):
        from printers44.history_storage import register_manual_replacement
        payload = {"serial": "SERIAL-F4", "consumableKey": "toner_black",
                   "replacementDate": "", "idempotencyKey": "troca-1"}
        first = register_manual_replacement(dict(payload), str(self.root))
        second = register_manual_replacement(dict(payload), str(self.root))
        self.assertEqual(first["event"]["eventId"], second["event"]["eventId"])
        self.assertTrue(second["idempotentReplay"])
        self.assertIn("analysisUpdated", first)
        from printers44.history_storage import read_all_history
        events = read_all_history(str(self.root))["events"]
        self.assertEqual(1, len(events))


class RetentionTests(unittest.TestCase):
    def test_retention_off_by_default_and_conservative_when_on(self):
        with tempfile.TemporaryDirectory() as root:
            from printers44.history_storage import ensure_history_structure, read_all_history
            from printers44.storage import open_store
            ensure_history_structure(printers=[{"id": 1, "serial": "S1", "name": "S1"}], root=root)
            now = datetime.now().astimezone()
            observations = [
                {"runId": f"r{i}", "collectedAt": (now - timedelta(days=days)).isoformat(),
                 "key": "toner", "name": "Toner", "level": 50, "serial": "S1"}
                for i, days in enumerate((90, 80, 70, 1))]
            with open_store(root) as store:
                printer = store.get_printer_by_serial("S1")
                for obs in observations:
                    store.insert_observation_dict(printer.id, obs)
                store.insert_event_dict(printer.id, {"eventId": "r0|S1|toner", "serial": "S1", "consumableKey": "toner", "detectedAt": observations[0]["collectedAt"]})
            self.assertFalse(apply_retention(root, 0)["enabled"])
            self.assertEqual(4, len(read_all_history(root)["observations"]))
            result = apply_retention(root, 30, now=now)
            kept = read_all_history(root)["observations"]
            self.assertEqual(["r0", "r2", "r3"], [o["runId"] for o in kept])
            self.assertEqual(1, result["removed"])

if __name__ == "__main__":
    unittest.main()
