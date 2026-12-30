"""Fase 5: API/frontend sem regra duplicada.

Contratos: god module quebrado com re-export, agregados calculados no
backend (home/série mensal/status), taxonomia de erros, worker com sink
sem monkey-patch, shell com ciclo de vida, sem CDN/rede externa em web/.
"""

import json
import re
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


def web_text():
    # Backup local (*.bak-*) não é asset servido nem entra no bundle;
    # varrer ele reprova o contrato pelo código antigo guardado, não pelo
    # que está no ar. Assets reais continuam todos varridos.
    return {path.name: path.read_text(encoding="utf-8")
            for path in sorted(WEB.iterdir())
            if path.is_file() and ".bak-" not in path.name}


class ModuleSplitTests(unittest.TestCase):
    def test_new_modules_import_and_shim_reexports_same_objects(self):
        from printers44 import (app_auth, app_config, app_routes,
                                app_services, printers_app, service_host,
                                worker)
        self.assertIs(printers_app.make_http_server, service_host.make_http_server)
        self.assertIs(printers_app.load_settings, app_config.load_settings)
        self.assertIs(printers_app.get_catalog, app_services.get_catalog)
        self.assertIs(printers_app.PrintersRequestHandler,
                      app_routes.PrintersRequestHandler)
        self.assertIs(printers_app.collector_loop, worker.collector_loop)
        self.assertTrue(hasattr(app_auth, "request_origin_matches"))
        # god module virou shim
        lines = (ROOT / "printers44" / "printers_app.py").read_text(
            encoding="utf-8").splitlines()
        self.assertLess(len(lines), 80)

    def test_worker_sink_without_monkey_patch(self):
        from printers44 import printer_collector, worker
        original_clear = printer_collector.clear_screen
        lines = []
        worker.run_collection_once(
            collector=lambda sink: sink("ciclo ok"), sink=lines.append)
        self.assertEqual(["ciclo ok"], lines)
        self.assertIs(printer_collector.clear_screen, original_clear)
        source = (ROOT / "printers44" / "worker.py").read_text(encoding="utf-8")
        self.assertNotIn("redirect_stdout", source)
        self.assertNotIn("clear_screen =", source)

    def test_collector_main_accepts_sink(self):
        import inspect
        from printers44.printer_collector import TerminalProgressBar, main
        self.assertIn("sink", inspect.signature(main).parameters)
        lines = []
        bar = TerminalProgressBar(2, sink=lines.append)
        bar.update(1, "ok", "Impressora")
        self.assertTrue(any("Progresso" in line for line in lines))

    def test_auth_helpers(self):
        from printers44 import app_auth
        self.assertEqual("abc", app_auth.session_token_from_cookie(
            "x=1; printers_session=abc", "http"))
        self.assertEqual("", app_auth.session_token_from_cookie(
            "printers_session=abc", "https"))
        self.assertIn("Secure", app_auth.set_session_cookie_header("https", "t"))
        self.assertEqual("/home.html", app_auth.safe_next_path("//evil.example"))
        self.assertEqual("/home.html", app_auth.safe_next_path("\\\\evil"))
        self.assertEqual("/eco_dashboard.html",
                         app_auth.safe_next_path("/eco_dashboard.html"))
        allowed = {"localhost", "127.0.0.1"}
        self.assertTrue(app_auth.request_origin_matches(
            "http://127.0.0.1:8964", "127.0.0.1:8964", "http", 8964, allowed))
        self.assertFalse(app_auth.request_origin_matches(
            "http://evil.example:8964", "127.0.0.1:8964", "http", 8964, allowed))


class AggregateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "config").mkdir(parents=True)
        fixture = Path(__file__).resolve().parent / "fixtures" / "printer_selectors.json"
        (self.root / "config" / "printer_selectors.json").write_bytes(
            fixture.read_bytes())
        (self.root / "config" / "printer_data.json").write_text(json.dumps([{
            "id": 1, "name": "Impressora A", "serial": "S1",
            "model": "Modelo", "manufacturer": "brother", "ip": "192.0.2.1",
        }]), encoding="utf-8")
        history = self.root / "data" / "history"
        printer_dir = history / "printers" / "S1"
        (printer_dir / "readings").mkdir(parents=True)
        (printer_dir / "latest.json").write_text(json.dumps({
            "name": "Impressora A", "serial": "S1", "status": "alerta",
            "monitorStatus": "Pronta", "errorMessage": None,
            "toners": [{"name": "Black", "level": 5}],
            "operationalState": {"kind": "alert", "monitorAlert": False,
                                 "lowSupplies": [{"name": "Black", "percentage": 5}],
                                 "emptySupplies": []},
        }), encoding="utf-8")
        observations = [
            {"collectedAt": "2026-10-01T10:00:00", "pageCounter": 1000},
            {"collectedAt": "2026-10-15T10:00:00", "pageCounter": 1300},
            {"collectedAt": "2026-11-02T10:00:00", "pageCounter": 1600},
            # conflito: mesmo instante, contadores divergentes
            {"collectedAt": "2026-11-10T10:00:00", "pageCounter": 1700},
            {"collectedAt": "2026-11-10T10:00:00", "pageCounter": 1750},
            {"collectedAt": "2026-11-20T10:00:00", "pageCounter": 1900},
            # reset de contador: delta negativo não conta
            {"collectedAt": "2026-12-01T10:00:00", "pageCounter": 50},
            {"collectedAt": "2026-12-10T10:00:00", "pageCounter": 150},
        ]
        (printer_dir / "readings" / "black.json").write_text(json.dumps(
            {"consumable": {"key": "black", "name": "Black"},
             "observations": observations}), encoding="utf-8")
        (history / "index.json").write_text(json.dumps({"printers": [{
            "serial": "S1", "name": "Impressora A",
            "snapshotFile": "printers/S1/latest.json",
            "consumables": [{"key": "black",
                             "file": "printers/S1/readings/black.json"}],
        }]}), encoding="utf-8")
        (self.root / "data" / "home_summary.json").write_text(json.dumps({
            "productionByPrinter": [
                {"printer": "Impressora A", "serial": "S1", "pages": 10}],
            "criticalItems": [], "alertPrinters": [], "pagesByPrinter": [],
            "recentRecords": [], "tonerLevels": [],
        }), encoding="utf-8")

    def tearDown(self):
        self.temp.cleanup()

    def test_monthly_series_delta_conflict_and_reset(self):
        from printers44.app_services import monthly_production_series
        summary = json.loads(
            (self.root / "data" / "home_summary.json").read_text(encoding="utf-8"))
        series = monthly_production_series(str(self.root), summary)
        self.assertEqual(["2026-10", "2026-11", "2026-12"], series["months"])
        # out: 300; nov: 300 (intervalos do conflito descartados); dez: 100
        self.assertEqual({"2026-10": 300, "2026-11": 300, "2026-12": 100},
                         series["valuesBySerial"]["S1"])
        self.assertFalse(series["partial"])

    def test_home_payload_aggregates(self):
        from printers44.app_services import get_home_payload
        payload = get_home_payload(str(self.root))
        self.assertTrue(payload["catalogAvailable"])
        self.assertEqual("S1", payload["printers"][0]["serial"])
        self.assertEqual("alerta", payload["printers"][0]["displayStatus"])
        self.assertEqual("alert", payload["printers"][0]["tone"])
        self.assertIn("monthlyProduction", payload)
        self.assertIsNotNone(payload["summary"])

    def test_printer_status_display_and_counts(self):
        from printers44.app_services import display_status, get_printer_status
        payload = get_printer_status(str(self.root))
        self.assertEqual(1, payload["counts"]["total"])
        self.assertEqual(1, payload["counts"]["alerta"])
        printer = payload["printers"][0]
        self.assertEqual("alerta", printer["displayStatus"])
        self.assertEqual("danger", printer["toners"][0]["tone"])
        self.assertEqual("error", display_status(
            {"status": "online", "errorMessage": "falha"}))
        self.assertEqual("offline", display_status({"status": "offline"}))
        # Esgotado com coleta boa é critico; erro é só coleta falhada.
        self.assertEqual("critico", display_status(
            {"status": "alerta", "toners": [{"name": "Black", "level": 0}]}))
        self.assertEqual("error", display_status(
            {"status": "error", "errorMessage": "falha",
             "toners": [{"name": "Black", "level": 0}]}))
        self.assertEqual("online", display_status(
            {"status": "online", "toners": [{"name": "Black", "level": 80}]}))

    def test_error_taxonomy(self):
        from printers44.app_services import (ApiError, internal_error_payload,
                                             validation_error_payload)
        payload = validation_error_payload(ApiError("inválido", code="bad_input"))
        self.assertEqual({"error": "inválido", "errorKind": "validation",
                          "errorCode": "bad_input"}, payload)
        self.assertEqual("validation_error",
                         validation_error_payload(ValueError("x"))["errorCode"])
        self.assertEqual("invalid_json", validation_error_payload(
            json.JSONDecodeError("x", "y", 0))["errorCode"])
        self.assertEqual("internal", internal_error_payload()["errorKind"])


