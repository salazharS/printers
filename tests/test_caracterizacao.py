"""Caracterização (Fase 1 do roadmap 4.5): trava o comportamento atual das
regras que vão mudar de lugar nas fases seguintes.

Só lacunas reais em relação à suíte existente — detecção de troca, baixa
FIFO/idempotência, política de compra e previsão já têm cobertura parcial em
test_history_storage/test_inventory_storage/test_toner_analyzer; aqui ficam as
fronteiras e os números que ainda não estavam travados. Fixtures próprias em
tests/fixtures/, raiz temporária fora do projeto, nada de config/ real.
"""

import json
import re
import tempfile
import unittest
from datetime import date
from pathlib import Path

from bs4 import BeautifulSoup

from printers44.history_storage import ensure_history_structure, record_collection
from printers44.home_summary import build_summary
from printers44.inventory_storage import add_purchase_units, consume_for_replacement, load_pools
from printers44.ping_checker import monitor_status_is_alert
from printers44.printer_profiles import extract_profile, validate_profiles
from printers44.seeds import initial_profile_seed as default_brother_profile
from printers44.toner_analyzer import calculate_consumable, classify_procurement_status

FIXTURES = Path(__file__).resolve().parent / "fixtures"
PROJECT_ROOT = Path(__file__).resolve().parents[1]


def sample(level, counter=100, status="online", error=None):
    return {
        "id": 1,
        "serial": "SERIAL-1",
        "name": "Demo",
        "model": "Brother Demo",
        "location": "Teste",
        "status": status,
        "errorMessage": error,
        "toners": [{"name": "Black", "level": level}],
        "maintenance": {"sections": [{"title": "Node Information", "kind": "counters", "items": [
            {"label": "Page Counter", "value": str(counter), "dataType": "page_counter"}]}]},
    }


class DeteccaoTrocaFronteirasTests(unittest.TestCase):
    def collect_pair(self, before, after):
        with tempfile.TemporaryDirectory() as temporary:
            root = temporary
            ensure_history_structure(
                printers=[{"id": 1, "serial": "SERIAL-1", "name": "Demo"}], root=root)
            record_collection([sample(before, 100)], root=root, run_id="antes",
                              collected_at="2026-01-01T00:00:00+00:00")
            return record_collection([sample(after, 200)], root=root, run_id="depois",
                                     collected_at="2026-01-02T00:00:00+00:00")

    def test_toner_exige_subida_minima_de_vinte_pontos_ate_noventa(self):
        # 71 -> 90 sobe 19 pontos: ruído de leitura, não troca.
        self.assertEqual(0, self.collect_pair(71, 90)["eventsAdded"])
        # 70 -> 90 sobe exatamente 20: troca detectada mesmo sem chegar a 100%.
        self.assertEqual(1, self.collect_pair(70, 90)["eventsAdded"])

    def test_leitura_anterior_acima_de_noventa_nao_detecta_troca(self):
        # Sem amostra baixa anterior, 91 -> 100 não vira evento.
        self.assertEqual(0, self.collect_pair(91, 100)["eventsAdded"])

    def test_queda_de_nivel_nunca_e_troca(self):
        self.assertEqual(0, self.collect_pair(80, 20)["eventsAdded"])

    def test_amostra_com_erro_nao_gera_observacao_nem_evento(self):
        with tempfile.TemporaryDirectory() as temporary:
            ensure_history_structure(
                printers=[{"id": 1, "serial": "SERIAL-1", "name": "Demo"}], root=temporary)
            record_collection([sample(10, 100)], root=temporary, run_id="antes",
                              collected_at="2026-01-01T00:00:00+00:00")
            result = record_collection(
                [sample(100, 200, status="offline", error="sem resposta")],
                root=temporary, run_id="erro", collected_at="2026-01-02T00:00:00+00:00")
            self.assertEqual(0, result["observationsAdded"])
            self.assertEqual(0, result["eventsAdded"])


class BaixaFifoIdempotenciaTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = self.temp.name
        self.printer = {"id": 1, "serial": "SERIAL-1", "name": "Demo", "model": "Brother Demo"}
        ensure_history_structure(printers=[self.printer], root=self.root)
        # Cadastro fora de ordem de propósito: a baixa segue a data da compra.
        for purchase_date in ("2026-01-03", "2026-01-01", "2026-01-02"):
            add_purchase_units(self.root, self.printer, {"key": "black", "name": "Black"},
                               "Brother", "TN-B021", 89, 1, ["Brother Demo"],
                               purchase_date=purchase_date)

    def tearDown(self):
        self.temp.cleanup()

    def event(self, event_id, detected_at):
        return {"eventId": event_id, "type": "replacement_detected",
                "detectedAt": detected_at, "consumableKey": "black", "serial": "SERIAL-1"}

    def used_dates(self):
        return sorted(item["purchaseDate"]
                      for pool in load_pools(self.root, "black")
                      for item in pool["purchases"] if item["stockStatus"] == "used")

    def test_baixa_consome_a_compra_mais_antiga_primeiro(self):
        consumed = consume_for_replacement(
            self.root, self.printer, "black", "Black",
            [self.event("troca-1", "2026-01-10T00:00:00+00:00")])
        self.assertEqual(1, consumed)
        self.assertEqual(["2026-01-01"], self.used_dates())

    def test_reprocessar_o_mesmo_evento_nao_baixa_outra_unidade(self):
        event = self.event("troca-1", "2026-01-10T00:00:00+00:00")
        self.assertEqual(1, consume_for_replacement(self.root, self.printer, "black", "Black", [event]))
        self.assertEqual(0, consume_for_replacement(self.root, self.printer, "black", "Black", [event]))
        self.assertEqual(["2026-01-01"], self.used_dates())

    def test_compra_posterior_ao_evento_nao_e_elegivel(self):
        consumed = consume_for_replacement(
            self.root, self.printer, "black", "Black",
            [self.event("troca-antiga", "2025-12-31T00:00:00+00:00")])
        self.assertEqual(0, consumed)
        self.assertEqual([], self.used_dates())


class PoliticaEPrevisaoTests(unittest.TestCase):
    def calculate(self, level, stock_units=1, cycles=2):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "data" / "history" / "printers" / "TEST-1" / "readings"
            folder.mkdir(parents=True)
            (folder / "black.json").write_text(json.dumps({"observations": [
                {"collectedAt": "2026-10-14T10:00:00-03:00", "pageCounter": 1000, "level": level + 6},
                {"collectedAt": "2026-10-15T10:00:00-03:00", "pageCounter": 1100, "level": level},
            ]}), encoding="utf-8")
            replacements = [{"consumableKey": "black", "pagesCycleStatus": "complete",
                             "pagesSincePreviousReplacement": 10000}] * cycles
            purchases = [{"consumableKey": "black", "stockStatus": "available",
                          "amountPaid": 100}] * stock_units
            return calculate_consumable(str(root), {"serial": "TEST-1"},
                                        {"key": "black", "name": "Black"},
                                        replacements, purchases)

    def test_previsao_numerica_de_dias_data_e_custo(self):
        # Ciclo médio 10.000 págs, 100 págs/dia útil, nível 49%:
        # restam 4.900 págs = 49 dias úteis a partir de 2026-10-15.
        result = self.calculate(level=49)
        self.assertEqual("ok", result["dataStatus"])
        self.assertEqual(100.0, result["averagePagesPerWorkday"])
        self.assertEqual(49, result["estimatedWorkdaysRemaining"])
        self.assertEqual("2026-12-23", result["estimatedReplacementDate"])
        self.assertEqual(0.01, result["costPerPage"])
        self.assertEqual("ok", result["procurementStatus"])
        self.assertIsNone(result["recommendedPurchaseDate"])

    def test_previsao_abaixo_de_vinte_dias_uteis_recomenda_compra(self):
        # Nível 10% com estoque: 1.000 págs restantes = 10 dias úteis.
        result = self.calculate(level=10)
        self.assertEqual(10, result["estimatedWorkdaysRemaining"])
        self.assertEqual("purchase_recommended", result["procurementStatus"])
        self.assertEqual("2026-10-15", result["recommendedPurchaseDate"])

    def test_menos_de_dois_ciclos_medidos_e_insuficiente(self):
        result = self.calculate(level=49, cycles=1)
        self.assertEqual("insufficient", result["dataStatus"])
        self.assertIsNone(result["estimatedWorkdaysRemaining"])
        self.assertIsNone(result["estimatedReplacementDate"])

    def test_nivel_desconhecido_e_insuficiente(self):
        self.assertEqual("insufficient",
                         classify_procurement_status({"key": "black", "name": "Black"}, None, 0, None))


