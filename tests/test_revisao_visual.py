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

    def test_badge_pares_originais_no_claro_solido_no_escuro(self):
        # Correção 2026-12-22: o claro usa os pares EXATOS do original
        # coletados do print/baseline, sem tint derivado nem bloqueio por
        # contraste; o escuro mantém o sólido imutável.
        self.assertGreaterEqual(contrast_ratio("#ffffff", "#16845b"), 4.5)
        self.assertGreaterEqual(contrast_ratio("#111111", "#f39c12"), 4.5)
        self.assertGreaterEqual(contrast_ratio("#ffffff", "#c43d3d"), 4.5)
        exact = (":root{--status-success-bg:#d5f4e6;"
                 "--status-success-fg:#27ae60;"
                 "--status-warning-bg:#fff3cd;"
                 "--status-warning-fg:#f39c12;"
                 "--status-danger-bg:#f8d7da;"
                 "--status-danger-fg:#e74c3c;"
                 "--status-offline-bg:#e2e8f0;--status-offline-fg:#475569;"
                 "--stale-meter:#94a3b8;"
                 "--kpi-blue-bg:#d8edfa;--kpi-blue-fg:#1688c5;"
                 "--kpi-purple-bg:#eee4f8;--kpi-purple-fg:#8055b8}")
        theme_css = (ROOT / "web/app_theme.css").read_text("utf-8")
        self.assertIn("--status-success-bg:#d5f4e6;", theme_css)
        self.assertIn("--status-success-fg:#27ae60;", theme_css)
        self.assertIn("--status-warning-bg:#fff3cd;", theme_css)
        self.assertIn("--status-warning-fg:#f39c12;", theme_css)
        self.assertIn("--status-danger-bg:#f8d7da;", theme_css)
        self.assertIn("--status-danger-fg:#e74c3c;", theme_css)
        self.assertIn("--status-offline-bg:#e2e8f0;", theme_css)
        self.assertIn("--status-offline-fg:#475569;", theme_css)
        self.assertNotIn("--status-success-bg:color-mix", theme_css)
        self.assertNotIn("--status-warning-bg:color-mix", theme_css)
        self.assertNotIn("--status-danger-bg:color-mix", theme_css)
        for selector in (
                ".status-badge.status-online",
                ".status-badge.status-alerta",
                ".status-badge.status-error",
                ".stat-icon.online", ".home-stat-icon.green",
                ".report-icon-green", ".stat-icon.alerta",
                ".home-stat-icon.amber", ".report-icon-orange",
                ".stat-icon.error", ".home-stat-icon.red",
                ".report-icon-red", ".toner-row-badge",
                ".exchange-origin", ".home-badge.critical",
                ".home-panel-count.alert", ".home-panel-count.critical",
                ".toast.success .toast-icon",
                ".toast.warning .toast-icon",
                ".toast.error .toast-icon"):
            self.assertIn(selector, theme_css)
        light = theme_stylesheet({"preset": "printers", "mode": "light"})
        self.assertIn(exact, light)
        self.assertNotIn("--status-success-bg:var(--theme-success);", light)
        dark = theme_stylesheet({"preset": "printers", "mode": "dark"})
        self.assertIn("--status-success-bg:var(--theme-success);--status-success-fg:#fff", dark)
        self.assertIn("--status-warning-bg:var(--theme-warning);--status-warning-fg:#111", dark)
        self.assertIn("--status-danger-bg:var(--theme-danger);--status-danger-fg:#fff", dark)

    def test_configuracoes_titulo_e_icone_cor_de_texto(self):
        for mode in ("light", "dark", "system"):
            css = theme_stylesheet({"preset": "printers", "mode": mode})
            self.assertIn(
                ".settings-category strong{color:var(--theme-text)!important}",
                css, mode)
            self.assertIn(
                ":is(.settings-category-icon,.settings-card-icon)"
                "{background:color-mix(in srgb,var(--theme-text) 8%,"
                "var(--theme-surface))!important;"
                "color:var(--theme-text)!important}", css, mode)
            self.assertNotIn(
                ".settings-category strong{color:#1767a8!important}", css, mode)
            self.assertNotIn(
                ".settings-category strong{color:#8fc3e8!important}", css, mode)

    def test_voltar_mesmo_respiro_em_todas_as_paginas(self):
        theme_css = (ROOT / "web/app_theme.css").read_text("utf-8")
        self.assertIn(
            ".settings-detail-toolbar{display:flex;align-items:center;"
            "flex-wrap:wrap;gap:.8rem;margin:0 0 1rem!important}", theme_css)
        for page in ("exchange_add.html", "printer_add.html",
                     "consumable_add.html"):
            html = (ROOT / "web" / page).read_text("utf-8")
            self.assertIn(
                '<div class="settings-detail-toolbar">'
                '<a class="btn btn-back"', html, page)
        # Página da impressora: mesma toolbar/classe (indentada).
        printer = (ROOT / "web" / "printer.html").read_text("utf-8")
        self.assertIn('<div class="settings-detail-toolbar">', printer)
        self.assertIn('<a class="btn btn-back" href="printer_dashboard.html">',
                      printer)
        # Tamanho único do Voltar, igual ao das páginas de formulário
        # (modelo Registrar troca): padding .5rem/1rem compensando a
        # borda, line-height 1.6 depois do font:inherit. O seletor
        # com body vence body.printer-dashboard .btn, então a página
        # da impressora (sem essa classe) não fica maior.
        self.assertIn(
            "body .btn.btn-back{display:inline-flex;align-items:center;"
            "justify-content:center;gap:.45rem;"
            "padding:calc(.5rem - 1px) calc(1rem - 1px);", theme_css)
        self.assertIn("font:inherit;line-height:1.6;font-weight:500;",
                      theme_css)
        self.assertNotIn(".printer-detail .btn-back", theme_css)
        self.assertNotIn(".printer-detail .settings-detail-toolbar .btn",
                         theme_css)

    def test_previa_identidade_visual_segue_modo_efetivo(self):
        script = (ROOT / "web/settings_theme.js").read_text("utf-8")
        self.assertIn("const palette = dark ? darkPalette(colors) : colors;", script)
        self.assertIn("preview.dataset.mode = dark ? 'dark' : 'light';", script)
        # Trocar o modo repinta a prévia sem recarregar.
        mode_handler = script.split("modeInputs.forEach(input => input.addEventListener('change'")[1]
        self.assertIn("paintPreview();", mode_handler.split("});")[0])

    def test_instalador_nao_tranca_git(self):
        script = (ROOT / "tools/install_service.ps1").read_text("utf-8")
        self.assertIn("Join-Path $Root '.git'", script)
        self.assertIn("/inheritance:r", script)
        # icacls exige '*' antes do SID; sem ele, "S-1-5-32-544" vira
        # nome de conta e o mapeamento falha (PC do Felipe, 2026-12-22).
        self.assertIn("/grant:r *S-1-5-32-544:(OI)(CI)F", script)
        self.assertIn("/grant:r *S-1-5-18:(OI)(CI)F", script)
        self.assertIn("/grant:r *$installerSid`:(OI)(CI)M", script)
        self.assertNotIn("/grant:r S-", script)
        self.assertNotIn("/grant:r 'S-", script)
        self.assertNotIn("Administradores`:", script)
        # Set-ProtectedAcl: SID sempre pelo construtor, nunca cast de
        # string (cast pode virar nome de conta e falhar o mapeamento).
        self.assertIn(
            "New-Object Security.Principal.SecurityIdentifier($item[0])",
            script)
        self.assertNotIn(
            "[Security.Principal.SecurityIdentifier]$item[0]", script)

    def test_presets_contraste_minimo_claro_e_escuro(self):
        # Sem clareamento automático (Felipe, 2026-12-22): no escuro o
        # accent vale como escolhido, então pares com accent não têm
        # mínimo garantido; os demais pares continuam >= 4,5:1.
        for name, colors in THEME_PRESETS.items():
            for mode, palette in (("claro", colors), ("escuro", dark_palette(colors))):
                for fg_key, bg_key, label in THEME_CONTRAST_PAIRS:
                    if mode == "escuro" and "accent" in (fg_key, bg_key):
                        continue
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
        self.assertIn("Talvez você não consiga ler os textos dependendo da cor do fundo.", script)
        self.assertNotIn("abaixo do mínimo de 4,5:1", script.split("contrastWarning.textContent")[1].split(";")[0])
        self.assertNotIn("Não dá para salvar assim", script)
        self.assertIn("$('saveTheme').disabled = false;", script)

    def test_identidade_visual_aplica_paleta_efetiva(self):
        script = (ROOT / "web/settings_theme.js").read_text("utf-8")
        self.assertIn("darkPalette(colors)", script)
        self.assertIn("applyThemeColors(personalTheme || globalTheme)", script)
        self.assertNotIn("applyThemeColors(data.colors)", script)


    def test_modo_aparencia_so_quadradinhos_de_icone(self):
        html = (ROOT / "web/settings_tema.html").read_text("utf-8")
        self.assertNotIn("Modo de aparência</h2>", html)
        self.assertNotIn("Sempre claro.", html)
        for icon, label in (("fa-sun", "Claro"), ("fa-moon", "Escuro"),
                            ("fa-desktop", "Sistema")):
            self.assertIn(f'class="fas {icon}"', html)
            self.assertIn(f'title="{label}" aria-label="{label}"', html)
        self.assertEqual(html.count('class="theme-mode-option"'), 3)


    def test_icones_kpi_imutaveis_em_relacao_ao_accent(self):
        css = (ROOT / "web/app_theme.css").read_text("utf-8")
        self.assertIn(".home-stat-icon.blue,.report-icon-blue{"
                      "background:var(--kpi-blue-bg,#d8edfa)!important;"
                      "color:var(--kpi-blue-fg,#1688c5)!important}", css)
        self.assertIn(".report-icon-purple{"
                      "background:var(--kpi-purple-bg,#eee4f8)!important;"
                      "color:var(--kpi-purple-fg,#8055b8)!important}", css)
        from printers44.app_config import theme_stylesheet
        lime = {"preset": "custom", "mode": "light", "colors": {
            "brand": "#0053a5", "sidebar": "#003972", "accent": "#a3e635",
            "background": "#f8f9fa", "surface": "#ffffff", "text": "#24364b",
            "muted": "#5b6b7c", "border": "#dfe7ef", "success": "#16845b",
            "warning": "#f39c12", "danger": "#c43d3d"}}
        for mode in ("light", "dark"):
            sheet = theme_stylesheet({**lime, "mode": mode})
            self.assertIn("--kpi-blue-bg:", sheet)
            self.assertNotIn("--kpi-blue-bg:var(--theme-accent)", sheet)
            self.assertNotIn("--kpi-purple-bg:var(--theme-accent)", sheet)


    def test_accent_escuro_sem_clareamento(self):
        from printers44.app_config import dark_palette, theme_stylesheet
        colors = {"brand": "#0053a5", "sidebar": "#003972",
                  "accent": "#123456", "background": "#f8f9fa",
                  "surface": "#ffffff", "text": "#24364b",
                  "muted": "#5b6b7c", "border": "#dfe7ef",
                  "success": "#16845b", "warning": "#f39c12",
                  "danger": "#c43d3d"}
        self.assertEqual(dark_palette(colors)["accent"], "#123456")
        sheet = theme_stylesheet({"preset": "custom", "mode": "dark",
                                  "colors": colors})
        self.assertIn("--theme-accent:#123456", sheet)
        js = (ROOT / "web/settings_theme.js").read_text("utf-8")
        self.assertNotIn("lighten", js)


    def test_estoque_agrupado_e_modal_sem_paragrafo(self):
        html = (ROOT / "web/toner_dashboard.html").read_text("utf-8")
        self.assertIn("stock-group-row", html)
        self.assertIn("toner-modal-group", html)
        self.assertIn("expandedStockGroups", html)
        self.assertNotIn("A análise inclui toner", html)
        printers = (ROOT / "web/printer_dashboard.html").read_text("utf-8")
        self.assertNotIn('type="checkbox"', printers)
        self.assertNotIn("selectAll", printers)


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

    def test_registrar_troca_oculto_para_visualizacao(self):
        # Felipe, 2026-12-22: Visualização vê Trocas, mas não o botão de
        # registrar. O CSS já oculta #openManualExchange para viewer (e no
        # shell pendente); o link precisa carregar esse id.
        html = (ROOT / "web/trocas_dashboard.html").read_text("utf-8")
        self.assertIn('id="openManualExchange" href="exchange_add.html"', html)
        theme_css = (ROOT / "web/app_theme.css").read_text("utf-8")
        self.assertIn('body[data-user-role="viewer"] :is(#openAddPrinter,#openAddConsumable,#openManualExchange', theme_css)

    def test_cards_admin_sem_flash_para_nao_admin(self):
        # Felipe, 2026-12-22: visualização via todos os cards de
        # Configurações e só no refresh sumiam. Oculto já no primeiro
        # render (shell pendente) e para qualquer papel não-admin (SPA).
        theme_css = (ROOT / "web/app_theme.css").read_text("utf-8")
        self.assertIn("html.printers-shell-pending body [data-admin-only]", theme_css)
        self.assertIn('body[data-user-role]:not([data-user-role="admin"]) [data-admin-only]{display:none!important}', theme_css)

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


