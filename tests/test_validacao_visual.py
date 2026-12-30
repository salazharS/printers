"""Regressões da validação visual (2026-12-21).

Snapshot legado sem operationalState de impressora de perfil não-Brother:
home, catálogo e status precisam usar o padrão de estados normais do
perfil dela — "Ready" não pode ser alerta numa tela e normal em outra.
Nome curto/fabricante vêm do cadastro, mesmo com índice antigo sem eles.
"""

import json
import tempfile
from datetime import datetime, timedelta, timezone
import unittest
from pathlib import Path

from printers44.app_services import get_catalog, get_printer_status
from printers44.home_summary import build_summary

FIXTURES = Path(__file__).resolve().parent / "fixtures"
ROOT = Path(__file__).resolve().parent.parent


def _write(root, relative, payload):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), "utf-8")


class EstadoConsistenteEntreTelasTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        brother = json.loads((FIXTURES / "printer_selectors.json").read_text("utf-8"))
        sintetico = json.loads((FIXTURES / "perfil_sintetico.json").read_text("utf-8"))
        _write(self.root, "config/printer_selectors.json", {
            "schemaVersion": 1,
            "manufacturers": brother["manufacturers"] + sintetico["manufacturers"]})
        _write(self.root, "config/printer_data.json", [{
            "id": 1, "name": "Sintética Dois", "shortName": "Dois",
            "serial": "SYN-102", "model": "Modelo S1",
            "manufacturer": "sintetico", "location": "Sala 2",
            "ip": "192.0.2.102", "baseUrl": "http://192.0.2.102",
            "maintenanceAuthRequired": False}])
        # Índice antigo: sem shortName/manufacturer/consumables.
        _write(self.root, "data/history/index.json", {
            "schemaVersion": 2, "printers": [{
                "serial": "SYN-102", "name": "Sintética Dois",
                "model": "Modelo S1",
                "snapshotFile": "printers/SYN-102/latest.json",
                "replacementsFile": "printers/SYN-102/replacements.json",
                "consumables": []}]})
        _write(self.root, "data/history/printers/SYN-102/latest.json", {
            "serial": "SYN-102", "name": "Sintética Dois", "model": "Modelo S1",
            "status": "online", "monitorStatus": "Ready",
            "monitorAlert": False, "errorMessage": None, "errorKind": None,
            "pageCounter": 21000,
            "toners": [{"name": "Toner Preto", "level": 80}],
            # Recente de propósito: snapshot velho vira alerta por idade,
            # e este teste é sobre "Ready" não ser alerta.
            "lastUpdate": (datetime.now(timezone.utc)
                           - timedelta(hours=1)).isoformat()})

    def tearDown(self):
        self.tmp.cleanup()

    def test_ready_nao_e_alerta_em_nenhuma_tela(self):
        status = get_printer_status(self.root)
        self.assertEqual(status["printers"][0]["displayStatus"], "online")
        self.assertEqual(status["counts"]["alerta"], 0)

        catalog = get_catalog(self.root)
        self.assertEqual(catalog["printers"][0]["displayStatus"], "online")

        summary = build_summary(self.root)
        self.assertEqual(summary["alertPrinters"], [])
        self.assertEqual(summary["productionByPrinter"][0]["shortName"], "Dois")


if __name__ == "__main__":
    unittest.main()


