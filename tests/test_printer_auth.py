import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bs4 import BeautifulSoup

from printers44.seeds import initial_profile_seed as default_brother_profile
from printers44.secret_storage import read_printer_credentials, write_printer_credentials


class FakeResponse:
    def __init__(self, text, url="http://printer/"):
        self.text = text
        self.url = url

    def raise_for_status(self):
        return None


class PrinterAuthTests(unittest.TestCase):
    @unittest.skipUnless(os.name == "nt", "DPAPI só está disponível no Windows")
    def test_credentials_are_encrypted_in_text_file_and_round_trip(self):
        with tempfile.TemporaryDirectory() as root:
            username = "printer-test-user"
            password = "test-password-never-write-in-clear"
            write_printer_credentials(root, username, password)
            path = Path(root) / "config" / "printer_credentials.txt"
            raw = path.read_bytes()
            self.assertTrue(raw.startswith(b"PRINTERS-DPAPI-V1:"))
            self.assertNotIn(password.encode(), raw)
            self.assertEqual({"username": username, "password": password}, read_printer_credentials(root))

    def test_login_posts_credentials_and_checks_response_with_same_profile(self):
        from printers44.printer_collector import _login

        login_html = '<form action="/session" method="post"><input type="hidden" name="csrf" value="token"><input name="user"><input type="password" name="pass"><input type="submit" name="submit" value="Login"></form>'
        accepted = '<html><div id="moni_data"><span class="moni">Ready</span></div></html>'

        class Session:
            def __init__(self):
                self.payload = None

            def post(self, url, data, timeout):
                self.payload = (url, data)
                return FakeResponse(accepted, url)

        session = Session()
        profile = default_brother_profile()
        response = _login(session, "http://printer/", BeautifulSoup(login_html, "html.parser"),
                          {"username": "operator", "password": "secret"}, profile)
        self.assertEqual("http://printer/session", response.url)
        self.assertEqual(("http://printer/session", {"csrf": "token", "user": "operator", "pass": "secret", "submit": "Login"}), session.payload)

    def test_plaintext_password_in_config_is_not_used(self):
        from printers44.printer_collector import load_config

        with tempfile.TemporaryDirectory() as root:
            config_dir = Path(root) / "config"
            config_dir.mkdir()
            (config_dir / "config.json").write_text(
                '{"auth":{"username":"legacy-user","password":"legacy-secret"}}', encoding="utf-8"
            )
            config = load_config(root)
            self.assertEqual("", config["auth"]["password"])
            self.assertEqual("", config["auth"]["username"])

    def test_home_login_is_not_submitted_when_maintenance_flag_is_false(self):
        from printers44 import printer_collector

        login_html = '<form action="/session" method="post"><input name="user"><input type="password" name="pass"></form>'
        home_html = '<div id="moni_data"><span class="moni">Ready</span></div>'

        class Session:
            def __init__(self):
                self.posts = 0

            def get(self, url, timeout):
                return FakeResponse(login_html, url)

            def post(self, url, data, timeout):
                self.posts += 1
                return FakeResponse(home_html, url)

        session = Session()
        profile = default_brother_profile()
        with tempfile.TemporaryDirectory() as root, \
             patch.object(printer_collector, "get_app_path", return_value=root), \
             patch("printers44.printer_profiles.load_profiles", return_value=[profile]), \
             patch.object(printer_collector, "create_printer_session", return_value=session), \
             patch.object(printer_collector.time, "sleep", return_value=None):
            result = printer_collector.collect_printer_data([
                {"id": 1, "name": "Test", "ip": "127.0.0.1", "manufacturer": "brother",
                 "maintenanceAuthRequired": False}
            ], {"auth": {"username": "operator", "password": "secret"}}, collect_maintenance=False)
            diagnostic = Path(root) / "data" / "logs" / "coleta-erros.txt"
            diagnostic_text = diagnostic.read_text(encoding="utf-8")
        self.assertEqual(0, session.posts)
        self.assertEqual(1, len(result))
        self.assertEqual("error", result[0]["status"])
        self.assertEqual("Não foi possível coletar dados da impressora.", result[0]["errorMessage"])
        self.assertIn("Login não tentado", diagnostic_text)

    def test_public_home_data_is_collected_without_login_when_form_is_present(self):
        from printers44 import printer_collector

        home_html = '<form><input type="password" name="pass"></form><div id="moni_data"><span class="moni">Pronta</span></div>'

        class Session:
            def __init__(self):
                self.posts = 0

            def get(self, url, timeout):
                return FakeResponse(home_html, url)

            def post(self, url, data, timeout):
                self.posts += 1
                return FakeResponse(home_html, url)

        session = Session()
        profile = default_brother_profile()
        with tempfile.TemporaryDirectory() as root, \
             patch.object(printer_collector, "get_app_path", return_value=root), \
             patch("printers44.printer_profiles.load_profiles", return_value=[profile]), \
             patch.object(printer_collector, "create_printer_session", return_value=session), \
             patch.object(printer_collector.time, "sleep", return_value=None):
            result = printer_collector.collect_printer_data([
                {"id": 1, "name": "Test", "ip": "127.0.0.1", "manufacturer": "brother",
                 "maintenanceAuthRequired": False}
            ], {"auth": {"username": "operator", "password": "secret"}}, collect_maintenance=False)
            diagnostic = Path(root) / "data" / "logs" / "coleta-erros.txt"
            diagnostic_text = diagnostic.read_text(encoding="utf-8") if diagnostic.is_file() else ""
        self.assertEqual(0, session.posts)
        self.assertEqual("online", result[0]["status"])
        self.assertIsNone(result[0]["errorMessage"])
        # Dados públicos lidos sem login não geram registro de erro no diagnóstico.
        self.assertNotIn("Login não tentado", diagnostic_text)

    def test_rejected_home_login_is_not_reported_as_online(self):
        from printers44 import printer_collector

        login_html = '<form action="/session" method="post"><input name="user"><input type="password" name="pass"></form>'

        class Session:
            def get(self, url, timeout):
                return FakeResponse(login_html, url)

            def post(self, url, data, timeout):
                return FakeResponse(login_html, url)

        profile = default_brother_profile()
        with tempfile.TemporaryDirectory() as root, \
             patch.object(printer_collector, "get_app_path", return_value=root), \
             patch("printers44.printer_profiles.load_profiles", return_value=[profile]), \
             patch.object(printer_collector, "create_printer_session", return_value=Session()), \
             patch.object(printer_collector.time, "sleep", return_value=None):
            result = printer_collector.collect_printer_data([
                {"id": 1, "name": "Test", "ip": "127.0.0.1", "manufacturer": "brother",
                 "maintenanceAuthRequired": True}
            ], {"auth": {"username": "operator", "password": "secret"}}, collect_maintenance=False)
            diagnostic = Path(root) / "data" / "logs" / "coleta-erros.txt"
            self.assertTrue(diagnostic.is_file())
            diagnostic_text = diagnostic.read_text(encoding="utf-8")
        self.assertEqual("error", result[0]["status"])
        self.assertEqual("Não foi possível coletar dados da impressora.", result[0]["errorMessage"])
        self.assertEqual([], result[0]["toners"])
        self.assertIn("Login recusado", diagnostic_text)
        self.assertNotIn("Login recusado", result[0]["errorMessage"])

    def test_maintenance_login_is_not_submitted_when_flag_is_false(self):
        from printers44 import printer_collector

        login_html = '<form action="/session" method="post"><input name="user"><input type="password" name="pass"></form>'
        home_html = '<div id="moni_data"><span class="moni">Ready</span></div><a href="/maintenance">Maintenance</a>'

        class Session:
            def __init__(self):
                self.posts = 0

            def get(self, url, timeout):
                if "maintenance" in url:
                    return FakeResponse(login_html, url)
                return FakeResponse(home_html, url)

            def post(self, url, data, timeout):
                self.posts += 1
                return FakeResponse(home_html, url)

        session = Session()
        profile = default_brother_profile()
        with tempfile.TemporaryDirectory() as root, \
             patch.object(printer_collector, "get_app_path", return_value=root), \
             patch("printers44.printer_profiles.load_profiles", return_value=[profile]), \
             patch.object(printer_collector, "create_printer_session", return_value=session), \
             patch.object(printer_collector.time, "sleep", return_value=None):
            result = printer_collector.collect_printer_data([
                {"id": 1, "name": "Test", "ip": "127.0.0.1", "manufacturer": "brother",
                 "maintenanceAuthRequired": False}
            ], {"auth": {"username": "operator", "password": "secret"}})
            diagnostic = Path(root) / "data" / "logs" / "coleta-erros.txt"
            diagnostic_text = diagnostic.read_text(encoding="utf-8")
        self.assertEqual(0, session.posts)
        self.assertEqual("Não foi possível coletar os dados de manutenção.", result[0]["maintenanceError"])
        self.assertIn("maintenanceAuthRequired está desativado", diagnostic_text)


if __name__ == "__main__":
    unittest.main()
