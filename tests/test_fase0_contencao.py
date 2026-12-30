"""Regressões da Fase 0 (contenção de segurança) do roadmap para a 4.5.

Fixture própria: raiz temporária fora do projeto, sem copiar config/ real.
"""

import json
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from urllib.error import HTTPError
from urllib.request import HTTPRedirectHandler, Request, build_opener, urlopen


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

from printers44.printers_app import make_http_server


class _ServerFixture(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "config").mkdir(parents=True)
        (self.root / "config" / "local_users.json").write_text(
            '[{"username": "segredo", "provider": "local", "role": "admin", "enabled": true}]',
            encoding="utf-8")
        (self.root / "data" / "history" / "printers" / "SERIE1").mkdir(parents=True)
        (self.root / "data" / "history" / "index.json").write_text('{"printers": []}', encoding="utf-8")
        (self.root / "data" / "history" / "printers" / "SERIE1" / "latest.json").write_text(
            '{"serial": "SERIE1"}', encoding="utf-8")
        (self.root / "data" / "home_summary.json").write_text('{"ok": true}', encoding="utf-8")
        (self.root / "data" / "inventory").mkdir(parents=True)
        (self.root / "data" / "inventory" / "index.json").write_text('{"pools": []}', encoding="utf-8")
        pool = self.root / "data" / "inventory" / "consumables" / "black"
        pool.mkdir(parents=True)
        (pool / "pool-a.json").write_text('{"purchases": []}', encoding="utf-8")
        (self.root / "data" / "logs").mkdir(parents=True)
        (self.root / "data" / "logs" / "printers-service.txt").write_text("log interno", encoding="utf-8")
        (self.root / "certs").mkdir()
        (self.root / "certs" / "chave.key.pem").write_text("chave", encoding="utf-8")
        self.server = make_http_server(str(self.root), host="127.0.0.1", port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:%s" % self.server.server_address[1]
        viewer = {"username": "viewer-teste", "displayName": "Viewer", "role": "viewer", "provider": "local"}
        self.viewer_session = self.server.auth_manager.create_session(viewer)
        admin = {"username": "admin-teste", "displayName": "Admin", "role": "admin", "provider": "local"}
        self.admin_session = self.server.auth_manager.create_session(admin)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.temp.cleanup()

    def get(self, path, session=None, headers=None):
        all_headers = dict(headers or {})
        if session:
            all_headers["Cookie"] = "printers_session=" + session
        request = Request(self.base + path, headers=all_headers)
        try:
            with build_opener(_NoRedirect).open(request, timeout=5) as response:
                return response.status, response.read()
        except HTTPError as response:
            return response.code, response.read()

class Fase0DataRouteTests(_ServerFixture):
    def test_data_allowlist_serves_only_page_jsons(self):
        # v5: nenhum JSON de data/ é servido; páginas usam /api.
        for path in ("/data/home_summary.json", "/data/history/index.json",
                     "/data/history/printers/SERIE1/latest.json", "/data/inventory/index.json",
                     "/data/inventory/consumables/black/pool-a.json",
                     "/data/logs/printers-service.txt", "/data/inventory/pools.json",
                     "/data/home_summary.txt", "/data", "/data/", "/collected_data.json"):
            status, _ = self.get(path, session=self.viewer_session)
            self.assertEqual(404, status, path)

    def test_data_route_cannot_traverse_out_of_data(self):
        attempts = (
            "/data/../config/local_users.json",
            "/data/history/../../config/local_users.json",
            "/data/%2e%2e/config/local_users.json",
            "/data/history/%2e%2e/%2e%2e/config/local_users.json",
            "/data/..%5cconfig%5clocal_users.json",
            "/data/history/..%5c..%5ccerts%5cchave.key.pem",
            "/data/../certs/chave.key.pem",
            "/../config/local_users.json",
            "/%2e%2e/config/local_users.json",
        )
        for path in attempts:
            for session in (self.viewer_session, self.admin_session):
                status, body = self.get(path, session=session)
                self.assertIn(status, (403, 404), path)
                self.assertNotIn(b"segredo", body, path)
                self.assertNotIn(b"chave", body, path)
        # Pedido cru, sem normalização de URL pelo cliente.
        port = self.server.server_address[1]
        raw = (
            "GET /data/history/../../config/local_users.json HTTP/1.1\r\n"
            "Host: 127.0.0.1:%s\r\nCookie: printers_session=%s\r\nConnection: close\r\n\r\n"
            % (port, self.viewer_session)
        ).encode("ascii")
        with socket.create_connection(("127.0.0.1", port), timeout=5) as connection:
            connection.sendall(raw)
            response = connection.recv(65536)
        self.assertNotIn(b"segredo", response)
        self.assertTrue(response.startswith((b"HTTP/1.1 403", b"HTTP/1.1 404", b"HTTP/1.0 403", b"HTTP/1.0 404")), response[:60])


class Fase0PublicAssetsTests(_ServerFixture):
    def test_only_login_and_its_css_are_public(self):
        for path in ("/login.html", "/app_theme.css"):
            status, _ = self.get(path)
            self.assertEqual(200, status, path)
        for path in ("/auth_ui.js", "/panel_management.js", "/settings_page.js",
                     "/home.html", "/data/home_summary.json", "/sidebar.html"):
            status, _ = self.get(path)
            self.assertIn(status, (302, 401), path)

    def test_forged_host_is_rejected_on_every_route(self):
        port = self.server.server_address[1]
        for path in ("/api/health", "/login.html", "/data/home_summary.json"):
            status, _ = self.get(path, session=self.viewer_session,
                                 headers={"Host": "rebinding.invalid:%s" % port})
            self.assertEqual(403, status, path)

    def test_forged_origin_is_rejected_on_mutation(self):
        port = self.server.server_address[1]
        payload = json.dumps({}).encode("utf-8")
        for origin in ("http://rebinding.invalid:%s" % port,
                       "http://127.0.0.1:1",
                       "https://127.0.0.1:%s" % port):
            request = Request(self.base + "/api/printers", data=payload, headers={
                "Content-Type": "application/json", "Origin": origin,
                "Cookie": "printers_session=" + self.admin_session,
            })
            try:
                with urlopen(request, timeout=5) as response:
                    status = response.status
            except HTTPError as response:
                status = response.code
            self.assertEqual(403, status, origin)


class Fase0PrinterLoginTests(unittest.TestCase):
    def test_login_form_declaring_get_is_sent_as_post_without_password_in_url(self):
        from bs4 import BeautifulSoup

        from printers44.printer_collector import _login
        from printers44.seeds import initial_profile_seed as default_brother_profile

        profile = default_brother_profile()
        calls = []

        class Response:
            text = "<html><body>ok</body></html>"

            def raise_for_status(self):
                pass

        class Session:
            def post(self, url, data=None, timeout=None):
                calls.append(("post", url, data))
                return Response()

            def get(self, url, params=None, timeout=None):
                calls.append(("get", url, params))
                return Response()

        for method in ("get", ""):
            calls.clear()
            html = ('<form method="%s" action="/login">'
                    '<input type="password" name="pwd"></form>' % method)
            _login(Session(), "http://impressora.exemplo/", BeautifulSoup(html, "html.parser"),
                   {"password": "senha-ficticia"}, profile)
            self.assertEqual(1, len(calls), method)
            verb, url, data = calls[0]
            self.assertEqual("post", verb, method)
            self.assertNotIn("senha-ficticia", url)
            self.assertEqual("senha-ficticia", data["pwd"])


class Fase0InternalErrorTests(_ServerFixture):
    def test_internal_error_is_generic(self):
        # Perfil corrompido no banco faz load_profiles falhar com detalhe
        # interno; o cliente só pode receber a mensagem genérica.
        import sqlite3
        conn = sqlite3.connect(self.root / "data" / "printers.sqlite3")
        conn.execute("INSERT OR REPLACE INTO profile (id, name, selectors_json, extra_json) VALUES ('quebrado', 'Quebrado', '{}', '{quebrado')")
        conn.commit(); conn.close()
        status, body = self.get("/api/printer-profiles", session=self.admin_session)
        self.assertEqual(500, status)
        self.assertNotIn(b"quebrado", body)
        self.assertIn("Erro interno", body.decode("utf-8"))


class Fase0AclTests(unittest.TestCase):
    def test_acl_command_includes_service_account(self):
        from printers44.secret_storage import sensitive_file_acl_command

        service_sid = "S-1-5-80-1234567890-1234567890-1234567890-1234567890-1234567890"
        command = sensitive_file_acl_command("C:\\Printers\\config\\ldap-bind.dpapi",
                                             (service_sid, service_sid, None, "S-1-5-18"))
        self.assertIn("/inheritance:r", command)
        self.assertIn("*S-1-5-18:(F)", command)
        self.assertIn("*S-1-5-32-544:(F)", command)
        self.assertEqual(1, command.count("*%s:(M)" % service_sid))

    def test_atomic_write_in_config_restricts_file(self):
        import os
        import stat

        from printers44.storage import ensure_storage

        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ensure_storage(root)
            db_file = root / "data" / "printers.sqlite3"
            self.assertTrue(db_file.is_file())
            self.assertFalse((root / "config" / "access_config.json").exists())
            if os.name != "nt":
                self.assertEqual(0o600, stat.S_IMODE(db_file.stat().st_mode))


class Fase0BindTests(unittest.TestCase):
    def _bind_host(self, service_config=None):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            if service_config is not None:
                (root / "config").mkdir()
                (root / "config" / "service_config.json").write_text(
                    json.dumps(service_config), encoding="utf-8")
            server = make_http_server(str(root), port=0)
            try:
                return server.bind_host
            finally:
                server.server_close()

    def test_without_web_host_binds_loopback_only(self):
        self.assertEqual("127.0.0.1", self._bind_host())
        self.assertEqual("127.0.0.1", self._bind_host({}))
        self.assertEqual("127.0.0.1", self._bind_host({"webHost": ""}))

    def test_explicit_web_host_is_respected(self):
        self.assertEqual("0.0.0.0", self._bind_host({"webHost": "0.0.0.0"}))

    def test_invalid_web_host_falls_back_to_loopback(self):
        self.assertEqual("127.0.0.1", self._bind_host({"webHost": "http://invalido/exemplo"}))
        self.assertEqual("127.0.0.1", self._bind_host({"webHost": "com espaco"}))


class Fase0DefaultRoleTests(unittest.TestCase):
    def test_unknown_default_role_becomes_viewer(self):
        from printers44.authentication import _ldap_role_for_memberships
        from printers44.printers_app import load_settings

        for value in ("admin", "administrador", "", None, 42, ["admin"]):
            self.assertEqual("viewer", _ldap_role_for_memberships({"defaultRole": value}, set()), value)
        self.assertEqual("technician", _ldap_role_for_memberships({"defaultRole": "technician"}, set()))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "config").mkdir()
            (root / "config" / "access_config.json").write_text(
                json.dumps({"defaultRole": "admin"}), encoding="utf-8")
            self.assertEqual("viewer", load_settings(str(root))["access"]["defaultRole"])


if __name__ == "__main__":
    unittest.main()