class ContratosVisuaisTests(unittest.TestCase):
    WEB = Path(__file__).resolve().parent.parent / "web"

    def _text(self, name):
        return (self.WEB / name).read_text("utf-8", errors="ignore")

    def test_titulos_sem_versao_antiga(self):
        for page in self.WEB.glob("*.html"):
            self.assertNotIn("Printers 4.4</title>", page.read_text("utf-8", errors="ignore"), page.name)

    def test_texto_cores_tema_bate_com_codigo(self):
        from printers44.app_config import THEME_FIXED_STATUS_COLORS
        tema = self._text("settings_tema.html")
        for color in set(THEME_FIXED_STATUS_COLORS.values()):
            self.assertIn(color, tema)

    def test_paginas_autenticadas_usam_fetch_do_shell(self):
        # 401 (sessão expirada) precisa voltar ao login em toda página.
        for name in ("toner_dashboard.html", "consumables_dashboard.html",
                     "eco_dashboard.html", "settings_page.js",
                     "settings_selectors.js", "settings_theme.js",
                     "exchanges_dashboard.js", "printer_add.js",
                     "consumable_add.js", "exchange_add.js",
                     "consumables_report.js"):
            text = self._text(name)
            self.assertNotRegex(text, r"(?<![\w.])fetch\(", name)
            self.assertIn("PrintersShell?.fetch", text, name)

    def test_arquivo_derivado_ausente_nao_derruba_painel(self):
        self.assertIn("/api/stock?include=purchases,analysis",
                      self._text("toner_dashboard.html"))
        relatorios = self._text("consumables_dashboard.html")
        self.assertIn("api/consumables-report", relatorios)
        self.assertIn("api/consumables-observations", relatorios)
        self.assertNotIn("data/history", relatorios)
        self.assertNotIn("initialize_history.py", relatorios)
        self.assertNotIn("consumables_collector.py", relatorios)

    def test_eco_sem_policy_nao_mostra_zero(self):
        eco = self._text("eco_dashboard.html")
        self.assertIn("factors=null", eco)
        self.assertIn("has=known.length>0&&!!factors", eco)
        self.assertIn("renderForest(has?total*factors.trees:0,has)", eco)
        # Banner fixo sem fatores: paginas do total geral, estimados
        # do balao como '—' (grandHas exige fatores), nunca zero.
        self.assertIn("const grandHas=latestCounters.size>0&&!!factors", eco)
        self.assertIn("value:grandHas?", eco)


