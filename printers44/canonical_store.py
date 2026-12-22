"""Fonte canônica SQLite (WAL) — Fase 2 do roadmap 4.5.

Um lugar só para cada fato, com transação de verdade. JSON legado vira
entrada de migração/exportação (ver ``migrate_json``), não fonte paralela.

Schema explícito e versionado: ``PRAGMA user_version`` + tabela
``schema_migrations``; migrações numeradas e idempotentes rodam uma vez;
banco com versão maior que a conhecida é recusado (nunca rebaixado).

Credencial aqui é só referência/metadado de escopo — o segredo continua no
cofre (DPAPI), nunca em texto claro nesta base.
"""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator, Optional

from .domain_types import (
    ConsumableCatalogEntry,
    CredentialRef,
    DerivedState,
    DomainError,
    Observation,
    Policy,
    Printer,
    Profile,
    ReplacementEvent,
    StockPool,
    StockUnit,
    format_instant,
    parse_date,
    parse_instant,
)

SCHEMA_VERSION = 2
DB_FILENAME = "printers.sqlite3"


class SchemaTooNewError(RuntimeError):
    """Banco criado por versão mais nova do código: recusar, não rebaixar."""


_MIGRATION_1 = """
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS profile (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    selectors_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS printer (
    id INTEGER PRIMARY KEY,
    serial TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name TEXT NOT NULL,
    short_name TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    profile_id TEXT REFERENCES profile(id) ON DELETE SET NULL,
    location TEXT NOT NULL DEFAULT '',
    node_name TEXT NOT NULL DEFAULT '',
    asset_tag TEXT NOT NULL DEFAULT '',
    mac_address TEXT NOT NULL DEFAULT '',
    ip TEXT NOT NULL DEFAULT '',
    base_url TEXT NOT NULL DEFAULT '',
    maintenance_path TEXT NOT NULL DEFAULT '',
    maintenance_auth_required INTEGER NOT NULL DEFAULT 0,
    printer_pool_id TEXT NOT NULL DEFAULT '',
    printer_pool_name TEXT NOT NULL DEFAULT '',
    active INTEGER NOT NULL DEFAULT 1,
    extra_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS credential (
    id INTEGER PRIMARY KEY,
    scope TEXT NOT NULL CHECK (scope IN ('global','profile','printer')),
    profile_id TEXT REFERENCES profile(id) ON DELETE CASCADE,
    printer_id INTEGER REFERENCES printer(id) ON DELETE CASCADE,
    vault_ref TEXT NOT NULL,
    username_hint TEXT NOT NULL DEFAULT '',
    UNIQUE (scope, profile_id, printer_id, vault_ref)
);
CREATE TABLE IF NOT EXISTS consumable_catalog (
    id INTEGER PRIMARY KEY,
    key TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    type TEXT NOT NULL DEFAULT 'outro'
        CHECK (type IN ('toner','drum','fusor','kit','outro')),
    color TEXT
);
CREATE TABLE IF NOT EXISTS observation (
    id INTEGER PRIMARY KEY,
    printer_id INTEGER NOT NULL REFERENCES printer(id) ON DELETE CASCADE,
    consumable_key TEXT NOT NULL,
    collected_at TEXT NOT NULL,
    level REAL NOT NULL CHECK (level >= 0 AND level <= 100),
    page_counter INTEGER CHECK (page_counter IS NULL OR page_counter >= 0),
    run_id TEXT NOT NULL DEFAULT '',
    source TEXT NOT NULL DEFAULT '',
    extra_json TEXT NOT NULL DEFAULT '{}'
);
CREATE UNIQUE INDEX IF NOT EXISTS observation_run_unique
    ON observation (printer_id, consumable_key, run_id) WHERE run_id <> '';
CREATE TABLE IF NOT EXISTS replacement_event (
    id INTEGER PRIMARY KEY,
    event_id TEXT NOT NULL UNIQUE,
    printer_id INTEGER NOT NULL REFERENCES printer(id) ON DELETE CASCADE,
    consumable_key TEXT NOT NULL,
    type TEXT NOT NULL DEFAULT 'replacement_detected',
    detected_at TEXT,
    registered_at TEXT,
    date_status TEXT NOT NULL DEFAULT 'known' CHECK (date_status IN ('known','unknown')),
    manual_entry INTEGER NOT NULL DEFAULT 0,
    previous_level REAL CHECK (previous_level IS NULL OR (previous_level >= 0 AND previous_level <= 100)),
    current_level REAL CHECK (current_level IS NULL OR (current_level >= 0 AND current_level <= 100)),
    page_counter INTEGER,
    pages_since_previous INTEGER,
    pages_cycle_status TEXT NOT NULL DEFAULT 'unknown',
    pages_calculation_source TEXT NOT NULL DEFAULT 'no_counter_baseline',
    previous_event_id TEXT,
    counter_reset_suspected INTEGER NOT NULL DEFAULT 0,
    extra_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS stock_pool (
    id INTEGER PRIMARY KEY,
    legacy_pool_id TEXT NOT NULL DEFAULT '',
    consumable_key TEXT NOT NULL,
    brand TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    scope_type TEXT NOT NULL DEFAULT 'shared'
        CHECK (scope_type IN ('shared','model_specific','printer_pool','printer_specific')),
    target_printer_pool_id TEXT NOT NULL DEFAULT '',
    target_printer_pool_name TEXT NOT NULL DEFAULT '',
    target_printer_id INTEGER REFERENCES printer(id) ON DELETE SET NULL,
    target_printer_serial TEXT NOT NULL DEFAULT '',
    target_printer_model TEXT NOT NULL DEFAULT '',
    reference_printer_model TEXT NOT NULL DEFAULT '',
    compatible_models_json TEXT NOT NULL DEFAULT '[]',
    extra_json TEXT NOT NULL DEFAULT '{}'
);
CREATE UNIQUE INDEX IF NOT EXISTS stock_pool_legacy_unique
    ON stock_pool (legacy_pool_id) WHERE legacy_pool_id <> '';
CREATE TABLE IF NOT EXISTS stock_unit (
    id INTEGER PRIMARY KEY,
    unit_id TEXT NOT NULL UNIQUE,
    pool_id INTEGER NOT NULL REFERENCES stock_pool(id) ON DELETE CASCADE,
    brand TEXT NOT NULL DEFAULT '',
    model TEXT NOT NULL DEFAULT '',
    amount_paid_cents INTEGER NOT NULL CHECK (amount_paid_cents >= 0),
    purchase_date TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'available'
        CHECK (status IN ('available','used','discarded')),
    used_at TEXT,
    used_by_printer_id INTEGER REFERENCES printer(id) ON DELETE SET NULL,
    used_by_serial TEXT NOT NULL DEFAULT '',
    replacement_event_id TEXT,
    discarded_at TEXT,
    discard_reason TEXT NOT NULL DEFAULT '',
    movement_source TEXT NOT NULL DEFAULT '',
    extra_json TEXT NOT NULL DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS policy (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL UNIQUE,
    values_json TEXT NOT NULL DEFAULT '{}',
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS derived_state (
    id INTEGER PRIMARY KEY,
    kind TEXT NOT NULL,
    scope TEXT NOT NULL DEFAULT '',
    payload_json TEXT NOT NULL,
    calculated_at TEXT NOT NULL,
    generation INTEGER NOT NULL CHECK (generation >= 1),
    UNIQUE (kind, scope, generation)
);
"""

