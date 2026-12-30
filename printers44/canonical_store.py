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
import os
import json
import re
import sqlite3
import threading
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

SCHEMA_VERSION = 4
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

_MIGRATION_3 = """
ALTER TABLE profile ADD COLUMN extra_json TEXT NOT NULL DEFAULT '{}';
CREATE TABLE IF NOT EXISTS counter_observation (
    id INTEGER PRIMARY KEY,
    printer_id INTEGER NOT NULL REFERENCES printer(id) ON DELETE CASCADE,
    collected_at TEXT NOT NULL,
    page_counter INTEGER NOT NULL CHECK (page_counter >= 0),
    run_id TEXT NOT NULL DEFAULT '',
    extra_json TEXT NOT NULL DEFAULT '{}'
);
CREATE UNIQUE INDEX IF NOT EXISTS counter_observation_run_unique
    ON counter_observation (printer_id, run_id) WHERE run_id <> '';
CREATE INDEX IF NOT EXISTS counter_observation_printer_time
    ON counter_observation (printer_id, collected_at);
CREATE TABLE IF NOT EXISTS idempotency_record (
    operation TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    result_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL,
    PRIMARY KEY (operation, idempotency_key)
);
CREATE INDEX IF NOT EXISTS observation_collected_desc
    ON observation (collected_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS observation_key_time
    ON observation (consumable_key, collected_at);
"""

_MIGRATION_4 = """
ALTER TABLE printer ADD COLUMN display_order INTEGER NOT NULL DEFAULT 0;
UPDATE printer SET display_order = id;
CREATE INDEX IF NOT EXISTS printer_display_order
    ON printer (active, display_order, id);
"""

MIGRATIONS = ((1, _MIGRATION_1), (2, _MIGRATION_2), (3, _MIGRATION_3),
              (4, _MIGRATION_4))

