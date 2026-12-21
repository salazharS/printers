"""Fase 2: fonte canônica SQLite + tipos de domínio."""

import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from printers44.canonical_store import SCHEMA_VERSION, CanonicalStore, SchemaTooNewError
from printers44.domain_types import (
    CredentialRef,
    DomainError,
    Observation,
    Policy,
    Printer,
    Profile,
    ReplacementEvent,
    StockPool,
    StockUnit,
    infer_consumable_type_color,
    parse_instant,
    price_to_cents,
    validate_level,
)
from printers44.home_summary import write_summary


def _printer(serial="SYN-001", printer_id=1):
    return Printer(id=printer_id, serial=serial, name=f"Impressora {serial}",
                   short_name="Curta", model="Modelo X", profile_id="acme")


class DomainValidationTests(unittest.TestCase):
    def test_level_bounds(self):
        self.assertEqual(validate_level(0), 0.0)
        self.assertEqual(validate_level(100), 100.0)
        for bad in (-0.1, 100.1, float("nan"), float("inf"), "alto", True, None):
            with self.assertRaises(DomainError, msg=repr(bad)):
                validate_level(bad)

    def test_price_to_cents_uses_decimal(self):
        self.assertEqual(price_to_cents(199.90), 19990)
        self.assertEqual(price_to_cents("0.1"), 10)
        self.assertEqual(price_to_cents(Decimal("10.005")), 1001)  # meio p/ cima
        self.assertEqual(price_to_cents(0), 0)
        for bad in (-1, float("nan"), float("inf"), "abc", None, True):
            with self.assertRaises(DomainError, msg=repr(bad)):
                price_to_cents(bad)

    def test_parse_instant_requires_timezone_and_compares_by_instant(self):
        with self.assertRaises(DomainError):
            parse_instant("2026-12-21T10:00:00")
        with self.assertRaises(DomainError):
            parse_instant("não é data")
        sao_paulo = parse_instant("2026-12-21T10:00:00-03:00")
        utc = parse_instant("2026-12-21T13:00:00Z")
        self.assertEqual(sao_paulo, utc)
        self.assertLess(parse_instant("2026-12-21T09:00:00-03:00"), utc)

    def test_infer_consumable_type_color(self):
        self.assertEqual(infer_consumable_type_color("toner_preto", "Toner Preto"),
                         ("toner", "black"))
        self.assertEqual(infer_consumable_type_color("cilindro", "Tambor"), ("drum", None))
        self.assertEqual(infer_consumable_type_color("fusor", "Fusor"), ("fusor", None))
        self.assertEqual(infer_consumable_type_color("kit_manutencao"), ("kit", None))
        self.assertEqual(infer_consumable_type_color("outro_item"), ("outro", None))

    def test_dataclass_validation(self):
        with self.assertRaises(DomainError):
            CredentialRef(scope="printer", vault_ref="dpapi:x")  # sem printer_id
        with self.assertRaises(DomainError):
            CredentialRef(scope="inventado", vault_ref="dpapi:x")
        with self.assertRaises(DomainError):
            ReplacementEvent(event_id="e1", printer_id=1, consumable_key="toner",
                             date_status="unknown",
                             detected_at=datetime.now(timezone.utc))
        unit = StockUnit(unit_id="u1", pool_id=1, amount_paid_cents=19990,
                         purchase_date="2026-12-01")
        self.assertEqual(unit.amount_paid, Decimal("199.90"))
        with self.assertRaises(DomainError):
            StockUnit(unit_id="u2", pool_id=1, amount_paid_cents=-5,
                      purchase_date="2026-12-01")


class CanonicalStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "data" / "printers.sqlite3"

    def tearDown(self):
        self.tmp.cleanup()

    def test_wal_schema_version_and_idempotent_reopen(self):
        with CanonicalStore(self.db) as store:
            self.assertEqual(store.journal_mode(), "wal")
            self.assertEqual(store.schema_version, SCHEMA_VERSION)
            store.upsert_profile(Profile(id="acme", name="Acme"))
            store.upsert_printer(_printer())
        with CanonicalStore(self.db) as store:  # migrações não rodam de novo
            self.assertEqual(store.schema_version, SCHEMA_VERSION)
            self.assertEqual(len(store.list_printers()), 1)
            rows = store._conn.execute("SELECT COUNT(*) FROM schema_migrations").fetchone()[0]
            self.assertEqual(rows, SCHEMA_VERSION)

    def test_newer_schema_is_refused(self):
        with CanonicalStore(self.db):
            pass
        conn = sqlite3.connect(self.db)
        conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
        conn.commit()
        conn.close()
        with self.assertRaises(SchemaTooNewError):
            CanonicalStore(self.db)

    def test_transaction_rollback_and_nested_savepoint(self):
        with CanonicalStore(self.db) as store:
            store.upsert_profile(Profile(id="acme", name="Acme"))
            with self.assertRaises(RuntimeError):
                with store.transaction():
                    store.upsert_printer(_printer())
                    raise RuntimeError("falha simulada")
            self.assertEqual(store.list_printers(), [])
            with store.transaction():
                store.upsert_printer(_printer())
                with self.assertRaises(RuntimeError):
                    with store.transaction():
                        store.set_setting("service", {"webPort": 1})
                        raise RuntimeError("rollback parcial")
                self.assertIsNone(store.get_setting("service"))
            self.assertEqual(len(store.list_printers()), 1)

    def test_foreign_keys_enforced(self):
        with CanonicalStore(self.db) as store:
            with self.assertRaises(sqlite3.IntegrityError):
                store.add_observation(Observation(
                    printer_id=999, consumable_key="toner",
                    collected_at="2026-12-21T10:00:00-03:00", level=50))

    def test_printer_identity_is_immutable(self):
        with CanonicalStore(self.db) as store:
            store.upsert_profile(Profile(id="acme", name="Acme"))
            saved = store.upsert_printer(_printer())
            self.assertEqual(saved.short_name, "Curta")
            renamed = store.upsert_printer(Printer(
                id=1, serial="SYN-001", name="Nome novo", profile_id="acme"))
            self.assertEqual(renamed.name, "Nome novo")
            with self.assertRaises(DomainError):
                store.upsert_printer(_printer(serial="OUTRO-9", printer_id=1))

    def test_settings_policy_derived_and_credential_ref(self):
        with CanonicalStore(self.db) as store:
            store.set_setting("service", {"webPort": 8964, "webHost": "127.0.0.1"})
            self.assertEqual(store.get_setting("service")["webPort"], 8964)
            store.set_policy(Policy(name="default", values={"criticalLevel": 10}))
            self.assertEqual(store.get_policy().values["criticalLevel"], 10)
            first = store.put_derived_state("home_summary", {"printerCount": 1})
            second = store.put_derived_state("home_summary", {"printerCount": 2})
            self.assertEqual((first.generation, second.generation), (1, 2))
            latest = store.get_derived_state("home_summary")
            self.assertEqual(latest.payload["printerCount"], 2)
            self.assertIsNotNone(latest.calculated_at.tzinfo)
            store.upsert_profile(Profile(id="acme", name="Acme"))
            ref = store.add_credential_ref(CredentialRef(
                scope="profile", profile_id="acme", vault_ref="dpapi:config/cred.txt"))
            self.assertIsNotNone(ref.id)
            self.assertEqual(store.list_credential_refs()[0].vault_ref,
                             "dpapi:config/cred.txt")

    def test_observation_and_unit_dedupe(self):
        with CanonicalStore(self.db) as store:
            store.upsert_profile(Profile(id="acme", name="Acme"))
            printer = store.upsert_printer(_printer())
            obs = Observation(printer_id=printer.id, consumable_key="toner_preto",
                              collected_at="2026-12-21T10:00:00-03:00", level=42,
                              run_id="run-1", page_counter=1000)
            self.assertIsNotNone(store.add_observation(obs))
            self.assertIsNone(store.add_observation(obs))
            pool = store.upsert_stock_pool(StockPool(
                consumable_key="toner_preto", brand="Marca", model="SKU-1",
                legacy_pool_id="pool-1"))
            unit = StockUnit(unit_id="u1", pool_id=pool.id, amount_paid_cents=1000,
                             purchase_date="2026-12-01")
            self.assertIsNotNone(store.add_stock_unit(unit))
            self.assertIsNone(store.add_stock_unit(unit))
            self.assertEqual(store.counts()["stock_unit"], 1)
            self.assertTrue(store.content_hash())

    def test_content_hash_ignores_clock_and_path_separator(self):
        # Regressão Windows: remigrar do backup em outro segundo (ou com
        # separador de caminho do SO) mudava o hash sem mudar o conteúdo.
        with CanonicalStore(self.db) as store:
            store.set_setting("origem", {"arquivo": "data\\history\\x.json"})
            store.set_policy(Policy(name="default", values={"limiar": 10}))
            store.record_quarantine("data\\history\\quebrado.json", "erro")
            before = store.content_hash()
        conn = sqlite3.connect(self.db)
        conn.execute("UPDATE settings SET updated_at = '2000-01-01T00:00:00-03:00'")
        conn.execute("UPDATE policy SET updated_at = '2000-01-01T00:00:00-03:00'")
        conn.execute("UPDATE quarantine SET quarantined_at = '2000-01-01T00:00:00-03:00',"
                     " source = 'data/history/quebrado.json'")
        conn.execute("UPDATE settings SET value_json = ? WHERE key = 'origem'",
                     (json.dumps({"arquivo": "data/history/x.json"}),))
        conn.commit()
        conn.close()
        with CanonicalStore(self.db) as store:
            self.assertEqual(before, store.content_hash())
            store.set_setting("origem", {"arquivo": "data/history/outro.json"})
            self.assertNotEqual(before, store.content_hash())

    def test_home_summary_mirrors_derived_only_when_db_exists(self):
        root = Path(self.tmp.name) / "raiz"
        (root / "data").mkdir(parents=True)
        output = write_summary(root)
        self.assertTrue(output.is_file())
        self.assertFalse((root / "data" / "printers.sqlite3").exists())
        summary_before = json.loads(output.read_text(encoding="utf-8"))
        with CanonicalStore.open_for_root(root):
            pass
        write_summary(root)
        with CanonicalStore.open_for_root(root) as store:
            derived = store.get_derived_state("home_summary")
            self.assertIsNotNone(derived)
            self.assertEqual(derived.generation, 1)
            self.assertEqual(derived.payload["printerCount"],
                             summary_before["printerCount"])


if __name__ == "__main__":
    unittest.main()
