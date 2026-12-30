"""Achados medios da revisao 2026-12-22: offline/stale, sonda,
legado divergente, alias, latest corrompido, credencial e UI."""

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from printers44 import ping_checker, printer_collector
from printers44.app_services import display_status, enrich_snapshot
from printers44.consumables_collector import _merge_fast_sample
from printers44.history_storage import (
    _recovered_maintenance, last_known_consumables,
    read_latest_snapshots, write_latest_snapshots)
from printers44.home_summary import (
    _fleet_status, _lowest_consumables, _printer_dashboard_state)
from printers44.printer_connection import sanitized_base_url

ROOT = Path(__file__).resolve().parent.parent
SECRET_URL = "http://usuario:segredo-sintetico@192.0.2.10:8080/admin"


class MergeFastSampleTests(unittest.TestCase):
    def _previous(self):
        return {"serial": "SYN-1", "status": "online",
                "lastUpdate": "2026-12-22 10:00:00",
                "lastSuccessAt": "2026-12-22 10:00:00",
                "monitorStatus": "Pronta",
                "toners": [{"name": "Black", "level": 75}],
                "maintenance": {"sections": [{
                    "kind": "consumables",
                    "items": [{"label": "Toner", "percentage": 75}]}],
                    "errorHistory": []}}

    def test_offline_preserves_like_error(self):
        for status in ("offline", "error"):
            merged = _merge_fast_sample(self._previous(), {
                "serial": "SYN-1", "status": status,
                "errorKind": "offline" if status == "offline" else "http",
                "consumablesStale": False, "toners": [],
                "monitorStatus": None,
                "maintenance": {"sections": [], "errorHistory": []}})
            self.assertEqual(merged["toners"][0]["level"], 75, status)
            self.assertEqual(merged["deviceMonitorStatus"], "Pronta", status)
            self.assertTrue(merged["consumablesStale"], status)
            self.assertEqual(merged["consumablesStaleSince"],
                             "2026-12-22 10:00:00", status)

    def test_offline_without_previous_is_not_stale(self):
        merged = _merge_fast_sample(None, {
            "serial": "SYN-1", "status": "offline", "toners": [],
            "maintenance": {"sections": [], "errorHistory": []}})
        self.assertFalse(merged["consumablesStale"])
        self.assertIsNone(merged["consumablesStaleSince"])


class ProbeInvalidPortTests(unittest.TestCase):
    def test_invalid_port_is_no_probe_without_exception(self):
        for url in ("http://192.0.2.10:99999", "http://192.0.2.10:abc",
                    "http://192.0.2.10:0", "http://[::1"):
            result = ping_checker.probe_reachability(url, ip="192.0.2.10")
            self.assertFalse(result["reachable"], url)
            self.assertEqual(result["method"], "none", url)