class GraficosEColunasTests(unittest.TestCase):
    def test_colunas_salvas_antigas_nao_escondem_tabela(self):
        js = (ROOT / "web/table_columns.js").read_text("utf-8")
        self.assertIn("migrate", js)
        self.assertIn("if(!visible.size)visible=new Set(canonical)", js)
        self.assertNotIn("`${slug(th.innerText)||'coluna'}-${i+1}`", js)

    def test_modal_impressoras_com_layout_e_ranking_sem_hash(self):
        home = (ROOT / "web/home.html").read_text("utf-8")
        # CSS dos componentes da home virou compartilhado (app_theme.css),
        # reusado pela página dedicada da impressora.
        theme = (ROOT / "web/app_theme.css").read_text("utf-8")
        self.assertIn(".home-printer-card{display:grid", theme)
        self.assertIn(".home-printer-card-info{display:flex", theme)
        self.assertNotIn("`#${index+1}`", home)
        self.assertIn("rowHeight=Math.min(72", home)
        # Margem esquerda do ranking sob medida do maior rótulo, sem faixa fixa.
        self.assertIn("measureText", home)
        self.assertIn("labelWidth=Math.min(labelCap", home)
        self.assertNotIn("Math.min(230,Math.max(130,width*.26))", home)

    def test_impressoras_expansao_e_barras_largas_com_fill(self):
        # Print do Felipe 2026-12-22: barras largas com fill só na
        # abertura. A expansão inline saiu (2026-12-23): detalhe é a
        # página dedicada printer.html, linkada por nome e chevron.
        theme = (ROOT / "web/app_theme.css").read_text("utf-8")
        page = (ROOT / "web/printer_dashboard.html").read_text("utf-8")
        self.assertIn('th[data-column-key="consumiveis"]{width:285px}', theme)
        # Acoes em grade 2x2 (Felipe, 2026-12-30): coluna de 116px e
        # tabela 64px mais estreita que o layout 1x4 anterior.
        self.assertIn('th[data-column-key="acoes"]{width:116px}', theme)
        self.assertIn(
            "body.printer-dashboard .printers-table .action-buttons"
            "{display:grid;grid-template-columns:repeat(2,38px)",
            theme,
        )
        self.assertIn(
            "body.printer-dashboard .printers-table{min-width:1556px}",
            theme,
        )
        self.assertNotIn(".printer-expansion-row", theme)
        self.assertIn("@keyframes printers-fill-grow", theme)
        # Fill só na abertura: animação restrita à classe temporária.
        self.assertIn(".animate-bars-once .consumable-fill", theme)
        self.assertNotIn("body.printer-dashboard .consumable-fill,body.printer-dashboard .detail-meter-fill{transform-origin", theme)
        self.assertIn("barsAnimatedOnce", page)
        self.assertNotIn("printer-expansion-anim", theme)
        self.assertNotIn("collapsePrinterDetails", page)
        self.assertIn("printer-details-link", page)
        self.assertIn("printer-name-link", page)
        # Toner: preto no claro, cinza claro visível no escuro; a cor
        # mora no módulo compartilhado de apresentação.
        shared = (ROOT / "web/maintenance_display.js").read_text("utf-8")
        self.assertIn("var(--toner-meter,#202124)", shared)
        config = (ROOT / "printers44/app_config.py").read_text("utf-8")
        self.assertIn("--toner-meter:#202124", config)
        self.assertIn("--toner-meter:#c9ced6", config)
        self.assertIn("prefers-reduced-motion:reduce", theme)
        self.assertIn("printer.serial", page)

    def test_aneis_sem_pelota_preta_na_transicao(self):
        home = (ROOT / "web/home.html").read_text("utf-8")
        theme = (ROOT / "web/app_theme.css").read_text("utf-8")
        self.assertIn("width:124,height:124", home)
        self.assertIn("fill:'none'", home)
        self.assertIn(".home-toner-track,.home-toner-arc", theme)
        self.assertIn("max-width:124px", theme)

    def test_mensal_fallback_sem_indice_e_data_ptbr(self):
        import json as _json
        from printers44.app_services import monthly_production_series
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            readings = root / "data/history/printers/SYN-9/readings"
            readings.mkdir(parents=True)
            (root / "data/history/printers/SYN-9/printer.json").write_text(
                _json.dumps({"serial": "syn-9"}), "utf-8")
            (readings / "black.json").write_text(_json.dumps({"observations": [
                {"collectedAt": "01/11/2026 10:00", "pageCounter": 100},
                {"collectedAt": "15/11/2026 10:00", "pageCounter": 260},
                {"collectedAt": "2026-12-02T10:00:00", "pageCounter": 400},
            ]}), "utf-8")
            summary = {"productionByPrinter": [
                {"printer": "Sintética", "serial": "SYN-9", "pages": 10}]}
            series = monthly_production_series(str(root), summary)
            self.assertEqual(series["months"], ["2026-11", "2026-12"])
            self.assertEqual(series["valuesBySerial"]["SYN-9"],
                             {"2026-11": 160, "2026-12": 140})
            self.assertFalse(series["partial"])

    def test_mensal_mistura_data_com_e_sem_fuso(self):
        # Diagnóstico real 2026-12-22: 8 impressoras, 26 arquivos,
        # meses set-dez, tudo legível — e a home mostrava vazio+parcial.
        # Causa: observação legada sem fuso (ISO naive/pt-BR) misturada
        # com coleta atual com fuso derrubava a ordenação (TypeError
        # naive x aware) e o payload devolvia meses vazios.
        import json as _json
        from printers44.app_services import monthly_production_series
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            printers, rows = [], []
            for i in range(8):
                serial = f"SYN-{i}"
                readings = root / f"data/history/printers/{serial}/readings"
                readings.mkdir(parents=True)
                consumables = []
                # 26 arquivos no total: 2 nas seis primeiras, 7 nas duas
                # últimas (2*6 + 7*2 = 26), como no diagnóstico.
                for j in range(2 if i < 6 else 7):
                    obs = [
                        {"collectedAt": "01/09/2026 10:00",
                         "pageCounter": 1000 * (i + 1)},
                        {"collectedAt": "2026-10-01T10:00:00",
                         "pageCounter": 1000 * (i + 1) + 500},
                        {"collectedAt": "2026-11-01T10:00:00-03:00",
                         "pageCounter": 1000 * (i + 1) + 1100},
                        {"collectedAt": "2026-12-01T10:00:00-03:00",
                         "pageCounter": 1000 * (i + 1) + 1800},
                    ]
                    name = f"c{j}.json"
                    (readings / name).write_text(
                        _json.dumps({"observations": obs}), "utf-8")
                    consumables.append(
                        {"key": f"c{j}",
                         "file": f"printers/{serial}/readings/{name}"})
                printers.append({"serial": serial, "name": f"Setor {i}",
                                 "consumables": consumables})
                rows.append({"printer": f"Setor {i}", "serial": serial,
                             "pages": 100 - i})
            (root / "data/history/index.json").write_text(
                _json.dumps({"printers": printers}), "utf-8")
            series = monthly_production_series(
                str(root), {"productionByPrinter": rows})
            self.assertEqual(series["months"], ["2026-09", "2026-10",
                                                "2026-11", "2026-12"])
            self.assertFalse(series["partial"])
            for i in range(8):
                self.assertEqual(
                    series["valuesBySerial"][f"SYN-{i}"],
                    {"2026-10": 500, "2026-11": 600, "2026-12": 700})

    def test_modal_chip_e_valor_sem_accent_nem_branco_fixo(self):
        dash = (ROOT / "web/printer_dashboard.html").read_text("utf-8")
        self.assertNotIn("background: white", dash)
        theme = (ROOT / "web/app_theme.css").read_text("utf-8")
        for sel in (".report-detail-value{", ".home-stat strong{",
                    ".home-chart-label strong{"):
            trecho = theme[theme.index(sel):theme.index("}", theme.index(sel))]
            self.assertIn("color:var(--theme-text", trecho)
            self.assertNotIn("--theme-accent", trecho)

    def test_mensal_mesma_fonte_de_relatorios_legado(self):
        # Relatórios lê todas as impressoras do índice; a home zerava
        # quando o serial do resumo divergia do índice. Formato legado:
        # arquivo com BOM, contador como texto, histórico desde setembro.
        import json as _json
        from printers44.app_services import monthly_production_series
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            readings = root / "data/history/printers/LEG-1/readings"
            readings.mkdir(parents=True)
            obs = [{"collectedAt": f"2026-{m:02d}-01T10:00:00",
                    "pageCounter": str(1000 * m)} for m in (9, 10, 11, 12)]
            (readings / "black.json").write_bytes(
                b"\xef\xbb\xbf" + _json.dumps({"observations": obs}).encode())
            (root / "data/history/index.json").write_text(_json.dumps(
                {"printers": [{"serial": "LEG-1", "name": "Setor Sintético",
                               "consumables": [{"key": "black", "file":
                                   "printers/LEG-1/readings/black.json"}]}]}),
                "utf-8")
            summary = {"productionByPrinter": [
                {"printer": "Setor Sintético", "serial": "OUTRO-9", "pages": 10}]}
            series = monthly_production_series(str(root), summary)
            self.assertEqual(series["months"],
                             ["2026-09", "2026-10", "2026-11", "2026-12"])
            self.assertEqual(series["valuesBySerial"]["OUTRO-9"],
                             {"2026-10": 1000, "2026-11": 1000, "2026-12": 1000})
            self.assertFalse(series["partial"])


