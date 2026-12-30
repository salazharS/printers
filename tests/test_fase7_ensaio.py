"""Fase 7: ensaio completo SINTÉTICO de migração, coleta, API e volta.

Nada aqui toca rede, serviço, executável ou dados reais: a raiz legada é
gerada em diretório temporário (multi-perfil, histórico, estoque, compras,
trocas, análise e home), a coleta usa sessão fake por IP e a API sobe em
127.0.0.1 com porta efêmera sobre a mesma raiz temporária.

Sequência ensaiada (roadmap, Fase 7): backup -> dry-run -> migração real ->
conferência por contagem/hash/saldos -> exportação JSON -> ciclo de coleta
simulado pelo pipeline real -> painéis via API. Depois, ensaio de volta:
restaurar o backup legado e conferir integridade; e rollback de arquivos
(backup datado -> troca -> falha forçada -> restaura), sem serviço/exe.
"""

import hashlib
import importlib.util
import json
import shutil
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch
from urllib.request import Request, urlopen

import requests

from printers44 import printer_collector
from printers44.canonical_store import CanonicalStore, canonical_db_path
from printers44.collection_pipeline import pending_stages
from printers44.migrate_json import dry_run, export_json, migrate

FIXTURES = Path(__file__).resolve().parent / "fixtures"
PROJECT_ROOT = Path(__file__).resolve().parent.parent


