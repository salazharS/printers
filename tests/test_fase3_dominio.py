"""Fase 3: domínio sem adivinhação — catálogo/política/perfil como dado."""

import json
import tempfile
import unittest
from pathlib import Path

from bs4 import BeautifulSoup

from printers44.consumable_catalog import is_toner
from printers44.credential_resolution import resolve_printer_credential
from printers44.domain_types import Policy
from printers44.home_summary import build_summary
from printers44.operational_state import level_tone, monitor_is_alert, operational_state
from printers44.policy import default_policy, load_policy
from printers44.printer_profiles import extract_profile, load_profiles, validate_profiles
from printers44.register_printer import create_printer_record
from printers44.register_toner import monitored_consumables
from printers44.seeds import blank_profile_seed, initial_profile_seed
from printers44.toner_analyzer import classify_procurement_status


class CatalogoComoDadoTests(unittest.TestCase):
    def test_type_do_catalogo_manda_sobre_nome(self):
        # Nome sugere toner, type declarado diz drum: vale o dado.
        self.assertFalse(is_toner({"key": "toner x", "name": "Toner X", "type": "drum"}))
        self.assertTrue(is_toner({"key": "supply-1", "name": "Supply 1", "type": "toner"}))
        self.assertTrue(is_toner({"key": "supply-1", "name": "Supply 1"},
                                 catalog=[{"key": "supply-1", "type": "toner"}]))

    def test_sem_type_fallback_legado_por_nome(self):
        self.assertTrue(is_toner({"key": "black", "name": "Black"}))
        self.assertFalse(is_toner({"key": "drum unit", "name": "Drum Unit"}))

    def test_nao_brother_nao_recebe_itens_brother(self):
        with tempfile.TemporaryDirectory() as root:
            outra = monitored_consumables(root, {"serial": "S1", "manufacturer": "outra-marca"})
            self.assertEqual([], outra)
            sem_perfil = monitored_consumables(root, {"serial": "S2"})
            self.assertEqual([], sem_perfil)
            seed_id = initial_profile_seed()["id"]
            do_seed = monitored_consumables(root, {"serial": "S3", "manufacturer": seed_id})
            self.assertEqual(4, len(do_seed))
            self.assertTrue(all(item.get("type") for item in do_seed))

    def test_catalogo_declarado_no_perfil(self):
        with tempfile.TemporaryDirectory() as root:
            config = Path(root) / "config"
            config.mkdir()
            profile = blank_profile_seed()
            profile.update({"id": "acme", "name": "Acme",
                            "consumables": [{"key": "fuser-x", "name": "Fusor X", "type": "fusor"}]})
            (config / "printer_selectors.json").write_text(
                json.dumps({"schemaVersion": 1, "manufacturers": [profile]}), encoding="utf-8")
            items = monitored_consumables(root, {"serial": "S1", "manufacturer": "acme"})
            self.assertEqual([{"key": "fuser-x", "name": "Fusor X", "type": "fusor"}], items)


class PoliticaComoDadoTests(unittest.TestCase):
    def test_seed_reproduz_limiares_atuais(self):
        policy = default_policy()
        self.assertEqual((10, 10, 20, 20),
                         (policy.critical_level, policy.alert_level,
                          policy.non_toner_purchase_level, policy.toner_purchase_workdays))

    def test_policy_customizada_muda_classificacao(self):
        drum = {"key": "drum", "name": "Drum", "type": "drum"}
        self.assertEqual("ok", classify_procurement_status(drum, 30, 0, None))
        custom = Policy(values={"nonTonerPurchaseLevel": 40, "criticalLevel": 5})
        self.assertEqual("purchase_recommended",
                         classify_procurement_status(drum, 30, 0, None, custom))
        toner = {"key": "black", "name": "Black", "type": "toner"}
        self.assertEqual("ok", classify_procurement_status(toner, 50, 1, 15, Policy(
            values={"tonerPurchaseWorkdays": 10})))
        self.assertEqual("danger", level_tone(30, Policy(values={"alertLevel": 35})))
        self.assertEqual("ok", level_tone(30))

    def test_load_policy_arquivo_editavel_e_regional_eco(self):
        with tempfile.TemporaryDirectory() as root:
            config = Path(root) / "config"
            config.mkdir()
            (config / "policy.json").write_text(json.dumps({"values": {
                "alertLevel": 15,
                "regional": {"locale": "pt-PT", "currency": "EUR"},
                "ecoFactors": {"paperCostPerPage": 0.05}}}), encoding="utf-8")
            policy = load_policy(root)
            self.assertEqual(15, policy.alert_level)
            self.assertEqual(10, policy.critical_level)  # completado pelo seed
            self.assertEqual({"locale": "pt-PT", "currency": "EUR"}, policy.regional)
            self.assertEqual(0.05, policy.eco_factors["paperCostPerPage"])
            self.assertGreater(policy.eco_factors["waterLitersPerPage"], 0)


class EstadoOperacionalTests(unittest.TestCase):
    def test_estado_unico_com_policy_e_perfil(self):
        snapshot = {"status": "online", "monitorStatus": "Ready"}
        supplies = [{"name": "Black", "percentage": 8, "type": "toner"}]
        state = operational_state(snapshot, supplies, normal_status_pattern=r"^ready$")
        self.assertEqual("alert", state["kind"])
        self.assertFalse(state["monitorAlert"])
        custom = Policy(values={"alertLevel": 5})
        state = operational_state(snapshot, supplies, custom, r"^ready$")
        self.assertEqual("operating", state["kind"])
        self.assertTrue(monitor_is_alert("Papel preso", r"^ready$"))
        self.assertFalse(monitor_is_alert("Ready", r"^ready$"))

    def test_excecao_kit_do_coletor_via_policy(self):
        supplies = [{"name": "Kit X", "percentage": 5, "type": "kit"}]
        state = operational_state({"status": "online"}, supplies,
                                  apply_alert_exclusions=True)
        self.assertEqual("operating", state["kind"])
        state = operational_state({"status": "online"}, supplies)
        self.assertEqual("alert", state["kind"])


