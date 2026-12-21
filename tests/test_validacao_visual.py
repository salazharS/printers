"""Regressões da validação visual (2026-12-21).

Snapshot legado sem operationalState de impressora de perfil não-Brother:
home, catálogo e status precisam usar o padrão de estados normais do
perfil dela — "Ready" não pode ser alerta numa tela e normal em outra.
Nome curto/fabricante vêm do cadastro, mesmo com índice antigo sem eles.
"""

import json
import tempfile
import unittest
from pathlib import Path

from printers44.app_services import get_catalog, get_printer_status
from printers44.home_summary import build_summary

FIXTURES = Path(__file__).resolve().parent / "fixtures"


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
            "lastUpdate": "2026-12-20T10:00:00-03:00"})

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
        self.assertIn("data/inventory/index.json').catch(()=>({pools:[]}))",
                      self._text("toner_dashboard.html"))
        relatorios = self._text("consumables_dashboard.html")
        self.assertIn("jsonAt(printer.replacementsFile).catch(() => ({events: []}))", relatorios)
        self.assertNotIn("initialize_history.py", relatorios)
        self.assertNotIn("consumables_collector.py", relatorios)

    def test_eco_sem_policy_nao_mostra_zero(self):
        eco = self._text("eco_dashboard.html")
        self.assertIn("factors=null", eco)
        self.assertIn("hasAllTime=allTimeKnown.length>0&&!!factors", eco)