class ResumoHomeTests(unittest.TestCase):
    def test_frota_vazia_sem_indice(self):
        with tempfile.TemporaryDirectory() as temporary:
            summary = build_summary(Path(temporary), date(2026, 12, 18))
        self.assertEqual(0, summary["printerCount"])
        self.assertEqual(0, summary["connectedPrinterCount"])
        self.assertIsNone(summary["pagesPrintedToday"])
        self.assertIsNone(summary["lifetimePages"])
        self.assertEqual([], summary["criticalItems"])
        self.assertEqual([], summary["alertPrinters"])

    def test_contagens_de_conectadas_criticas_e_vida_util(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            history = root / "data" / "history"
            printers = []
            snapshots = {
                "SYN-201": {"name": "Online", "serial": "SYN-201", "status": "online",
                            "monitorStatus": "Pronta", "pageCounter": 5000,
                            "toners": [{"name": "Black", "level": 80}]},
                "SYN-202": {"name": "Offline", "serial": "SYN-202", "status": "offline",
                            "errorMessage": "sem resposta", "pageCounter": 7000, "toners": []},
            }
            for serial, snapshot in snapshots.items():
                printers.append({"name": snapshot["name"], "serial": serial,
                                 "snapshotFile": f"printers/{serial}/latest.json",
                                 "consumables": []})
                path = history / "printers" / serial / "latest.json"
                path.parent.mkdir(parents=True)
                path.write_text(json.dumps(snapshot), encoding="utf-8")
            (history / "index.json").write_text(json.dumps({"printers": printers}),
                                                encoding="utf-8")
            summary = build_summary(root, date(2026, 12, 18))
        self.assertEqual(2, summary["printerCount"])
        self.assertEqual(1, summary["connectedPrinterCount"])
        self.assertEqual(12000, summary["lifetimePages"])
        # Offline não é crítico: vai para alertPrinters com kind próprio.
        self.assertEqual([], [item for item in summary["criticalItems"]
                              if item["type"] == "printer"])
        self.assertEqual([("Offline", "offline")],
                         [(item["printer"], item["kind"])
                          for item in summary["alertPrinters"]])


class ExtracaoPerfilTests(unittest.TestCase):
    def load_fixture_profile(self, name):
        payload = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
        validate_profiles(payload)
        return payload["manufacturers"][0]

    def test_fixture_brother_equivale_ao_seed_de_perfil(self):
        # Fixture trava equivalência com o seed (dado), não com código.
        seed_payload = {"schemaVersion": 1, "manufacturers": [default_brother_profile()]}
        validate_profiles(seed_payload)
        self.assertEqual(seed_payload["manufacturers"][0],
                         self.load_fixture_profile("printer_selectors.json"))

    def test_formato_sintetico_diferente_extrai_sem_codigo_novo(self):
        profile = self.load_fixture_profile("perfil_sintetico.json")
        html = (FIXTURES / "sintetico_home.html").read_text(encoding="utf-8")
        result = extract_profile(profile, BeautifulSoup(html, "html.parser"))
        # data-level no primeiro card, width:% no segundo (levelStylePattern).
        self.assertEqual([("Toner Preto", 73), ("Toner Ciano", 15)],
                         [(item["name"], item["level"]) for item in result["toners"]])
        self.assertEqual("Ready", result["monitorStatus"])
        self.assertFalse(monitor_status_is_alert(
            result["monitorStatus"], profile["selectors"]["home"]["normalMonitorStatusPattern"]))
        sections = result["maintenance"]["sections"]
        self.assertEqual("consumables", sections[0]["kind"])
        self.assertEqual(64.0, sections[0]["items"][0]["percentage"])
        self.assertEqual("counters", sections[1]["kind"])
        self.assertEqual("page_counter", sections[1]["items"][0]["dataType"])
        self.assertEqual([{"Code": "E42", "Fault": "Cover Open"}],
                         result["maintenance"]["errorHistory"])

    def test_nivel_acima_do_maximo_e_limitado_e_sem_nivel_e_ignorado(self):
        profile = default_brother_profile()
        profile["consumablesSource"] = "home"
        html = ('<div class="tonerremain"><img alt="Black" height="999"></div>'
                '<div class="tonerremain"><img alt="Cyan"></div>')
        result = extract_profile(profile, BeautifulSoup(html, "html.parser"))
        self.assertEqual([("Black", 100)],
                         [(item["name"], item["level"]) for item in result["toners"]])


class ManifestoAssetsTests(unittest.TestCase):
    """web/ é a fonte; spec e build derivam dela via asset_manifest (Fase 6)."""

    def web_assets(self):
        return {path.name for path in (PROJECT_ROOT / "web").iterdir() if path.is_file()}

    def assert_covers_web(self, relative_path, glob_marker, listed_pattern):
        text = (PROJECT_ROOT / relative_path).read_text(encoding="utf-8")
        if glob_marker in text:
            return  # manifesto derivado da pasta: cobre web/ por construção
        listed = set(re.findall(listed_pattern, text))
        self.assertEqual(self.web_assets(), listed,
                         f"{relative_path} diverge de web/: faltam "
                         f"{sorted(self.web_assets() - listed)}, sobram {sorted(listed - self.web_assets())}")

    def test_spec_e_build_incluem_todos_os_assets_de_web(self):
        self.assertTrue(self.web_assets())
        self.assert_covers_web("tools/printers44.spec", "asset_manifest",
                               r'"([\w.-]+\.(?:html|js|css))"')
        self.assert_covers_web("tools/build_printers44.ps1", "asset_manifest",
                               r"'([\w.-]+\.(?:html|js|css))'")


if __name__ == "__main__":
    unittest.main()