def _load_migrate_helpers():
    """Reusa _write de tests/test_migrate_json.py sem depender do pacote."""
    spec = importlib.util.spec_from_file_location(
        "test_migrate_json_helpers", Path(__file__).parent / "test_migrate_json.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_write = _load_migrate_helpers()._write


def _obs(run, when, serial, key, name, level, counter, source="toner"):
    return {"runId": run, "collectedAt": when, "serial": serial, "key": key,
            "name": name, "level": level, "pageCounter": counter, "source": source}


def _readings(root, folder, filename, serial, key, name, observations):
    _write(root, f"data/history/printers/{folder}/readings/{filename}", {
        "schemaVersion": 1, "printer": {"serial": serial},
        "consumable": {"key": key, "name": name}, "observations": observations})


def build_rich_legacy_root(root: Path) -> Path:
    """Raiz legada sintética rica e determinística (contagens no teste)."""
    brother = json.loads((FIXTURES / "printer_selectors.json").read_text("utf-8"))
    brother["manufacturers"][0]["consumablesSource"] = "home"  # cenário legado
    sintetico = json.loads((FIXTURES / "perfil_sintetico.json").read_text("utf-8"))
    _write(root, "config/printer_selectors.json", {
        "schemaVersion": 1,
        "manufacturers": brother["manufacturers"] + sintetico["manufacturers"]})
    printers = [
        {"id": 1, "name": "Sintética Um", "shortName": "Um", "serial": "SYN-101",
         "model": "Modelo B1", "manufacturer": "brother", "location": "Sala 1",
         "ip": "192.0.2.101", "baseUrl": "http://192.0.2.101",
         "maintenanceAuthRequired": False,
         "printerPoolId": "pool-a", "printerPoolName": "Pool A"},
        {"id": 2, "name": "Sintética Dois", "shortName": "Dois", "serial": "SYN-102",
         "model": "Modelo S1", "manufacturer": "sintetico", "location": "Sala 2",
         "ip": "192.0.2.102", "baseUrl": "http://192.0.2.102",
         "maintenanceAuthRequired": False,
         "printerPoolId": "pool-a", "printerPoolName": "Pool A"},
        {"id": 3, "name": "Sintética Três", "shortName": "Três", "serial": "SYN-103",
         "model": "Modelo B1", "manufacturer": "brother", "location": "Sala 3",
         "ip": "192.0.2.103", "baseUrl": "http://192.0.2.103",
         "maintenanceAuthRequired": False,
         "printerPoolId": "pool-b", "printerPoolName": "Pool B"},
        {"id": 4, "name": "Sintética Quatro", "shortName": "Quatro", "serial": "SYN-104",
         "model": "Modelo S2", "manufacturer": "sintetico", "location": "Sala 4",
         "ip": "192.0.2.104", "baseUrl": "http://192.0.2.104",
         "maintenanceAuthRequired": False},
    ]
    _write(root, "config/printer_data.json", printers)
    _write(root, "config/service_config.json",
           {"collectionIntervalMinutes": 60, "webHost": "127.0.0.1", "webPort": 8964})
    _write(root, "config/access_config.json",
           {"ldapEnabled": False, "ldapBindPassword": "SEGREDO-NAO-MIGRAR"})
    _write(root, "config/theme_config.json", {"preset": "printers"})
    _write(root, "config/printer_credentials.txt", "CIFRADO-SINTETICO-NAO-LER")
    _write(root, "config/ldap-bind.dpapi", "CIFRADO-SINTETICO-NAO-LER-2")
    _write(root, "data/inventory/printer_pools.json", {
        "schemaVersion": 1, "pools": [
            {"id": "pool-a", "name": "Pool A",
             "printerSerials": ["SYN-101", "SYN-102", "FANTASMA-1"]},
            {"id": "pool-b", "name": "Pool B", "printerSerials": ["SYN-103"]}]})

    # --- histórico: 15 observações válidas + dup + nível inválido + quebrado
    _readings(root, "SYN-101", "black.json", "SYN-101", "black", "Black", [
        _obs("run-a1", "2026-11-01T10:00:00-03:00", "SYN-101", "black", "Black", 80, 10000),
        _obs("run-a2", "2026-12-01T10:00:00-03:00", "SYN-101", "black", "Black", 55, 11000),
        _obs("run-a3", "2026-12-20T10:00:00-03:00", "SYN-101", "black", "Black", 12, 11800),
        _obs("run-a3", "2026-12-20T10:00:00-03:00", "SYN-101", "black", "Black", 12, 11800),
        _obs("run-a4", "2026-12-20T11:00:00-03:00", "SYN-101", "black", "Black", 150, 11801),
    ])
    _readings(root, "SYN-101", "cilindro.json", "SYN-101", "cilindro", "Cilindro", [
        _obs("run-a1", "2026-11-01T10:00:00-03:00", "SYN-101", "cilindro", "Cilindro", 70, 10000, "maintenance"),
        _obs("run-a3", "2026-12-20T10:00:00-03:00", "SYN-101", "cilindro", "Cilindro", 65, 11800, "maintenance"),
    ])
    _write(root, "data/history/printers/SYN-101/readings/quebrado.json", "{isto nao e json")
    _readings(root, "SYN-102", "toner_preto.json", "SYN-102", "toner_preto", "Toner Preto", [
        _obs("run-b1", "2026-11-05T10:00:00-03:00", "SYN-102", "toner_preto", "Toner Preto", 90, 20000),
        _obs("run-b2", "2026-12-05T10:00:00-03:00", "SYN-102", "toner_preto", "Toner Preto", 80, 21000),
    ])
    _readings(root, "SYN-102", "toner_ciano.json", "SYN-102", "toner_ciano", "Toner Ciano", [
        _obs("run-b1", "2026-11-05T10:00:00-03:00", "SYN-102", "toner_ciano", "Toner Ciano", 40, 20000),
        _obs("run-b2", "2026-12-05T10:00:00-03:00", "SYN-102", "toner_ciano", "Toner Ciano", 25, 21000),
    ])
    _readings(root, "SYN-102", "drum_unit.json", "SYN-102", "drum_unit", "Drum Unit", [
        _obs("run-b1", "2026-11-05T10:00:00-03:00", "SYN-102", "drum_unit", "Drum Unit", 70, 20000, "maintenance"),
        _obs("run-b2", "2026-12-05T10:00:00-03:00", "SYN-102", "drum_unit", "Drum Unit", 66, 21000, "maintenance"),
    ])
    _readings(root, "SYN-103", "black.json", "SYN-103", "black", "Black", [
        _obs("run-c1", "2026-11-10T10:00:00-03:00", "SYN-103", "black", "Black", 95, 5000),
        _obs("run-c2", "2026-12-10T10:00:00-03:00", "SYN-103", "black", "Black", 60, 6000),
    ])
    _readings(root, "SYN-104", "toner_preto.json", "SYN-104", "toner_preto", "Toner Preto", [
        _obs("run-d1", "2026-12-15T10:00:00-03:00", "SYN-104", "toner_preto", "Toner Preto", 50, 7000),
    ])
    # Órfã: fora do inventário, preservada inativa.
    _write(root, "data/history/printers/ORFAO-9/printer.json",
           {"serial": "ORFAO-9", "name": "Antiga", "model": "Modelo Z"})
    _readings(root, "ORFAO-9", "cilindro.json", "ORFAO-9", "cilindro", "Cilindro", [
        _obs("run-o1", "2026-11-01T09:00:00-03:00", "ORFAO-9", "cilindro", "Cilindro", 40, 500, "maintenance"),
    ])

    # --- trocas: 4 eventos válidos + 1 duplicado
    _write(root, "data/history/printers/SYN-101/replacements.json", {
        "schemaVersion": 1, "events": [
            {"eventId": "run-a0|SYN-101|black", "type": "replacement_detected",
             "detectedAt": "2026-10-15T10:00:00-03:00", "serial": "SYN-101",
             "consumableKey": "black", "consumableName": "Black",
             "previousLevel": 10, "currentLevel": 95, "pageCounter": 9000,
             "pagesCycleStatus": "unknown",
             "pagesCalculationSource": "no_counter_baseline"},
            {"eventId": "manual:x|SYN-101|cilindro", "type": "replacement_registered",
             "detectedAt": "", "dateStatus": "unknown", "manualEntry": True,
             "registeredAt": "2026-12-21T12:00:00-03:00", "serial": "SYN-101",
             "consumableKey": "cilindro", "consumableName": "Cilindro"},
        ]})
    event_b = {"eventId": "run-b0|SYN-102|toner_preto", "type": "replacement_detected",
               "detectedAt": "2026-10-20T10:00:00-03:00", "serial": "SYN-102",
               "consumableKey": "toner_preto", "consumableName": "Toner Preto",
               "previousLevel": 8, "currentLevel": 98, "pageCounter": 19000,
               "pagesCycleStatus": "unknown",
               "pagesCalculationSource": "no_counter_baseline"}
    _write(root, "data/history/printers/SYN-102/replacements.json",
           {"schemaVersion": 1, "events": [event_b, dict(event_b)]})
    _write(root, "data/history/printers/SYN-103/replacements.json", {
        "schemaVersion": 1, "events": [
            {"eventId": "manual:y|SYN-103|black", "type": "replacement_registered",
             "detectedAt": "2026-09-01T10:00:00-03:00", "dateStatus": "known",
             "manualEntry": True, "registeredAt": "2026-09-01T11:00:00-03:00",
             "serial": "SYN-103", "consumableKey": "black", "consumableName": "Black",
             "pageCounter": 4000}]})

    # --- retratos, análises e índice (derivados: 4+4, +home = 9)
    snapshots = {
        "SYN-101": ("SYN-101", "Sintética Um", "Modelo B1", "alerta", "Pronta", 11800,
                    [{"name": "Black", "level": 12}]),
        "SYN-102": ("SYN-102", "Sintética Dois", "Modelo S1", "online", "Ready", 21000,
                    [{"name": "Toner Preto", "level": 80},
                     {"name": "Toner Ciano", "level": 25}]),
        "SYN-103": ("SYN-103", "Sintética Três", "Modelo B1", "online", "Pronta", 6000,
                    [{"name": "Black", "level": 60}]),
        "SYN-104": ("SYN-104", "Sintética Quatro", "Modelo S2", "online", "Ready", 7000,
                    [{"name": "Toner Preto", "level": 50}]),
    }
    index_printers = []
    for folder, (serial, name, model, status, monitor, counter, toners) in snapshots.items():
        _write(root, f"data/history/printers/{folder}/printer.json",
               {"serial": serial, "name": name, "model": model})
        _write(root, f"data/history/printers/{folder}/latest.json", {
            "serial": serial, "name": name, "model": model, "status": status,
            "monitorStatus": monitor, "monitorAlert": False, "errorMessage": None,
            "errorKind": None, "pageCounter": counter, "toners": toners,
            "lastUpdate": "2026-12-20T10:00:00-03:00"})
        _write(root, f"data/history/printers/{folder}/consumables_analysis.json", {
            "serial": serial, "calculatedAt": "2026-12-20T10:05:00-03:00",
            "consumables": [{"key": t["name"].lower().replace(" ", "_"),
                             "level": t["level"], "status": "ok"} for t in toners]})
        index_printers.append({
            "serial": serial, "name": name, "model": model,
            "snapshotFile": f"printers/{folder}/latest.json",
            "replacementsFile": f"printers/{folder}/replacements.json",
            "consumables": []})
    _write(root, "data/history/index.json",
           {"schemaVersion": 2, "printers": index_printers})
    _write(root, "data/home_summary.json", {
        "schemaVersion": 1, "updatedAt": "2026-12-20T10:06:00-03:00",
        "printerCount": 4, "connectedCount": 4, "criticalCount": 0,
        "productionByPrinter": [
            {"printer": p["name"], "serial": p["serial"], "pages": 100}
            for p in printers],
        "criticalItems": [], "alertPrinters": [], "pagesByPrinter": [],
        "recentRecords": [], "tonerLevels": []})

    # --- estoque: 4 pools, 8 unidades válidas (5 disp., 2 usadas, 1 descarte)
    def pool(rel, pool_id, key, name, scope, purchases, **extra):
        _write(root, rel, {"schemaVersion": 1, "poolId": pool_id,
                           "consumableKey": key, "consumableName": name,
                           "brand": "Marca", "model": "SKU-" + pool_id,
                           "stockScopeType": scope,
                           "compatiblePrinterModels": ["Modelo B1", "Modelo S1"],
                           "purchases": purchases, **extra})

    def unit(uid, key, price, date, status="available", **extra):
        return {"id": uid, "consumableKey": key, "brand": "Marca",
                "model": "SKU", "amountPaid": price, "purchaseDate": date,
                "stockStatus": status, **extra}

    pool("data/inventory/consumables/black/pool-black-a.json", "pool-black-a",
         "black", "Black", "printer_pool", [
             unit("u-b1", "black", 199.90, "2026-12-01"),
             unit("u-b2", "black", 189.00, "2026-11-01", "used",
                  usedAt="2026-10-15", usedByPrinterSerial="SYN-101",
                  replacementEventId="run-a0|SYN-101|black",
                  stockMovementSource="confirmed_replacement"),
             unit("u-b3", "black", 150.00, "2026-10-01", "discarded",
                  discardedAt="2026-12-02", discardReason="danificado"),
             unit("u-b1", "black", 199.90, "2026-12-01"),          # duplicada
             unit("u-bx", "black", "caro", "2026-12-02"),           # quarentena
         ], targetPrinterPoolId="pool-a", targetPrinterPoolName="Pool A")
    pool("data/inventory/consumables/toner_preto/pool-preto.json", "pool-preto",
         "toner_preto", "Toner Preto", "shared", [
             unit("u-p1", "toner_preto", 250.00, "2026-12-03"),
             unit("u-p2", "toner_preto", 240.00, "2026-11-03"),
             unit("u-p3", "toner_preto", 245.00, "2026-10-03", "used",
                  usedAt="2026-10-20", usedByPrinterSerial="SYN-102",
                  replacementEventId="run-b0|SYN-102|toner_preto",
                  stockMovementSource="confirmed_replacement"),
         ])
    pool("data/inventory/consumables/toner_ciano/pool-ciano.json", "pool-ciano",
         "toner_ciano", "Toner Ciano", "printer_specific", [
             unit("u-c1", "toner_ciano", 260.00, "2026-12-04"),
         ], targetPrinterSerial="SYN-102")
    pool("data/inventory/consumables/cilindro/pool-cilindro.json", "pool-cilindro",
         "cilindro", "Cilindro", "model_specific", [
             unit("u-d1", "cilindro", 400.00, "2026-12-05"),
         ], targetPrinterModel="Modelo B1")
    return root


EXPECTED_COUNTS = {
    "profile": 2, "printer": 5, "credential": 2, "consumable_catalog": 5,
    "observation": 15, "replacement_event": 4, "stock_pool": 4,
    "stock_unit": 8, "derived_state": 9, "quarantine": 3,
    "counter_observation": 0,
}


def _tree_hashes(root: Path):
    # Chave POSIX sempre: no Windows str(relative_to) usa backslash e o
    # filtro de .backup/ nunca casava. A pasta de backup do próprio
    # rollback não é conteúdo da instalação, fica fora do snapshot.
    hashes = {}
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root)
        if ".backup" in rel.parts:
            continue
        hashes[rel.as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
    return hashes


class FakeResponse:
    def __init__(self, text, url):
        self.text, self.url, self.status_code, self.closed = text, url, 200, False

    def raise_for_status(self):
        pass

    def close(self):
        self.closed = True


class FakeSession:
    """Sessão fake por IP: página do perfil certo; SYN-104 fora do ar."""

    PAGES = {"192.0.2.101": "brother_home.html", "192.0.2.103": "brother_home.html",
             "192.0.2.102": "sintetico_home.html"}

    def __init__(self):
        self.requested = []

    def get(self, url, **kwargs):
        self.requested.append(url)
        for ip, fixture in self.PAGES.items():
            if ip in url:
                return FakeResponse((FIXTURES / fixture).read_text("utf-8"), url)
        raise requests.exceptions.ConnectionError("impressora sintética fora do ar")

    def close(self):
        pass


class EnsaioCompletoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = build_rich_legacy_root(Path(self.tmp.name) / "raiz")

    def tearDown(self):
        self.tmp.cleanup()

    def test_ensaio_migracao_coleta_simulada_e_api(self):
        # 1) Dry-run: relatório completo, nada escrito.
        report = dry_run(self.root)
        self.assertEqual("dry_run", report["status"])
        self.assertEqual(EXPECTED_COUNTS, report["counts"])
        self.assertFalse(canonical_db_path(self.root).exists())
        self.assertFalse((self.root / "data" / "archive").exists())
        self.assertEqual(3, len(report["duplicates"]))   # obs, evento, unidade
        self.assertEqual(2, len(report["orphans"]))      # órfã + membro fantasma
        self.assertTrue(report["sourceFingerprint"])

        # 2) Migração real: backup datado antes, transação, conferência.
        migrated = migrate(self.root)
        self.assertEqual("migrated", migrated["status"])
        self.assertEqual(EXPECTED_COUNTS, migrated["counts"])
        self.assertEqual(report["sourceFingerprint"], migrated["sourceFingerprint"])
        backup = Path(migrated["backupPath"])
        self.assertIn("legacy-json-backup-", backup.name)
        for rel in ("config/printer_data.json", "config/printer_selectors.json",
                    "data/home_summary.json",
                    "data/history/printers/SYN-101/readings/black.json"):
            self.assertEqual((self.root / rel).read_bytes(),
                             (backup / rel).read_bytes(), rel)

        with CanonicalStore.open_for_root(self.root) as store:
            counts = store.counts()
            for table, expected in EXPECTED_COUNTS.items():
                self.assertEqual(expected, counts[table], table)
            self.assertEqual(1, counts["policy"])
            self.assertEqual(4, counts["settings"])  # service/access/theme/pools
            self.assertEqual(migrated["contentHash"], store.content_hash())
            self.assertEqual(migrated["contentHash"],
                             migrated["verification"]["exportContentHash"])
            self.assertIsNotNone(store.migration_completed())
            # Saldos de estoque conferidos em centavos.
            units = store.list_stock_units()
            by_status = {}
            for u in units:
                by_status.setdefault(u.status, []).append(u)
            self.assertEqual({"available": 5, "used": 2, "discarded": 1},
                             {k: len(v) for k, v in by_status.items()})
            self.assertEqual(134990, sum(u.amount_paid_cents
                                         for u in by_status["available"]))
            self.assertEqual(193390, sum(u.amount_paid_cents for u in units))
            # Última análise e home como derived_state carimbado.
            analysis = store.get_derived_state("consumables_analysis", scope="SYN-101")
            self.assertEqual("2026-12-20T10:05:00-03:00",
                             analysis.payload["calculatedAt"])
            home = store.get_derived_state("home_summary")
            self.assertEqual(4, home.payload["printerCount"])
            self.assertFalse(store.get_printer_by_serial("ORFAO-9").active)
            self.assertEqual(2, len(store.list_credential_refs()))
            # 3) Exportação JSON legada a partir do banco.
            out = Path(self.tmp.name) / "exportado"
            exported = export_json(store, out)
        self.assertEqual({"printer": 4, "profile": 2, "observation": 15,
                          "replacement_event": 4, "stock_pool": 4,
                          "stock_unit": 8}, exported["counts"])
        self.assertEqual(migrated["contentHash"], exported["contentHash"])
        # Exportado é relido pela própria ferramenta com as mesmas contagens
        # (órfã volta como inativa; quarentena/duplicatas não renascem).
        reimport = dry_run(out)
        self.assertEqual(15, reimport["counts"]["observation"])
        self.assertEqual(4, reimport["counts"]["replacement_event"])
        self.assertEqual(8, reimport["counts"]["stock_unit"])
        self.assertEqual(5, reimport["counts"]["printer"])
        self.assertEqual([], reimport["quarantine"])
        db_bytes = canonical_db_path(self.root).read_bytes()
        self.assertNotIn(b"SEGREDO-NAO-MIGRAR", db_bytes)
        self.assertNotIn(b"CIFRADO-SINTETICO-NAO-LER", db_bytes)

        # Segunda migração é no-op marcado, não reconciliação eterna.
        self.assertEqual("already_migrated", migrate(self.root)["status"])
        # v5 falha fechado com quarentena: para o ensaio de coleta, os
        # registros ilegíveis são corrigidos/removidos no legado e a
        # subida remigra+arquiva (backup acima preserva o original).
        (self.root / "data/history/printers/SYN-101/readings/quebrado.json").unlink()
        black_path = self.root / "data/history/printers/SYN-101/readings/black.json"
        black = json.loads(black_path.read_text("utf-8"))
        black["observations"] = [o for o in black["observations"] if o.get("level", 0) <= 100]
        black_path.write_text(json.dumps(black), "utf-8")
        pool_path = self.root / "data/inventory/consumables/black/pool-black-a.json"
        pool_data = json.loads(pool_path.read_text("utf-8"))
        pool_data["purchases"] = [u for u in pool_data["purchases"] if isinstance(u.get("amountPaid"), (int, float))]
        pool_path.write_text(json.dumps(pool_data), "utf-8")

        # 4) Ciclo de coleta SIMULADO pelo pipeline real, sem rede.
        session = FakeSession()
        lines = []
        with patch.object(printer_collector, "get_app_path",
                          return_value=str(self.root)), \
                patch.object(printer_collector, "create_printer_session",
                             return_value=session), \
                patch.object(printer_collector, "load_config",
                             return_value={"auth": {}}), \
                patch.object(printer_collector, "probe_reachability",
                             return_value={"reachable": False,
                                           "method": "none"}):
            # SYN-104 fora do ar e sem resposta à sonda -> offline,
            # determinístico em qualquer ambiente (sem rede real).
            result = printer_collector.main(sink=lines.append)
        self.assertEqual("ok", result.status)
        self.assertEqual([], result.pendencies)
        self.assertEqual([], pending_stages(self.root)["pendencies"])
        stages = {s.name: s.status for s in result.stages}
        self.assertEqual({"collect": "ok", "record": "ok", "reconcile": "ok",
                          "analyze": "ok", "summarize": "ok",
                          "notify": "ok"}, stages)
        collected = {p["serial"]: p for p in result.context["collect"]}
        self.assertEqual({"SYN-101", "SYN-102", "SYN-103", "SYN-104"},
                         set(collected))
        self.assertIn(collected["SYN-101"]["status"], ("online", "alerta"))
        self.assertIn(collected["SYN-102"]["status"], ("online", "alerta"))
        self.assertEqual("offline", collected["SYN-104"]["status"])  # fora do ar
        self.assertEqual("offline", collected["SYN-104"]["errorKind"])
        self.assertTrue(session.requested)  # só URLs sintéticas 192.0.2.x
        self.assertTrue(all("192.0.2." in url for url in session.requested))
        # Novas leituras gravadas no banco: 101 black,
        # 102 preto/ciano/drum, 103 black = 5; offline não vira zero.
        self.assertGreaterEqual(result.context["record"]["observationsAdded"], 5)
        with CanonicalStore.open_for_root(self.root) as store:
            latest104 = store.get_derived_state("printer_snapshot", "SYN-104").payload
            self.assertEqual("offline", latest104["status"])
            self.assertIsNotNone(store.get_derived_state("home_summary"))
            self.assertIsNotNone(store.get_derived_state("consumables_analysis", "SYN-101"))
        self.assertFalse((self.root / "data" / "home_summary.json").exists())
        self.assertFalse((self.root / "data/history/printers/SYN-101" / "consumables_analysis.json").exists())

        # 5) API em raiz temporária: painéis conferidos.
        from printers44.printers_app import make_http_server
        server = make_http_server(str(self.root), host="127.0.0.1", port=0)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base = "http://127.0.0.1:%s" % server.server_address[1]
            identity = server.auth_manager.create_initial_admin(
                "admin-ensaio", uuid.uuid4().hex + uuid.uuid4().hex)
            token = server.auth_manager.create_session(identity)

            def get(path):
                request = Request(base + path, headers={
                    "Cookie": "printers_session=" + token, "Origin": base})
                with urlopen(request, timeout=5) as response:
                    return response.status, json.loads(response.read().decode())

            status, health = get("/api/health")
            self.assertEqual(200, status)
            self.assertEqual("ok", health["status"])
            self.assertEqual("5.0.1", health["version"])
            self.assertEqual("sqlite", health["storageBackend"])

            status, catalog = get("/api/catalog")
            self.assertEqual(200, status)
            self.assertEqual({"SYN-101", "SYN-102", "SYN-103", "SYN-104"},
                             {p["serial"] for p in catalog["printers"]})
            self.assertEqual(2, len(catalog["printerPools"]))
            self.assertEqual(5, len(catalog["stock"]))  # saldo disponível

            status, home_payload = get("/api/home")
            self.assertEqual(200, status)
            self.assertTrue(home_payload["catalogAvailable"])
            self.assertEqual(4, len(home_payload["printers"]))
            self.assertIsNotNone(home_payload["summary"])
            self.assertIn("monthlyProduction", home_payload)

            status, printer_status = get("/api/printer-status")
            self.assertEqual(200, status)
            self.assertEqual(4, printer_status["counts"]["total"])
            self.assertEqual(0, printer_status["counts"]["error"])
            self.assertEqual(1, printer_status["counts"]["offline"])  # SYN-104
            for printer in printer_status["printers"]:
                self.assertIn("displayStatus", printer)
                self.assertIn("tone", printer)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)


class EnsaioDeVoltaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = build_rich_legacy_root(Path(self.tmp.name) / "raiz")

    def tearDown(self):
        self.tmp.cleanup()

    def test_restaurar_backup_legado_e_conferir_integridade(self):
        before = _tree_hashes(self.root)
        migrated = migrate(self.root)
        backup = Path(migrated["backupPath"])
        # Simula o estado pós-migração degradado: apaga JSONs quentes e o
        # banco, restaura só o backup legado numa raiz nova.
        restored = Path(self.tmp.name) / "restaurado"
        shutil.copytree(backup, restored)
        # Integridade: todo arquivo do backup é byte a byte o original.
        for rel, digest in _tree_hashes(backup).items():
            self.assertEqual(before[rel], digest, rel)
        # A raiz restaurada é lida de novo com as mesmas contagens/hash de
        # origem — voltar atrás não depende do SQLite.
        report = dry_run(restored)
        self.assertEqual(EXPECTED_COUNTS, report["counts"])
        self.assertEqual(migrated["sourceFingerprint"],
                         report["sourceFingerprint"])
        self.assertFalse(canonical_db_path(restored).exists())
        # E pode migrar de novo a partir do backup restaurado.
        remigrated = migrate(restored)
        self.assertEqual("migrated", remigrated["status"])
        self.assertEqual(migrated["contentHash"], remigrated["contentHash"])

    def test_rollback_de_arquivos_backup_datado_falha_e_restaura(self):
        """Troca de arquivos sem serviço/exe: backup datado -> troca ->
        falha forçada no meio -> restaura exe/código e some o resíduo."""
        install = Path(self.tmp.name) / "instalacao"
        (install / "web").mkdir(parents=True)
        (install / "printers44").mkdir()
        (install / "printers44.exe").write_bytes(b"EXE-ANTIGO-SINTETICO")
        (install / "web" / "home.html").write_text("home antiga", encoding="utf-8")
        (install / "web" / "removido.html").write_text("some na nova", encoding="utf-8")
        (install / "printers44" / "modulo.py").write_text("VERSAO=1\n", encoding="utf-8")
        original = _tree_hashes(install)

        backup = install / ".backup" / "update-20261221-150000"
        for rel in ("printers44.exe", "web", "printers44"):
            source, target = install / rel, backup / rel
            if source.is_dir():
                shutil.copytree(source, target)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)

        def trocar_com_falha():
            (install / "printers44.exe").write_bytes(b"EXE-NOVO-SINTETICO")
            (install / "web" / "home.html").write_text("home nova", encoding="utf-8")
            (install / "web" / "removido.html").unlink()
            (install / "web" / "novo.html").write_text("resíduo", encoding="utf-8")
            (install / "printers44" / "modulo.py").write_text("VERSAO=2\n",
                                                              encoding="utf-8")
            raise RuntimeError("falha forçada no meio da troca")

        with self.assertRaises(RuntimeError):
            try:
                trocar_com_falha()
            except RuntimeError:
                # Rollback: espelha o backup de volta (sem resíduo do novo).
                for rel in ("web", "printers44"):
                    shutil.rmtree(install / rel)
                    shutil.copytree(backup / rel, install / rel)
                shutil.copy2(backup / "printers44.exe", install / "printers44.exe")
                raise

        restored = {rel: digest for rel, digest in _tree_hashes(install).items()
                    if not rel.startswith(".backup/")}
        self.assertEqual(original, restored)
        self.assertFalse((install / "web" / "novo.html").exists())
        self.assertTrue((install / "web" / "removido.html").is_file())


class GateDocsTests(unittest.TestCase):
    def test_gate_e_docs_registram_estado_real_sem_maquiagem(self):
        gate = (PROJECT_ROOT / "docs" / "gate-4.5.md").read_text("utf-8")
        for criterion in ("Nenhum fato existe em dois lugares",
                          "transacional ou retomável",
                          "perfil novo só com dados",
                          "Atualizar e voltar atrás",
                          "contagem/hash"):
            self.assertIn(criterion, gate)
        # O gate não pode declarar pronto o que não aconteceu.
        self.assertIn("NÃO", gate)
        self.assertIn("cutover", gate.lower())
        changelog = (PROJECT_ROOT / "CHANGELOG.md").read_text("utf-8")
        self.assertIn("5.0.1", changelog)
        readme = (PROJECT_ROOT / "README.md").read_text("utf-8")
        self.assertIn("5.0.1", readme)
        self.assertIn("fonte única", readme.lower())
        self.assertIn("rollback", readme.lower())


if __name__ == "__main__":
    unittest.main()