if __name__ == "__main__":
    unittest.main()


class EcoFlorestaTests(unittest.TestCase):
    def test_eco_floresta_sem_imagem_externa_e_noite(self):
        html = (ROOT / "web" / "eco_dashboard.html").read_text(encoding="utf-8")
        self.assertIn("eco-scene", html)
        self.assertIn("--eco-night", html)
        self.assertNotIn("http://", html.split("<script>")[0].replace("http://www.w3.org", ""))
        self.assertNotIn("<img", html)
        for element_id in ("ecoPages", "ecoTrees", "ecoWater", "ecoCo2",
                           "ecoCost", "ecoPrinterRows", "ecoApply", "ecoClear"):
            self.assertIn(f'id="{element_id}"', html)
        from printers44.app_config import theme_stylesheet
        self.assertIn("--eco-night:1", theme_stylesheet({"preset": "printers", "mode": "dark"}))
        # Banner sem frasezinha e titulo Impacto Ambiental (Felipe, 2026-12-22).
        self.assertNotIn("Impacto do papel", html)
        self.assertIn('<h1 id="ecoMainTitle">Impacto Ambiental</h1>', html)
        # Filtros abaixo da tabela, antes das premissas.
        self.assertLess(html.index('section class="eco-table-card"'), html.index('section class="eco-filters"'))
        self.assertLess(html.index('section class="eco-filters"'), html.index('section class="eco-method-card"'))
        # Cena responsiva (Felipe, 2026-12-22): ceu separado das colinas,
        # sol/lua sempre visiveis; card rotativo so rotulo+valor, maior.
        self.assertIn('class="eco-sky"', html)
        self.assertIn('preserveAspectRatio="xMidYMax slice"', html)
        self.assertNotIn("ecoSpotlightNote", html)
        self.assertNotIn("Todo o período;", html)
        self.assertIn("min-width:min(340px,100%)", html)
        # Floresta-grafico (Felipe, 2026-12-22/23): sem fileira de
        # arvorezinhas e sem legenda/explicacao da escala; regra como
        # dado da politica (ecoForest no backend): 20 arvores ate 10
        # impressoras, +1 acima de 10, teto 40 com 30; cada toco =
        # 10 eq., deserto com todas cortadas, periodo filtrado.
        self.assertNotIn("ecoHeroGrove", html)
        self.assertIn("ecoForestRule", html)
        self.assertIn("policy.ecoForest", html)
        self.assertNotIn("ECO_EQ_PER_TREE", html)
        self.assertNotIn("cada árvore representa", html)
        self.assertNotIn("20 árvores até 9 impressoras", html)
        self.assertIn("ecoStump", html)
        self.assertIn("is-desert", html)
        self.assertIn("--eco-degrade", html)
        self.assertIn("renderForest(has?total*factors.trees:0,has)", html)
        # Banner fixo no total geral (Felipe, 2026-12-23): paginas e
        # balao branco da leitura mais recente de TODAS as impressoras
        # (latestCounters), ignorando periodo e impressora; floresta,
        # cards, tabela e modais (ecoTotals) seguem o filtro. Filtrar
        # nao reinicia a rotacao do balao.
        self.assertIn("function updateBanner()", html)
        self.assertIn("const grandTotal=[...latestCounters.values()]", html)
        self.assertIn("const grandHas=latestCounters.size>0&&!!factors", html)
        self.assertIn("$('ecoPages').textContent=latestCounters.size>0?compact(grandTotal):'—'", html)
        for marker in ("grandTotal*factors.trees", "grandTotal*factors.paper",
                       "grandTotal*factors.water", "co2(grandTotal)"):
            self.assertIn(marker, html)
        self.assertIn("updateBanner();render();", html)
        self.assertNotIn("updateHero", html)
        self.assertNotIn("spotlightIndex=0;showSpotlightMetric", html)
        # render() (filtrado) nao toca banner/balao: so floresta/cards/
        # tabela/modais a partir do total do periodo.
        render_body = html.split("function render(){", 1)[1].split(
            "const periodNames=", 1)[0]
        self.assertNotIn("ecoPages", render_body)
        self.assertNotIn("spotlightMetrics", render_body)
        self.assertIn("ecoTotals=has?{pages:total", render_body)
        self.assertIn("renderForest(has?total*factors.trees:0,has)", render_body)
        # Animação sutil de entrada: fade/subida, árvores do chão em
        # ordem embaralhada, céu lento; reduced-motion desliga tudo.
        for marker in ("@keyframes eco-rise", "@keyframes eco-grow",
                       "@keyframes eco-sky-stage", "is-entering",
                       "--eco-tree-delay", "Math.random",
                       "transform-origin:50% 100%"):
            self.assertIn(marker, html)
        self.assertIn("prefers-reduced-motion:reduce){.eco-hero", html)
        # Ceu bem lento (240s por sentido); so a coloracao desacelerou.
        self.assertIn("eco-sky-stage 240s ease-in-out infinite alternate", html)
        # Fog do ceu surge bem lentamente (fade da camada de cor e
        # transicao do --eco-degrade posto pelo JS, sem salto); lua/
        # sol/estrelas estaticos, sempre visiveis, sem fade nem drift.
        self.assertIn("@keyframes eco-fog-in", html)
        self.assertIn(".eco-hero::before", html)
        self.assertIn("eco-fog-in 16s ease-out both", html)
        self.assertIn("@property --eco-degrade", html)
        self.assertIn("transition:--eco-degrade 16s ease", html)
        self.assertNotIn(".eco-sky{animation:", html)
        self.assertNotIn("eco-drift", html)
        # Cards ECO clicaveis: modal comparativo padronizado, fatores
        # da politica (ecoComparisons), valores do periodo real.
        for marker in ("data-eco-compare", "ecoCompareModal", "app-modal",
                       "ecoComparisons", "footballFieldM2",
                       "olympicPoolLiters", "carCo2KgPerKm"):
            self.assertIn(marker, html)
        # Texto dos comparativos direto e ludico, valores arredondados
        # com fracoes simples; sem rodape explicativo, sem a linha
        # repetida de paginas e sem o fator tecnico no texto.
        for marker in ("countText", "bigText", "moneyText", "areaText",
                       "campo de futebol", "quadra de tênis",
                       "piscina olímpica", "banhos", "garrafinhas de água",
                       "km de carro", "notebooks", "em um ano"):
            self.assertIn(marker, html)
        for banned in ("ecoCompareNote", "eco-compare-note",
                       "Vem de ${", "páginas impressas no período",
                       "espaçamento de 3×3", "kg de CO₂ por km",
                       "referência de", "Equivalência estimada pela massa do papel — não é uma contagem",
                       "Água estimada da produção",
                       "Comparativos ilustrativos",
                       "Só o custo estimado"):
            self.assertNotIn(banned, html)
        # Card ECO da home com mini-floresta na mesma identidade; o CSS
        # dos componentes da home é compartilhado (app_theme.css).
        home = (ROOT / "web" / "home.html").read_text(encoding="utf-8")
        theme = (ROOT / "web" / "app_theme.css").read_text(encoding="utf-8")
        for marker in ("homeEcoForest", "homeEcoTrees", "home-eco-forest"):
            self.assertIn(marker, home)
        for marker in ("@keyframes homeEcoGrow", "@keyframes homeEcoSky",
                       ".home-eco-forest{"):
            self.assertIn(marker, theme)
        self.assertIn("homeEcoSky 240s ease-in-out infinite alternate", theme)
        # Mini-floresta como bloco interno do card: margens alinhadas
        # aos mini-cards abaixo e bordas arredondadas (Felipe, 2026-12-23).
        self.assertIn("margin:0 0 .65rem", theme)
        self.assertIn("border-radius:13px;background:var(--h-surface)}", theme)
        self.assertNotIn("margin:0 -1.5rem", theme)
        self.assertNotIn("margin-inline:-1rem", theme)
        self.assertIn(".home-eco-forest svg{position:relative;z-index:1;display:block;width:100%;height:clamp(66px,11vw,96px)}", theme)
        self.assertIn("homeSummary?.ecoForest", home)
        self.assertIn("homeEcoFogIn 16s ease-out both", theme)
        # Pinheiro escuro com contraste proprio (Felipe, 2026-12-23):
        # token unico --eco-pine-dark nas duas cenas, mais profundo que
        # o solo da frente (antes banner usava o mesmo --eco-pine do
        # solo e a base sumia); pinheiro claro inalterado.
        self.assertIn("--eco-pine-dark:color-mix(in srgb,"
                      "var(--theme-success,#16845b) calc(60% - "
                      "var(--eco-night,0)*14%),#041a12)", theme)
        self.assertIn(".home-eco-forest .pine{fill:var(--eco-pine-dark)}",
                      theme)
        self.assertIn("var(--eco-degrade)*55%),var(--eco-pine-dark))", html)
        self.assertIn(".eco-scene .hill-front{fill:color-mix(in srgb,"
                      "var(--eco-sand) calc(var(--eco-degrade)*95%),"
                      "var(--eco-pine))}", html)
        self.assertIn(".home-eco-forest .pine-soft{fill:color-mix(in srgb,"
                      "var(--h-success) 55%,var(--h-surface))}", theme)
        # Responsivo: viewBox dinamico nas duas cenas (ResizeObserver),
        # arvores redistribuidas sem deformar em qualquer largura.
        self.assertIn("layoutEcoScene", html)
        self.assertIn("ResizeObserver", html)
        self.assertIn("layoutHomeEco", home)
        self.assertIn("ResizeObserver", home)
        self.assertNotIn(".home-eco-forest svg{display:block;width:100%;height:64px}", theme)


    def test_eco_forest_regra_backend(self):
        # 20 ate 10 impressoras, +1 acima de 10, teto 40 com 30;
        # toco a cada 10 eq. (Felipe, 2026-12-23).
        from printers44.policy import default_policy, policy_payload
        policy = default_policy()
        self.assertEqual(policy.eco_forest, {"baseTrees": 20, "basePrinters": 10,
                                             "maxTrees": 40, "eqPerTree": 10})
        self.assertEqual(policy_payload(policy)["ecoForest"], policy.eco_forest)
        for fleet, trees in ((0, 20), (10, 20), (11, 21), (20, 30),
                             (30, 40), (31, 40), (80, 40)):
            self.assertEqual(policy.eco_forest_state(fleet, 0)["treeCount"], trees)
        for eq, cut in ((0, 0), (9.9, 0), (10, 1), (30.57, 3), (199, 19),
                        (200, 20), (9999, 20)):
            state = policy.eco_forest_state(8, eq)
            self.assertEqual(state["cut"], cut)
            self.assertAlmostEqual(state["degrade"], cut / 20)