_MIGRATION_2 = """
CREATE TABLE IF NOT EXISTS quarantine (
    id INTEGER PRIMARY KEY,
    source TEXT NOT NULL,
    error TEXT NOT NULL,
    detail_json TEXT NOT NULL DEFAULT '{}',
    quarantined_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS migration_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    source_fingerprint TEXT NOT NULL,
    completed_at TEXT NOT NULL,
    report_json TEXT NOT NULL DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS observation_printer_time
    ON observation (printer_id, consumable_key, collected_at);
CREATE INDEX IF NOT EXISTS replacement_printer_time
    ON replacement_event (printer_id, consumable_key, detected_at);
CREATE INDEX IF NOT EXISTS stock_unit_pool_status
    ON stock_unit (pool_id, status, purchase_date);
CREATE INDEX IF NOT EXISTS derived_state_latest
    ON derived_state (kind, scope, generation DESC);
"""

MIGRATIONS = ((1, _MIGRATION_1), (2, _MIGRATION_2))

_ENTITY_TABLES = (
    "settings", "profile", "printer", "credential", "consumable_catalog",
    "observation", "replacement_event", "stock_pool", "stock_unit",
    "policy", "derived_state", "quarantine",
)


def canonical_db_path(root) -> Path:
    return Path(root) / "data" / DB_FILENAME


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, default=str)


