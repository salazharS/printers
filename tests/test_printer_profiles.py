import json
from pathlib import Path
import re
import tempfile
import unittest

from bs4 import BeautifulSoup

from printers44.printer_profiles import SELECTOR_FIELDS, extract_profile, load_profiles, validate_profiles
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
        self.assertEqual(49, result["toners"][0]["level"])
        self.assertEqual("consumables", result["maintenance"]["sections"][0]["kind"])
        self.assertEqual(42.0, result["maintenance"]["sections"][0]["items"][0]["percentage"])
        self.assertEqual("life_remaining", result["maintenance"]["sections"][0]["items"][0]["dataType"])
        self.assertEqual("page_counter", result["maintenance"]["sections"][1]["items"][0]["dataType"])
        self.assertEqual("1", result["maintenance"]["errorHistory"][0]["No."])
        sample = {"serial": "S", "model": "Brother Demo", "maintenance": result["maintenance"]}
        self.assertEqual(12345, extract_printer_info(sample)["pageCounter"])
        self.assertEqual(1, len(extract_consumables({**sample, "toners": result["toners"]})))

    def test_profile_rejects_invalid_css_and_duplicate_ids(self):
        payload = {"schemaVersion": 1, "manufacturers": [default_brother_profile()]}
        payload["manufacturers"][0]["selectors"]["home"]["tonerItems"] = "[broken"
        with self.assertRaises(ValueError):
            validate_profiles(payload)

        profile = default_brother_profile()
        with self.assertRaises(ValueError):
            validate_profiles({"schemaVersion": 1, "manufacturers": [profile, profile.copy()]})


if __name__ == "__main__":
    unittest.main()