class FrontendContractTests(unittest.TestCase):
    def test_no_external_network_or_cdn_in_web(self):
        for name, text in web_text().items():
            # xmlns do SVG é identificador, não requisição de rede.
            text = text.replace('xmlns="http://www.w3.org/2000/svg"', "")
            if name == "icons.css":
                # Atribuição/licença CC BY 4.0 no comentário não é rede.
                text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
            self.assertNotIn("http://", text, name)
            self.assertNotIn("https://", text, name)
            self.assertNotIn("cdnjs", text, name)
            self.assertNotIn("html2pdf", text, name)
            if name != "icons.css":
                self.assertNotIn("Font Awesome", text, name)

    def test_no_eval_or_monkey_patch(self):
        for name, text in web_text().items():
            self.assertNotIn("new Function", text, name)
            self.assertNotIn("window.fetch =", text, name)
            self.assertNotIn("addEventListener =", text, name)
            self.assertNotIn("generateCharts", text, name)
        auth = web_text()["auth_ui.js"]
        self.assertIn("PrintersShell", auth)
        self.assertIn("createObjectURL", auth)  # script element + blob
        self.assertIn("cleanupPageScope", auth)

    def test_icons_css_covers_every_fa_class_used(self):
        texts = web_text()
        used = set()
        for name, text in texts.items():
            if name == "icons.css":
                continue
            used.update(re.findall(r"fa-[a-z0-9-]+", text))
        # dinâmicos: fa-${visible?'minus':'plus'}
        used.update({"fa-minus", "fa-plus"})
        icons = texts["icons.css"]
        missing = sorted(icon for icon in used
                         if f".{icon}::before" not in icons
                         or "mask-image" not in icons.split(
                             f".{icon}::before", 1)[1].split("}", 1)[0])
        self.assertEqual([], missing)
        # Ícone é glifo Font Awesome Free solid embutido localmente
        # (máscara currentColor, visual Snipe-IT), nunca emoji/glifo
        # colorido nem outline desenhado: zero emoji em toda a web/.
        self.assertIn("background-color:currentColor", icons)
        self.assertIn("Font Awesome Free", icons)
        self.assertIn("CC BY 4.0", icons)
        emoji = re.compile(
            "[\U0001F000-\U0001FAFF☀-➿⬀-⯿️]")
        offenders = {name: sorted(set(emoji.findall(text)))
                     for name, text in texts.items()
                     if emoji.search(text)}
        self.assertEqual({}, offenders)
        for name, text in texts.items():
            if name.endswith(".html") and name != "sidebar.html":
                self.assertIn("icons.css", text, name)

    def test_pages_consume_aggregates_not_raw_history(self):
        texts = web_text()
        self.assertIn("/api/home", texts["home.html"])
        self.assertNotIn("data/history", texts["home.html"])
        self.assertNotIn("monthlyPagesByPrinter", texts["home.html"])
        self.assertIn("/api/printer-status", texts["printer_dashboard.html"])
        self.assertNotIn("data/history", texts["printer_dashboard.html"])
        self.assertIn("displayStatus", texts["printer_dashboard.html"])
        self.assertIn("PrintersEscape", texts["escape.js"])
        self.assertIn("PrintersEscape.html", texts["panel_management.js"])
        self.assertIn("poolRef", texts["panel_management.js"])
        self.assertNotIn("onclick=", texts["printer_dashboard.html"])

    def test_timers_and_global_listeners_registered_in_shell(self):
        for name, text in web_text().items():
            if name == "auth_ui.js":
                continue
            self.assertNotIn("setInterval(", text, name)
            self.assertNotIn("window.addEventListener", text, name)


class HttpContractTests(unittest.TestCase):
    def setUp(self):
        from printers44.printers_app import make_http_server
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "config").mkdir(parents=True)
        fixture = Path(__file__).resolve().parent / "fixtures" / "printer_selectors.json"
        (self.root / "config" / "printer_selectors.json").write_bytes(
            fixture.read_bytes())
        self.server = make_http_server(str(self.root), host="127.0.0.1", port=0)
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:%s" % self.server.server_address[1]
        identity = self.server.auth_manager.create_initial_admin(
            "admin-fase5", uuid.uuid4().hex + uuid.uuid4().hex)
        self.session = self.server.auth_manager.create_session(identity)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.temp.cleanup()

    def request(self, path, payload=None, session=True):
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        headers = {"Content-Type": "application/json", "Origin": self.base}
        if session:
            headers["Cookie"] = "printers_session=" + self.session
        request = Request(self.base + path, data=data, headers=headers)
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, response.headers, response.read()
        except HTTPError as response:
            return response.code, response.headers, response.read()

    def test_aggregate_endpoints_and_csp(self):
        for path in ("/api/home", "/api/printer-status", "/home.html"):
            status, headers, _body = self.request(path)
            self.assertEqual(200, status, path)
            csp = headers.get("Content-Security-Policy", "")
            self.assertIn("default-src 'self'", csp)
            self.assertIn("object-src 'none'", csp)
            self.assertNotIn("http", csp)
        status, _headers, body = self.request("/api/home")
        payload = json.loads(body.decode("utf-8"))
        self.assertIn("monthlyProduction", payload)
        self.assertIn("catalogAvailable", payload)

    def test_error_taxonomy_over_http(self):
        status, _headers, body = self.request("/api/catalog", session=False)
        self.assertEqual(401, status)
        payload = json.loads(body.decode("utf-8"))
        self.assertEqual("auth", payload["errorKind"])
        self.assertEqual("session_expired", payload["errorCode"])
        status, _headers, body = self.request(
            "/api/settings/theme", {"preset": "inexistente"})
        self.assertEqual(400, status)
        payload = json.loads(body.decode("utf-8"))
        self.assertEqual("validation", payload["errorKind"])
        self.assertTrue(payload["error"])

    def test_icons_and_escape_are_public_assets(self):
        for path in ("/icons.css", "/escape.js"):
            status, _headers, body = self.request(path, session=False)
            self.assertEqual(200, status, path)
            self.assertTrue(body.strip())


if __name__ == "__main__":
    unittest.main()