class LegacyOfflineDivergenceTests(unittest.TestCase):
    def _legacy(self, status="alerta"):
        return {"serial": "SYN-1", "name": "Sintetica", "status": status,
                "errorKind": "connection",
                "errorMessage": "Nao foi possivel conectar.",
                "monitorStatus": "Papel preso",
                "lastUpdate": "2026-12-22T17:00:00-03:00",
                "lastSuccessAt": "2026-12-22 10:00:00",
                "operationalState": {
                    "kind": "critical", "detail": "Toner esgotado",
                    "monitorAlert": True,
                    "lowSupplies": [{"name": "Toner", "percentage": 5}],
                    "emptySupplies": [{"name": "Toner", "percentage": 0}]},
                "toners": [{"name": "Black", "level": 5}]}

    def test_panel_home_and_fleet_agree_offline(self):
        for status in ("online", "alerta"):
            snapshot = self._legacy(status)
            self.assertEqual(display_status(snapshot), "offline")
            enriched = enrich_snapshot(snapshot)
            self.assertEqual(enriched["displayStatus"], "offline")
            self.assertEqual(enriched["operationalState"]["kind"], "offline")
            self.assertEqual(enriched["operationalState"]["lowSupplies"], [])
            self.assertEqual(enriched["operationalState"]["emptySupplies"], [])
            self.assertTrue(enriched["consumablesStale"])
            kind, _ = _printer_dashboard_state({}, snapshot)
            self.assertEqual(kind, "offline")
            fleet = _fleet_status([{}], [snapshot])
            self.assertEqual(fleet["noResponse"], 1)
            self.assertEqual(fleet["critical"], 0)
            self.assertEqual(fleet["alert"], 0)
            self.assertEqual(fleet["operating"], 0)

    def test_home_stale_does_not_count_purchase_from_old_data(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            folder = root / "data" / "history" / "printers" / "SYN-1"
            folder.mkdir(parents=True)
            (folder / "latest.json").write_text(json.dumps(self._legacy()))
            (folder / "consumables_analysis.json").write_text(json.dumps({
                "printer": "Sintetica",
                "calculatedAt": "2026-12-22T10:00:00-03:00",
                "consumables": [{
                    "key": "black", "name": "Black", "type": "toner",
                    "currentLevel": 5,
                    "levelAt": "2026-12-22T10:00:00-03:00",
                    "procurementStatus": "purchase_recommended"}]}))
            entries, toners, fresh, count, purchase, critical, items = \
                _lowest_consumables(root, [{"serial": "SYN-1",
                                            "name": "Sintetica"}])
            self.assertEqual(purchase, 0)
            self.assertEqual(critical, 0)
            self.assertEqual(fresh, 0)
            self.assertTrue(toners[0]["stale"])
            self.assertEqual(toners[0]["tone"], "muted")

    def test_write_preserves_stale_for_legacy_offline(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            history = root / "data" / "history"
            history.mkdir(parents=True)
            (history / "index.json").write_text(json.dumps({"printers": [{
                "serial": "SYN-1",
                "snapshotFile": "printers/SYN-1/latest.json"}]}))
            write_latest_snapshots([{
                "serial": "SYN-1", "status": "online",
                "lastUpdate": "2026-12-22 10:00:00",
                "toners": [{"name": "Black", "level": 75}],
                "maintenance": {"sections": [], "errorHistory": []}}],
                root=root)
            legacy = {**self._legacy("online"), "toners": [],
                      "maintenance": {"sections": [], "errorHistory": []}}
            write_latest_snapshots([legacy], root=root)
            saved = read_latest_snapshots(root=root)[0]
            self.assertEqual(saved["toners"][0]["level"], 75)
            self.assertTrue(saved["consumablesStale"])


class AliasDedupeTests(unittest.TestCase):
    def test_last_known_keeps_most_recent_alias(self):
        with tempfile.TemporaryDirectory() as temporary:
            readings = (Path(temporary) / "data" / "history" / "printers"
                        / "SYN-9" / "readings")
            readings.mkdir(parents=True)
            for key, name, level, when in (
                    ("black", "Black", 80, "2026-12-20T10:00:00-03:00"),
                    ("toner", "Toner", 30, "2026-12-22T10:00:00-03:00"),
                    ("drumunit", "Drum Unit", 60, "2026-12-22T10:00:00-03:00")):
                (readings / f"{key}.json").write_text(json.dumps({
                    "consumable": {"key": key, "name": name},
                    "observations": [{"key": key, "name": name,
                                      "level": level, "collectedAt": when}]}))
            recovered = last_known_consumables("SYN-9", root=temporary)
            levels = {item["name"]: item["level"] for item in recovered}
            self.assertEqual(levels, {"Toner": 30.0, "Drum Unit": 60.0})
            items = _recovered_maintenance([
                {"key": "black", "name": "Black", "level": 80.0,
                 "collectedAt": "2026-12-20T10:00:00-03:00"},
                {"key": "toner", "name": "Toner", "level": 30.0,
                 "collectedAt": "2026-12-22T10:00:00-03:00"},
            ])["sections"][0]["items"]
            self.assertEqual(items, [{"label": "Toner", "percentage": 30.0,
                                      "value": "30%"}])


class CorruptLatestTests(unittest.TestCase):
    def test_write_heals_corrupt_or_non_dict_latest(self):
        # v5: JSON legado corrompido é quarentena + falha fechada;
        # nada é apagado nem o serviço sobe perdendo dado em silêncio.
        from printers44.storage import StorageMigrationError
        for payload in ("{corrompido", "[1, 2]", '"texto"', "42"):
            with tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                folder = root / "data" / "history" / "printers" / "SYN-1"
                folder.mkdir(parents=True)
                (folder / "latest.json").write_text(payload)
                (folder / "printer.json").write_text("{corrompido")
                (root / "data" / "history" / "index.json").write_text(
                    json.dumps({"printers": [{
                        "serial": "SYN-1",
                        "snapshotFile": "printers/SYN-1/latest.json"}]}))
                with self.assertRaises(StorageMigrationError, msg=payload):
                    write_latest_snapshots([{
                        "serial": "SYN-1", "status": "online",
                        "lastUpdate": "2026-12-22 10:00:00",
                        "toners": [{"name": "Black", "level": 75}],
                        "maintenance": {"sections": [], "errorHistory": []}}],
                        root=root)
                self.assertTrue((folder / "latest.json").exists(), payload)


class CredentialUrlTests(unittest.TestCase):
    def test_sanitized_strips_credentials_and_invalid(self):
        self.assertEqual(sanitized_base_url(SECRET_URL),
                         "http://192.0.2.10:8080/admin")
        self.assertEqual(sanitized_base_url("ftp://192.0.2.10"), "")
        self.assertEqual(sanitized_base_url("http://192.0.2.10:99999"), "")
        self.assertEqual(sanitized_base_url(""), "")

    def test_collect_one_profile_error_never_keeps_credentials(self):
        info = printer_collector._collect_one(
            {"serial": "SYN-1", "ip": "192.0.2.10", "baseUrl": SECRET_URL},
            0, {}, {}, {}, None, None, True, None)
        self.assertNotIn("segredo-sintetico", json.dumps(info))
        self.assertEqual(info["baseUrl"], "http://192.0.2.10:8080/admin")

    def test_deadline_fallback_never_keeps_credentials(self):
        from printers44.collection_pipeline import CollectionSettings
        from printers44.policy import default_policy
        printer = {"serial": "SYN-1", "ip": "192.0.2.10",
                   "baseUrl": SECRET_URL}
        with mock.patch("printers44.printer_profiles.load_profiles",
                        return_value=[]), \
                mock.patch.object(printer_collector, "collect_fleet",
                                  return_value=[("timeout", printer)]), \
                mock.patch.object(printer_collector, "probe_reachability",
                                  return_value={"reachable": False,
                                                "method": "none"}):
            collected = printer_collector.collect_printer_data(
                [printer], {}, policy=default_policy(),
                settings=CollectionSettings())
        self.assertNotIn("segredo-sintetico", json.dumps(collected))
        self.assertEqual(collected[0]["baseUrl"],
                         "http://192.0.2.10:8080/admin")

    def test_enrich_never_exposes_legacy_credentials(self):
        enriched = enrich_snapshot({"status": "online", "baseUrl": SECRET_URL,
                                    "toners": [{"name": "Black",
                                                "level": 75}]})
        self.assertNotIn("segredo-sintetico", json.dumps(enriched))


class UiTests(unittest.TestCase):
    def test_toast_cap_and_below_modal(self):
        dashboard = (ROOT / "web" / "printer_dashboard.html").read_text(
            encoding="utf-8")
        self.assertIn("const MAX_TOASTS = 3;", dashboard)
        self.assertIn("toastContainer.children.length >= MAX_TOASTS",
                      dashboard)
        self.assertIn("removeChild(toastContainer.firstElementChild)",
                      dashboard)
        theme = (ROOT / "web" / "app_theme.css").read_text(encoding="utf-8")
        toast_block = theme.split(".toast-container{")[1].split("}")[0]
        self.assertIn("z-index: 900", toast_block)
        modal_block = theme.split(".modal{")[1].split("}")[0]
        self.assertIn("z-index: 1000", modal_block)

    def test_eco_money_never_wraps_mid_number(self):
        eco = (ROOT / "web" / "eco_dashboard.html").read_text(encoding="utf-8")
        metric = eco.split(".eco-metric strong{")[1].split("}")[0]
        self.assertIn("white-space:nowrap", metric)
        self.assertNotIn("overflow-wrap:anywhere", metric)
        self.assertIn("clamp(1rem,5vw,1.35rem)", eco)


if __name__ == "__main__":
    unittest.main()