_ENTITY_TABLES = (
    "settings", "profile", "printer", "credential", "consumable_catalog",
    "observation", "replacement_event", "stock_pool", "stock_unit",
    "policy", "derived_state", "quarantine", "counter_observation",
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


_schema_ready = {}
_schema_ready_lock = threading.Lock()
_counter_points_cache = {}


def db_file_stamp(path):
    parts = []
    for suffix in ("", "-wal"):
        try:
            stat = os.stat(str(path) + suffix)
            parts.append((stat.st_mtime_ns, stat.st_size))
        except OSError:
            parts.append(None)
    return tuple(parts)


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
            # Schema já conferido neste processo para este arquivo
            # inalterado: pular _migrate/chmod a cada abertura (eram
            # dezenas de aberturas por request nas páginas).
            stamp = None
            if self.path != ":memory:":
                try:
                    stat = os.stat(self.path)
                    stamp = (stat.st_mtime_ns, stat.st_size)
                except OSError:
                    stamp = None
            with _schema_ready_lock:
                ready = stamp is not None and _schema_ready.get(self.path) == stamp
            if not ready:
                self._migrate()
                if os.name != "nt" and str(self.path) != ":memory:":
                    try:
                        os.chmod(self.path, 0o600)
                    except OSError:
                        pass
                if stamp is not None:
                    try:
                        stat = os.stat(self.path)
                        stamp = (stat.st_mtime_ns, stat.st_size)
                    except OSError:
                        pass
                    with _schema_ready_lock:
                        _schema_ready[self.path] = stamp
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
    def connection(self):
        return self._conn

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
            # Derivado é retrato, não histórico: mantém só as últimas
            # gerações por (kind, scope) para o banco não crescer a cada coleta.
            self._conn.execute(
                "DELETE FROM derived_state WHERE kind = ? AND scope = ? "
                "AND generation <= ? - 3", (kind, scope, state.generation))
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
    def upsert_profile(self, profile: Profile, extra: Optional[dict] = None) -> Profile:
        with self.transaction():
            self._conn.execute(
                "INSERT INTO profile (id, name, selectors_json, extra_json) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET name=excluded.name, "
                "selectors_json=excluded.selectors_json, extra_json=excluded.extra_json",
                (profile.id, profile.name, _dumps(dict(profile.selectors)),
                 _dumps(extra or {})),
            )
        return profile

    def list_profiles(self) -> list:
        return [
            Profile(id=row[0], name=row[1], selectors=json.loads(row[2]))
            for row in self._conn.execute("SELECT id, name, selectors_json FROM profile ORDER BY id")
        ]

    def list_profile_records(self) -> list:
        """Perfis no formato legado (dict completo do fabricante)."""
        records = []
        for row in self._conn.execute(
                "SELECT id, name, selectors_json, extra_json FROM profile ORDER BY id"):
            extra = json.loads(row[3] or "{}")
            if isinstance(extra, dict) and extra.get("id"):
                records.append(extra)
            else:
                records.append({"id": row[0], "name": row[1],
                                "selectors": json.loads(row[2])})
        return records

    def replace_profile_records(self, records: list) -> None:
        with self.transaction():
            self._conn.execute("DELETE FROM profile")
            for item in records:
                self._conn.execute(
                    "INSERT INTO profile (id, name, selectors_json, extra_json) "
                    "VALUES (?, ?, ?, ?)",
                    (str(item.get("id") or ""), str(item.get("name") or ""),
                     _dumps(item.get("selectors") or {}), _dumps(item)))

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
                    "printer_pool_name, active, extra_json, display_order) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                    "(SELECT COALESCE(MAX(display_order), 0) + 1 FROM printer))",
                    (printer_id, *values))
            else:
                cur = self._conn.execute(
                    "INSERT INTO printer (serial, name, short_name, model, profile_id, "
                    "location, node_name, asset_tag, mac_address, ip, base_url, "
                    "maintenance_path, maintenance_auth_required, printer_pool_id, "
                    "printer_pool_name, active, extra_json, display_order) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, "
                    "(SELECT COALESCE(MAX(display_order), 0) + 1 FROM printer))", values)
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
            active=bool(row["active"]),
            display_order=int(row["display_order"] or 0),
            extra=json.loads(row["extra_json"]),
        )

    def get_printer(self, printer_id: int) -> Optional[Printer]:
        row = self._conn.execute("SELECT * FROM printer WHERE id = ?", (printer_id,)).fetchone()
        return None if row is None else self._printer_from_row(row)

    def get_printer_by_serial(self, serial: str) -> Optional[Printer]:
        row = self._conn.execute(
            "SELECT * FROM printer WHERE serial = ? COLLATE NOCASE", (str(serial),)).fetchone()
        return None if row is None else self._printer_from_row(row)

    def list_printers(self, active_only: bool = False) -> list:
        sql = ("SELECT * FROM printer" + (" WHERE active = 1" if active_only else "")
               + " ORDER BY display_order, id")
        return [self._printer_from_row(row) for row in self._conn.execute(sql)]

    def reorder_printers(self, serials) -> list:
        """Grava a ordem de exibição da frota (display_order sequencial).

        Recebe os seriais na ordem desejada; impressora fora da lista
        (nova/inativa) vai para o fim preservando a ordem atual entre
        elas. Serial desconhecido ou duplicado é erro, sem gravar nada.
        """
        wanted = [str(item or "").strip() for item in (serials or [])]
        if any(not item for item in wanted):
            raise DomainError("Ordem de impressoras com serial vazio.")
        folded = [item.casefold() for item in wanted]
        if len(set(folded)) != len(folded):
            raise DomainError("Ordem de impressoras com serial duplicado.")
        with self.transaction():
            rows = self._conn.execute(
                "SELECT id, serial FROM printer ORDER BY display_order, id"
            ).fetchall()
            by_serial = {row[1].casefold(): row[0] for row in rows}
            unknown = [item for item in wanted if item.casefold() not in by_serial]
            if unknown:
                raise DomainError(
                    "Ordem de impressoras com serial desconhecido: "
                    + ", ".join(unknown))
            ordered_ids = [by_serial[key] for key in folded]
            ordered_ids += [row[0] for row in rows if row[0] not in set(ordered_ids)]
            for position, printer_id in enumerate(ordered_ids, start=1):
                self._conn.execute(
                    "UPDATE printer SET display_order = ? WHERE id = ?",
                    (position, printer_id))
        return [printer.serial for printer in self.list_printers()]

    def delete_printer_permanently(self, serial: str):
        """Apaga a impressora e todos os dados dela, numa transação.

        Observações, contador, trocas e credenciais referenciadas saem
        por CASCADE; estado derivado do serial é apagado. Estoque:
        unidades compradas NÃO são apagadas — as usadas por ela perdem
        o vínculo (status e compra preservados); pools específicos
        perdem o alvo. Retorna contagens do que saiu, ou None se o
        serial não existe.
        """
        with self.transaction():
            row = self._conn.execute(
                "SELECT id, serial, name FROM printer WHERE serial = ? COLLATE NOCASE",
                (str(serial),)).fetchone()
            if row is None:
                return None
            printer_id, real_serial, name = row[0], row[1], row[2]
            counts = {}
            for table in ("observation", "counter_observation",
                          "replacement_event", "credential"):
                counts[table] = self._conn.execute(
                    f"SELECT COUNT(*) FROM {table} WHERE printer_id = ?",
                    (printer_id,)).fetchone()[0]
            counts["derived_state"] = self._conn.execute(
                "SELECT COUNT(*) FROM derived_state WHERE scope = ?",
                (real_serial,)).fetchone()[0]
            counts["stock_units_unlinked"] = self._conn.execute(
                "SELECT COUNT(*) FROM stock_unit WHERE used_by_printer_id = ?",
                (printer_id,)).fetchone()[0]
            self._conn.execute(
                "UPDATE stock_unit SET used_by_printer_id = NULL, "
                "used_by_serial = '' WHERE used_by_printer_id = ?",
                (printer_id,))
            self._conn.execute(
                "UPDATE stock_pool SET target_printer_id = NULL, "
                "target_printer_serial = '' WHERE target_printer_id = ?",
                (printer_id,))
            self._conn.execute(
                "DELETE FROM derived_state WHERE scope = ?", (real_serial,))
            self._conn.execute("DELETE FROM printer WHERE id = ?", (printer_id,))
        return {"serial": real_serial, "name": name, "removed": counts}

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

    # -- registros legados (dict) sobre as tabelas canônicas ----------------
    # A v5 lê/grava só no banco; os dicts são o formato de domínio que as
    # telas e regras já conhecem, reconstruídos das colunas + extra_json.

    def list_printer_records(self, active_only: bool = False) -> list:
        records = []
        for printer in self.list_printers(active_only=active_only):
            record = dict(printer.extra) if isinstance(printer.extra, dict) else {}
            record.update({
                "id": printer.id, "serial": printer.serial,
                "name": printer.name or record.get("name") or printer.serial,
                "model": printer.model or record.get("model") or "",
                "location": printer.location or record.get("location") or "",
                "printerPoolId": printer.printer_pool_id or record.get("printerPoolId") or "",
                "printerPoolName": printer.printer_pool_name or record.get("printerPoolName") or "",
                "active": printer.active,
            })
            record["displayOrder"] = getattr(printer, "display_order", 0)
            if printer.profile_id and not record.get("manufacturer"):
                record["manufacturer"] = printer.profile_id
            records.append(record)
        return records

    def upsert_printer_record(self, record: dict, active: Optional[bool] = None):
        serial = str(record.get("serial") or "").strip()
        if not serial:
            raise DomainError("Impressora sem serial não entra no banco.")
        existing = self.get_printer_by_serial(serial)
        manufacturer = str(record.get("manufacturer") or "").strip().casefold()
        printer = Printer(
            id=record.get("id") if isinstance(record.get("id"), int) else None,
            serial=serial,
            name=str(record.get("name") or serial),
            short_name=str(record.get("shortName") or ""),
            model=str(record.get("model") or ""),
            profile_id=manufacturer or (existing.profile_id if existing else ""),
            location=str(record.get("location") or ""),
            node_name=str(record.get("nodeName") or ""),
            asset_tag=str(record.get("assetTag") or ""),
            mac_address=str(record.get("macAddress") or ""),
            ip=str(record.get("ip") or ""),
            base_url=str(record.get("baseUrl") or ""),
            maintenance_path=str(record.get("maintenancePath") or ""),
            maintenance_auth_required=bool(record.get("maintenanceAuthRequired")),
            printer_pool_id=str(record.get("printerPoolId") or ""),
            printer_pool_name=str(record.get("printerPoolName") or ""),
            active=(existing.active if existing else False) if active is None else bool(active),
            extra=dict(record),
        )
        return self.upsert_printer(printer)

    def sync_printer_registry(self, records: list) -> None:
        """Cadastro ativo = exatamente estes seriais; histórico é preservado."""
        with self.transaction():
            active_serials = set()
            for record in records:
                saved = self.upsert_printer_record(record, active=True)
                active_serials.add(saved.serial.casefold())
            for printer in self.list_printers():
                if printer.active and printer.serial.casefold() not in active_serials:
                    self._conn.execute(
                        "UPDATE printer SET active = 0 WHERE id = ?", (printer.id,))

    def set_printer_active(self, serial: str, active: bool) -> None:
        with self.transaction():
            self._conn.execute(
                "UPDATE printer SET active = ? WHERE serial = ? COLLATE NOCASE",
                (int(active), str(serial)))

    def ensure_printer(self, serial: str, name: str = "", model: str = "",
                       location: str = "", printer_id=None):
        existing = self.get_printer_by_serial(serial)
        if existing is not None:
            return existing
        return self.upsert_printer_record(
            {"id": printer_id, "serial": serial, "name": name or serial,
             "model": model or "", "location": location or ""}, active=False)

    # observações / contador / trocas em dict
    def insert_observation_dict(self, printer_id: int, observation: dict):
        from .domain_types import parse_legacy_instant
        collected = parse_legacy_instant(observation.get("collectedAt"), "collectedAt")
        return self.add_observation(Observation(
            printer_id=printer_id,
            consumable_key=str(observation.get("key") or observation.get("consumableKey") or ""),
            collected_at=collected, level=observation.get("level"),
            page_counter=observation.get("pageCounter"),
            run_id=str(observation.get("runId") or ""),
            source=str(observation.get("source") or ""), extra=dict(observation)))

    def observations_for(self, printer_id: int, consumable_key: Optional[str] = None) -> list:
        sql = "SELECT extra_json FROM observation WHERE printer_id = ?"
        params: list = [printer_id]
        if consumable_key:
            sql += " AND consumable_key = ?"
            params.append(consumable_key)
        sql += " ORDER BY collected_at, id"
        return [json.loads(row[0]) for row in self._conn.execute(sql, params)]

    def latest_observation(self, printer_id: int, consumable_key: str):
        row = self._conn.execute(
            "SELECT extra_json FROM observation WHERE printer_id = ? "
            "AND consumable_key = ? ORDER BY collected_at DESC, id DESC LIMIT 1",
            (printer_id, consumable_key)).fetchone()
        return None if row is None else json.loads(row[0])

    def insert_counter_dict(self, printer_id: int, observation: dict):
        from .domain_types import parse_legacy_instant
        collected = parse_legacy_instant(observation.get("collectedAt"), "collectedAt")
        with self.transaction():
            cur = self._conn.execute(
                "INSERT OR IGNORE INTO counter_observation "
                "(printer_id, collected_at, page_counter, run_id, extra_json) "
                "VALUES (?, ?, ?, ?, ?)",
                (printer_id, format_instant(collected),
                 int(observation["pageCounter"]),
                 str(observation.get("runId") or ""), _dumps(dict(observation))))
            return int(cur.lastrowid) if cur.rowcount else None

    def counter_observations_for(self, printer_id: int) -> list:
        return [json.loads(row[0]) for row in self._conn.execute(
            "SELECT extra_json FROM counter_observation WHERE printer_id = ? "
            "ORDER BY collected_at, id", (printer_id,))]

    def latest_counter_observation(self, printer_id: int):
        row = self._conn.execute(
            "SELECT extra_json FROM counter_observation WHERE printer_id = ? "
            "ORDER BY collected_at DESC, id DESC LIMIT 1", (printer_id,)).fetchone()
        return None if row is None else json.loads(row[0])

    def insert_event_dict(self, printer_id: int, event: dict):
        from .domain_types import parse_legacy_instant
        detected = parse_legacy_instant(event.get("detectedAt"), "detectedAt")
        date_status = str(event.get("dateStatus") or ("known" if detected else "unknown"))
        if date_status == "unknown":
            detected = None
        return self.add_replacement_event(ReplacementEvent(
            event_id=str(event.get("eventId") or ""), printer_id=printer_id,
            consumable_key=str(event.get("consumableKey") or ""),
            type=str(event.get("type") or "replacement_detected"),
            detected_at=detected,
            registered_at=parse_legacy_instant(event.get("registeredAt"), "registeredAt"),
            date_status=date_status,
            manual_entry=bool(event.get("manualEntry")
                              or event.get("type") == "replacement_registered"),
            previous_level=event.get("previousLevel"),
            current_level=event.get("currentLevel"),
            page_counter=event.get("pageCounter"),
            pages_since_previous=event.get("pagesSincePreviousReplacement"),
            pages_cycle_status=str(event.get("pagesCycleStatus") or "unknown"),
            pages_calculation_source=str(event.get("pagesCalculationSource")
                                         or "no_counter_baseline"),
            previous_event_id=event.get("previousReplacementEventId") or None,
            counter_reset_suspected=bool(event.get("counterResetSuspected")),
            extra=dict(event)))

    def events_for(self, printer_id: Optional[int] = None,
                   consumable_key: Optional[str] = None) -> list:
        sql = "SELECT extra_json FROM replacement_event WHERE 1 = 1"
        params: list = []
        if printer_id is not None:
            sql += " AND printer_id = ?"
            params.append(printer_id)
        if consumable_key:
            sql += " AND consumable_key = ?"
            params.append(consumable_key)
        sql += " ORDER BY COALESCE(detected_at, registered_at, ''), id"
        return [json.loads(row[0]) for row in self._conn.execute(sql, params)]

    def get_event_dict(self, event_id: str):
        row = self._conn.execute(
            "SELECT printer_id, extra_json FROM replacement_event WHERE event_id = ?",
            (str(event_id),)).fetchone()
        return None if row is None else (int(row[0]), json.loads(row[1]))

    def update_event_dict(self, printer_id: int, event: dict) -> None:
        with self.transaction():
            self._conn.execute("DELETE FROM replacement_event WHERE event_id = ?",
                               (str(event.get("eventId") or ""),))
            self.insert_event_dict(printer_id, event)

    def delete_event(self, event_id: str) -> bool:
        with self.transaction():
            cur = self._conn.execute(
                "DELETE FROM replacement_event WHERE event_id = ?", (str(event_id),))
            return bool(cur.rowcount)

    # derivado / idempotência
    def latest_derived_by_scope(self, kind: str) -> dict:
        result = {}
        for row in self._conn.execute(
                "SELECT scope, payload_json FROM derived_state WHERE kind = ? "
                "ORDER BY scope, generation", (kind,)):
            result[row[0]] = json.loads(row[1])
        return result

    def delete_derived_state(self, kind: str, scope: str = "") -> None:
        with self.transaction():
            self._conn.execute(
                "DELETE FROM derived_state WHERE kind = ? AND scope = ?", (kind, scope))

    def get_idempotency(self, operation: str, key: str):
        row = self._conn.execute(
            "SELECT fingerprint, result_json FROM idempotency_record "
            "WHERE operation = ? AND idempotency_key = ?", (operation, key)).fetchone()
        return None if row is None else (row[0], json.loads(row[1]))

    def put_idempotency(self, operation: str, key: str, fingerprint: str,
                        result: Any) -> None:
        with self.transaction():
            self._conn.execute(
                "INSERT OR REPLACE INTO idempotency_record "
                "(operation, idempotency_key, fingerprint, result_json, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (operation, key, fingerprint, _dumps(result), _now_iso()))
            self._conn.execute(
                "DELETE FROM idempotency_record WHERE rowid IN "
                "(SELECT rowid FROM idempotency_record "
                "ORDER BY created_at DESC, rowid DESC LIMIT -1 OFFSET 500)")

    # estoque em dict (pool com purchases), como as regras já consomem
    def load_pool_records(self, consumable_key: Optional[str] = None) -> list:
        pools = []
        for pool in self.list_stock_pools():
            if consumable_key and pool.consumable_key != consumable_key:
                continue
            record = dict(pool.extra) if isinstance(pool.extra, dict) else {}
            record.update({
                "schemaVersion": 1, "poolId": pool.legacy_pool_id or f"pool-{pool.id}",
                "consumableKey": pool.consumable_key,
                "consumableName": record.get("consumableName") or pool.consumable_key,
                "brand": pool.brand, "model": pool.model,
                "allocationType": pool.scope_type, "stockScopeType": pool.scope_type,
                "targetPrinterPoolId": pool.target_printer_pool_id,
                "targetPrinterPoolName": pool.target_printer_pool_name,
                "targetPrinterSerial": pool.target_printer_serial,
                "targetPrinterModel": pool.target_printer_model,
                "referencePrinterModel": pool.reference_printer_model,
                "compatiblePrinterModels": list(pool.compatible_printer_models),
                "path": f"db://stock_pool/{pool.legacy_pool_id or pool.id}",
                "purchases": [],
            })
            for unit in self.list_stock_units(pool.id):
                item = dict(unit.extra) if isinstance(unit.extra, dict) else {}
                item.update({
                    "id": unit.unit_id, "brand": unit.brand, "model": unit.model,
                    "amountPaid": unit.amount_paid_cents / 100,
                    "purchaseDate": unit.purchase_date.isoformat(),
                    "stockStatus": unit.status,
                })
                if unit.used_at:
                    item["usedAt"] = unit.used_at.isoformat()
                if unit.used_by_serial:
                    item["usedByPrinterSerial"] = unit.used_by_serial
                if unit.replacement_event_id:
                    item["replacementEventId"] = unit.replacement_event_id
                if unit.discarded_at:
                    item["discardedAt"] = unit.discarded_at.isoformat()
                if unit.discard_reason:
                    item["discardReason"] = unit.discard_reason
                if unit.movement_source:
                    item["stockMovementSource"] = unit.movement_source
                record["purchases"].append(item)
            pools.append(record)
        return pools

    def save_pool_records(self, pools: list) -> None:
        """Substitui pools/unidades numa transação (conjuntos pequenos)."""
        from .domain_types import parse_date, price_to_cents
        with self.transaction():
            self._conn.execute("DELETE FROM stock_unit")
            self._conn.execute("DELETE FROM stock_pool")
            for record in pools:
                scope = str(record.get("stockScopeType")
                            or record.get("allocationType") or "shared")
                if scope not in ("shared", "model_specific",
                                 "printer_pool", "printer_specific"):
                    scope = "shared"
                target_serial = str(record.get("targetPrinterSerial") or "")
                target = self.get_printer_by_serial(target_serial) if target_serial else None
                extra = {k: v for k, v in record.items()
                         if k not in ("purchases", "path")}
                saved = self.upsert_stock_pool(StockPool(
                    consumable_key=str(record.get("consumableKey") or ""),
                    brand=str(record.get("brand") or ""),
                    model=str(record.get("model") or ""), scope_type=scope,
                    target_printer_pool_id=str(record.get("targetPrinterPoolId") or ""),
                    target_printer_pool_name=str(record.get("targetPrinterPoolName") or ""),
                    target_printer_id=target.id if target else None,
                    target_printer_serial=target_serial,
                    target_printer_model=str(record.get("targetPrinterModel") or ""),
                    reference_printer_model=str(record.get("referencePrinterModel") or ""),
                    compatible_printer_models=tuple(
                        record.get("compatiblePrinterModels") or ()),
                    legacy_pool_id=str(record.get("poolId") or ""),
                    extra=extra))
                for unit in record.get("purchases") or []:
                    used_serial = str(unit.get("usedByPrinterSerial") or "")
                    used_printer = (self.get_printer_by_serial(used_serial)
                                    if used_serial else None)
                    unit_id = str(unit.get("id") or "")
                    if not unit_id:
                        import uuid
                        unit_id = uuid.uuid4().hex[:16]
                        unit = {**unit, "id": unit_id}
                    self.add_stock_unit(StockUnit(
                        unit_id=unit_id, pool_id=saved.id,
                        brand=str(unit.get("brand") or record.get("brand") or ""),
                        model=str(unit.get("model") or record.get("model") or ""),
                        amount_paid_cents=price_to_cents(unit.get("amountPaid") or 0),
                        purchase_date=parse_date(unit.get("purchaseDate")),
                        status=str(unit.get("stockStatus") or "available"),
                        used_at=parse_date(unit["usedAt"]) if unit.get("usedAt") else None,
                        used_by_printer_id=used_printer.id if used_printer else None,
                        used_by_serial=used_serial,
                        replacement_event_id=unit.get("replacementEventId") or None,
                        discarded_at=(parse_date(unit["discardedAt"])
                                      if unit.get("discardedAt") else None),
                        discard_reason=str(unit.get("discardReason") or ""),
                        movement_source=str(unit.get("stockMovementSource") or ""),
                        extra=dict(unit)))


    # consultas do caminho quente (v5)
    def tracked_consumables(self, printer_id: int) -> list:
        catalog = {entry.key: entry for entry in self.list_catalog()}
        result = []
        for row in self._conn.execute(
                "SELECT consumable_key, MAX(collected_at) AS latest_at "
                "FROM observation WHERE printer_id = ? "
                "GROUP BY consumable_key ORDER BY consumable_key", (printer_id,)):
            key = row[0]
            latest = self.latest_observation(printer_id, key) or {}
            entry = catalog.get(key)
            item = {"key": key,
                    "name": latest.get("name") or (entry.name if entry else key),
                    "_latestAt": row[1] or ""}
            type_ = latest.get("type") or (entry.type if entry else None)
            color = latest.get("color") or (entry.color if entry else None)
            if type_:
                item["type"] = type_
            if color:
                item["color"] = color
            result.append(item)
        return result

    def observation_rows(self, printer_id: int, consumable_key=None) -> list:
        sql = ("SELECT consumable_key, collected_at, level, page_counter, "
               "run_id, source, extra_json FROM observation "
               "WHERE printer_id = ?")
        params = [printer_id]
        if consumable_key:
            sql += " AND consumable_key = ?"
            params.append(consumable_key)
        sql += " ORDER BY collected_at, id"
        rows = []
        for row in self._conn.execute(sql, params):
            extra = json.loads(row[6] or "{}")
            rows.append({
                "key": row[0], "consumableKey": row[0],
                "name": extra.get("name") or row[0],
                "type": extra.get("type"), "color": extra.get("color"),
                "collectedAt": row[1], "level": row[2],
                "pageCounter": row[3], "runId": row[4], "source": row[5],
                "serial": extra.get("serial"), "printerName": extra.get("printerName"),
            })
        return rows

    def counter_points(self, printer_ids=None) -> list:
        """Pontos de contador (observações + contador próprio), com serial.

        Cache por carimbo do arquivo (+WAL): relatórios/ECO/home pedem
        os pontos várias vezes por request e a varredura completa era
        o gargalo. Escrita muda o carimbo e invalida sozinho.
        """
        cache_key = None
        if printer_ids is None and self.path != ":memory:":
            cache_key = (self.path, db_file_stamp(self.path))
            with _schema_ready_lock:
                cached = _counter_points_cache.get(cache_key)
            if cached is not None:
                return [dict(point) for point in cached]
        where = ""
        params = []
        if printer_ids is not None:
            ids = [int(item) for item in printer_ids]
            if not ids:
                return []
            where = f"WHERE o.printer_id IN ({','.join('?' * len(ids))})"
            params = ids
        sql = f"""
            SELECT p.serial, o.collected_at, o.page_counter
            FROM observation o JOIN printer p ON p.id = o.printer_id
            {where} {'AND' if where else 'WHERE'} o.page_counter IS NOT NULL
            UNION
            SELECT p.serial, c.collected_at, c.page_counter
            FROM counter_observation c JOIN printer p ON p.id = c.printer_id
            {where.replace('o.printer_id', 'c.printer_id')}
            ORDER BY 1, 2
        """
        points = [{"serial": row[0], "collectedAt": row[1],
                   "pageCounter": row[2]}
                  for row in self._conn.execute(sql, (*params, *params))]
        if cache_key is not None:
            with _schema_ready_lock:
                _counter_points_cache.clear()
                _counter_points_cache[cache_key] = points
            return [dict(point) for point in points]
        return points

    def report_catalogs(self) -> dict:
        printers = []
        for record in self.list_printer_records():
            printers.append({"serial": record.get("serial"),
                             "name": record.get("name") or record.get("serial"),
                             "active": bool(record.get("active", True))})
        supplies = {}
        for entry in self.list_catalog():
            supplies[entry.key] = entry.name
        for row in self._conn.execute(
                "SELECT DISTINCT consumable_key FROM observation "
                "UNION SELECT DISTINCT consumable_key FROM replacement_event"):
            supplies.setdefault(row[0], row[0])
        return {"printers": printers,
                "supplies": [{"key": key, "name": supplies[key]}
                             for key in sorted(supplies)]}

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