class CadastroComoDadoTests(unittest.TestCase):
    def test_short_name_preservado_no_cadastro(self):
        with tempfile.TemporaryDirectory() as root:
            load_profiles(root)  # semeia perfil inicial
            record = create_printer_record(
                {"name": "Setor Longo Demais", "shortName": "Curto", "serial": "S1",
                 "ip": "192.0.2.1", "manufacturer": initial_profile_seed()["id"]}, [], root)
            self.assertEqual("Curto", record["shortName"])

    def test_resumo_traz_short_name_policy_regional_eco(self):
        with tempfile.TemporaryDirectory() as root:
            root = Path(root)
            history = root / "data" / "history"
            (history / "printers" / "S1").mkdir(parents=True)
            (history / "printers" / "S1" / "latest.json").write_text(json.dumps(
                {"name": "Nome Longo", "serial": "S1", "status": "online",
                 "monitorStatus": "Pronta", "pageCounter": 10, "toners": []}), encoding="utf-8")
            (history / "index.json").write_text(json.dumps({"printers": [
                {"name": "Nome Longo", "shortName": "Curto", "serial": "S1",
                 "snapshotFile": "printers/S1/latest.json", "consumables": []}]}),
                encoding="utf-8")
            summary = build_summary(root)
            self.assertEqual("Curto", summary["productionByPrinter"][0]["shortName"])
            self.assertEqual("BRL", summary["regional"]["currency"])
            self.assertGreater(summary["ecoFactors"]["waterLitersPerPage"], 0)
            self.assertEqual(10, summary["policy"]["alertLevel"])


class PerfilComoDadoTests(unittest.TestCase):
    def test_seed_cria_primeiro_perfil_como_dado(self):
        with tempfile.TemporaryDirectory() as root:
            profiles = load_profiles(root)
            self.assertEqual(initial_profile_seed()["id"], profiles[0]["id"])
            self.assertFalse((Path(root) / "config" / "printer_selectors.json").exists())
            self.assertTrue((Path(root) / "data" / "printers.sqlite3").is_file())
            # Segunda leitura usa o banco (dado da instalação), não o seed.
            self.assertEqual(profiles, load_profiles(root))

    def test_perfil_em_branco_valido_sem_clone(self):
        payload = {"schemaVersion": 1, "manufacturers": [blank_profile_seed()]}
        validate_profiles(payload)

    def test_sem_login_manutencao_valida_e_extrai(self):
        profile = blank_profile_seed()
        profile["selectors"].pop("login")
        profile["selectors"].pop("maintenance")
        profile["family"] = "Família X"
        profile["modelPattern"] = r"^MX-\d+$"
        validate_profiles({"schemaVersion": 1, "manufacturers": [profile]})
        html = ('<div class="supply" data-level="42" data-name="Toner Preto"></div>'
                '<div id="status"><span class="status-text">Ready</span></div>')
        result = extract_profile(profile, BeautifulSoup(html, "html.parser"))
        self.assertEqual([("Toner Preto", 42)], [(i["name"], i["level"]) for i in result["toners"]])
        self.assertEqual("Ready", result["monitorStatus"])
        self.assertIsNone(result["maintenance"])

    def test_manutencao_sem_tabela_de_erros(self):
        profile = initial_profile_seed()
        profile["selectors"]["maintenance"].pop("errorTable")
        profile["selectors"]["maintenance"].pop("errorRows")
        profile["selectors"]["maintenance"].pop("errorCells")
        profile["selectors"]["maintenance"].pop("errorHeaderCells")
        validate_profiles({"schemaVersion": 1, "manufacturers": [profile]})
        result = extract_profile(profile, BeautifulSoup("<html></html>", "html.parser"))
        self.assertIsNone(result["maintenance"])


class CredencialEscopoTests(unittest.TestCase):
    def _reader(self, mapping):
        def read(path):
            return mapping.get(str(path), {})
        return read

    def test_precedencia_printer_profile_global(self):
        with tempfile.TemporaryDirectory() as root:
            from printers44.secret_storage import credential_scope_path
            paths = {
                "printer": credential_scope_path(root, "printer", "S1"),
                "profile": credential_scope_path(root, "profile", "acme"),
                "global": credential_scope_path(root, "global"),
            }
            for path in paths.values():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("cofre", encoding="utf-8")
            mapping = {str(paths["global"]): {"username": "g", "password": "global-pw"},
                       str(paths["profile"]): {"username": "p", "password": "profile-pw"},
                       str(paths["printer"]): {"username": "i", "password": "printer-pw"}}
            printer = {"serial": "S1", "manufacturer": "acme"}
            resolved = resolve_printer_credential(root, printer, reader=self._reader(mapping))
            self.assertEqual(("printer", "i"), (resolved["scope"], resolved["username"]))
            mapping[str(paths["printer"])] = {}
            resolved = resolve_printer_credential(root, printer, reader=self._reader(mapping))
            self.assertEqual("profile", resolved["scope"])
            mapping[str(paths["profile"])] = {}
            resolved = resolve_printer_credential(root, printer, reader=self._reader(mapping))
            self.assertEqual("global", resolved["scope"])


if __name__ == "__main__":
    unittest.main()
