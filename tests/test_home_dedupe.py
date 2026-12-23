"""Home sem anéis duplicados após troca de fonte (2026-12-22).

A home chamava o toner de "Black" e a manutenção de "Toner": a troca
para consumablesSource=maintenance abriu uma segunda partição do mesmo
suprimento e a home passou a mostrar cada impressora duas vezes.
Identidade canônica (type+cor) deduplica coleta, análise e resumo.
Sem rede real, só massa sintética.
"""
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path

from printers44.app_services import enrich_snapshot
from printers44.consumables_collector import extract_consumables
from printers44.home_summary import build_summary
from printers44.register_toner import monitored_consumables


def sample(toners, maintenance_items=()):
    return {
        "toners": toners,
        "maintenance": {"sections": [
            {"kind": "consumables", "items": [
                {"label": label, "percentage": level}
                for label, level in maintenance_items]}]},
    }


class ExtractDedupeTests(unittest.TestCase):
    def test_home_black_e_manutencao_toner_mesma_chave(self):
        home = extract_consumables(sample(
            [{"name": "Black", "level": 20.0, "source": "toner"}],
            [("Toner", 19.0), ("Drum Unit", 66.0)]))
        maint = extract_consumables(sample(
            [{"name": "Toner", "level": 19.0, "source": "maintenance"},
             {"name": "Drum Unit", "level": 66.0, "source": "maintenance"}],
            [("Toner", 19.0), ("Drum Unit", 66.0)]))
        self.assertEqual(["black", "drum unit"], [r["key"] for r in home])
        self.assertEqual(["black", "drum unit"], [r["key"] for r in maint])
        # Fonte declarada manda: nível da lista toners, não o da seção.
        self.assertEqual(20.0, home[0]["level"])
        self.assertEqual(19.0, maint[0]["level"])

    def test_toners_coloridos_continuam_distintos(self):
        readings = extract_consumables(sample([
            {"name": "Black", "level": 50.0},
            {"name": "Cyan", "level": 60.0},
            {"name": "Magenta", "level": 70.0},
            {"name": "Yellow", "level": 80.0},
        ]))
        self.assertEqual(["black", "cyan", "magenta", "yellow"],
                         [r["key"] for r in readings])


def write_partition(root, serial, key, name, observations):
    folder = root / "data" / "history" / "printers" / serial / "readings"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{key}.json").write_text(json.dumps({
        "consumable": {"key": key, "name": name},
        "observations": observations}), encoding="utf-8")


class MonitoredDedupeTests(unittest.TestCase):
    def test_particoes_alias_vale_a_leitura_mais_recente(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            write_partition(root, "SYN-1", "black", "Black", [
                {"collectedAt": "2026-12-22T10:00:00-03:00", "level": 20.0}])
            write_partition(root, "SYN-1", "toner", "Toner", [
                {"collectedAt": "2026-12-22T14:00:00-03:00", "level": 19.0}])
            write_partition(root, "SYN-1", "drum_unit", "Drum Unit", [
                {"collectedAt": "2026-12-22T14:00:00-03:00", "level": 66.0}])
            items = monitored_consumables(
                root, {"serial": "SYN-1", "manufacturer": "desconhecido"})
            keys = sorted(item["key"] for item in items)
            self.assertEqual(["drum_unit", "toner"], keys)


class HomeSummaryDedupeTests(unittest.TestCase):
    def test_analise_legada_duplicada_gera_um_anel_por_impressora(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            history = root / "data" / "history"
            printer = {
                "name": "Impressora sintética", "serial": "SYN-1",
                "snapshotFile": "printers/SYN-1/latest.json",
                "consumables": [],
            }
            folder = history / "printers" / "SYN-1"
            folder.mkdir(parents=True)
            (history / "index.json").write_text(
                json.dumps({"printers": [printer]}), encoding="utf-8")
            (folder / "latest.json").write_text(json.dumps({
                "status": "online", "lastUpdate": "2026-12-22T14:00:00-03:00",
                "pageCounter": 1000}), encoding="utf-8")
            (folder / "consumables_analysis.json").write_text(json.dumps({
                "printer": "Impressora sintética",
                "calculatedAt": "2026-12-22T14:05:00-03:00",
                "consumables": [
                    {"key": "black", "name": "Black", "type": "toner",
                     "color": "black", "currentLevel": 20.0,
                     "levelAt": "2026-12-22T10:00:00-03:00",
                     "procurementStatus": "purchase_recommended"},
                    {"key": "toner", "name": "Toner", "type": "toner",
                     "currentLevel": 19.0,
                     "levelAt": "2026-12-22T14:00:00-03:00",
                     "procurementStatus": "purchase_recommended"},
                ]}), encoding="utf-8")
            summary = build_summary(root, date(2026, 12, 22))
            self.assertEqual(1, len(summary["tonerLevels"]))
            self.assertEqual(19.0, summary["tonerLevels"][0]["level"])
            self.assertEqual(1, summary["attentionTotalCount"])


class CilindroDuplicadoTests(unittest.TestCase):
    """Cilindro home × manutenção (Felipe, 2026-12-23): um item só,
    com o valor da página de manutenção, mesmo com nomes variantes."""

    def test_display_um_cilindro_so_valor_da_manutencao(self):
        snapshot = sample(
            [{"name": "Drum", "level": 70.0},
             {"name": "Black", "level": 90.0}],
            [("Drum Unit*", 66.0), ("Toner", 90.0),
             ("Fuser Unit", 63.0), ("Laser Unit", 63.0),
             ("Paper Feeding Kit MF", 100.0),
             ("Paper Feeding Kit 1", 69.0)])
        snapshot["status"] = "online"
        display = enrich_snapshot(snapshot)["displayConsumables"]
        nomes = [item["name"] for item in display]
        self.assertEqual(
            ["Drum Unit", "Black", "Fuser Unit", "Laser Unit",
             "Paper Feeding Kit MF", "Paper Feeding Kit 1"], nomes)
        self.assertEqual(66.0, display[0]["percentage"])

    def test_display_variante_pt_do_cilindro(self):
        snapshot = sample(
            [{"name": "Unidade de tambor/Cilindro", "level": 70.0},
             {"name": "Toner", "level": 90.0, "source": "maintenance"}],
            [("Drum Unit", 66.0), ("Toner", 90.0)])
        snapshot["status"] = "online"
        display = enrich_snapshot(snapshot)["displayConsumables"]
        self.assertEqual(["Drum Unit", "Toner"],
                         [item["name"] for item in display])
        self.assertEqual(66.0, display[0]["percentage"])

    def test_extract_cilindro_da_manutencao_manda(self):
        readings = extract_consumables(sample(
            [{"name": "Drum", "level": 70.0},
             {"name": "Black", "level": 90.0}],
            [("Drum Unit*", 66.0), ("Toner", 90.0)]))
        by_name = {r["name"]: r["level"] for r in readings}
        self.assertEqual({"Drum Unit": 66.0, "Black": 90.0}, by_name)


if __name__ == "__main__":
    unittest.main()
