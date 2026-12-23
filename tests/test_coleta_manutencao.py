"""Fonte de consumíveis na manutenção (pedido do Felipe, 2026-12-22).

Brother exibe % (Remaining Life) na página de manutenção, não na home.
Perfil declara consumablesSource=maintenance como dado; padrão home
mantém compatibilidade. Sem rede real.
"""
import copy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests
from bs4 import BeautifulSoup

from printers44 import printer_collector
from printers44.consumables_collector import extract_consumables
from printers44.printer_profiles import (consumables_source, extract_profile,
                                         maintenance_toners, parse_profiles_csv,
                                         profile_to_csv, validate_profiles)
from printers44.seeds import initial_profile_seed

HOME = ('<div id="moni_data"><span class="moni">Pronta</span></div>'
        '<a href="/general/information.html?kind=item">Maintenance</a>')
MAINTENANCE = """
<div id="pageContents">
 <h3>Remaining Life</h3>
 <dl class="items">
  <dt>Toner</dt><dd>42%</dd>
  <dt>Drum Unit</dt><dd>75%</dd>
  <dt>Fuser Unit</dt><dd></dd>
  <dt>Life Remaining</dt><dd>66%</dd>
 </dl>
 <h3>Device Status</h3>
 <dl class="items"><dt>Page Counter</dt><dd>12345</dd></dl>
</div>"""


class Resp:
    def __init__(self, text, url="http://printer/"):
        self.text, self.url, self.status_code, self.encoding = text, url, 200, "utf-8"

    def raise_for_status(self):
        pass


def collect(profile, collect_maintenance=True, home=None, maintenance=None):
    calls = []

    class Session:
        def get(self, url, timeout=None, **kw):
            calls.append(url)
            return Resp((maintenance or MAINTENANCE) if "information" in url
                        else (home or HOME), url)

        def close(self):
            pass

    printer = {"id": 1, "name": "Fake", "ip": "127.0.0.1",
               "manufacturer": profile["id"], "maintenanceAuthRequired": False}
    with tempfile.TemporaryDirectory() as root, \
            patch.object(printer_collector, "get_app_path", return_value=root), \
            patch("printers44.printer_profiles.load_profiles_isolated",
                  return_value=([profile], {})), \
            patch.object(printer_collector, "create_printer_session",
                         return_value=Session()):
        result = printer_collector.collect_printer_data(
            [printer], {"auth": {}}, collect_maintenance=collect_maintenance)[0]
    return result, calls


class FonteManutencaoTests(unittest.TestCase):
    def test_seed_brother_usa_manutencao(self):
        self.assertEqual("maintenance", consumables_source(initial_profile_seed()))

    def test_coleta_extrai_percentuais_da_manutencao_sem_requisicao_extra(self):
        result, calls = collect(initial_profile_seed())
        self.assertEqual("online", result["status"], result)
        levels = {t["name"]: t["level"] for t in result["toners"]}
        self.assertEqual({"Toner": 42.0, "Drum Unit": 75.0, "Fuser Unit": 66.0}, levels)
        self.assertTrue(all(t["source"] == "maintenance" for t in result["toners"]))
        # home + manutenção: nenhuma busca a mais pela fonte nova
        self.assertEqual(2, len(calls), calls)
        readings = extract_consumables(result)
        self.assertEqual(3, len(readings))  # sem duplicar toner/manutenção
        self.assertTrue(all(r["source"] == "maintenance" for r in readings))

    def test_manutencao_sem_percentual_nao_apaga_nivel_da_home(self):
        # Tanque: manutenção só tem contador, nenhum %; nível lido na
        # home não pode ser apagado pela fonte declarada vazia.
        home = ('<div id="moni_data"><span class="moni">Pronta</span></div>'
                '<div class="tonerremain"><img alt="Black" height="31">'
                '</div>'
                '<a href="/general/information.html?kind=item">'
                'Maintenance</a>')
        maintenance = """
<div id="pageContents">
 <h3>Device Status</h3>
 <dl class="items"><dt>Page Counter</dt><dd>12345</dd></dl>
</div>"""
        result, _ = collect(initial_profile_seed(), home=home,
                            maintenance=maintenance)
        self.assertEqual("online", result["status"], result)
        levels = {t["name"]: t["level"] for t in result["toners"]}
        self.assertEqual({"Black"}, set(levels))
        self.assertGreater(levels["Black"], 0)

    def test_home_continua_padrao_e_compativel(self):
        profile = initial_profile_seed()
        del profile["consumablesSource"]
        validate_profiles({"schemaVersion": 1, "manufacturers": [profile]})
        self.assertEqual("home", profile["consumablesSource"])

    def test_fonte_invalida_e_manutencao_desativada_sao_erro(self):
        profile = initial_profile_seed()
        profile["consumablesSource"] = "snmp"
        with self.assertRaises(ValueError):
            validate_profiles({"schemaVersion": 1, "manufacturers": [profile]})
        profile = initial_profile_seed()
        profile["selectors"]["maintenance"] = {"enabled": False}
        with self.assertRaises(ValueError):
            validate_profiles({"schemaVersion": 1, "manufacturers": [profile]})

    def test_seletores_home_de_nivel_dispensaveis_com_manutencao(self):
        profile = initial_profile_seed()
        home = profile["selectors"]["home"]
        for field in ("tonerItems", "levelCandidates", "tonerImage", "tonerName",
                      "levelAttribute", "levelStylePattern"):
            home[field] = ""
        home["levelMaximum"] = 0
        home["nameAttributes"] = []
        validate_profiles({"schemaVersion": 1, "manufacturers": [profile]})
        result, _ = collect(profile)
        self.assertEqual(3, len(result["toners"]), result)

    def test_csv_roundtrip_preserva_fonte(self):
        profile = initial_profile_seed()
        parsed = parse_profiles_csv(profile_to_csv(profile))[0]
        self.assertEqual("maintenance", parsed["consumablesSource"])
        self.assertIn("consumablesSource", profile_to_csv(profile))

    def test_html_real_de_manutencao_sem_percentual_nao_inventa_nivel(self):
        # impressora.html real (tanque de tinta): manutenção tem contador,
        # nenhum % — ausência continua ausência, nunca zero.
        html = Path.home().joinpath(
            "workspace/user/files/impressora.html")
        if not html.is_file():
            self.skipTest("HTML real não disponível nesta cópia")
        profile = initial_profile_seed()
        extracted = extract_profile(
            profile, BeautifulSoup(html.read_text(errors="replace"), "html.parser"))
        self.assertEqual([], maintenance_toners(extracted["maintenance"]))


if __name__ == "__main__":
    unittest.main()
