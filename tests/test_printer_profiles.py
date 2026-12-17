import json
from pathlib import Path
import unittest

from bs4 import BeautifulSoup

from printers44.printer_profiles import SELECTOR_FIELDS, default_brother_profile, extract_profile, load_profiles, validate_profiles
from printers44.printer_info_collector import extract_printer_info
from printers44.consumables_collector import extract_consumables
from printers44.ping_checker import monitor_status_is_alert


class PrinterProfileTests(unittest.TestCase):
    def setUp(self):
        path = Path(__file__).resolve().parents[1] / "config" / "printer_selectors.json"
        self.payload = json.loads(path.read_text(encoding="utf-8"))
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
        self.assertEqual("brother", load_profiles()[0]["id"])
        editor = (Path(__file__).resolve().parents[1] / "web" / "settings_selectors.js").read_text(encoding="utf-8")
        for path, _, _ in SELECTOR_FIELDS:
            self.assertIn(f"['{path}'", editor)

    def test_brother_profile_extracts_supplies_monitor_maintenance_errors_and_counters(self):
        html = '''
        <div id="moni_data"><span class="moni">Pronta</span></div>
        <div class="tonerremain"><img alt="Black" height="28"></div>
        <main id="pageContents">
          <h3>Remaining Life</h3><dl><dt>Toner</dt><dd>2,500 pages</dd><dt>Life Remaining</dt><dd>42%</dd></dl>
          <h3>Total Pages Printed</h3><dl><dt>Total</dt><dd>12,345</dd></dl>
          <table class="list errorHistory"><tr><th>No.</th><th>Error</th><th>Page</th></tr><tr><td>1</td><td>Paper Jam</td><td>25</td></tr></table>
        </main>'''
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