class AjustesVisuaisTests(unittest.TestCase):
    """Ajustes pedidos após a validação visual (2026-12-21)."""

    def web(self, name):
        return (ROOT / "web" / name).read_text(encoding="utf-8", errors="ignore")

    def test_alerta_ambar_erro_vermelho(self):
        from printers44.app_config import THEME_FIXED_STATUS_COLORS
        self.assertEqual("#16845b", THEME_FIXED_STATUS_COLORS["success"])
        self.assertEqual("#f39c12", THEME_FIXED_STATUS_COLORS["warning"])
        self.assertEqual("#c43d3d", THEME_FIXED_STATUS_COLORS["danger"])
        self.assertNotEqual(THEME_FIXED_STATUS_COLORS["warning"],
                            THEME_FIXED_STATUS_COLORS["danger"])

    def test_contraste_padrao_acima_de_45(self):
        def ratio(a, b="#ffffff"):
            def lum(h):
                h = h.lstrip("#")
                vals = [int(h[i:i+2], 16) / 255 for i in (0, 2, 4)]
                vals = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in vals]
                return 0.2126 * vals[0] + 0.7152 * vals[1] + 0.0722 * vals[2]
            x, y = lum(a), lum(b)
            return (max(x, y) + 0.05) / (min(x, y) + 0.05)
        for color in ("#1767a8", "#5b6b7c"):  # status é imutável (#16845b/#f39c12/#c43d3d), fora do mínimo
            self.assertGreaterEqual(ratio(color), 4.5, color)

    def test_dark_mode_e_configuracoes_cor_de_texto(self):
        from printers44.app_config import theme_stylesheet, THEME_DEFAULT
        css = theme_stylesheet(THEME_DEFAULT)
        self.assertIn("prefers-color-scheme: dark", css)
        self.assertIn(".settings-category strong{color:var(--theme-text)!important}", css)
        self.assertIn(":is(.settings-category-icon,.settings-card-icon){background:color-mix(in srgb,var(--theme-text) 8%,var(--theme-surface))!important;color:var(--theme-text)!important}", css)
        self.assertNotIn(".settings-category strong{color:#1767a8!important}", css)
        self.assertNotIn(".settings-category strong{color:#8fc3e8!important}", css)
        custom = theme_stylesheet({"preset": "custom", "mode": "dark", "colors": {
            "brand": "#111111", "sidebar": "#222222", "accent": "#8fc3e8",
            "background": "#0f1720", "surface": "#16222e", "text": "#e6eef6",
            "muted": "#a8bdd1", "border": "#2b3d4f"}})
        self.assertNotIn("prefers-color-scheme", custom)

    def test_voltar_padronizado_e_favicon(self):
        for name in ("printer_add.html", "consumable_add.html", "exchange_add.html",
                     "consumables_report.html", "settings_tema.html"):
            self.assertIn('class="btn btn-back"', self.web(name), name)
        for page in (ROOT / "web").glob("*.html"):
            if page.name == "sidebar.html":
                continue  # fragmento, não é página
            self.assertIn('rel="icon"', page.read_text(encoding="utf-8", errors="ignore"), page.name)
        self.assertTrue((ROOT / "web" / "favicon.svg").exists())
        # Logo do Felipe: SVG inline (mesmo path de web/logo.svg) no
        # cabeçalho de todas as páginas E no shell servido
        # (auth_ui.js reconstrói o cabeçalho; sem inline lá, o logo
        # sumia no PC dele), fill currentColor, sem depender de
        # asset externo/cache; favicon com o mesmo desenho.
        import re
        logo_svg = (ROOT / "web" / "logo.svg").read_text(encoding="utf-8")
        path_d = re.search(r'\bd="([^"]+)"', logo_svg).group(1)
        self.assertIn('fill="currentColor"', logo_svg)
        css = self.web("app_theme.css")
        self.assertIn(".logo-svg{", css)
        self.assertNotIn("mask:url(logo.svg)", css)
        for page in (ROOT / "web").glob("*.html"):
            text = page.read_text(encoding="utf-8", errors="ignore")
            if 'class="logo"' in text or 'class="auth-logo"' in text:
                self.assertIn('class="logo-svg"', text, page.name)
                self.assertIn(path_d, text, page.name)
                self.assertNotIn('class="logo-mark"', text, page.name)
        auth = self.web("auth_ui.js")
        self.assertIn('class="logo-svg"', auth)
        self.assertIn(path_d, auth)
        self.assertNotIn(
            "brand.innerHTML = '<i class=\"fas fa-print\"", auth)
        favicon = (ROOT / "web" / "favicon.svg").read_text(
            encoding="utf-8")
        self.assertIn('fill="#fff"', favicon)
        self.assertIn(path_d, favicon)

    def test_h1_igual_menu_e_pool_explicado_e_spa_impressoras(self):
        self.assertIn("<h1>Início</h1>", self.web("home.html"))
        self.assertIn("<h1>Consumíveis</h1>", self.web("toner_dashboard.html"))
        self.assertIn("<h1>Relatórios</h1>", self.web("consumables_dashboard.html"))
        self.assertIn("<h1>Impressoras</h1>", self.web("printer_dashboard.html"))
        self.assertIn("estoque compartilhado entre impressoras compatíveis",
                      self.web("consumable_add.html"))
        self.assertNotIn("pageName === 'printer_dashboard.html'", self.web("auth_ui.js"))


