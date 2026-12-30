"""5.2.0: arrastar linhas/colunas, ECO sem removidas, exclusão
definitiva e notificação offline habilitada com impressora já offline."""

import sqlite3
import tempfile
import unittest
from pathlib import Path

from printers44.app_services import (
    delete_printer_permanently, get_eco_payload, reorder_printers)
from printers44.canonical_store import CanonicalStore, SCHEMA_VERSION
from printers44.chatseguro_notifications import (
    default_config, detect_events, notify_transitions, save_config,
    validate_config)
from printers44.storage import open_store

ROOT = Path(__file__).resolve().parents[1]


def seed(root, serials=("AAA", "BBB", "CCC")):
    with open_store(root) as store:
        for serial in serials:
            store.upsert_printer_record(
                {"serial": serial, "name": f"Imp {serial}",
                 "manufacturer": "brother"}, active=True)
    return root


class SchemaOrderTests(unittest.TestCase):
    def test_migracao_schema4_preserva_dados_e_ordem_por_id(self):
        with tempfile.TemporaryDirectory() as temporary:
            db = Path(temporary) / "old.sqlite3"
            conn = sqlite3.connect(db)
            conn.execute(
                "CREATE TABLE schema_migrations (version INTEGER PRIMARY KEY,"
                " applied_at TEXT NOT NULL)")
            for version in (1, 2, 3):
                conn.execute("INSERT INTO schema_migrations VALUES (?, 'x')",
                             (version,))
            conn.execute(
                "CREATE TABLE printer (id INTEGER PRIMARY KEY, serial TEXT,"
                " name TEXT, short_name TEXT DEFAULT '', model TEXT DEFAULT '',"
                " profile_id TEXT, location TEXT DEFAULT '',"
                " node_name TEXT DEFAULT '', asset_tag TEXT DEFAULT '',"
                " mac_address TEXT DEFAULT '', ip TEXT DEFAULT '',"
                " base_url TEXT DEFAULT '', maintenance_path TEXT DEFAULT '',"
                " maintenance_auth_required INTEGER DEFAULT 0,"
                " printer_pool_id TEXT DEFAULT '',"
                " printer_pool_name TEXT DEFAULT '', active INTEGER DEFAULT 1,"
                " extra_json TEXT DEFAULT '{}')")
            conn.execute("INSERT INTO printer (id, serial, name) VALUES"
                         " (7, 'ZZZ', 'Z'), (3, 'AAA', 'A')")
            conn.execute("PRAGMA user_version = 3")
            conn.commit()
            conn.close()
            with CanonicalStore(db) as store:
                self.assertEqual(store.schema_version, SCHEMA_VERSION)
                self.assertEqual(SCHEMA_VERSION, 4)
                self.assertEqual(
                    [(p.serial, p.display_order) for p in store.list_printers()],
                    [("AAA", 3), ("ZZZ", 7)])

    def test_ordem_salva_lida_e_nova_no_fim(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = seed(Path(temporary))
            result = reorder_printers(["CCC", "AAA"], root)
            self.assertEqual(result["order"], ["CCC", "AAA", "BBB"])
            with open_store(root) as store:
                self.assertEqual(
                    [p.serial for p in store.list_printers()],
                    ["CCC", "AAA", "BBB"])
                store.upsert_printer_record(
                    {"serial": "DDD", "name": "Nova"}, active=True)
                self.assertEqual(
                    [p.serial for p in store.list_printers()],
                    ["CCC", "AAA", "BBB", "DDD"])
            with self.assertRaises(ValueError):
                reorder_printers(["CCC", "CCC"], root)
            with self.assertRaises(ValueError):
                reorder_printers(["NOPE"], root)


class EcoAndDeleteTests(unittest.TestCase):
    def test_eco_so_impressoras_ativas(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = seed(Path(temporary))
            with open_store(root) as store:
                store.set_printer_active("BBB", False)
            serials = [p["serial"] for p in get_eco_payload(root)["printers"]]
            self.assertEqual(serials, ["AAA", "CCC"])

    def test_exclusao_definitiva_remove_tudo_so_dela(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = seed(Path(temporary))
            with open_store(root) as store:
                for serial in ("AAA", "BBB"):
                    printer = store.get_printer_by_serial(serial)
                    store.insert_observation_dict(printer.id, {
                        "consumableKey": "black", "level": 50,
                        "collectedAt": "2026-12-30T10:00:00-03:00"})
                    store.put_derived_state(
                        "printer_snapshot", {"serial": serial}, scope=serial)
                # Compra usada pela BBB: preservada, vínculo limpo.
                pool = store._conn.execute(
                    "INSERT INTO stock_pool (consumable_key) VALUES ('black')"
                ).lastrowid
                bbb = store.get_printer_by_serial("BBB")
                store._conn.execute(
                    "INSERT INTO stock_unit (unit_id, pool_id,"
                    " amount_paid_cents, purchase_date, status,"
                    " used_by_printer_id, used_by_serial)"
                    " VALUES ('u1', ?, 1000, '2026-12-01', 'used', ?, 'BBB')",
                    (pool, bbb.id))
            with self.assertRaises(ValueError):
                delete_printer_permanently("BBB", "ERRADO", root)
            result = delete_printer_permanently("BBB", "bbb", root)
            self.assertTrue(result["deleted"])
            self.assertEqual(result["removed"]["observation"], 1)
            with open_store(root) as store:
                self.assertEqual(
                    [p.serial for p in store.list_printers()], ["AAA", "CCC"])
                self.assertIsNone(store.get_derived_state(
                    "printer_snapshot", "BBB"))
                self.assertIsNotNone(store.get_derived_state(
                    "printer_snapshot", "AAA"))
                unit = store._conn.execute(
                    "SELECT status, used_by_printer_id, used_by_serial"
                    " FROM stock_unit WHERE unit_id = 'u1'").fetchone()
                self.assertEqual(tuple(unit), ("used", None, ""))
                aaa = store.get_printer_by_serial("AAA")
                self.assertEqual(len(store.observations_for(aaa.id)), 1)

    def test_rota_exclusao_admin_only_e_reorder(self):
        routes = (ROOT / "printers44" / "app_routes.py").read_text("utf-8")
        self.assertIn("/api/printers/delete-permanent", routes)
        self.assertIn('session["role"] != "admin"', routes)
        self.assertIn("/api/printers/reorder", routes)
        # Escrita genérica já exige técnico/admin (viewer barrado).
        self.assertIn('session["role"] not in {"technician", "admin"}', routes)


class ChatSeguroOfflineTests(unittest.TestCase):
    def _cfg(self, offline=True, after=2):
        return validate_config({
            **default_config(), "enabled": True,
            "senderJid": "printers@empresa.com",
            "recipients": ["ti@empresa.com"],
            "events": {"critico": True, "error": True,
                       "offline": offline, "recovery": True},
            "offlineAfterCollections": after})

    def _snap(self, status):
        return {"serial": "S1", "name": "PCP", "location": "Produção",
                "status": status,
                "toners": [{"name": "Black", "level": 80}]}

    def test_habilitar_offline_com_impressora_ja_offline_dispara_uma_vez(self):
        # Cenário do Felipe: offline desligado, impressora cai e fica
        # offline por muitas coletas; habilitar depois precisa disparar.
        cfg_off = self._cfg(offline=False)
        _, state = detect_events([self._snap("online")], {}, cfg_off)
        for _ in range(5):
            events, state = detect_events([self._snap("offline")], state, cfg_off)
            self.assertEqual(events, [])
        cfg_on = self._cfg(offline=True)
        events, state = detect_events([self._snap("offline")], state, cfg_on)
        self.assertEqual([e["status"] for e in events], ["offline"])
        events, state = detect_events([self._snap("offline")], state, cfg_on)
        self.assertEqual(events, [])  # não repete
        events, state = detect_events([self._snap("online")], state, cfg_on)
        self.assertEqual([e["status"] for e in events], ["recovery"])

    def test_baseline_offline_limiar_1_e_restart_persistido(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            save_config(root, self._cfg(offline=True, after=1))

            class Fake:
                def __init__(self):
                    self.sent = []

                def send(self, recipient, message):
                    self.sent.append((recipient, message))
                    return "1"

            fake = Fake()
            # Primeira observação já offline: baseline silenciosa.
            notify_transitions(root, [self._snap("offline")], client=fake)
            self.assertEqual(fake.sent, [])
            # Volta e cai de novo (estado persistido no banco = restart
            # no meio não perde a transição): dispara.
            notify_transitions(root, [self._snap("online")], client=fake)
            result = notify_transitions(root, [self._snap("offline")],
                                        client=fake)
            self.assertEqual(result["events"], 1)
            self.assertIn("Offline", fake.sent[-1][1])


class FrontendTests(unittest.TestCase):
    def test_arrastar_presente(self):
        columns = (ROOT / "web" / "table_columns.js").read_text("utf-8")
        for marker in ("column-draggable", "column-drop-before",
                       "enableHeaderDrag", "Alt"):
            self.assertIn(marker, columns)
        dashboard = (ROOT / "web" / "printer_dashboard.html").read_text("utf-8")
        for marker in ("printer-row-handle", "/api/printers/reorder",
                       "row-drop-before", "fa-bars"):
            self.assertIn(marker, dashboard)
        panel = (ROOT / "web" / "panel_management.js").read_text("utf-8")
        for marker in ("Excluir definitivamente", "confirmSerial",
                       "/api/printers/delete-permanent", "Remover da frota"):
            self.assertIn(marker, panel)
        css = (ROOT / "web" / "app_theme.css").read_text("utf-8")
        self.assertIn(".columns-dialog", css)
        self.assertIn("th.column-drop-after", css)


if __name__ == "__main__":
    unittest.main()
