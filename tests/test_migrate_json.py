"""Fase 2: migração JSON legado -> SQLite, com fixture sintética completa."""

import json
import tempfile
import unittest
from pathlib import Path

from printers44.canonical_store import CanonicalStore, canonical_db_path
from printers44.migrate_json import dry_run, export_json, migrate


def _write(root: Path, rel: str, data) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, str):
        path.write_text(data, encoding="utf-8")
    else:
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def build_legacy_root(root: Path) -> Path:
    _write(root, "config/printer_selectors.json", {
        "schemaVersion": 1,
        "manufacturers": [{"id": "acme", "name": "Acme",
                           "selectors": {"home": {}, "login": {}, "maintenance": {}}}]})
    _write(root, "config/printer_data.json", [
        {"id": 1, "name": "Impressora Um", "shortName": "Um", "serial": "SYN-001",
         "model": "Modelo X", "manufacturer": "acme", "location": "Sala 1",
         "nodeName": "Impressora Um", "ip": "192.0.2.10",
         "baseUrl": "http://192.0.2.10", "maintenancePath": "",
         "maintenanceAuthRequired": True, "printerPoolId": "pool-a",
         "printerPoolName": "Pool A"},
        {"id": 2, "name": "Impressora Dois", "serial": "SYN/002", "model": "Modelo X",
         "manufacturer": "acme", "ip": "192.0.2.11"},
        # slug igual ao de SYN/002, id duplicado e fabricante sem perfil
        {"id": 2, "name": "Impressora Três", "serial": "SYN.002", "model": "Modelo Y",
         "manufacturer": "sem-perfil", "ip": "192.0.2.12"},
        # serial duplicado: colisão, mantido o primeiro
        {"id": 3, "name": "Clone", "serial": "syn-001", "model": "Modelo X",
         "manufacturer": "acme", "ip": "192.0.2.13"},
    ])
    _write(root, "config/service_config.json",
           {"collectionIntervalMinutes": 60, "webHost": "127.0.0.1", "webPort": 8964})
    _write(root, "config/access_config.json",
           {"ldapEnabled": False, "ldapBindPassword": "SEGREDO-NAO-MIGRAR"})
    _write(root, "config/printer_credentials.txt", "CIFRADO-SINTETICO-NAO-LER")
    _write(root, "data/inventory/printer_pools.json", {
        "schemaVersion": 1,
        "pools": [{"id": "pool-a", "name": "Pool A",
                   "printerSerials": ["SYN-001", "FANTASMA-1"]}]})
    _write(root, "data/history/printers/SYN_001/printer.json",
           {"id": 1, "serial": "SYN-001", "name": "Impressora Um", "model": "Modelo X"})
    _write(root, "data/history/printers/SYN_001/readings/toner_preto.json", {
        "schemaVersion": 1,
        "printer": {"id": 1, "serial": "SYN-001"},
        "consumable": {"key": "toner_preto", "name": "Toner Preto"},
        "observations": [
            {"runId": "run-1", "collectedAt": "2026-12-20T10:00:00-03:00",
             "serial": "SYN-001", "key": "toner_preto", "name": "Toner Preto",
             "level": 12, "pageCounter": 1000, "source": "toner"},
            {"runId": "run-2", "collectedAt": "2026-12-21T10:00:00-03:00",
             "serial": "SYN-001", "key": "toner_preto", "name": "Toner Preto",
             "level": 98, "pageCounter": 1100, "source": "toner"},
            {"runId": "run-2", "collectedAt": "2026-12-21T10:00:00-03:00",
             "serial": "SYN-001", "key": "toner_preto", "name": "Toner Preto",
             "level": 98, "pageCounter": 1100, "source": "toner"},
            {"runId": "run-3", "collectedAt": "2026-12-21T11:00:00-03:00",
             "serial": "SYN-001", "key": "toner_preto", "name": "Toner Preto",
             "level": 150, "pageCounter": 1101, "source": "toner"},
        ]})
    _write(root, "data/history/printers/SYN_001/readings/quebrado.json", "{isto nao e json")
    _write(root, "data/history/printers/SYN_001/replacements.json", {
        "schemaVersion": 1,
        "events": [
            {"eventId": "run-2|SYN-001|toner_preto", "type": "replacement_detected",
             "detectedAt": "2026-12-21T10:00:00-03:00", "serial": "SYN-001",
             "consumableKey": "toner_preto", "consumableName": "Toner Preto",
             "previousLevel": 12, "currentLevel": 98, "pageCounter": 1100,
             "pagesCycleStatus": "unknown",
             "pagesCalculationSource": "no_counter_baseline"},
            {"eventId": "manual:abc|SYN-001|toner_preto", "type": "replacement_registered",
             "detectedAt": "", "dateStatus": "unknown", "manualEntry": True,
             "registeredAt": "2026-12-21T12:00:00-03:00", "serial": "SYN-001",
             "consumableKey": "toner_preto", "consumableName": "Toner Preto"},
        ]})
    _write(root, "data/history/printers/SYN_001/latest.json",
           {"serial": "SYN-001", "status": "online", "lastUpdate": "2026-12-21T10:00:00-03:00"})
    _write(root, "data/history/printers/SYN_001/consumables_analysis.json",
           {"serial": "SYN-001", "calculatedAt": "2026-12-21T10:05:00-03:00", "items": []})
    # Histórico órfão: impressora fora do inventário, preservada inativa
    _write(root, "data/history/printers/ORFAO_9/printer.json",
           {"serial": "ORFAO-9", "name": "Antiga", "model": "Modelo Z"})
    _write(root, "data/history/printers/ORFAO_9/readings/cilindro.json", {
        "schemaVersion": 1, "printer": {"serial": "ORFAO-9"},
        "consumable": {"key": "cilindro", "name": "Cilindro"},
        "observations": [{"runId": "run-o1", "collectedAt": "2026-11-01T09:00:00-03:00",
                          "serial": "ORFAO-9", "key": "cilindro", "name": "Cilindro",
                          "level": 40, "pageCounter": 500, "source": "maintenance"}]})
    _write(root, "data/inventory/consumables/toner_preto/pool1.json", {
        "schemaVersion": 1, "poolId": "pool1", "consumableKey": "toner_preto",
        "consumableName": "Toner Preto", "brand": "Marca", "model": "SKU-1",
        "stockScopeType": "printer_pool", "targetPrinterPoolId": "pool-a",
        "targetPrinterPoolName": "Pool A", "compatiblePrinterModels": ["Modelo X"],
        "purchases": [
            {"id": "u1", "consumableKey": "toner_preto", "brand": "Marca",
             "model": "SKU-1", "amountPaid": 199.90, "purchaseDate": "2026-12-01",
             "stockStatus": "available"},
            {"id": "u2", "consumableKey": "toner_preto", "brand": "Marca",
             "model": "SKU-1", "amountPaid": 189.00, "purchaseDate": "2026-11-01",
             "stockStatus": "used", "usedAt": "2026-12-21",
             "usedByPrinterSerial": "SYN-001",
             "replacementEventId": "run-2|SYN-001|toner_preto",
             "stockMovementSource": "confirmed_replacement"},
            {"id": "u1", "consumableKey": "toner_preto", "brand": "Marca",
             "model": "SKU-1", "amountPaid": 199.90, "purchaseDate": "2026-12-01",
             "stockStatus": "available"},
            {"id": "u3", "consumableKey": "toner_preto", "brand": "Marca",
             "model": "SKU-1", "amountPaid": "caro", "purchaseDate": "2026-12-02",
             "stockStatus": "available"},
        ]})
    _write(root, "data/home_summary.json",
           {"schemaVersion": 1, "updatedAt": "2026-12-21T10:06:00-03:00", "printerCount": 3})
    return root


class MigrateJsonTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = build_legacy_root(Path(self.tmp.name) / "raiz")

    def tearDown(self):
        self.tmp.cleanup()

    def test_dry_run_reports_without_writing(self):
        report = dry_run(self.root)
        self.assertEqual(report["status"], "dry_run")
        self.assertFalse(canonical_db_path(self.root).exists())
        self.assertFalse((self.root / "data" / "archive").exists())
        counts = report["counts"]
        self.assertEqual(counts["profile"], 1)
        self.assertEqual(counts["printer"], 4)       # 3 ativas + 1 órfã inativa
        self.assertEqual(counts["observation"], 3)   # dup e nível 150 fora
        self.assertEqual(counts["replacement_event"], 2)
        self.assertEqual(counts["stock_unit"], 2)    # dup e preço inválido fora
        kinds = {c["kind"] for c in report["collisions"]}
        self.assertTrue({"serial", "slug", "printer_id"} <= kinds)
        self.assertTrue(any("quebrado.json" in q["source"] for q in report["quarantine"]))
        self.assertTrue(any("nível" in q["error"].lower() or "150" in q["error"]
                            for q in report["quarantine"]))
        self.assertTrue(report["orphans"])
        self.assertTrue(any(d["kind"] == "stock_unit" for d in report["duplicates"]))

    def test_migration_backup_counts_and_no_secrets(self):
        report = migrate(self.root)
        self.assertEqual(report["status"], "migrated")
        backup = Path(report["backupPath"])
        self.assertTrue((backup / "config" / "printer_data.json").is_file())
        self.assertTrue(report["contentHash"])
        with CanonicalStore.open_for_root(self.root) as store:
            counts = store.counts()
            self.assertEqual(counts["printer"], 4)
            self.assertEqual(counts["observation"], 3)
            self.assertEqual(counts["replacement_event"], 2)
            self.assertEqual(counts["stock_unit"], 2)
            self.assertGreaterEqual(counts["quarantine"], 2)
            printer = store.get_printer_by_serial("SYN-001")
            self.assertEqual(printer.short_name, "Um")
            self.assertTrue(printer.active)
            orphan = store.get_printer_by_serial("ORFAO-9")
            self.assertFalse(orphan.active)
            units = {u.unit_id: u for u in store.list_stock_units()}
            self.assertEqual(units["u1"].amount_paid_cents, 19990)
            self.assertEqual(units["u2"].used_by_printer_id, printer.id)
            catalog = {e.key: e for e in store.list_catalog()}
            self.assertEqual((catalog["toner_preto"].type, catalog["toner_preto"].color),
                             ("toner", "black"))
            self.assertEqual(catalog["cilindro"].type, "drum")
            self.assertNotIn("ldapBindPassword", store.get_setting("access"))
            self.assertEqual(store.get_policy().values["criticalLevel"], 10)
            refs = store.list_credential_refs()
            self.assertEqual([r.vault_ref for r in refs],
                             ["dpapi:config/printer_credentials.txt"])
            self.assertIsNotNone(store.migration_completed())
            events = {e.event_id: e for e in store.list_replacement_events()}
            manual = events["manual:abc|SYN-001|toner_preto"]
            self.assertIsNone(manual.detected_at)
            self.assertEqual(manual.date_status, "unknown")
        db_bytes = canonical_db_path(self.root).read_bytes()
        self.assertNotIn(b"SEGREDO-NAO-MIGRAR", db_bytes)
        self.assertNotIn(b"CIFRADO-SINTETICO-NAO-LER", db_bytes)

    def test_second_migration_is_noop_and_force_is_idempotent(self):
        first = migrate(self.root)
        second = migrate(self.root)
        self.assertEqual(second["status"], "already_migrated")
        forced = migrate(self.root, force=True)
        self.assertEqual(forced["status"], "migrated")
        with CanonicalStore.open_for_root(self.root) as store:
            counts = store.counts()
            self.assertEqual(counts["observation"], 3)
            self.assertEqual(counts["stock_unit"], 2)
            self.assertEqual(counts["printer"], 4)
        self.assertNotEqual(first["backupPath"], forced["backupPath"])

    def test_export_roundtrip_counts(self):
        migrate(self.root)
        out = Path(self.tmp.name) / "exportado"
        with CanonicalStore.open_for_root(self.root) as store:
            exported = export_json(store, out)
        self.assertEqual(exported["counts"]["printer"], 3)  # só ativas no inventário
        self.assertEqual(exported["counts"]["observation"], 3)
        self.assertEqual(exported["counts"]["stock_unit"], 2)
        self.assertTrue(exported["contentHash"])
        inventory = json.loads((out / "config" / "printer_data.json").read_text("utf-8"))
        self.assertEqual({p["serial"] for p in inventory},
                         {"SYN-001", "SYN/002", "SYN.002"})
        # Exportação é legível pela própria ferramenta (compatibilidade).
        report = dry_run(out)
        self.assertEqual(report["counts"]["observation"], 3)
        self.assertEqual(report["counts"]["replacement_event"], 2)
        self.assertEqual(report["counts"]["stock_unit"], 2)
        exported_text = (out / "config" / "access_config.json").read_text("utf-8")
        self.assertNotIn("SEGREDO-NAO-MIGRAR", exported_text)


if __name__ == "__main__":
    unittest.main()