class TemaEscopoContrasteTests(unittest.TestCase):
    """Tema pessoal/global, autorização por perfil e anti-invisível."""

    def setUp(self):
        import threading
        from printers44.printers_app import make_http_server
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "config").mkdir(parents=True)
        (self.root / "config" / "access_config.json").write_text(
            json.dumps({"ldapEnabled": True, "defaultRole": "viewer"}), encoding="utf-8")
        self.server = make_http_server(str(self.root), host="127.0.0.1", port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:%s" % self.server.server_address[1]
        manager = self.server.auth_manager
        self.admin = manager.create_session(
            {"username": "admin", "displayName": "Admin", "role": "admin", "provider": "local"})
        self.viewer = manager.create_session(
            {"username": "maria.ldap", "displayName": "Maria", "role": "viewer", "provider": "ldap"})
        self.tech = manager.create_session(
            {"username": "tecnico", "displayName": "Tec", "role": "technician", "provider": "local"})

    def tearDown(self):
        self.server.shutdown(); self.server.server_close(); self.thread.join(timeout=2)
        self.temp.cleanup()

    def call(self, path, session, payload=None):
        from urllib.error import HTTPError
        from urllib.request import Request, urlopen
        data = json.dumps(payload).encode() if payload is not None else None
        request = Request(self.base + path, data=data, headers={
            "Content-Type": "application/json", "Origin": self.base,
            "Cookie": "printers_session=" + session})
        try:
            with urlopen(request, timeout=5) as response:
                body = response.read().decode()
                return response.status, (json.loads(body) if body.startswith("{") else body)
        except HTTPError as response:
            body = response.read().decode()
            try:
                return response.code, json.loads(body)
            except ValueError:
                return response.code, body

    def test_viewer_so_pessoal_admin_global_e_precedencia(self):
        # Viewer (LDAP) acessa identidade, mas não o restante das configurações.
        self.assertEqual(200, self.call("/settings_tema.html", self.viewer)[0])
        self.assertEqual(200, self.call("/settings.html", self.viewer)[0])
        self.assertEqual(403, self.call("/settings_servico.html", self.viewer)[0])
        # Não-admin gravando global = 403; pessoal = ok.
        status, _ = self.call("/api/settings/theme", self.viewer,
                              {"scope": "global", "preset": "roxo"})
        self.assertEqual(403, status)
        status, result = self.call("/api/settings/theme", self.viewer,
                                   {"scope": "personal", "preset": "roxo"})
        self.assertEqual(200, status)
        self.assertEqual("roxo", result["personal"]["preset"])
        # Admin grava global; pessoal da viewer continua precedendo para ela.
        status, _ = self.call("/api/settings/theme", self.admin,
                              {"scope": "global", "preset": "grafite"})
        self.assertEqual(200, status)
        _, mine = self.call("/api/settings/theme", self.viewer)
        self.assertEqual("roxo", mine["preset"])
        self.assertEqual("grafite", mine["global"]["preset"])
        _, css = self.call("/api/theme.css", self.viewer)
        self.assertIn("--theme-brand:#6b21a8", css)
        _, css_admin = self.call("/api/theme.css", self.admin)
        self.assertIn("--theme-brand:#374151", css_admin)
        # Limpar pessoal volta ao global.
        status, _ = self.call("/api/settings/theme", self.viewer,
                              {"scope": "personal", "clear": True})
        self.assertEqual(200, status)
        _, mine = self.call("/api/settings/theme", self.viewer)
        self.assertEqual("grafite", mine["preset"])
        self.assertIsNone(mine["personal"])
        # Técnico também só pessoal.
        self.assertEqual(403, self.call("/api/settings/theme", self.tech,
                                        {"scope": "global", "preset": "roxo"})[0])

    def test_contraste_insuficiente_nao_bloqueia_salvar(self):
        # Decisão do Felipe (2026-12-21): contraste baixo é só aviso na UI;
        # quem decide é o usuário, mesmo que fique ruim.
        from printers44.app_config import THEME_PRESETS
        colors = {k: THEME_PRESETS["printers"][k] for k in
                  ("brand", "sidebar", "accent", "background", "surface", "text", "muted", "border")}
        colors["text"] = colors["background"]  # fonte = fundo: invisível
        status, result = self.call("/api/settings/theme", self.viewer,
                                   {"scope": "personal", "preset": "custom", "colors": colors})
        self.assertEqual(200, status)
        _, mine = self.call("/api/settings/theme", self.viewer)
        self.assertIsNotNone(mine["personal"])
        self.assertEqual(colors["text"], mine["personal"]["colors"]["text"])


class TemaModoTests(unittest.TestCase):
    def test_modo_persistencia_precedencia_e_contraste_dois_modos(self):
        from printers44.app_config import (load_effective_theme, load_theme,
                                           save_user_theme, theme_stylesheet,
                                           validate_theme)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); (root / "config").mkdir()
            (root / "config" / "theme_config.json").write_text(
                json.dumps({"preset": "grafite", "mode": "dark"}), encoding="utf-8")
            self.assertEqual("dark", load_theme(root)["mode"])
            save_user_theme(root, "Maria", {"preset": "roxo", "mode": "light"})
            effective = load_effective_theme(root, "maria")
            self.assertEqual(("roxo", "light"), (effective["preset"], effective["mode"]))
            # Sem pessoal: global; fábrica sem arquivo: sistema.
            self.assertEqual("dark", load_effective_theme(root, "outro")["mode"])
            from printers44.storage import set_document
            set_document(root, "theme", None)
            self.assertEqual("system", load_theme(root)["mode"])
        # Stylesheet: claro sem dark, escuro forçado, sistema via media query.
        base = {"preset": "printers"}
        self.assertNotIn("prefers-color-scheme", theme_stylesheet({**base, "mode": "light"}))
        dark_css = theme_stylesheet({**base, "mode": "dark"})
        self.assertIn("--theme-background:#0f1720", dark_css)
        self.assertNotIn("@media", dark_css)
        self.assertIn("@media (prefers-color-scheme: dark)",
                      theme_stylesheet({**base, "mode": "system"}))
        # Contraste não bloqueia em modo nenhum: paleta só-escura salva
        # também em system (aviso informativo fica na UI).
        colors = {"brand": "#111111", "sidebar": "#222222", "accent": "#8fc3e8",
                  "background": "#0f1720", "surface": "#16222e", "text": "#e6eef6",
                  "muted": "#a8bdd1", "border": "#2b3d4f"}
        self.assertEqual("dark", validate_theme(
            {"preset": "custom", "mode": "dark", "colors": colors})["mode"])
        self.assertEqual("system", validate_theme(
            {"preset": "custom", "mode": "system", "colors": colors})["mode"])
        with self.assertRaises(ValueError):
            validate_theme({"preset": "printers", "mode": "auto"})