class ModaisPadronizadosTests(unittest.TestCase):
    """Padronização dos modais (2026-12-23): um único padrão .app-modal*
    em Início, Relatórios, Consumíveis e Trocas, inspirado nos modais do
    painel de impressoras — que segue intacto no padrão .modal próprio."""

    PAGINAS = ("web/home.html", "web/consumables_dashboard.html",
               "web/toner_dashboard.html", "web/trocas_dashboard.html")

    def test_padrao_unico_no_css_compartilhado(self):
        theme = (ROOT / "web/app_theme.css").read_text("utf-8")
        # Backdrop, dialog, cabeçalho brand, corpo, rodapé e scroll lock.
        for marker in ("body .app-modal.app-modal", "backdrop-filter:blur(5px)",
                       "width:min(800px,100%)", "border-radius:12px",
                       "animation:modalSlideIn .3s ease",
                       "background:var(--theme-brand,#0053a5)",
                       "body .app-modal .app-modal-body",
                       "body .app-modal .app-modal-footer",
                       "body.app-modal-open,body.eco-modal-open{overflow:hidden}",
                       "body .app-modal .filters-grid",
                       "body .app-modal .app-modal-details"):
            self.assertIn(marker, theme)
        # Responsivo e movimento reduzido.
        self.assertIn("@media(max-width:600px){body .app-modal.app-modal", theme)
        self.assertIn("prefers-reduced-motion:reduce){body .app-modal "
                      ".app-modal-dialog", theme)
        # Filtros de relatórios não têm mais modal próprio divergente.
        self.assertNotIn("body.reports-dashboard .modal{", theme)
        self.assertNotIn("body.reports-dashboard .modal-header{", theme)

    def test_paginas_usam_so_o_padrao(self):
        import re
        for pagina in self.PAGINAS:
            html = (ROOT / pagina).read_text("utf-8")
            self.assertIn('class="app-modal', html, pagina)
            self.assertIn('app-modal-backdrop" data-app-modal-close', html,
                          pagina)
            self.assertIn('role="dialog" aria-modal="true" '
                          'aria-labelledby=', html, pagina)
            self.assertIn("app-modal-header", html, pagina)
            self.assertIn("app-modal-close", html, pagina)
            self.assertIn("app-modal-body", html, pagina)
            # Scroll lock no JS da página (em Trocas, no arquivo externo).
            js = html + (ROOT / "web/exchanges_dashboard.js").read_text("utf-8")
            self.assertIn("app-modal-open", js, pagina)
            # Nenhum resquício dos padrões antigos.
            for antigo in (r"eco-modal", r"eco-close", r"eco-title-mark",
                           r'class="modal[\s"]', r"(?<!app-)modal-content",
                           r"(?<!app-)modal-header", r"(?<!app-)modal-title",
                           r"(?<!app-)modal-body", r"printer-filters-modal"):
                self.assertIsNone(re.search(antigo, html),
                                  f"{pagina}: {antigo}")

    def test_painel_impressoras_intacto_sem_vazamento(self):
        printers = (ROOT / "web/printer_dashboard.html").read_text("utf-8")
        self.assertIn('class="modal printer-filters-modal"', printers)
        self.assertNotIn("app-modal", printers)
        theme = (ROOT / "web/app_theme.css").read_text("utf-8")
        self.assertIn("body.printer-dashboard .printer-filters-modal{",
                      theme)

    def test_shell_reconhece_app_modal(self):
        shell = (ROOT / "web/auth_ui.js").read_text("utf-8")
        self.assertIn("closest('.modal,.app-modal,.eco-modal,"
                      ".columns-modal')", shell)
        self.assertIn("button.app-modal-close", shell)
        self.assertIn("classList.remove('app-modal-open','eco-modal-open')",
                      shell)

    def test_consumiveis_preserva_agrupamento_expansivel(self):
        html = (ROOT / "web/toner_dashboard.html").read_text("utf-8")
        self.assertIn("toner-modal-group", html)
        self.assertIn("toner-modal-row", html)
        self.assertIn("aria-expanded", html)
        self.assertIn('id="tonerModalDescription"', html)

    def test_conteudo_interno_harmonizado(self):
        # Mesmo card de linha/estado vazio nas 4 páginas (não só a casca).
        theme = (ROOT / "web/app_theme.css").read_text("utf-8")
        for marker in ("Conteúdo interno dos modais",
                       "body .app-modal .toner-modal-group",
                       "body .app-modal .home-printer-card",
                       "body .app-modal .toner-modal-status",
                       "body .app-modal .toner-modal-chevron",
                       "body .app-modal .app-modal-empty"):
            self.assertIn(marker, theme)
        # Home: modal fica fora de .home-dashboard; variáveis --h-* não
        # existem lá e apagavam borda/fundo do card de impressora.
        home = (ROOT / "web/home.html").read_text("utf-8")
        self.assertNotIn("border:1px solid var(--h-border);border-radius:9px;"
                         "background:var(--h-surface)", home)
        # Toner: ícone por tipo, chevron do grupo e título sem contagem,
        # como os demais modais de resumo.
        toner = (ROOT / "web/toner_dashboard.html").read_text("utf-8")
        self.assertIn("app-modal-row-icon", toner)
        self.assertIn("toner-modal-chevron", toner)
        self.assertIn("$('tonerModalTitle').textContent=titles[type];", toner)

    def test_trocas_tem_detalhe_acessivel_da_troca(self):
        html = (ROOT / "web/trocas_dashboard.html").read_text("utf-8")
        self.assertIn('id="exchangeDetailModal"', html)
        self.assertIn('id="exchangeDetailList"', html)
        self.assertNotIn("closeExchangeDetailFooter", html)  # sem rodapé exclusivo
        js = (ROOT / "web/exchanges_dashboard.js").read_text("utf-8")
        self.assertIn("openExchangeDetail", js)
        self.assertIn("exchange-detail", js)
        self.assertIn("aria-haspopup','dialog'", js)
        self.assertIn("aria-controls','exchangeDetailModal'", js)
        # Dados do evento já disponíveis, sem backend novo.
        for campo in ("detectedAt", "serial", "consumableName", "manualEntry",
                      "pagesSincePreviousReplacement", "pagesCycleStatus",
                      "registeredAt", "pageCounter", "previousLevel"):
            self.assertIn(campo, js)
        # Detalhe montado com textContent, nunca innerHTML com dado.
        detalhe = js[js.index("const openExchangeDetail"):]
        detalhe = detalhe[:detalhe.index("const openEdit")]
        self.assertIn("textContent", detalhe)
        self.assertNotIn("innerHTML", detalhe)