# Colunas de bookkeeping que mudam sem o conteúdo mudar; fora do hash.
_VOLATILE_HASH_COLUMNS = {
    "settings": ("updated_at",),
    "policy": ("updated_at",),
    "derived_state": ("calculated_at", "generation"),
    "quarantine": ("quarantined_at",),
}

# String com cara de caminho (relativo conhecido, com extensão ou drive):
# o separador é do SO, não do conteúdo.
_PATH_LIKE = re.compile(
    r"^(?:[A-Za-z]:\\|(?:config|data|web|printers44|tools|tests|\.backup)\\"
    r"|\S+\\\S+\.[A-Za-z0-9]{1,8}$)")


def _canonical_hash_value(value: Any) -> Any:
    """Normaliza separador de caminho para POSIX, inclusive dentro de JSON."""
    if isinstance(value, str):
        if value[:1] in "{[":
            try:
                parsed = json.loads(value)
            except ValueError:
                parsed = None
            if parsed is not None:
                return _dumps(_canonical_hash_value(parsed))
        if "\\" in value and _PATH_LIKE.match(value):
            return value.replace("\\", "/")
        return value
    if isinstance(value, dict):
        return {key: _canonical_hash_value(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_canonical_hash_value(item) for item in value]
    return value


class CanonicalStore:
    """Conexão única com o SQLite canônico; escrita só via transação."""

    def __init__(self, path):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, isolation_level=None)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._conn.execute("PRAGMA busy_timeout = 5000")
        if self.path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")
            self._conn.execute("PRAGMA synchronous = NORMAL")
        self._tx_depth = 0
        try:
            self._migrate()
        except BaseException:
            self._conn.close()
            raise

    @classmethod
    def open_for_root(cls, root) -> "CanonicalStore":
        """Abre (criando/migrando) a base canônica de uma raiz do Printers."""
        return cls(canonical_db_path(root))

    def close(self) -> None:
        self._conn.close()

    def __enter__(self) -> "CanonicalStore":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- schema -----------------------------------------------------------
    def _migrate(self) -> None:
        version = self._conn.execute("PRAGMA user_version").fetchone()[0]
        if version > SCHEMA_VERSION:
            raise SchemaTooNewError(
                f"Banco canônico na versão {version}, maior que a suportada "
                f"({SCHEMA_VERSION}); atualize o Printers em vez de rebaixar a base."
            )
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            " version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        applied = {row[0] for row in self._conn.execute("SELECT version FROM schema_migrations")}
        if applied and max(applied) > SCHEMA_VERSION:
            raise SchemaTooNewError(
                f"schema_migrations registra versão {max(applied)}, maior que a "
                f"suportada ({SCHEMA_VERSION}); recusando abrir."
            )
        for number, sql in MIGRATIONS:
            if number in applied:
                continue
            with self.transaction():
                # executescript commitaria a transação; executar sentença a sentença.
                statement = ""
                for chunk in sql.split(";"):
                    statement += chunk + ";"
                    if sqlite3.complete_statement(statement):
                        if statement.strip().strip(";").strip():
                            self._conn.execute(statement)
                        statement = ""
                self._conn.execute(
                    "INSERT OR IGNORE INTO schema_migrations (version, applied_at) VALUES (?, ?)",
                    (number, _now_iso()),
                )
                self._conn.execute(f"PRAGMA user_version = {number}")
        # user_version pode estar atrás se um crash caiu entre commits antigos.
        current = self._conn.execute("PRAGMA user_version").fetchone()[0]
        if current < SCHEMA_VERSION:
            self._conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    @property
    def schema_version(self) -> int:
        return self._conn.execute("PRAGMA user_version").fetchone()[0]

    def journal_mode(self) -> str:
        return str(self._conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()

    @contextmanager
    def transaction(self) -> Iterator["CanonicalStore"]:
        """Transação real; aninhada vira SAVEPOINT (rollback parcial)."""
        if self._tx_depth == 0:
            self._conn.execute("BEGIN IMMEDIATE")
            self._tx_depth = 1
            try:
                yield self
            except BaseException:
                self._conn.execute("ROLLBACK")
                raise
            else:
                self._conn.execute("COMMIT")
            finally:
                self._tx_depth = 0
        else:
            name = f"sp_{self._tx_depth}"
            self._conn.execute(f"SAVEPOINT {name}")
            self._tx_depth += 1
            try:
                yield self
            except BaseException:
                self._conn.execute(f"ROLLBACK TO {name}")
                self._conn.execute(f"RELEASE {name}")
                raise
            else:
                self._conn.execute(f"RELEASE {name}")
            finally:
                self._tx_depth -= 1

    # -- settings / policy / derived --------------------------------------
    def set_setting(self, key: str, value: Any) -> None:
        with self.transaction():
            self._conn.execute(
                "INSERT INTO settings (key, value_json, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value_json=excluded.value_json, "
                "updated_at=excluded.updated_at",
                (str(key), _dumps(value), _now_iso()),
            )

    def get_setting(self, key: str, default: Any = None) -> Any:
        row = self._conn.execute("SELECT value_json FROM settings WHERE key = ?", (str(key),)).fetchone()
        return default if row is None else json.loads(row[0])

    def all_settings(self) -> dict:
        return {
            row[0]: json.loads(row[1])
            for row in self._conn.execute("SELECT key, value_json FROM settings ORDER BY key")
        }

    def set_policy(self, policy: Policy) -> Policy:
        with self.transaction():
            cur = self._conn.execute(
                "INSERT INTO policy (name, values_json, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET values_json=excluded.values_json, "
                "updated_at=excluded.updated_at",
                (policy.name, _dumps(dict(policy.values)), _now_iso()),
            )
            row = self._conn.execute("SELECT id FROM policy WHERE name = ?", (policy.name,)).fetchone()
        return Policy(name=policy.name, values=dict(policy.values), id=row[0])

    def get_policy(self, name: str = "default") -> Optional[Policy]:
        row = self._conn.execute(
            "SELECT id, name, values_json FROM policy WHERE name = ?", (name,)
        ).fetchone()
        if row is None:
            return None
        return Policy(id=row[0], name=row[1], values=json.loads(row[2]))

    def put_derived_state(self, kind: str, payload: dict, scope: str = "",
                          calculated_at: Optional[datetime] = None) -> DerivedState:
        """Grava derivado carimbado; geração é monotônica por (kind, scope)."""
        stamp = calculated_at or datetime.now().astimezone()
        with self.transaction():
            row = self._conn.execute(
                "SELECT COALESCE(MAX(generation), 0) + 1 FROM derived_state "
                "WHERE kind = ? AND scope = ?", (kind, scope),
            ).fetchone()
            state = DerivedState(kind=kind, scope=scope, payload=dict(payload),
                                 calculated_at=stamp, generation=int(row[0]))
            self._conn.execute(
                "INSERT INTO derived_state (kind, scope, payload_json, calculated_at, generation) "
                "VALUES (?, ?, ?, ?, ?)",
                (state.kind, state.scope, _dumps(dict(state.payload)),
                 format_instant(state.calculated_at), state.generation),
            )
        return state

    def get_derived_state(self, kind: str, scope: str = "") -> Optional[DerivedState]:
        row = self._conn.execute(
            "SELECT id, payload_json, calculated_at, generation FROM derived_state "
            "WHERE kind = ? AND scope = ? ORDER BY generation DESC LIMIT 1", (kind, scope),
        ).fetchone()
        if row is None:
            return None
        return DerivedState(id=row[0], kind=kind, scope=scope, payload=json.loads(row[1]),
                            calculated_at=parse_instant(row[2]), generation=row[3])

    # -- profile / printer / credential / catalog --------------------------
    def upsert_profile(self, profile: Profile) -> Profile:
        with self.transaction():
            self._conn.execute(
                "INSERT INTO profile (id, name, selectors_json) VALUES (?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET name=excluded.name, "
                "selectors_json=excluded.selectors_json",
                (profile.id, profile.name, _dumps(dict(profile.selectors))),
            )
        return profile

    def list_profiles(self) -> list:
        return [
            Profile(id=row[0], name=row[1], selectors=json.loads(row[2]))
            for row in self._conn.execute("SELECT id, name, selectors_json FROM profile ORDER BY id")
        ]

    def upsert_printer(self, printer: Printer) -> Printer:
        """Insere/atualiza preservando o id interno (identidade imutável)."""
        with self.transaction():
            existing = None
            if printer.id is not None:
                existing = self._conn.execute(
                    "SELECT id, serial FROM printer WHERE id = ?", (printer.id,)).fetchone()
                if existing and existing[1].casefold() != printer.serial.casefold():
                    raise DomainError(
                        f"Id interno {printer.id} já pertence a outro serial; "
                        "identidade não muda de equipamento.")
            if existing is None:
                existing = self._conn.execute(
                    "SELECT id FROM printer WHERE serial = ? COLLATE NOCASE",
                    (printer.serial,)).fetchone()
            profile_id = printer.profile_id or None
            if profile_id and not self._conn.execute(
                    "SELECT 1 FROM profile WHERE id = ?", (profile_id,)).fetchone():
                profile_id = None  # perfil ausente é órfão relatado na migração, não FK quebrada
            values = (
                printer.serial, printer.name, printer.short_name, printer.model,
                profile_id, printer.location, printer.node_name, printer.asset_tag,
                printer.mac_address, printer.ip, printer.base_url,
                printer.maintenance_path, int(printer.maintenance_auth_required),
                printer.printer_pool_id, printer.printer_pool_name,
                int(printer.active), _dumps(dict(printer.extra)),
            )
            if existing:
                printer_id = int(existing[0])
                self._conn.execute(
                    "UPDATE printer SET serial=?, name=?, short_name=?, model=?, "
                    "profile_id=?, location=?, node_name=?, asset_tag=?, mac_address=?, "
                    "ip=?, base_url=?, maintenance_path=?, maintenance_auth_required=?, "
                    "printer_pool_id=?, printer_pool_name=?, active=?, extra_json=? "
                    "WHERE id=?", (*values, printer_id))
            elif printer.id is not None:
                printer_id = printer.id
                self._conn.execute(
                    "INSERT INTO printer (id, serial, name, short_name, model, profile_id, "
                    "location, node_name, asset_tag, mac_address, ip, base_url, "
                    "maintenance_path, maintenance_auth_required, printer_pool_id, "
                    "printer_pool_name, active, extra_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                    (printer_id, *values))
            else:
                cur = self._conn.execute(
                    "INSERT INTO printer (serial, name, short_name, model, profile_id, "
                    "location, node_name, asset_tag, mac_address, ip, base_url, "
                    "maintenance_path, maintenance_auth_required, printer_pool_id, "
                    "printer_pool_name, active, extra_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", values)
                printer_id = int(cur.lastrowid)
        return self.get_printer(printer_id)

    def _printer_from_row(self, row) -> Printer:
        return Printer(
            id=row["id"], serial=row["serial"], name=row["name"],
            short_name=row["short_name"], model=row["model"],
            profile_id=row["profile_id"] or "", location=row["location"],
            node_name=row["node_name"], asset_tag=row["asset_tag"],
            mac_address=row["mac_address"], ip=row["ip"], base_url=row["base_url"],
            maintenance_path=row["maintenance_path"],
            maintenance_auth_required=bool(row["maintenance_auth_required"]),
            printer_pool_id=row["printer_pool_id"],
            printer_pool_name=row["printer_pool_name"],
            active=bool(row["active"]), extra=json.loads(row["extra_json"]),
        )

    def get_printer(self, printer_id: int) -> Optional[Printer]:
        row = self._conn.execute("SELECT * FROM printer WHERE id = ?", (printer_id,)).fetchone()
        return None if row is None else self._printer_from_row(row)

    def get_printer_by_serial(self, serial: str) -> Optional[Printer]:
        row = self._conn.execute(
            "SELECT * FROM printer WHERE serial = ? COLLATE NOCASE", (str(serial),)).fetchone()
        return None if row is None else self._printer_from_row(row)

    def list_printers(self, active_only: bool = False) -> list:
        sql = "SELECT * FROM printer" + (" WHERE active = 1" if active_only else "") + " ORDER BY id"
        return [self._printer_from_row(row) for row in self._conn.execute(sql)]

    def add_credential_ref(self, credential: CredentialRef) -> CredentialRef:
        with self.transaction():
            self._conn.execute(
                "INSERT OR IGNORE INTO credential "
                "(scope, profile_id, printer_id, vault_ref, username_hint) VALUES (?, ?, ?, ?, ?)",
                (credential.scope, credential.profile_id or None,
                 credential.printer_id, credential.vault_ref, credential.username_hint),
            )
            row = self._conn.execute(
                "SELECT id FROM credential WHERE scope=? AND vault_ref=? "
                "AND profile_id IS ? AND printer_id IS ?",
                (credential.scope, credential.vault_ref,
                 credential.profile_id or None, credential.printer_id)).fetchone()
        return CredentialRef(id=row[0], scope=credential.scope, vault_ref=credential.vault_ref,
                             profile_id=credential.profile_id,
                             printer_id=credential.printer_id,
                             username_hint=credential.username_hint)

    def list_credential_refs(self) -> list:
        return [
            CredentialRef(id=row[0], scope=row[1], profile_id=row[2] or "",
                          printer_id=row[3], vault_ref=row[4], username_hint=row[5])
            for row in self._conn.execute(
                "SELECT id, scope, profile_id, printer_id, vault_ref, username_hint "
                "FROM credential ORDER BY id")
        ]

    def upsert_catalog_entry(self, entry: ConsumableCatalogEntry) -> ConsumableCatalogEntry:
        with self.transaction():
            self._conn.execute(
                "INSERT INTO consumable_catalog (key, name, type, color) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET name=excluded.name, type=excluded.type, "
                "color=excluded.color",
                (entry.key, entry.name, entry.type, entry.color),
            )
            row = self._conn.execute(
                "SELECT id FROM consumable_catalog WHERE key = ?", (entry.key,)).fetchone()
        return ConsumableCatalogEntry(id=row[0], key=entry.key, name=entry.name,
                                      type=entry.type, color=entry.color)

    def list_catalog(self) -> list:
        return [
            ConsumableCatalogEntry(id=row[0], key=row[1], name=row[2], type=row[3], color=row[4])
            for row in self._conn.execute(
                "SELECT id, key, name, type, color FROM consumable_catalog ORDER BY key")
        ]

    # -- observation / replacement -----------------------------------------
    def add_observation(self, observation: Observation) -> Optional[int]:
        """Retorna o id, ou None se (impressora, chave, runId) já existia."""
        with self.transaction():
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO observation (printer_id, consumable_key, "
                "collected_at, level, page_counter, run_id, source, extra_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (observation.printer_id, observation.consumable_key,
                 format_instant(observation.collected_at), observation.level,
                 observation.page_counter, observation.run_id, observation.source,
                 _dumps(dict(observation.extra))),
            )
            return int(cur.lastrowid) if cur.rowcount else None

    def list_observations(self, printer_id: Optional[int] = None) -> list:
        sql = "SELECT * FROM observation"
        params: tuple = ()
        if printer_id is not None:
            sql += " WHERE printer_id = ?"
            params = (printer_id,)
        sql += " ORDER BY collected_at, id"
        return [
            Observation(id=row["id"], printer_id=row["printer_id"],
                        consumable_key=row["consumable_key"],
                        collected_at=parse_instant(row["collected_at"]),
                        level=row["level"], page_counter=row["page_counter"],
                        run_id=row["run_id"], source=row["source"],
                        extra=json.loads(row["extra_json"]))
            for row in self._conn.execute(sql, params)
        ]

    def add_replacement_event(self, event: ReplacementEvent) -> Optional[int]:
        with self.transaction():
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO replacement_event (event_id, printer_id, "
                "consumable_key, type, detected_at, registered_at, date_status, "
                "manual_entry, previous_level, current_level, page_counter, "
                "pages_since_previous, pages_cycle_status, pages_calculation_source, "
                "previous_event_id, counter_reset_suspected, extra_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (event.event_id, event.printer_id, event.consumable_key, event.type,
                 format_instant(event.detected_at) if event.detected_at else None,
                 format_instant(event.registered_at) if event.registered_at else None,
                 event.date_status, int(event.manual_entry), event.previous_level,
                 event.current_level, event.page_counter, event.pages_since_previous,
                 event.pages_cycle_status, event.pages_calculation_source,
                 event.previous_event_id, int(event.counter_reset_suspected),
                 _dumps(dict(event.extra))),
            )
            return int(cur.lastrowid) if cur.rowcount else None

    def list_replacement_events(self, printer_id: Optional[int] = None) -> list:
        sql = "SELECT * FROM replacement_event"
        params: tuple = ()
        if printer_id is not None:
            sql += " WHERE printer_id = ?"
            params = (printer_id,)
        sql += " ORDER BY COALESCE(detected_at, registered_at, ''), id"
        return [
            ReplacementEvent(
                id=row["id"], event_id=row["event_id"], printer_id=row["printer_id"],
                consumable_key=row["consumable_key"], type=row["type"],
                detected_at=parse_instant(row["detected_at"]) if row["detected_at"] else None,
                registered_at=parse_instant(row["registered_at"]) if row["registered_at"] else None,
                date_status=row["date_status"], manual_entry=bool(row["manual_entry"]),
                previous_level=row["previous_level"], current_level=row["current_level"],
                page_counter=row["page_counter"],
                pages_since_previous=row["pages_since_previous"],
                pages_cycle_status=row["pages_cycle_status"],
                pages_calculation_source=row["pages_calculation_source"],
                previous_event_id=row["previous_event_id"],
                counter_reset_suspected=bool(row["counter_reset_suspected"]),
                extra=json.loads(row["extra_json"]))
            for row in self._conn.execute(sql, params)
        ]

    # -- estoque ------------------------------------------------------------
    def upsert_stock_pool(self, pool: StockPool) -> StockPool:
        with self.transaction():
            existing = None
            if pool.id is not None:
                existing = self._conn.execute(
                    "SELECT id FROM stock_pool WHERE id = ?", (pool.id,)).fetchone()
            if existing is None and pool.legacy_pool_id:
                existing = self._conn.execute(
                    "SELECT id FROM stock_pool WHERE legacy_pool_id = ?",
                    (pool.legacy_pool_id,)).fetchone()
            values = (
                pool.legacy_pool_id, pool.consumable_key, pool.brand, pool.model,
                pool.scope_type, pool.target_printer_pool_id,
                pool.target_printer_pool_name, pool.target_printer_id,
                pool.target_printer_serial, pool.target_printer_model,
                pool.reference_printer_model,
                _dumps(list(pool.compatible_printer_models)), _dumps(dict(pool.extra)),
            )
            if existing:
                pool_id = int(existing[0])
                self._conn.execute(
                    "UPDATE stock_pool SET legacy_pool_id=?, consumable_key=?, brand=?, "
                    "model=?, scope_type=?, target_printer_pool_id=?, "
                    "target_printer_pool_name=?, target_printer_id=?, "
                    "target_printer_serial=?, target_printer_model=?, "
                    "reference_printer_model=?, compatible_models_json=?, extra_json=? "
                    "WHERE id=?", (*values, pool_id))
            else:
                cur = self._conn.execute(
                    "INSERT INTO stock_pool (legacy_pool_id, consumable_key, brand, model, "
                    "scope_type, target_printer_pool_id, target_printer_pool_name, "
                    "target_printer_id, target_printer_serial, target_printer_model, "
                    "reference_printer_model, compatible_models_json, extra_json) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", values)
                pool_id = int(cur.lastrowid)
        return self.get_stock_pool(pool_id)

    def _pool_from_row(self, row) -> StockPool:
        return StockPool(
            id=row["id"], legacy_pool_id=row["legacy_pool_id"],
            consumable_key=row["consumable_key"], brand=row["brand"], model=row["model"],
            scope_type=row["scope_type"],
            target_printer_pool_id=row["target_printer_pool_id"],
            target_printer_pool_name=row["target_printer_pool_name"],
            target_printer_id=row["target_printer_id"],
            target_printer_serial=row["target_printer_serial"],
            target_printer_model=row["target_printer_model"],
            reference_printer_model=row["reference_printer_model"],
            compatible_printer_models=tuple(json.loads(row["compatible_models_json"])),
            extra=json.loads(row["extra_json"]))

    def get_stock_pool(self, pool_id: int) -> Optional[StockPool]:
        row = self._conn.execute("SELECT * FROM stock_pool WHERE id = ?", (pool_id,)).fetchone()
        return None if row is None else self._pool_from_row(row)

    def list_stock_pools(self) -> list:
        return [self._pool_from_row(row)
                for row in self._conn.execute("SELECT * FROM stock_pool ORDER BY id")]

    def add_stock_unit(self, unit: StockUnit) -> Optional[int]:
        """Retorna o id, ou None se unit_id já existia (duplicada)."""
        with self.transaction():
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO stock_unit (unit_id, pool_id, brand, model, "
                "amount_paid_cents, purchase_date, status, used_at, used_by_printer_id, "
                "used_by_serial, replacement_event_id, discarded_at, discard_reason, "
                "movement_source, extra_json) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (unit.unit_id, unit.pool_id, unit.brand, unit.model,
                 unit.amount_paid_cents, unit.purchase_date.isoformat(), unit.status,
                 unit.used_at.isoformat() if unit.used_at else None,
                 unit.used_by_printer_id, unit.used_by_serial,
                 unit.replacement_event_id,
                 unit.discarded_at.isoformat() if unit.discarded_at else None,
                 unit.discard_reason, unit.movement_source, _dumps(dict(unit.extra))),
            )
            return int(cur.lastrowid) if cur.rowcount else None

    def list_stock_units(self, pool_id: Optional[int] = None) -> list:
        sql = "SELECT * FROM stock_unit"
        params: tuple = ()
        if pool_id is not None:
            sql += " WHERE pool_id = ?"
            params = (pool_id,)
        sql += " ORDER BY purchase_date, id"
        return [
            StockUnit(
                id=row["id"], unit_id=row["unit_id"], pool_id=row["pool_id"],
                brand=row["brand"], model=row["model"],
                amount_paid_cents=row["amount_paid_cents"],
                purchase_date=parse_date(row["purchase_date"]), status=row["status"],
                used_at=parse_date(row["used_at"]) if row["used_at"] else None,
                used_by_printer_id=row["used_by_printer_id"],
                used_by_serial=row["used_by_serial"],
                replacement_event_id=row["replacement_event_id"],
                discarded_at=parse_date(row["discarded_at"]) if row["discarded_at"] else None,
                discard_reason=row["discard_reason"],
                movement_source=row["movement_source"],
                extra=json.loads(row["extra_json"]))
            for row in self._conn.execute(sql, params)
        ]

    # -- quarentena / estado da migração / conferência ----------------------
    def record_quarantine(self, source: str, error: str, detail: Optional[dict] = None) -> None:
        with self.transaction():
            self._conn.execute(
                "INSERT INTO quarantine (source, error, detail_json, quarantined_at) "
                "VALUES (?, ?, ?, ?)",
                (str(source), str(error), _dumps(detail or {}), _now_iso()))

    def list_quarantine(self) -> list:
        return [
            {"id": row[0], "source": row[1], "error": row[2],
             "detail": json.loads(row[3]), "quarantinedAt": row[4]}
            for row in self._conn.execute(
                "SELECT id, source, error, detail_json, quarantined_at "
                "FROM quarantine ORDER BY id")
        ]

    def migration_completed(self) -> Optional[dict]:
        row = self._conn.execute(
            "SELECT source_fingerprint, completed_at, report_json FROM migration_state "
            "WHERE id = 1").fetchone()
        if row is None:
            return None
        return {"sourceFingerprint": row[0], "completedAt": row[1],
                "report": json.loads(row[2])}

    def mark_migration_completed(self, source_fingerprint: str, report: dict) -> None:
        with self.transaction():
            self._conn.execute(
                "INSERT INTO migration_state (id, source_fingerprint, completed_at, report_json) "
                "VALUES (1, ?, ?, ?) ON CONFLICT(id) DO UPDATE SET "
                "source_fingerprint=excluded.source_fingerprint, "
                "completed_at=excluded.completed_at, report_json=excluded.report_json",
                (source_fingerprint, _now_iso(), _dumps(report)))

    def counts(self) -> dict:
        return {
            table: int(self._conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])
            for table in _ENTITY_TABLES
        }

    def content_hash(self) -> str:
        """Hash determinístico do conteúdo (conferência pós-migração/exportação).

        Só o conteúdo entra: colunas voláteis de bookkeeping (``updated_at``,
        ``quarantined_at``, carimbo/geração do derivado) ficam fora, senão o
        mesmo conteúdo migrado em outro segundo — ou em outra máquina — gera
        hash diferente e a conferência de volta (backup -> remigração)
        falha sem nada ter mudado. Caminhos relativos são normalizados para
        POSIX pelo mesmo motivo (separador do SO não é conteúdo).
        """
        digest = hashlib.sha256()
        for table in _ENTITY_TABLES:
            digest.update(table.encode())
            volatile = _VOLATILE_HASH_COLUMNS.get(table, ())
            for row in self._conn.execute(f"SELECT * FROM {table} ORDER BY 1, 2"):
                record = {key: _canonical_hash_value(value)
                          for key, value in dict(row).items()
                          if key not in volatile}
                digest.update(_dumps(record).encode("utf-8"))
        return digest.hexdigest()