class PosImplantacaoTests(unittest.TestCase):
    """Correções pós-implantação (2026-12-21): home, SPA, escuro, status, footer."""

    def test_home_reconstroi_resumo_ausente_ou_corrompido(self):
        from printers44.app_services import get_home_payload
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir(); (root / "data").mkdir()
            (root / "config" / "printer_data.json").write_text("[]", encoding="utf-8")
            payload = get_home_payload(str(root))
            self.assertIsNotNone(payload["summary"])
            self.assertEqual(0, payload["summary"]["printerCount"])
            (root / "data" / "home_summary.json").write_text("{quebrado", encoding="utf-8")
            payload = get_home_payload(str(root))
            self.assertIsNotNone(payload["summary"])

    def test_status_imutavel_e_footer_discreto(self):
        from printers44.app_config import THEME_FIXED_STATUS_COLORS, theme_stylesheet, THEME_DEFAULT
        self.assertEqual({"success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"},
                         THEME_FIXED_STATUS_COLORS)
        css = theme_stylesheet(THEME_DEFAULT)
        self.assertIn(".made-by", css)
        self.assertIn("color-mix(in srgb,var(--theme-text) 16%", css)
        self.assertIn(".table-container", css)
        self.assertIn(".toast", css)
        tema = (ROOT / "web" / "settings_tema.html").read_text(encoding="utf-8", errors="ignore")
        self.assertNotIn("As cores de status são fixas", tema)

    def test_paginas_iniciam_fora_do_domcontentloaded(self):
        # Na navegação SPA o script roda com o documento já carregado:
        # depender só de DOMContentLoaded deixa a página sem conteúdo.
        for page in (ROOT / "web").glob("*.html"):
            text = page.read_text(encoding="utf-8", errors="ignore")
            if "DOMContentLoaded" in text:
                self.assertIn("readyState", text, page.name)
