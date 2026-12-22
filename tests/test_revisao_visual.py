"""Regressões da revisão visual completa (2026-12-21).

Cores/paletas: status imutável também no escuro, presets com contraste
mínimo nos dois modos, badge sólido legível. Posições: altura mínima de
botões/campos e reserva de espaço das tabelas. Estados extremos:
instalação vazia sem 500/404 em derivado ausente.
"""

import json
import tempfile
import unittest
from pathlib import Path

from printers44.app_config import (
    THEME_CONTRAST_PAIRS, THEME_DARK_TOKENS, THEME_FIXED_STATUS_COLORS,
    THEME_PRESETS, contrast_ratio, dark_palette, theme_stylesheet,
)
from printers44.app_routes import _empty_derived_payload
from printers44.app_services import get_catalog

ROOT = Path(__file__).resolve().parent.parent


class CoresImutaveisTests(unittest.TestCase):
    def test_status_nao_muda_no_escuro(self):
        self.assertEqual(THEME_FIXED_STATUS_COLORS, {
            "success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"})
        for key in ("success", "warning", "danger"):
            self.assertNotIn(key, THEME_DARK_TOKENS)
        for colors in THEME_PRESETS.values():
            palette = dark_palette(colors)
            for key, value in THEME_FIXED_STATUS_COLORS.items():
                self.assertEqual(palette[key], value)
        css = theme_stylesheet({"preset": "printers", "mode": "dark"})
        for variant in ("#4ade80", "#fbbf24", "#f87171"):
            self.assertNotIn(variant, css)

    def test_badge_solido_legivel_nos_dois_modos(self):
        # Texto sobre o fundo sólido do status, igual no claro e no escuro.
        self.assertGreaterEqual(contrast_ratio("#ffffff", "#16845b"), 4.5)
        self.assertGreaterEqual(contrast_ratio("#111111", "#f39c12"), 4.5)
        self.assertGreaterEqual(contrast_ratio("#ffffff", "#c43d3d"), 4.5)
        theme_css = (ROOT / "web/app_theme.css").read_text("utf-8")
        self.assertIn(".status-badge.status-alerta{background:var(--theme-warning,#f39c12)!important;color:#111!important}", theme_css)
        self.assertIn(".notice{color:var(--theme-text,#24364b)!important", theme_css)

    def test_presets_contraste_minimo_claro_e_escuro(self):
        for name, colors in THEME_PRESETS.items():
            for mode, palette in (("claro", colors), ("escuro", dark_palette(colors))):
                for fg_key, bg_key, label in THEME_CONTRAST_PAIRS:
                    fg = fg_key if fg_key.startswith("#") else palette[fg_key]
                    bg = bg_key if bg_key.startswith("#") else palette[bg_key]
                    if mode == "escuro" and fg_key == "#ffffff" and bg_key == "accent":
                        fg = THEME_DARK_TOKENS["background"]
                    self.assertGreaterEqual(
                        contrast_ratio(fg, bg), 4.5,
                        f"{name}/{mode}: {label}")

    def test_contraste_baixo_avisa_mas_nao_bloqueia(self):
        from printers44.app_config import validate_theme
        colors = {"brand": "#ffffff", "sidebar": "#ffffff", "accent": "#fefefe",
                  "background": "#ffffff", "surface": "#ffffff", "text": "#ffffff",
                  "muted": "#fefefe", "border": "#ffffff"}
        for mode in ("light", "dark", "system"):
            theme = validate_theme({"preset": "custom", "mode": mode, "colors": colors})
            self.assertEqual(mode, theme["mode"])
        script = (ROOT / "web/settings_theme.js").read_text("utf-8")
        self.assertIn("Você pode salvar assim mesmo, se quiser.", script)
        self.assertNotIn("Não dá para salvar assim", script)
        self.assertIn("$('saveTheme').disabled = false;", script)

    def test_identidade_visual_aplica_paleta_efetiva(self):
        script = (ROOT / "web/settings_theme.js").read_text("utf-8")
        self.assertIn("darkPalette(colors)", script)
        self.assertIn("applyThemeColors(personalTheme || globalTheme)", script)
        self.assertNotIn("applyThemeColors(data.colors)", script)


class PosicoesEConsistenciaTests(unittest.TestCase):
    def test_altura_minima_e_reserva_de_espaco(self):
        theme_css = (ROOT / "web/app_theme.css").read_text("utf-8")
        self.assertIn("min-height:38px", theme_css)
        self.assertIn(".table-container,.table-section{min-height:300px}", theme_css)
        self.assertIn('h1[tabindex="-1"]:focus{outline:none!important}', theme_css)

    def test_svg_da_home_usa_namespace_constante(self):
        html = (ROOT / "web/home.html").read_text("utf-8")
        self.assertIn("const svgNamespace='http:'+'//www.w3.org/2000/svg'", html)
        self.assertNotIn("DOMParser().parseFromString('<svg>", html)

    def test_footer_sem_estilo_inline_divergente(self):
        for page in ("toner_dashboard.html", "trocas_dashboard.html"):
            html = (ROOT / "web" / page).read_text("utf-8")
            self.assertNotIn("color: grey", html)
            self.assertIn('<div class="made-by">', html)


class EstadosExtremosTests(unittest.TestCase):
    def test_derivado_ausente_vira_vazio_conhecido(self):
        self.assertEqual(_empty_derived_payload("inventory/index.json"),
                         {"schemaVersion": 1, "pools": []})
        self.assertEqual(_empty_derived_payload("history/index.json"),
                         {"schemaVersion": 2, "printers": []})
        self.assertEqual(
            _empty_derived_payload("history/printers/SYN-1/replacements.json"),
            {"schemaVersion": 1, "events": []})
        self.assertIsNone(
            _empty_derived_payload("history/printers/SYN-1/latest.json"))

    def test_catalogo_vazio_sem_impressora(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            (root / "config/printer_data.json").write_text("[]", "utf-8")
            catalog = get_catalog(str(root))
            self.assertEqual(catalog["printers"], [])


if __name__ == "__main__":
    unittest.main()
