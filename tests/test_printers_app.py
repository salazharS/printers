import json
import os
import re
from pathlib import Path
import tempfile
import threading
import unittest
import uuid
from datetime import datetime
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from printers44.printers_app import make_http_server


class PrintersAppTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()  # fora da raiz do projeto (hermético)
        self.root = Path(self.temp.name)
        (self.root / "config").mkdir(parents=True, exist_ok=True)
        source_profiles = Path(__file__).resolve().parent / "fixtures" / "printer_selectors.json"
        (self.root / "config" / "printer_selectors.json").write_bytes(source_profiles.read_bytes())
        self.server = make_http_server(str(self.root), host="127.0.0.1", port=0)
        self.server.server_port = self.server.server_address[1]
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:%s" % self.server.server_port
        self.admin_password = "LocalAdmin-Test-2026!"
        identity = self.server.auth_manager.create_initial_admin("test-admin", self.admin_password)
        self.session = self.server.auth_manager.create_session(identity)

    def open_path(self, path):
        request = Request(self.base + path, headers={
            "Cookie": "printers_session=" + self.session,
        })
        return urlopen(request, timeout=5)

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.temp.cleanup()

    def request_json(self, path, payload=None, session=None):
        if path in ("/api/printers", "/api/printers/update") and isinstance(payload, dict):
            payload.setdefault("manufacturer", "brother")
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        request = Request(self.base + path, data=data, headers={
            "Content-Type": "application/json",
            "Origin": self.base,
            "Cookie": "printers_session=" + (session or self.session),
        })
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, json.loads(response.read().decode("utf-8"))
        except HTTPError as response:
            return response.code, json.loads(response.read().decode("utf-8"))

    def test_health_and_embedded_dashboard_routes(self):
        status, health = self.request_json("/api/health")
        self.assertEqual(200, status)
        self.assertEqual(self.server.server_port, health["port"])
        with self.assertRaises(HTTPError) as unauthorized:
            urlopen(self.base + "/api/catalog", timeout=5)
        self.assertEqual(401, unauthorized.exception.code)
        with self.assertRaises(HTTPError):
            self.open_path("/management_dashboard.html")
        with self.open_path("/panel_management.js") as response:
            self.assertIn(b"Adicionar impressora", response.read())
        with self.open_path("/toner_dashboard.html") as response:
            dashboard = response.read()
            self.assertIn(b"/api/catalog", dashboard)
            self.assertNotIn(b"printer_data.json", dashboard)
        for page in ("home.html", "printer_dashboard.html", "consumables_dashboard.html", "toner_dashboard.html", "trocas_dashboard.html", "settings.html", "settings_servico.html", "settings_https.html", "settings_ldap.html", "settings_grupos.html", "settings_selectors.html", "settings_tema.html", "settings_notificacoes.html"):
            with self.open_path("/" + page) as response:
                html = response.read()
                self.assertNotIn(b"Atualizar", html)
                self.assertNotIn(b"refreshBtn", html)
                self.assertIn(b'<script src="auth_ui.js"', html)
                self.assertIn(b'<script src="auth_ui.js"></script></head>', html)
                self.assertIn(b'/api/theme.css', html)
                if page == "trocas_dashboard.html":
                    self.assertIn(b"Trocas", html)
                if page == "settings.html":
                    self.assertIn(b"settingsCategories", html)
                    self.assertIn(b'href="settings_ldap.html"', html)
                    self.assertNotIn(b"Recarregar", html)
                if page.startswith("settings_"):
                    self.assertIn(b'href="settings.html"', html)
                    if page == "settings_tema.html":
                        self.assertIn(b'id="themeForm"', html)
                    elif page != "settings_selectors.html":
                        self.assertIn(b'id="settingsForm"', html)
                    else:
                        self.assertIn(b'id="profileForm"', html)
                    self.assertNotIn(b"Recarregar", html)
                    self.assertIn(b'href="home.html">', html)
                if page == "settings_ldap.html":
                    self.assertIn(b'>Conex\xc3\xa3o</h3>', html)
                    self.assertIn(b'>Autentica\xc3\xa7\xc3\xa3o e escopo</h3>', html)
                    self.assertIn(b'>Mapeamento</h3>', html)
                    self.assertIn(b'>Sincroniza\xc3\xa7\xc3\xa3o/padr\xc3\xb5es</h3>', html)
                if page == "settings.html":
                    self.assertIn(b'href="settings_tema.html"', html)
        with self.open_path("/settings_dashboard.html") as response:
            self.assertTrue(response.geturl().endswith("/settings.html"))
        # Comportamento, não trecho de JS/CSS: asset servido com tipo certo e
        # navegação para os painéis presente no shell.
        with self.open_path("/auth_ui.js") as response:
            self.assertEqual(200, response.status)
            self.assertIn("javascript", response.headers.get_content_type())
            sidebar = response.read()
            self.assertIn(b"printer_dashboard.html", sidebar)
            self.assertIn(b"consumables_dashboard.html", sidebar)
        with self.open_path("/app_theme.css") as response:
            self.assertEqual(200, response.status)
            self.assertEqual("text/css", response.headers.get_content_type())
            self.assertTrue(response.read().strip())
        with self.open_path("/sidebar.html") as response:
            shared_sidebar = response.read()
            self.assertIn(b"Navega\xc3\xa7\xc3\xa3o principal", shared_sidebar)
            self.assertNotIn(b"data-admin-only", shared_sidebar)  # Configurações/Identidade visual é de todos os perfis
        with self.open_path("/exchanges_dashboard.js") as response:
            self.assertIn(b"exchange_add.html?eventId=", response.read())
        with self.open_path("/exchange_add.html") as response:
            self.assertIn(b'name="dateUnknown"', response.read())
        with self.open_path("/consumables_report.html") as response:
            self.assertIn(b"Gerar relat\xc3\xb3rio de consum\xc3\xadveis", response.read())
        with self.open_path("/consumables_report.js") as response:
            self.assertIn(b"relatorio_consumiveis_", response.read())
        with self.open_path("/printer_dashboard.html") as response:
            dashboard = response.read()
            # Fase 5: sem CDN; ícones locais e estado agregado do backend.
            self.assertNotIn(b"cdnjs", dashboard)
            self.assertNotIn(b"html2pdf", dashboard)
            self.assertIn(b"icons.css", dashboard)
            self.assertIn(b"/api/printer-status", dashboard)

    def test_theme_presets_custom_colors_and_admin_persistence(self):
        with urlopen(self.base + "/api/theme.css", timeout=5) as anonymous_theme:
            anonymous_css = anonymous_theme.read().decode("utf-8")
        css_vars = {}
        for name, value in re.findall(r"(--theme-[\w-]+)\s*:\s*([^;}]+)", anonymous_css):
            css_vars.setdefault(name, value)  # primeira definição = tema claro; dark vem depois
        self.assertEqual("#f39c12", css_vars["--theme-warning"].strip())
        self.assertEqual("#16845b", css_vars["--theme-success"].strip())
        self.assertEqual("#c43d3d", css_vars["--theme-danger"].strip())
        with urlopen(self.base + "/login.html", timeout=5) as login_page:
            login_html = login_page.read()
        self.assertIn(b'data-printers-theme="true"', login_html)
        self.assertNotIn(b"auth_ui.js", login_html)
        original_admin_check = self.server.auth_manager.local_admin_exists
        self.server.auth_manager.local_admin_exists = lambda: False
        try:
            with urlopen(self.base + "/setup.html", timeout=5) as setup_page:
                setup_html = setup_page.read()
        finally:
            self.server.auth_manager.local_admin_exists = original_admin_check
        self.assertIn(b'data-printers-theme="true"', setup_html)
        self.assertNotIn(b"auth_ui.js", setup_html)
        with self.open_path("/api/settings/theme") as response:
            theme = json.loads(response.read().decode("utf-8"))
        self.assertEqual("printers", theme["preset"])
        self.assertEqual({"success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"}, {key: theme["colors"][key] for key in ("success", "warning", "danger")})

        expected_presets = {
            "roxo": "#6b21a8",
            "amarelo": "#8a6d00",
            "laranja": "#b93800",
        }
        for preset, expected_brand in expected_presets.items():
            with self.subTest(preset=preset):
                status, result = self.request_json("/api/settings/theme", {"preset": preset})
                self.assertEqual(200, status)
                self.assertEqual(preset, result["theme"]["preset"])
                self.assertEqual(expected_brand, result["theme"]["colors"]["brand"])
                self.assertEqual({"success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"}, {key: result["theme"]["colors"][key] for key in ("success", "warning", "danger")})
        status, removed_preset = self.request_json("/api/settings/theme", {"preset": "viva"})
        self.assertEqual(400, status)
        legacy_colors = {"brand": "#3b5bdb", "sidebar": "#495057", "accent": "#1767a8", "background": "#f4f8fb", "surface": "#ffffff", "text": "#263746", "muted": "#5b6b7c", "border": "#d7e2ea", "success": "#75b857", "warning": "#aeba00", "danger": "#c43d3d"}
        (self.root / "config" / "theme_config.json").write_text(json.dumps({"preset": "viva", "colors": legacy_colors}), encoding="utf-8")
        with self.open_path("/api/settings/theme") as response:
            migrated = json.loads(response.read().decode("utf-8"))
        self.assertEqual("custom", migrated["preset"])
        editable = ("brand", "sidebar", "accent", "background", "surface", "text", "muted", "border")
        self.assertEqual({key: legacy_colors[key] for key in editable}, {key: migrated["colors"][key] for key in editable})
        self.assertEqual({"success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"}, {key: migrated["colors"][key] for key in ("success", "warning", "danger")})

        status, saved = self.request_json("/api/settings/theme", {"preset": "oceano"})
        self.assertEqual(200, status)
        self.assertEqual("oceano", saved["theme"]["preset"])
        self.assertTrue((self.root / "config" / "theme_config.json").is_file())
        with self.open_path("/api/theme.css") as response:
            stylesheet = response.read().decode("utf-8")
        css_vars = dict(re.findall(r"(--theme-[\w-]+)\s*:\s*([^;}]+)", stylesheet))
        self.assertEqual("#075985", css_vars["--theme-brand"].strip())
        self.assertEqual("#082f49", css_vars["--theme-sidebar"].strip())

        fixed_status = {"success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"}
        editable = ("brand", "sidebar", "accent", "background", "surface", "text", "muted", "border")
        custom = {"preset": "custom", "colors": {key: saved["theme"]["colors"][key] for key in editable}}
        custom["colors"]["brand"] = "#0b7285"
        status, saved = self.request_json("/api/settings/theme", custom)
        self.assertEqual(200, status)
        self.assertEqual("#0b7285", saved["theme"]["colors"]["brand"])
        self.assertEqual(fixed_status, {key: saved["theme"]["colors"][key] for key in fixed_status})
        tampered = {"preset": "custom", "colors": dict(saved["theme"]["colors"])}
        tampered["colors"].update({"success": "#000000", "warning": "#000000", "danger": "#000000"})
        status, saved = self.request_json("/api/settings/theme", tampered)
        self.assertEqual(200, status)
        self.assertEqual(fixed_status, {key: saved["theme"]["colors"][key] for key in fixed_status})
        invalid = {"preset": "custom", "colors": dict(saved["theme"]["colors"])}
        invalid["colors"]["brand"] = "red"
        status, invalid = self.request_json("/api/settings/theme", invalid)
        self.assertEqual(400, status)
        self.assertIn("hexadecimal", invalid["error"])

    def test_viewer_session_can_read_but_cannot_mutate_or_read_settings(self):
        status, _ = self.request_json("/api/settings", {"access": {
            "ldapEnabled": True, "ldapsUrl": "ldap://directory.example.test:389",
            "baseDn": "DC=example,DC=test", "viewerMembers": ["leitor@teste.local"],
            "technicianMembers": [], "adminMembers": [],
        }})
        self.assertEqual(200, status)
        viewer = self.server.auth_manager.create_session({
            "username": "leitor@teste.local", "displayName": "Leitor", "role": "viewer", "provider": "ldap",
            "_authorizationIds": ["leitor@teste.local", "leitor"],
        })
        status, current_user = self.request_json("/api/auth/me", session=viewer)
        self.assertEqual(200, status)
        self.assertEqual("viewer", current_user["user"]["role"])
        status, result = self.request_json("/api/printers", {
            "name": "Não deve cadastrar", "ip": "127.0.0.2", "serial": "BLOQUEADO", "model": "Teste",
        }, session=viewer)
        self.assertEqual(403, status)
        self.assertIn("somente visualização", result["error"])
        status, result = self.request_json("/api/settings", session=viewer)
        self.assertEqual(403, status)
        self.assertIn("Administradores", result["error"])
        status, result = self.request_json("/api/settings/theme", {"scope": "global", "preset": "grafite"}, session=viewer)
        self.assertEqual(403, status)
        self.assertIn("Administradores", result["error"])
        with urlopen(Request(self.base + "/api/theme.css", headers={"Cookie": "printers_session=" + viewer}), timeout=5) as theme_css:
            self.assertIn(b"--theme-brand:", theme_css.read())
        with urlopen(Request(self.base + "/settings.html", headers={"Cookie": "printers_session=" + viewer}), timeout=5) as settings_page:
            self.assertEqual(200, settings_page.status)
        with self.assertRaises(HTTPError) as ldap_page:
            urlopen(Request(self.base + "/settings_ldap.html", headers={"Cookie": "printers_session=" + viewer}), timeout=5)
        self.assertEqual(403, ldap_page.exception.code)
        with urlopen(Request(self.base + "/settings_tema.html", headers={"Cookie": "printers_session=" + viewer}), timeout=5) as theme_page:
            self.assertEqual(200, theme_page.status)

    def test_chatseguro_notifications_settings_roundtrip(self):
        status, settings = self.request_json("/api/settings")
        self.assertEqual(200, status)
        chatseguro = settings["notifications"]["chatseguro"]
        self.assertFalse(chatseguro["enabled"])
        self.assertFalse(chatseguro["passwordConfigured"])
        payload = {"notifications": {"chatseguro": {
            "enabled": False, "companyLabel": "Matriz",
            "baseUrl": "https://www.chatseguro.net/api2",
            "senderJid": "printers@empresa.com",
            "recipients": ["ti@empresa.com"],
            "events": {"critico": True, "error": True,
                       "offline": False, "recovery": True},
            "offlineAfterCollections": 3, "password": "",
            "clearPassword": False}}}
        status, _ = self.request_json("/api/settings", payload)
        self.assertEqual(200, status)
        status, settings = self.request_json("/api/settings")
        chatseguro = settings["notifications"]["chatseguro"]
        self.assertEqual(chatseguro["companyLabel"], "Matriz")
        self.assertEqual(chatseguro["recipients"], ["ti@empresa.com"])
        self.assertNotIn("password", chatseguro)
        # Ativar sem senha salva/digitada é recusado antes de gravar.
        payload["notifications"]["chatseguro"]["enabled"] = True
        status, result = self.request_json("/api/settings", payload)
        self.assertEqual(400, status)
        self.assertIn("senha do remetente", result["error"])
        # Teste de envio usa a config da tela (envio mockado).
        from unittest import mock
        with mock.patch(
                "printers44.chatseguro_notifications.send_test",
                return_value={"tested": True,
                              "sent": [{"to": "ti@empresa.com", "id": "1"}]}) as send:
            status, result = self.request_json(
                "/api/settings/chatseguro/test",
                {"chatseguro": payload["notifications"]["chatseguro"]})
        self.assertEqual(200, status)
        self.assertTrue(result["tested"])
        send.assert_called_once()

    def test_technician_cannot_open_or_change_settings(self):
        status, _ = self.request_json("/api/settings", {"access": {
            "ldapEnabled": True, "ldapsUrl": "ldap://directory.example.test:389",
            "baseDn": "DC=example,DC=test", "viewerMembers": [],
            "technicianMembers": ["tecnico@teste.local"], "adminMembers": [],
        }})
        self.assertEqual(200, status)
        technician = self.server.auth_manager.create_session({
            "username": "tecnico@teste.local", "displayName": "Técnico", "role": "technician", "provider": "ldap",
            "_authorizationIds": ["tecnico@teste.local", "tecnico"],
        })
        status, settings = self.request_json("/api/settings", session=technician)
        self.assertEqual(403, status)
        self.assertIn("Administradores", settings["error"])
        with urlopen(Request(self.base + "/settings.html", headers={"Cookie": "printers_session=" + technician}), timeout=5) as settings_page:
            self.assertEqual(200, settings_page.status)
        with self.assertRaises(HTTPError) as settings_section:
            urlopen(Request(self.base + "/settings_grupos.html", headers={"Cookie": "printers_session=" + technician}), timeout=5)
        self.assertEqual(403, settings_section.exception.code)
        status, saved = self.request_json("/api/settings", {"access": {
            "technicianMembers": ["tecnico@teste.local", "colega@teste.local"],
            "adminMembers": ["tentativa@teste.local"],
        }}, session=technician)
        self.assertEqual(403, status)

    def test_removed_ldap_member_is_redirected_on_next_html_request(self):
        status, _ = self.request_json("/api/settings", {"access": {
            "ldapEnabled": True,
            "ldapsUrl": "ldap://directory.example.test:389",
            "baseDn": "DC=example,DC=test",
            "viewerMembers": ["removido@example.test"],
            "technicianMembers": [],
            "adminMembers": [],
        }})
        self.assertEqual(200, status)
        ldap_session = self.server.auth_manager.create_session({
            "username": "removido@example.test", "displayName": "Conta AD", "role": "viewer",
            "provider": "ldap", "_authorizationIds": ["removido@example.test", "removido"],
        })
        page = Request(self.base + "/home.html", headers={"Cookie": "printers_session=" + ldap_session})
        with urlopen(page, timeout=5) as response:
            self.assertTrue(response.geturl().endswith("/home.html"))

        status, _ = self.request_json("/api/settings", {"access": {
            "viewerMembers": ["outro@example.test"],
        }})
        self.assertEqual(200, status)
        with urlopen(page, timeout=5) as response:
            self.assertIn("/login.html?next=", response.geturl())

        status, result = self.request_json("/api/catalog", session=ldap_session)
        self.assertEqual(401, status)
        self.assertIn("sessão terminou", result["error"])

    def test_login_uses_local_cookie_and_rejects_http_rebinding_host(self):
        payload = json.dumps({"provider": "local", "username": "test-admin",
                              "password": self.admin_password}).encode("utf-8")
        request = Request(self.base + "/api/auth/login", data=payload, headers={
            "Content-Type": "application/json", "Origin": self.base,
        })
        with urlopen(request, timeout=5) as response:
            self.assertEqual(200, response.status)
            self.assertIn("HttpOnly", response.headers.get("Set-Cookie", ""))
            self.assertIn("SameSite=Strict", response.headers.get("Set-Cookie", ""))

        rebound_host = "rebinding.invalid:%s" % self.server.server_port
        rebound_origin = "http://" + rebound_host
        request = Request(self.base + "/api/auth/login", data=payload, headers={
            "Host": rebound_host, "Origin": rebound_origin, "Content-Type": "application/json",
        })
        with self.assertRaises(HTTPError) as denied:
            urlopen(request, timeout=5)
        self.assertEqual(403, denied.exception.code)

    def test_login_is_allowed_over_http_for_configured_remote_host(self):
        self.server.bind_host = "printers.example.test"
        status, auth_status = self.request_json("/api/auth/status")
        self.assertEqual(200, status)
        self.assertFalse(auth_status["secureRemoteRequired"])

        payload = json.dumps({"provider": "local", "username": "test-admin",
                              "password": self.admin_password}).encode("utf-8")
        request = Request(self.base + "/api/auth/login", data=payload, headers={
            "Host": "printers.example.test:%s" % self.server.server_port,
            "Content-Type": "application/json",
            "Origin": "http://printers.example.test:%s" % self.server.server_port,
        })
        with urlopen(request, timeout=5) as response:
            self.assertEqual(200, response.status)
            self.assertIn("HttpOnly", response.headers.get("Set-Cookie", ""))
            self.assertIn("SameSite=Strict", response.headers.get("Set-Cookie", ""))

    def test_ldap_settings_accept_plain_ldap_and_snipe_style_filter(self):
        access = {
            "ldapsUrl": "ldaps://dc.example.test:636",
            "baseDn": "DC=example,DC=test",
            "caCertificatePath": "ldap://dc.example.test:389",
            "userDomain": "example.test",
            "ldapBindUsername": "svc-printers@example.test",
            "ldapBindPassword": "senha-ficticia-para-teste",
            "authenticationQuery": "sAMAccountName=",
            "userFilter": "&(objectCategory=person)(objectClass=user)",
            "displayNameAttribute": "displayName",
            "emailAttribute": "mail",
        }
        status, result = self.request_json("/api/settings", {"access": access})
        self.assertEqual(400, status)
        self.assertIn("arquivo PEM", result["error"])

        access["caCertificatePath"] = ""
        access["ldapsUrl"] = "ldap://192.0.2.10:389"
        if os.name != "nt":
            # Gravar a senha de bind exige DPAPI (Windows); fora dele, o resto
            # das configurações LDAP continua coberto sem a senha.
            access["ldapBindPassword"] = ""
            access["ldapBindUsername"] = ""
        status, result = self.request_json("/api/settings", {"access": access})
        self.assertEqual(200, status)
        saved = json.loads((self.root / "config" / "access_config.json").read_text(encoding="utf-8"))
        self.assertEqual("ldap://192.0.2.10:389", saved["ldapsUrl"])
        self.assertEqual("sAMAccountName=", saved["authenticationQuery"])
        self.assertEqual("&(objectCategory=person)(objectClass=user)", saved["userFilter"])
        self.assertNotIn("ldapBindPassword", saved)

    def test_ldap_transport_uses_plain_port_389_or_validated_ldaps(self):
        from printers44.authentication import _ldap_server

        class FakeLdap3:
            NONE = object()

            class Tls:
                def __init__(self, **options):
                    self.options = options

            class Server:
                def __init__(self, host, **options):
                    self.host = host
                    self.options = options

        plain, encrypted = _ldap_server(FakeLdap3, "ldap://192.0.2.10:389", "")
        self.assertFalse(encrypted)
        self.assertEqual(389, plain.options["port"])
        self.assertFalse(plain.options["use_ssl"])
        self.assertNotIn("tls", plain.options)

        secure, encrypted = _ldap_server(FakeLdap3, "ldaps://dc.example.test:636", "ca.pem")
        self.assertTrue(encrypted)
        self.assertEqual(636, secure.options["port"])
        self.assertTrue(secure.options["use_ssl"])
        self.assertEqual(["dc.example.test"], secure.options["tls"].options["valid_names"])

    def test_ldap_default_role_allows_domain_users_when_no_groups_are_configured(self):
        from printers44.authentication import _ldap_role_for_memberships

        self.assertEqual("viewer", _ldap_role_for_memberships({"defaultRole": "viewer"}, set()))
        self.assertEqual("technician", _ldap_role_for_memberships({"defaultRole": "technician"}, set()))

    def test_ldap_app_managed_groups_assign_upn_or_sam_accounts(self):
        from printers44.authentication import _ldap_role_for_memberships

        self.assertEqual("admin", _ldap_role_for_memberships(
            {"adminMembers": ["Admin@Example.test"]}, ["admin@example.test", "admin"]))
        self.assertEqual("technician", _ldap_role_for_memberships(
            {"technicianMembers": ["tecnico"]}, ["DOMAIN\\TECNICO", "tecnico"]))

    def test_catalog_includes_supported_maintenance_supplies_before_first_reading(self):
        config = self.root / "config"
        config.mkdir(parents=True, exist_ok=True)
        (config / "printer_data.json").write_text(json.dumps([{
            "id": 1, "name": "Teste", "serial": "SERIAL-TESTE", "model": "Brother Teste", "manufacturer": "brother",
        }]), encoding="utf-8")

        _, catalog = self.request_json("/api/catalog")
        supplies = {item["name"] for item in catalog["printers"][0]["consumables"]}
        self.assertTrue({
            "Unidade laser", "Kit de alimentação de papel MF",
            "Kit de alimentação de papel 1", "Unidade do fusor",
        }.issubset(supplies))

    def test_manual_replacement_accepts_unknown_date_and_updates_history(self):
        serial = "SERIAL-TROCA-" + uuid.uuid4().hex[:8].upper()
        status, created = self.request_json("/api/printers", {
            "name": "Impressora Troca", "ip": "troca-" + uuid.uuid4().hex[:10] + ".invalid",
            "serial": serial, "model": "Modelo Troca", "location": "Lab",
        })
        self.assertEqual(201, status)
        consumable_path = self.root / "data" / "history" / "printers" / serial / "readings" / "toner_black.json"
        consumable_path.parent.mkdir(parents=True, exist_ok=True)
        consumable_path.write_text(json.dumps({"consumable": {"key": "toner_black", "name": "Toner preto"}}), encoding="utf-8")

        status, result = self.request_json("/api/replacements/manual", {
            "serial": serial, "consumableKey": "toner_black", "replacementDate": "",
        })
        self.assertEqual(201, status)
        event = result["event"]
        self.assertEqual("replacement_registered", event["type"])
        self.assertEqual("unknown", event["dateStatus"])
        self.assertEqual("", event["detectedAt"])
        self.assertIsNone(event["pageCounter"])
        self.assertEqual("unknown", event["pagesCycleStatus"])
        self.assertEqual(0, result["stockUnitsConsumed"])
        _, history = self.request_json("/api/replacements")
        self.assertTrue(any(item["eventId"] == event["eventId"] for item in history["events"]))

        status, dated = self.request_json("/api/replacements/manual", {
            "serial": serial, "consumableKey": "toner_black", "replacementDate": "2025-06-01",
        })
        self.assertEqual(201, status)
        self.assertEqual("known", dated["event"]["dateStatus"])
        self.assertTrue(dated["event"]["detectedAt"].startswith("2025-06-01"))

        status, purchase = self.request_json("/api/consumables", {
            "printerSerial": serial, "consumableKey": "toner_black",
            "stockScope": "printer:" + serial,
            "brand": "Marca Teste", "model": "SKU Teste", "amountPaid": "100", "quantity": 1,
        })
        self.assertEqual(201, status)
        self.assertEqual(1, purchase["added"])
        today = datetime.now().astimezone().date().isoformat()
        status, current = self.request_json("/api/replacements/manual", {
            "serial": serial, "consumableKey": "toner_black", "replacementDate": today,
        })
        self.assertEqual(201, status)
        self.assertEqual(1, current["stockUnitsConsumed"])
        self.assertEqual([], self.request_json("/api/stock")[1]["stock"])

    def test_manual_replacement_can_be_updated_and_deleted(self):
        serial = "SERIAL-EDICAO-" + uuid.uuid4().hex[:8].upper()
        status, _ = self.request_json("/api/printers", {
            "name": "Impressora Edição", "ip": "edicao-" + uuid.uuid4().hex[:10] + ".invalid",
            "serial": serial, "model": "Modelo Edição", "location": "Lab",
        })
        self.assertEqual(201, status)
        readings = self.root / "data" / "history" / "printers" / serial / "readings"
        readings.mkdir(parents=True, exist_ok=True)
        (readings / "toner_black.json").write_text(json.dumps({"consumable": {"key": "toner_black", "name": "Toner preto"}}), encoding="utf-8")
        today = datetime.now().astimezone().date().isoformat()
        status, purchase = self.request_json("/api/consumables", {
            "printerSerial": serial, "consumableKey": "toner_black", "stockScope": "printer:" + serial,
            "brand": "Marca Teste", "model": "SKU Teste", "amountPaid": "100", "quantity": 1,
            "purchaseDate": today,
        })
        self.assertEqual(201, status)
        status, created = self.request_json("/api/replacements/manual", {
            "serial": serial, "consumableKey": "toner_black", "replacementDate": "",
        })
        self.assertEqual(201, status)
        event_id = created["event"]["eventId"]

        status, updated = self.request_json("/api/replacements/manual/update", {
            "eventId": event_id, "serial": serial, "consumableKey": "toner_black",
            "replacementDate": today,
        })
        self.assertEqual(200, status)
        self.assertEqual("known", updated["event"]["dateStatus"])
        self.assertEqual(event_id, updated["event"]["eventId"])
        pool_file = next((self.root / "data" / "inventory" / "consumables").rglob("*.json"))
        unit = json.loads(pool_file.read_text(encoding="utf-8"))["purchases"][0]
        self.assertEqual("used", unit["stockStatus"])
        self.assertEqual(event_id, unit["replacementEventId"])

        status, deleted = self.request_json("/api/replacements/manual/delete", {"eventId": event_id})
        self.assertEqual(200, status)
        self.assertEqual(event_id, deleted["deletedEventId"])
        unit = json.loads(pool_file.read_text(encoding="utf-8"))["purchases"][0]
        self.assertEqual("available", unit["stockStatus"])
        self.assertNotIn("replacementEventId", unit)
        _, history = self.request_json("/api/replacements")
        self.assertFalse(any(item.get("eventId") == event_id for item in history["events"]))

    def test_named_printer_pool_registration_edit_and_consumable_purchase(self):
        serial = "SERIAL-GRUPO-" + uuid.uuid4().hex[:8].upper()
        host = "pool-printer-" + uuid.uuid4().hex[:10] + ".invalid"
        status, created = self.request_json("/api/printers", {
            "name": "Grupo Teste", "ip": host, "serial": serial,
            "model": "Modelo Teste", "location": "Lab",
            "newPrinterPoolName": "Pequeno porte",
        })
        self.assertEqual(201, status)
        printer = created["printer"]
        self.assertEqual("Pequeno porte", printer["printerPoolName"])
        self.assertTrue(printer["printerPoolId"])
        catalog = self.request_json("/api/catalog")[1]
        self.assertEqual([serial], catalog["printerPools"][0]["printerSerials"])

        status, updated = self.request_json("/api/printers/update", {
            "serial": serial, "name": "Grupo Teste", "ip": host,
            "model": "Modelo Teste", "location": "Lab",
            "printerPoolId": "", "newPrinterPoolName": "",
        })
        self.assertEqual(200, status)
        self.assertEqual("", updated["printer"].get("printerPoolId"))
        catalog = self.request_json("/api/catalog")[1]
        self.assertEqual([], catalog["printerPools"][0]["printerSerials"])

        status, assigned = self.request_json("/api/printers/update", {
            "serial": serial, "name": "Grupo Teste", "ip": host,
            "model": "Modelo Teste", "location": "Lab",
            "newPrinterPoolName": "Pequeno porte",
        })
        self.assertEqual(200, status)
        printer = assigned["printer"]
        reading = self.root / "data" / "history" / "printers" / serial / "readings" / "toner_black.json"
        reading.parent.mkdir(parents=True, exist_ok=True)
        reading.write_text(json.dumps({"consumable": {"key": "toner_black", "name": "Toner Black"}}), encoding="utf-8")
        status, purchase = self.request_json("/api/consumables", {
            "printerSerial": serial, "consumableKey": "toner_black",
            "stockScope": "pool:" + printer["printerPoolId"],
            "brand": "Marca", "model": "SKU-POOL", "amountPaid": "100", "quantity": 1,
        })
        self.assertEqual(201, status)
        self.assertEqual("printer_pool", purchase["stockScopeType"])
        self.assertEqual("Pequeno porte", purchase["targetPrinterPoolName"])
        self.assertEqual(1, len(self.request_json("/api/catalog")[1]["stock"]))

    def test_remove_orphaned_history_entry_without_deleting_history_files(self):
        config = self.root / "config"
        history = self.root / "data" / "history"
        config.mkdir(parents=True, exist_ok=True)
        history.mkdir(parents=True, exist_ok=True)
        (config / "printer_data.json").write_text("[]", encoding="utf-8")
        index = {"schemaVersion": 2, "printers": [{
            "id": 99, "serial": "SERIAL-ORFAO", "name": "Teste órfã",
            "snapshotFile": "printers/SERIAL-ORFAO/latest.json",
            "consumables": [],
        }]}
        (history / "index.json").write_text(json.dumps(index), encoding="utf-8")
        history_file = history / "printers" / "SERIAL-ORFAO" / "latest.json"
        history_file.parent.mkdir(parents=True)
        history_file.write_text(json.dumps({"serial": "SERIAL-ORFAO", "history": "preservar"}), encoding="utf-8")

        status, removed = self.request_json("/api/printers/remove", {"serial": "SERIAL-ORFAO"})

        self.assertEqual(200, status)
        self.assertTrue(removed["removed"])
        self.assertEqual("Teste órfã", removed["name"])
        self.assertTrue(removed["historyPreserved"])
        self.assertFalse(removed["wasInActiveInventory"])
        self.assertEqual([], json.loads((history / "index.json").read_text(encoding="utf-8"))["printers"])
        self.assertEqual("preservar", json.loads(history_file.read_text(encoding="utf-8"))["history"])

    def test_removed_printer_stays_out_of_active_index_after_replacement_and_edit(self):
        active_serial = "SERIAL-ATIVO-" + uuid.uuid4().hex[:8].upper()
        removed_serial = "SERIAL-REMOVIDO-" + uuid.uuid4().hex[:8].upper()
        for name, serial, host in (
            ("Ativa", active_serial, "ativa-" + uuid.uuid4().hex[:10] + ".invalid"),
            ("Teste removido", removed_serial, "removida-" + uuid.uuid4().hex[:10] + ".invalid"),
        ):
            status, _ = self.request_json("/api/printers", {
                "name": name, "ip": host, "serial": serial,
                "model": "Brother Teste", "location": "Lab",
            })
            self.assertEqual(201, status)

        status, catalog = self.request_json("/api/catalog")
        self.assertEqual(200, status)
        active = next(item for item in catalog["printers"] if item["serial"] == active_serial)
        consumable_key = active["consumables"][0]["key"]

        status, removed = self.request_json("/api/printers/remove", {"serial": removed_serial})
        self.assertEqual(200, status)
        self.assertTrue(removed["historyPreserved"])

        status, _ = self.request_json("/api/replacements/manual", {
            "serial": active_serial, "consumableKey": consumable_key, "replacementDate": "",
        })
        self.assertEqual(201, status)
        index_path = self.root / "data" / "history" / "index.json"
        index = json.loads(index_path.read_text(encoding="utf-8"))
        self.assertNotIn(removed_serial, {item["serial"] for item in index["printers"]})

        status, updated = self.request_json("/api/printers/update", {
            **active, "ip": "nova-" + uuid.uuid4().hex[:10] + ".invalid",
        })
        self.assertEqual(200, status)
        index = json.loads(index_path.read_text(encoding="utf-8"))
        self.assertNotIn(removed_serial, {item["serial"] for item in index["printers"]})
        self.assertTrue((self.root / "data" / "history" / "printers" / removed_serial / "printer.json").exists())

    def test_printer_and_purchase_forms_persist_to_temp_root(self):
        serial = "SERIAL-TESTE-" + uuid.uuid4().hex[:8].upper()
        host = "printer-" + uuid.uuid4().hex[:12] + ".invalid"
        status, created = self.request_json("/api/printers", {
            "name": "Teste", "ip": host, "serial": serial,
            "model": "Modelo Teste", "location": "Lab",
            "baseUrl": "https://" + host, "maintenanceAuthRequired": True,
            "newPrinterPoolName": "Pool Teste",
        })
        self.assertEqual(201, status)
        # Fase 4: https preservado, sem rebaixamento silencioso.
        self.assertEqual("https://" + host, created["printer"]["baseUrl"])
        self.assertTrue(created["printer"]["maintenanceAuthRequired"])

        second_serial = "SERIAL-TESTE-POOL-" + uuid.uuid4().hex[:8].upper()
        second_host = "printer-pool-" + uuid.uuid4().hex[:12] + ".invalid"
        status, second_created = self.request_json("/api/printers", {
            "name": "Teste Pool", "ip": second_host, "serial": second_serial,
            "model": "Modelo Teste", "location": "Lab",
            "newPrinterPoolName": "Pool Teste",
        })
        self.assertEqual(201, status)

        reading = self.root / "data" / "history" / "printers" / serial / "readings" / "toner_black.json"
        reading.parent.mkdir(parents=True, exist_ok=True)
        reading.write_text(json.dumps({"consumable": {"key": "toner_black", "name": "Toner Black"}}), encoding="utf-8")
        second_reading = self.root / "data" / "history" / "printers" / second_serial / "readings" / "toner_black.json"
        second_reading.parent.mkdir(parents=True, exist_ok=True)
        second_reading.write_text(json.dumps({"consumable": {"key": "toner_black", "name": "Toner Black"}}), encoding="utf-8")

        status, catalog = self.request_json("/api/catalog")
        self.assertEqual(200, status)
        consumable_key = next((item["key"] for item in catalog["printers"][0]["consumables"] if item["key"] == "toner_black"), None)
        self.assertEqual("toner_black", consumable_key)

        status, purchase = self.request_json("/api/consumables", {
            "printerSerial": serial, "consumableKey": "toner_black",
            "allocationType": "shared", "compatiblePrinterModels": ["Modelo Teste"],
            "brand": "Marca", "model": "SKU-1", "amountPaid": "249,90", "quantity": 2,
        })
        self.assertEqual(201, status)
        self.assertEqual(2, purchase["added"])
        pools = list((self.root / "data" / "inventory" / "consumables").rglob("*.json"))
        self.assertTrue(pools)
        analysis = self.root / "data" / "history" / "printers" / serial / "consumables_analysis.json"
        analyzed = json.loads(analysis.read_text(encoding="utf-8"))
        self.assertEqual(2, analyzed["consumables"][0]["stockAvailable"])
        stock = self.request_json("/api/catalog")[1]["stock"]
        self.assertEqual(2, len(stock))
        original_unit = stock[0]
        status, invalid_scope = self.request_json("/api/stock/update", {
            "unitId": original_unit["id"], "path": original_unit["path"],
            "brand": original_unit["brand"], "model": original_unit["model"],
            "amountPaid": original_unit["amountPaid"], "purchaseDate": original_unit["purchaseDate"],
            "stockScope": "pool:inexistente",
        })
        self.assertEqual(400, status)
        self.assertIn("pool", invalid_scope["error"].lower())
        status, updated = self.request_json("/api/stock/update", {
            "unitId": original_unit["id"], "path": original_unit["path"],
            "brand": "Marca Atualizada", "model": "SKU-2",
            "amountPaid": "300.00", "purchaseDate": "2026-01-15",
            "stockScope": "pool:" + created["printer"]["printerPoolId"],
        })
        self.assertEqual(200, status)
        self.assertTrue(updated["updated"])
        stock_after_edit = self.request_json("/api/catalog")[1]["stock"]
        edited_unit = next(item for item in stock_after_edit if item["id"] == original_unit["id"])
        self.assertEqual("Marca Atualizada", edited_unit["brand"])
        self.assertEqual("SKU-2", edited_unit["model"])
        self.assertEqual(300.0, edited_unit["amountPaid"])
        self.assertEqual("2026-01-15", edited_unit["purchaseDate"])
        self.assertEqual("printer_pool", edited_unit["stockScopeType"])
        self.assertEqual(created["printer"]["printerPoolId"], edited_unit["targetPrinterPoolId"])
        self.assertEqual("Pool Teste", edited_unit["targetPrinterPoolName"])
        self.assertEqual(2, len(stock_after_edit), "A edição deve manter a unidade no estoque e sua identidade.")
        stock = stock_after_edit
        status, moved = self.request_json("/api/stock/movement", {
            "unitId": next(item["id"] for item in stock if item["id"] != original_unit["id"]),
            "path": next(item["path"] for item in stock if item["id"] != original_unit["id"]),
            "action": "consume", "printerSerial": serial,
        })
        self.assertEqual(200, status)
        self.assertEqual(1, moved["changed"])
        analyzed = json.loads(analysis.read_text(encoding="utf-8"))
        self.assertEqual(1, analyzed["consumables"][0]["stockAvailable"], "A baixa manual deve regenerar a análise do estoque.")
        self.assertEqual(1, len(self.request_json("/api/catalog")[1]["stock"]))
        status, discarded = self.request_json("/api/stock/movement", {
            "unitId": original_unit["id"], "path": edited_unit["path"], "action": "discard",
        })
        self.assertEqual(200, status)
        self.assertEqual(1, discarded["changed"])
        self.assertEqual([], self.request_json("/api/catalog")[1]["stock"])
        analyzed = json.loads(analysis.read_text(encoding="utf-8"))
        self.assertEqual(0, analyzed["consumables"][0]["stockAvailable"])
        status, removed = self.request_json("/api/printers/remove", {"serial": serial})
        self.assertEqual(200, status)
        self.assertTrue(removed["historyPreserved"])
        self.assertEqual(200, self.request_json("/api/printers/remove", {"serial": second_serial})[0])
        inventory = json.loads((self.root / "config" / "printer_data.json").read_text(encoding="utf-8"))
        self.assertEqual([], inventory)
        self.assertTrue((self.root / "data" / "history" / "printers" / serial).exists())
    def test_manufacturer_profiles_control_printer_catalog_and_are_protected_when_in_use(self):
        status, data = self.request_json("/api/printer-profiles")
        self.assertEqual(200, status)
        self.assertEqual(["brother"], [profile["id"] for profile in data["manufacturers"]])
        self.assertTrue(any(item[0] == "home.tonerItems" for item in data["selectorFields"]))

        status, invalid = self.request_json("/api/printers", {
            "name": "Fabricante inválido", "ip": "fabricante-invalido.invalid", "serial": "SERIAL-FAB-INV",
            "manufacturer": "epson",
        })
        self.assertEqual(400, status)
        self.assertIn("perfil de seletores", invalid["error"])

        status, created = self.request_json("/api/printers", {
            "name": "Impressora Brother", "ip": "perfil-brother.invalid", "serial": "SERIAL-PERFIL-BROTHER",
            "manufacturer": "brother",
        })
        self.assertEqual(201, status)
        self.assertEqual("brother", created["printer"]["manufacturer"])

        status, refused = self.request_json("/api/settings/printer-profiles", {"schemaVersion": 1, "manufacturers": []})
        self.assertEqual(400, status)
        self.assertIn("associado", refused["error"])

    def test_saved_manufacturer_profile_becomes_a_valid_printer_option(self):
        status, catalog = self.request_json("/api/printer-profiles")
        self.assertEqual(200, status)
        profile = json.loads(json.dumps(catalog["manufacturers"][0]))
        profile["id"] = "epson"
        profile["name"] = "Epson"
        status, saved = self.request_json("/api/settings/printer-profiles", {
            "schemaVersion": 1, "manufacturers": [*catalog["manufacturers"], profile],
        })
        self.assertEqual(200, status)
        self.assertTrue(any(item["id"] == "epson" for item in saved["manufacturers"]))
        status, created = self.request_json("/api/printers", {
            "name": "Impressora Epson", "ip": "perfil-epson.invalid", "serial": "SERIAL-PERFIL-EPSON",
            "manufacturer": "epson",
        })
        self.assertEqual(201, status)
        self.assertEqual("epson", created["printer"]["manufacturer"])


if __name__ == "__main__":
    unittest.main()
