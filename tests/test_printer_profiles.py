import json
from pathlib import Path
import re
import tempfile
import unittest

from bs4 import BeautifulSoup

from printers44.printer_profiles import SELECTOR_FIELDS, extract_profile, import_profiles_csv, load_profiles, parse_profiles_csv, profile_csv_template, profile_to_csv, save_profiles, select_all, select_one, split_selectors, validate_profiles
from printers44.seeds import initial_profile_seed as default_brother_profile
from printers44.printer_info_collector import extract_printer_info
from printers44.consumables_collector import extract_consumables
from printers44.ping_checker import monitor_status_is_alert


class PrinterProfileTests(unittest.TestCase):
    def setUp(self):
        # Fixture própria (gerada do seed de perfil); nada de config/ real.
        self.fixtures = Path(__file__).resolve().parent / "fixtures"
        self.payload = json.loads((self.fixtures / "printer_selectors.json").read_text(encoding="utf-8"))
        self.profile = self.payload["manufacturers"][0]

    def test_brother_profile_contains_all_configurable_selectors(self):
        selector_paths = {
            f"{section}.{field}"
            for section, values in self.profile["selectors"].items()
            for field, value in values.items()
            if isinstance(value, str) and value
        }
        expected_paths = {field[0] for field in SELECTOR_FIELDS}
        self.assertTrue(expected_paths.issubset(selector_paths))
        with tempfile.TemporaryDirectory() as root:
            config = Path(root) / "config"
            config.mkdir()
            (config / "printer_selectors.json").write_bytes(
                (self.fixtures / "printer_selectors.json").read_bytes())
            self.assertEqual("brother", load_profiles(root)[0]["id"])
        # Contrato editor x schema: todo campo configurável aparece no editor.
        editor = (Path(__file__).resolve().parents[1] / "web" / "settings_selectors.js").read_text(encoding="utf-8")
        editor_fields = set(re.findall(r"\['([\w.]+)'", editor))
        self.assertTrue(expected_paths.issubset(editor_fields))

    def test_brother_profile_extracts_supplies_monitor_maintenance_errors_and_counters(self):
        html = (self.fixtures / "brother_home.html").read_text(encoding="utf-8")
        result = extract_profile(self.profile, BeautifulSoup(html, "html.parser"))
        self.assertEqual("Pronta", result["monitorStatus"])
        self.assertFalse(monitor_status_is_alert(result["monitorStatus"], self.profile["selectors"]["home"]["normalMonitorStatusPattern"]))
        self.assertTrue(monitor_status_is_alert("Service Required", self.profile["selectors"]["home"]["normalMonitorStatusPattern"]))
        # Fonte do perfil brother é a manutenção, mas a home também é
        # extraída (fallback de tanque sem % na manutenção); quem
        # decide a fonte é o coletor, e o nível oficial (42%) vem da
        # seção Remaining Life.
        self.assertEqual([("Black", 49)],
                         [(i["name"], i["level"]) for i in result["toners"]])
        self.assertEqual("consumables", result["maintenance"]["sections"][0]["kind"])
        self.assertEqual(42.0, result["maintenance"]["sections"][0]["items"][0]["percentage"])
        self.assertEqual("life_remaining", result["maintenance"]["sections"][0]["items"][0]["dataType"])
        self.assertEqual("page_counter", result["maintenance"]["sections"][1]["items"][0]["dataType"])
        self.assertEqual("1", result["maintenance"]["errorHistory"][0]["No."])
        sample = {"serial": "S", "model": "Brother Demo", "maintenance": result["maintenance"]}
        self.assertEqual(12345, extract_printer_info(sample)["pageCounter"])
        from printers44.printer_profiles import maintenance_toners
        toners = maintenance_toners(result["maintenance"])
        self.assertEqual(42.0, toners[0]["level"])
        self.assertEqual(1, len(extract_consumables({**sample, "toners": toners})))

    def test_profile_rejects_invalid_css_and_duplicate_ids(self):
        payload = {"schemaVersion": 1, "manufacturers": [default_brother_profile()]}
        payload["manufacturers"][0]["selectors"]["home"]["tonerItems"] = "[broken"
        with self.assertRaises(ValueError):
            validate_profiles(payload)

        profile = default_brother_profile()
        with self.assertRaises(ValueError):
            validate_profiles({"schemaVersion": 1, "manufacturers": [profile, profile.copy()]})

    def test_seletores_multiplos_fallback_por_ponto_e_virgula(self):
        soup = BeautifulSoup('<div class="novo" title="a;b">x</div><span class="outro">y</span>', "html.parser")
        # Primeiro falha, segundo casa.
        self.assertEqual("x", select_one(soup, ".inexistente; .novo").get_text())
        self.assertEqual(1, len(select_all(soup, ".inexistente; .outro")))
        # Ambos falham = ausência, nunca zero/inventado.
        self.assertIsNone(select_one(soup, ".a; .b"))
        self.assertEqual([], select_all(soup, ".a; .b"))
        # ';' dentro de atributo entre aspas não separa.
        self.assertEqual(['[title="a;b"]'], split_selectors('[title="a;b"]'))
        self.assertEqual("x", select_one(soup, '[title="a;b"]; .outro').get_text())
        # Extração real: perfil com alternativa no campo principal.
        import copy
        profile = copy.deepcopy(self.profile)
        profile["consumablesSource"] = "home"
        profile["selectors"]["home"]["tonerItems"] = ".nao-existe; " + profile["selectors"]["home"]["tonerItems"]
        html = (self.fixtures / "brother_home.html").read_text(encoding="utf-8")
        self.assertEqual(49, extract_profile(profile, BeautifulSoup(html, "html.parser"))["toners"][0]["level"])
        # Validação: parte inválida e parte vazia rejeitam; antigo intacto valida.
        validate_profiles({"schemaVersion": 1, "manufacturers": [copy.deepcopy(self.profile)]})
        for bad in (".ok; [broken", ".ok;; .outro", "; .ok"):
            payload = {"schemaVersion": 1, "manufacturers": [copy.deepcopy(self.profile)]}
            payload["manufacturers"][0]["selectors"]["home"]["tonerItems"] = bad
            with self.assertRaises(ValueError, msg=bad):
                validate_profiles(payload)

    def test_csv_template_import_export_roundtrip_e_conflito(self):
        import copy
        # Template pensado para agents: instruções, header e exemplos;
        # importado como está, valida (login/manutenção ausentes).
        template = profile_csv_template()
        self.assertIn("# Printers - CSV de perfil", template)
        self.assertIn("profile_id,section,field,value,required,type,description,example", template)
        parsed = parse_profiles_csv(template)
        self.assertEqual("exemplo-fabricante", parsed[0]["id"])
        self.assertEqual({"enabled": False}, parsed[0]["selectors"]["login"])
        # Roundtrip export -> import preserva o perfil.
        original = copy.deepcopy(self.profile)
        esperado = copy.deepcopy(original)
        validate_profiles({"schemaVersion": 1, "manufacturers": [esperado]})
        # Opcional vazio vira ausente no CSV (path "" == sem path).
        if not esperado["selectors"]["maintenance"].get("path"):
            esperado["selectors"]["maintenance"].pop("path", None)
        self.assertEqual(esperado, parse_profiles_csv(profile_to_csv(original))[0])
        with tempfile.TemporaryDirectory() as root:
            config = Path(root) / "config"; config.mkdir()
            (config / "printer_selectors.json").write_text(
                json.dumps({"schemaVersion": 1, "manufacturers": [original]}), encoding="utf-8")
            # Conflito sem overwrite: erro e nada salvo.
            with self.assertRaisesRegex(ValueError, "já existente"):
                import_profiles_csv(profile_to_csv(original), root)
            # Com overwrite explícito: substitui.
            result = import_profiles_csv(profile_to_csv(original), root, overwrite=True)
            self.assertEqual([original["id"]], result["overwritten"])
            # Perfil novo entra sem tocar o existente.
            novo = parse_profiles_csv(template)[0]
            result = import_profiles_csv(profile_to_csv(novo), root)
            self.assertEqual(2, len(result["manufacturers"]))
        # Erro claro por linha/campo: desconhecido, duplicado, tipo inválido.
        for bad, trecho in (
            (template + "exemplo-fabricante,home,campoInventado,x,,,\n", "campo desconhecido"),
            (template + "exemplo-fabricante,home,tonerItems,.x,,,\n", "duplicado"),
            (template.replace(",100,", ",abc,"), "numérico inválido"),
            ("profile_id,section\n", "coluna obrigatória"),
        ):
            with self.assertRaisesRegex(ValueError, trecho):
                parse_profiles_csv(bad)

    def test_csv_bool_error_table_e_demais_campos(self):
        # Regressão (2026-12-22): manutenção ativa + errorTableEnabled=true
        # no CSV era rejeitado com "precisa ser texto" — a validação tratava
        # o booleano já convertido como seletor. Template padrão escondia o
        # bug porque maintenance.enabled=false descartava a seção.
        for raw, expected in (("true", True), ("false", False)):
            text = profile_csv_template().replace(
                "maintenance,enabled,false", "maintenance,enabled,true").replace(
                "maintenance,errorTableEnabled,true",
                f"maintenance,errorTableEnabled,{raw}")
            parsed = parse_profiles_csv(text)[0]
            value = parsed["selectors"]["maintenance"]["errorTableEnabled"]
            self.assertIs(value, expected)
            # Roundtrip export -> import preserva bool (export minúsculo).
            exported = profile_to_csv(parsed)
            self.assertIn(f"maintenance,errorTableEnabled,{raw},", exported)
            self.assertEqual(parsed, parse_profiles_csv(exported)[0])
        # Todos os bool do CSV: tlsVerify, login.enabled, maintenance.enabled.
        text = profile_csv_template().replace(
            "connection,tlsVerify,false", "connection,tlsVerify,true").replace(
            "login,enabled,false", "login,enabled,true").replace(
            "maintenance,enabled,false", "maintenance,enabled,true")
        parsed = parse_profiles_csv(text)[0]
        self.assertIs(parsed["connection"]["tlsVerify"], True)
        self.assertIs(parsed["selectors"]["login"]["enabled"], True)
        self.assertIs(parsed["selectors"]["maintenance"]["enabled"], True)
        self.assertIn("connection,tlsVerify,true,", profile_to_csv(parsed))
        self.assertEqual(parsed, parse_profiles_csv(profile_to_csv(parsed))[0])
        # Bool inválido continua erro claro; texto 'true/false' em JSON
        # manual normaliza para booleano na validação.
        import copy
        profile = copy.deepcopy(self.profile)
        profile["selectors"]["maintenance"]["errorTableEnabled"] = "false"
        validate_profiles({"schemaVersion": 1, "manufacturers": [profile]})
        self.assertIs(profile["selectors"]["maintenance"]["errorTableEnabled"], False)
        profile["selectors"]["maintenance"]["errorTableEnabled"] = "talvez"
        with self.assertRaisesRegex(ValueError, "errorTableEnabled.*booleano"):
            validate_profiles({"schemaVersion": 1, "manufacturers": [profile]})

    def test_save_and_import_overwrite_backup_previous_profiles(self):
        # Sobrescrever perfil nunca é irreversível (incidente 2026-12-22):
        # salvar pela tela e importar CSV com overwrite geram cópia datada
        # do arquivo anterior em config/backups/, com retenção.
        import copy
        with tempfile.TemporaryDirectory() as root:
            config = Path(root) / "config"
            config.mkdir()
            original = (self.fixtures / "printer_selectors.json").read_bytes()
            (config / "printer_selectors.json").write_bytes(original)
            changed = copy.deepcopy(self.payload)
            changed["manufacturers"][0]["name"] = "Brother Alterado"
            save_profiles(changed, root)
            from printers44.storage import get_document
            backups = get_document(root, "profileBackups", [])
            self.assertEqual(1, len(backups))
            self.assertEqual(backups[0][0]["id"], "brother")
            self.assertEqual(backups[0][0]["name"], "Brother")
            # Import com overwrite também preserva o estado anterior.
            import_profiles_csv(profile_to_csv(self.profile), root, overwrite=True)
            backups = get_document(root, "profileBackups", [])
            self.assertEqual(2, len(backups))
            self.assertIn("Brother Alterado", json.dumps(backups[1]))
            self.assertEqual("Brother", load_profiles(root)[0]["name"])


if __name__ == "__main__":
    unittest.main()
