"""Migração única dos JSONs legados para o SQLite (v5: fonte única).

Uso:
    python -m printers44.migrate_json --root <raiz> --dry-run
    python -m printers44.migrate_json --root <raiz>
    python -m printers44.migrate_json --root <raiz> --export-to <destino>

Regras: dry-run não escreve nada; migração faz backup datado da origem antes,
grava tudo numa transação, confere contagens/hash e marca a conclusão
(segunda execução é no-op, salvo --force). Arquivo/registro corrompido vai
para quarentena com erro explícito e não derruba o resto. Segredos nunca são
lidos: credencial legada vira só referência de cofre.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
import tempfile
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from .canonical_store import CanonicalStore, canonical_db_path
from .domain_types import (
    ConsumableCatalogEntry,
    CredentialRef,
    DomainError,
    Observation,
    Policy,
    Printer,
    Profile,
    ReplacementEvent,
    StockPool,
    StockUnit,
    cents_to_decimal,
    infer_consumable_type_color,
    parse_date,
    parse_legacy_instant,
    price_to_cents,
    safe_component,
)

_SECRET_SETTING_FIELDS = {"ldapBindPassword", "_ldapBindPassword", "clearLdapBindPassword",
                          "password", "senha"}
# Seed de política vem de seeds/default_policy.json (Fase 3): limiares,
# regional e fatores ECO como dado, sem constante duplicada aqui.
from .policy import default_policy as _default_policy

_LEGACY_POLICY_SEED = {**_default_policy().values,
                       "origin": "seed de política (seeds/default_policy.json)"}


class _Scan:
    def __init__(self, root: Path):
        self.root = root
        self.profiles: list = []
        self.printers: list = []
        self.catalog: dict = {}
        self.observations: list = []          # (serial, Observation-sem-printer_id via extra)
        self.events: list = []
        self.pools: list = []                 # (StockPool, [unit dicts crus])
        self.settings: dict = {}
        self.credentials: list = []
        self.derived: list = []               # (kind, scope, payload)
        self.counter_observations: list = []  # (serial, dict)
        self.policy_values = None
        self.idempotency: list = []           # (operation, key, fingerprint, result)
        self.printer_pools: list = []
        self.orphans: list = []
        self.collisions: list = []
        self.duplicates: list = []
        self.quarantine: list = []
        self.source_files: list = []          # (relpath, abspath, hash_content: bool)
        self._printer_by_serial: dict = {}

    def quarantine_file(self, rel: str, error: Exception) -> None:
        self.quarantine.append({"source": rel, "error": f"{type(error).__name__}: {error}"})

    def add_catalog(self, key: str, name: str = "") -> None:
        key = str(key or "").strip()
        if not key or key in self.catalog:
            return
        type_, color = infer_consumable_type_color(key, name)
        self.catalog[key] = ConsumableCatalogEntry(
            key=key, name=str(name or key).strip() or key, type=type_, color=color)

    def ensure_printer(self, serial: str, name: str = "", orphan_reason: str = "") -> Printer:
        found = self._printer_by_serial.get(serial.casefold())
        if found is not None:
            return found
        printer = Printer(id=None, serial=serial, name=name or serial, active=False)
        self.printers.append(printer)
        self._printer_by_serial[serial.casefold()] = printer
        if orphan_reason:
            self.orphans.append({"kind": "printer", "serial": serial, "reason": orphan_reason})
        return printer


def _read_json(scan: _Scan, path: Path, rel: str) -> Any:
    scan.source_files.append((rel, path, True))
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        scan.quarantine_file(rel, exc)
        return None


def _scan_profiles(scan: _Scan) -> set:
    path = scan.root / "config" / "printer_selectors.json"
    if not path.is_file():
        scan.orphans.append({"kind": "profile", "reason": "config/printer_selectors.json ausente"})
        return set()
    data = _read_json(scan, path, "config/printer_selectors.json")
    if not isinstance(data, dict) or not isinstance(data.get("manufacturers"), list):
        if data is not None:
            scan.quarantine_file("config/printer_selectors.json",
                                 DomainError("esperado objeto com lista 'manufacturers'"))
        return set()
    ids = set()
    for item in data["manufacturers"]:
        try:
            profile = Profile(id=str(item.get("id") or ""), name=str(item.get("name") or ""),
                              selectors=item.get("selectors") or {})
            profile = (profile, dict(item))
        except (DomainError, AttributeError) as exc:
            scan.quarantine_file("config/printer_selectors.json", exc)
            continue
        if profile[0].id in ids:
            scan.collisions.append({"kind": "profile", "id": profile[0].id,
                                    "reason": "id de perfil duplicado; mantido o primeiro"})
            continue
        ids.add(profile[0].id)
        scan.profiles.append(profile)
    return ids


def _scan_settings_and_credentials(scan: _Scan) -> None:
    for filename, key in (("service_config.json", "service"),
                          ("access_config.json", "access"),
                          ("theme_config.json", "theme")):
        path = scan.root / "config" / filename
        if not path.is_file():
            continue
        data = _read_json(scan, path, f"config/{filename}")
        if isinstance(data, dict):
            scan.settings[key] = {k: v for k, v in data.items()
                                  if k not in _SECRET_SETTING_FIELDS}
        elif data is not None:
            scan.quarantine_file(f"config/{filename}", DomainError("esperado objeto JSON"))
    # Demais documentos de configuração/estado da v5: tudo vai ao banco.
    def _doc(filename, key, rel_prefix="config"):
        path = scan.root / rel_prefix / filename
        if not path.is_file():
            return None
        data = _read_json(scan, path, f"{rel_prefix}/{filename}")
        if isinstance(data, dict):
            scan.settings[key] = data
            return data
        if data is not None:
            scan.quarantine_file(f"{rel_prefix}/{filename}",
                                 DomainError("esperado objeto JSON"))
        return None

    notifications = _doc("notifications_config.json", "_notifications_raw")
    if isinstance(notifications, dict):
        inner = notifications.get("chatseguro")
        scan.settings["notifications.chatseguro"] = (
            {k: v for k, v in inner.items() if k not in _SECRET_SETTING_FIELDS}
            if isinstance(inner, dict) else {})
        scan.settings.pop("_notifications_raw", None)
    _doc("user_themes.json", "userThemes")
    users_path = scan.root / "config" / "local_users.json"
    if users_path.is_file():
        data = _read_json(scan, users_path, "config/local_users.json")
        if isinstance(data, list):
            scan.settings["localUsers"] = data
        elif data is not None:
            scan.quarantine_file("config/local_users.json",
                                 DomainError("esperado lista de usuários"))
    legacy_config = _doc("config.json", "_legacy_config_raw")
    if isinstance(legacy_config, dict):
        clean = {k: v for k, v in legacy_config.items() if k != "auth"}
        auth = legacy_config.get("auth")
        if isinstance(auth, dict):
            clean["auth"] = {k: v for k, v in auth.items()
                             if k not in ("username", "password")}
        scan.settings["legacyConfig"] = clean
        scan.settings.pop("_legacy_config_raw", None)
    policy_path = scan.root / "config" / "policy.json"
    if policy_path.is_file():
        data = _read_json(scan, policy_path, "config/policy.json")
        if isinstance(data, dict):
            values = data.get("values") if isinstance(data.get("values"), dict) else data
            scan.policy_values = values
        elif data is not None:
            scan.quarantine_file("config/policy.json",
                                 DomainError("esperado objeto JSON"))
    # Estado operacional em data/: notificações, pipeline e idempotência.
    state_path = scan.root / "data" / "notifications_state.json"
    if state_path.is_file():
        data = _read_json(scan, state_path, "data/notifications_state.json")
        if isinstance(data, dict):
            scan.derived.append(("notifications_state", "global", data))
        elif data is not None:
            scan.quarantine_file("data/notifications_state.json",
                                 DomainError("esperado objeto JSON"))
    pipeline_path = scan.root / "data" / "pipeline_state.json"
    if pipeline_path.is_file():
        data = _read_json(scan, pipeline_path, "data/pipeline_state.json")
        if isinstance(data, dict):
            scan.settings["pipelineState"] = data
        elif data is not None:
            scan.quarantine_file("data/pipeline_state.json",
                                 DomainError("esperado objeto JSON"))
    idem_path = scan.root / "data" / "idempotency.json"
    if idem_path.is_file():
        data = _read_json(scan, idem_path, "data/idempotency.json")
        records = data if isinstance(data, dict) else None
        if isinstance(records, dict):
            for compound, record in records.items():
                if not isinstance(record, dict):
                    continue
                operation, _, key = str(compound).partition(":")
                scan.idempotency.append((
                    operation, key, str(record.get("fingerprint") or ""),
                    record.get("result")))
        elif data is not None:
            scan.quarantine_file("data/idempotency.json",
                                 DomainError("esperado objeto JSON"))
    # Credenciais: só existência vira referência; conteúdo nunca é lido.
    for filename, scope, ref in (
            ("printer_credentials.txt", "global", "dpapi:config/printer_credentials.txt"),
            ("ldap-bind.dpapi", "global", "dpapi:config/ldap-bind.dpapi"),
            ("chatseguro.dpapi", "global", "dpapi:config/chatseguro.dpapi")):
        path = scan.root / "config" / filename
        if path.is_file():
            scan.source_files.append((f"config/{filename}", path, False))
            scan.credentials.append(CredentialRef(scope=scope, vault_ref=ref))


def _printer_from_legacy(item: dict, profile_ids: set, scan: _Scan) -> Printer:
    manufacturer = str(item.get("manufacturer") or "").strip().casefold()
    extra = dict(item)
    if manufacturer and manufacturer not in profile_ids:
        scan.orphans.append({"kind": "profile", "serial": item.get("serial"),
                             "reason": f"fabricante '{manufacturer}' sem perfil de seletores"})
    printer_id = item.get("id")
    if not isinstance(printer_id, int) or isinstance(printer_id, bool) or printer_id <= 0:
        printer_id = None
    return Printer(
        id=printer_id, serial=str(item.get("serial") or ""),
        name=str(item.get("name") or item.get("serial") or ""),
        short_name=str(item.get("shortName") or ""),
        model=str(item.get("model") or ""), profile_id=manufacturer,
        location=str(item.get("location") or ""), node_name=str(item.get("nodeName") or ""),
        asset_tag=str(item.get("assetTag") or ""), mac_address=str(item.get("macAddress") or ""),
        ip=str(item.get("ip") or ""), base_url=str(item.get("baseUrl") or ""),
        maintenance_path=str(item.get("maintenancePath") or ""),
        maintenance_auth_required=bool(item.get("maintenanceAuthRequired")),
        printer_pool_id=str(item.get("printerPoolId") or ""),
        printer_pool_name=str(item.get("printerPoolName") or ""),
        active=True, extra=extra)


def _scan_inventory(scan: _Scan, profile_ids: set) -> None:
    path = scan.root / "config" / "printer_data.json"
    if not path.is_file():
        scan.orphans.append({"kind": "inventory", "reason": "config/printer_data.json ausente"})
        return
    data = _read_json(scan, path, "config/printer_data.json")
    if data is None:
        return
    if not isinstance(data, list):
        scan.quarantine_file("config/printer_data.json", DomainError("esperado lista de impressoras"))
        return
    seen_ids: dict = {}
    seen_slugs: dict = {}
    for item in data:
        if not isinstance(item, dict):
            scan.quarantine_file("config/printer_data.json", DomainError(f"registro não-objeto: {item!r}"))
            continue
        try:
            printer = _printer_from_legacy(item, profile_ids, scan)
        except DomainError as exc:
            scan.quarantine_file("config/printer_data.json", exc)
            continue
        if printer.serial.casefold() in scan._printer_by_serial:
            scan.collisions.append({"kind": "serial", "serial": printer.serial,
                                    "reason": "serial duplicado no inventário; mantido o primeiro"})
            continue
        slug = safe_component(printer.serial)
        if slug in seen_slugs:
            scan.collisions.append({"kind": "slug", "slug": slug,
                                    "serials": [seen_slugs[slug], printer.serial],
                                    "reason": "seriais distintos geram a mesma pasta legada"})
        else:
            seen_slugs[slug] = printer.serial
        if printer.id is not None and printer.id in seen_ids:
            scan.collisions.append({"kind": "printer_id", "id": printer.id,
                                    "serials": [seen_ids[printer.id], printer.serial],
                                    "reason": "id interno duplicado; segundo recebe id novo"})
            printer = Printer(**{**printer.__dict__, "id": None})
        if printer.id is not None:
            seen_ids[printer.id] = printer.serial
        scan.printers.append(printer)
        scan._printer_by_serial[printer.serial.casefold()] = printer


def _scan_history_index(scan: _Scan) -> None:
    path = scan.root / "data" / "history" / "index.json"
    if not path.is_file():
        return
    data = _read_json(scan, path, "data/history/index.json")
    printers = data.get("printers") if isinstance(data, dict) else None
    if not isinstance(printers, list):
        return
    for meta in printers:
        if not isinstance(meta, dict):
            continue
        serial = str(meta.get("serial") or "")
        if not serial:
            continue
        existing = scan._printer_by_serial.get(serial.casefold())
        if existing is None:
            printer = Printer(id=None, serial=serial,
                              name=str(meta.get("name") or serial),
                              model=str(meta.get("model") or ""),
                              location=str(meta.get("location") or ""),
                              active=True, extra=dict(meta))
            scan.printers.append(printer)
            scan._printer_by_serial[serial.casefold()] = printer
        elif not existing.active and not any(
                item.serial.casefold() == serial.casefold() and item.active
                for item in scan.printers):
            idx = scan.printers.index(existing)
            scan.printers[idx] = Printer(**{**existing.__dict__, "active": True})
            scan._printer_by_serial[serial.casefold()] = scan.printers[idx]


def _scan_history(scan: _Scan) -> None:
    base = scan.root / "data" / "history" / "printers"
    if not base.is_dir():
        return
    seen_runs: set = set()
    seen_events: set = set()
    for directory in sorted(p for p in base.iterdir() if p.is_dir()):
        rel_dir = f"data/history/printers/{directory.name}"
        serial = ""
        meta_path = directory / "printer.json"
        if meta_path.is_file():
            meta = _read_json(scan, meta_path, f"{rel_dir}/printer.json")
            if isinstance(meta, dict):
                serial = str(meta.get("serial") or "")
                if serial and serial.casefold() not in scan._printer_by_serial:
                    printer = scan.ensure_printer(
                        serial, str(meta.get("name") or serial),
                        "histórico de impressora fora do inventário ativo (inativa)")
                    # preserva metadados legados no extra
                    idx = scan.printers.index(printer)
                    scan.printers[idx] = Printer(
                        **{**printer.__dict__, "model": str(meta.get("model") or ""),
                           "location": str(meta.get("location") or ""), "extra": dict(meta)})
                    scan._printer_by_serial[serial.casefold()] = scan.printers[idx]
        for readings_name in ("readings", "consumables"):
         readings = directory / readings_name
         if readings.is_dir():
            for path in sorted(readings.glob("*.json")):
                rel = f"{rel_dir}/{readings_name}/{path.name}"
                data = _read_json(scan, path, rel)
                if not isinstance(data, dict) or not isinstance(data.get("observations"), list):
                    if data is not None:
                        scan.quarantine_file(rel, DomainError("esperado objeto com lista 'observations'"))
                    continue
                consumable = data.get("consumable") or {}
                for obs in data["observations"]:
                    if not isinstance(obs, dict):
                        scan.quarantine_file(rel, DomainError(f"observação não-objeto: {obs!r}"))
                        continue
                    obs_serial = str(obs.get("serial") or serial or (data.get("printer") or {}).get("serial") or directory.name)
                    key = str(obs.get("key") or obs.get("consumableKey") or consumable.get("key") or path.stem)
                    if not obs_serial or not key:
                        scan.orphans.append({"kind": "observation", "source": rel,
                                             "reason": "sem serial ou chave de consumível"})
                        continue
                    scan.ensure_printer(obs_serial, str(obs.get("printerName") or obs_serial),
                                        "observação de impressora fora do inventário")
                    scan.add_catalog(key, str(obs.get("name") or consumable.get("name") or key))
                    run_id = str(obs.get("runId") or "")
                    marker = (obs_serial.casefold(), key, run_id)
                    if run_id and marker in seen_runs:
                        scan.duplicates.append({"kind": "observation", "serial": obs_serial,
                                                "consumableKey": key, "runId": run_id})
                        continue
                    if obs.get("level") is None and obs.get("pageCounter") is not None:
                        counter_obs = dict(obs)
                        try:
                            counter_obs["pageCounter"] = int(str(counter_obs["pageCounter"]).replace(".", "").replace(",", ""))
                        except ValueError:
                            pass
                        scan.counter_observations.append((obs_serial, counter_obs))
                        continue
                    try:
                        collected = parse_legacy_instant(obs.get("collectedAt"), "collectedAt")
                        if collected is None:
                            raise DomainError("collectedAt vazio")
                        observation = Observation(
                            printer_id=0, consumable_key=key, collected_at=collected,
                            level=obs.get("level"), run_id=run_id,
                            page_counter=obs.get("pageCounter"),
                            source=str(obs.get("source") or ""), extra=dict(obs))
                    except DomainError as exc:
                        scan.quarantine.append({"source": rel, "error": str(exc),
                                                "record": {"runId": run_id, "key": key}})
                        continue
                    if run_id:
                        seen_runs.add(marker)
                    scan.observations.append((obs_serial, observation))
        replacements = directory / "replacements.json"
        if replacements.is_file():
            rel = f"{rel_dir}/replacements.json"
            data = _read_json(scan, replacements, rel)
            events = data.get("events") if isinstance(data, dict) else None
            if not isinstance(events, list):
                if data is not None:
                    scan.quarantine_file(rel, DomainError("esperado objeto com lista 'events'"))
            else:
                for event in events:
                    if not isinstance(event, dict):
                        scan.quarantine_file(rel, DomainError(f"evento não-objeto: {event!r}"))
                        continue
                    event_serial = str(event.get("serial") or serial or "")
                    key = str(event.get("consumableKey") or "")
                    event_id = str(event.get("eventId") or "")
                    if not event_serial or not key or not event_id:
                        scan.orphans.append({"kind": "replacement_event", "source": rel,
                                             "reason": "sem serial, chave ou eventId"})
                        continue
                    if event_id in seen_events:
                        scan.duplicates.append({"kind": "replacement_event", "eventId": event_id})
                        continue
                    scan.ensure_printer(event_serial, str(event.get("printerName") or event_serial),
                                        "troca de impressora fora do inventário")
                    scan.add_catalog(key, str(event.get("consumableName") or key))
                    try:
                        detected = parse_legacy_instant(event.get("detectedAt"), "detectedAt")
                        date_status = str(event.get("dateStatus") or ("known" if detected else "unknown"))
                        if date_status == "unknown":
                            detected = None
                        parsed = ReplacementEvent(
                            event_id=event_id, printer_id=0, consumable_key=key,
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
                            extra=dict(event))
                    except DomainError as exc:
                        scan.quarantine.append({"source": rel, "error": str(exc),
                                                "record": {"eventId": event_id}})
                        continue
                    seen_events.add(event_id)
                    scan.events.append((event_serial, parsed))
        counter_path = directory / "counter_observations.json"
        if counter_path.is_file():
            rel = f"{rel_dir}/counter_observations.json"
            data = _read_json(scan, counter_path, rel)
            rows = data.get("observations") if isinstance(data, dict) else None
            if isinstance(rows, list):
                for obs in rows:
                    if not isinstance(obs, dict) or obs.get("pageCounter") is None:
                        continue
                    obs_serial = str(obs.get("serial") or serial or directory.name)
                    if not obs_serial:
                        continue
                    scan.ensure_printer(obs_serial,
                                        str(obs.get("printerName") or obs_serial),
                                        "contador de impressora fora do inventário")
                    try:
                        parse_legacy_instant(obs.get("collectedAt"), "collectedAt")
                        int(obs["pageCounter"])
                    except (DomainError, TypeError, ValueError) as exc:
                        scan.quarantine.append({"source": rel, "error": str(exc),
                                                "record": {"runId": obs.get("runId")}})
                        continue
                    scan.counter_observations.append((obs_serial, dict(obs)))
            elif data is not None:
                scan.quarantine_file(rel, DomainError("esperado objeto com 'observations'"))
        for filename, kind in (("latest.json", "printer_snapshot"),
                               ("consumables_analysis.json", "consumables_analysis")):
            path = directory / filename
            if path.is_file():
                data = _read_json(scan, path, f"{rel_dir}/{filename}")
                if isinstance(data, dict) and data:
                    scope = str(data.get("serial") or serial or directory.name)
                    scan.derived.append((kind, scope, data))


def _scan_inventory_stock(scan: _Scan) -> None:
    pools_path = scan.root / "data" / "inventory" / "printer_pools.json"
    if pools_path.is_file():
        data = _read_json(scan, pools_path, "data/inventory/printer_pools.json")
        if isinstance(data, dict) and isinstance(data.get("pools"), list):
            scan.printer_pools = [p for p in data["pools"] if isinstance(p, dict)]
            known = {p.serial.casefold() for p in scan.printers}
            for pool in scan.printer_pools:
                for member in pool.get("printerSerials") or []:
                    if str(member).casefold() not in known:
                        scan.orphans.append({"kind": "printer_pool_member",
                                             "pool": pool.get("id"), "serial": member,
                                             "reason": "membro do pool fora do inventário"})
        elif data is not None:
            scan.quarantine_file("data/inventory/printer_pools.json",
                                 DomainError("esperado objeto com lista 'pools'"))

    seen_units: set = set()

    def add_pool(pool_dict: dict, rel: str, legacy_id: str) -> None:
        key = str(pool_dict.get("consumableKey") or "")
        if not key:
            scan.orphans.append({"kind": "stock_pool", "source": rel,
                                 "reason": "pool sem consumableKey"})
            return
        scan.add_catalog(key, str(pool_dict.get("consumableName") or key))
        scope = str(pool_dict.get("stockScopeType") or pool_dict.get("allocationType") or "shared")
        if scope not in ("shared", "model_specific", "printer_pool", "printer_specific"):
            scan.quarantine.append({"source": rel, "error": f"escopo de estoque inválido: {scope!r}"})
            scope = "shared"
        target_serial = str(pool_dict.get("targetPrinterSerial") or "")
        if target_serial and target_serial.casefold() not in scan._printer_by_serial:
            scan.orphans.append({"kind": "stock_pool", "source": rel, "serial": target_serial,
                                 "reason": "estoque exclusivo de impressora fora do inventário"})
        pool = StockPool(
            consumable_key=key, brand=str(pool_dict.get("brand") or ""),
            model=str(pool_dict.get("model") or ""), scope_type=scope,
            target_printer_pool_id=str(pool_dict.get("targetPrinterPoolId") or ""),
            target_printer_pool_name=str(pool_dict.get("targetPrinterPoolName") or ""),
            target_printer_serial=target_serial,
            target_printer_model=str(pool_dict.get("targetPrinterModel") or ""),
            reference_printer_model=str(pool_dict.get("referencePrinterModel") or ""),
            compatible_printer_models=tuple(pool_dict.get("compatiblePrinterModels") or ()),
            legacy_pool_id=str(pool_dict.get("poolId") or legacy_id),
            extra={k: v for k, v in pool_dict.items() if k != "purchases"})
        units = []
        for unit in pool_dict.get("purchases") or []:
            if not isinstance(unit, dict):
                scan.quarantine_file(rel, DomainError(f"unidade não-objeto: {unit!r}"))
                continue
            unit_id = str(unit.get("id") or "")
            if not unit_id:
                scan.orphans.append({"kind": "stock_unit", "source": rel, "reason": "unidade sem id"})
                continue
            if unit_id in seen_units:
                scan.duplicates.append({"kind": "stock_unit", "unitId": unit_id, "source": rel})
                continue
            try:
                price_to_cents(unit.get("amountPaid"))
                parse_date(unit.get("purchaseDate"), "purchaseDate")
                status = str(unit.get("stockStatus") or "available")
                if status not in ("available", "used", "discarded"):
                    raise DomainError(f"stockStatus inválido: {status!r}")
            except DomainError as exc:
                scan.quarantine.append({"source": rel, "error": str(exc),
                                        "record": {"unitId": unit_id}})
                continue
            seen_units.add(unit_id)
            units.append(unit)
        scan.pools.append((pool, units))

    base = scan.root / "data" / "inventory" / "consumables"
    if base.is_dir():
        for path in sorted(base.rglob("*.json")):
            rel = path.relative_to(scan.root).as_posix()
            data = _read_json(scan, path, rel)
            if not isinstance(data, dict) or not isinstance(data.get("purchases"), list):
                if data is not None:
                    scan.quarantine_file(rel, DomainError("esperado pool com lista 'purchases'"))
                continue
            add_pool(data, rel, legacy_id=f"file:{rel}")
    # Compras legadas por impressora (origem de migração antiga). Unidade já
    # importada para um pool (migration.sourceId) não entra de novo.
    imported_source_ids = set()
    for _pool, units in scan.pools:
        for unit in units:
            migration = unit.get("migration") or {}
            if migration.get("sourceId"):
                imported_source_ids.add(str(migration["sourceId"]))
            if unit.get("id"):
                imported_source_ids.add(str(unit["id"]))
    history = scan.root / "data" / "history" / "printers"
    if history.is_dir():
        for directory in sorted(p for p in history.iterdir() if p.is_dir()):
            for filename in ("consumable_purchases.json", "toner_purchases.json"):
                path = directory / filename
                if not path.is_file():
                    continue
                rel = f"data/history/printers/{directory.name}/{filename}"
                data = _read_json(scan, path, rel)
                purchases = data.get("purchases") if isinstance(data, dict) else data
                if not isinstance(purchases, list):
                    if data is not None:
                        scan.quarantine_file(rel, DomainError("esperado lista de compras"))
                    continue
                by_key: dict = {}
                for unit in purchases:
                    if isinstance(unit, dict) and str(unit.get("id") or "") not in imported_source_ids:
                        by_key.setdefault(str(unit.get("consumableKey") or "toner"), []).append(unit)
                for key, units in by_key.items():
                    first = units[0] if units else {}
                    owner = scan._printer_by_serial.get(directory.name.casefold())
                    models = first.get("compatiblePrinterModels") or ([owner.model] if owner is not None and owner.model else [])
                    add_pool({"consumableKey": key,
                              "consumableName": first.get("consumableName") or key,
                              "brand": first.get("brand") or "",
                              "model": first.get("model") or "",
                              "compatiblePrinterModels": models,
                              "referencePrinterModel": owner.model if owner is not None else "",
                              "purchases": [{**unit, "migration": {"sourceId": str(unit.get("id") or "")}} for unit in units]}, rel,
                             legacy_id=f"legacy:{directory.name}:{filename}:{key}")


def _scan_home_summary(scan: _Scan) -> None:
    path = scan.root / "data" / "home_summary.json"
    if path.is_file():
        data = _read_json(scan, path, "data/home_summary.json")
        if isinstance(data, dict) and data:
            scan.derived.append(("home_summary", "", data))


def _scan_root_legacy(scan: _Scan) -> None:
    """Arquivos legados na raiz: retrato combinado e histórico v1."""
    collected = scan.root / "collected_data.json"
    if collected.is_file():
        data = _read_json(scan, collected, "collected_data.json")
        if isinstance(data, list):
            known = {scope for kind, scope, _ in scan.derived
                     if kind == "printer_snapshot"}
            for record in data:
                if not isinstance(record, dict) or not record.get("serial"):
                    continue
                serial = str(record["serial"])
                scan.ensure_printer(serial, str(record.get("name") or serial),
                                    "retrato legado fora do inventário")
                if serial not in known:
                    scan.derived.append(("printer_snapshot", serial, record))
        elif data is not None:
            scan.quarantine_file("collected_data.json",
                                 DomainError("esperado lista de retratos"))
    legacy = scan.root / "consumable_history.json"
    if legacy.is_file():
        data = _read_json(scan, legacy, "consumable_history.json")
        if isinstance(data, dict):
            seen = {(serial.casefold(), obs.consumable_key, obs.run_id)
                    for serial, obs in scan.observations if obs.run_id}
            for obs in data.get("observations") or []:
                if not isinstance(obs, dict):
                    continue
                serial = str(obs.get("serial") or "")
                key = str(obs.get("key") or obs.get("consumableKey") or "")
                run_id = str(obs.get("runId") or "")
                if not serial or not key or (serial.casefold(), key, run_id) in seen:
                    continue
                scan.ensure_printer(serial, str(obs.get("printerName") or serial),
                                    "histórico v1 fora do inventário")
                scan.add_catalog(key, str(obs.get("name") or key))
                try:
                    observation = Observation(
                        printer_id=0, consumable_key=key,
                        collected_at=parse_legacy_instant(
                            obs.get("collectedAt"), "collectedAt"),
                        level=obs.get("level"), run_id=run_id,
                        page_counter=obs.get("pageCounter"), extra=dict(obs))
                except DomainError as exc:
                    scan.quarantine.append({"source": "consumable_history.json",
                                            "error": str(exc),
                                            "record": {"runId": run_id, "key": key}})
                    continue
                seen.add((serial.casefold(), key, run_id))
                scan.observations.append((serial, observation))
            seen_events = {event.event_id for _, event in scan.events}
            for event in data.get("events") or []:
                if not isinstance(event, dict):
                    continue
                serial = str(event.get("serial") or "")
                key = str(event.get("consumableKey") or "")
                event_id = str(event.get("eventId") or "")
                if not serial or not key or not event_id or event_id in seen_events:
                    continue
                scan.ensure_printer(serial, str(event.get("printerName") or serial),
                                    "troca v1 fora do inventário")
                scan.add_catalog(key, str(event.get("consumableName") or key))
                detected = parse_legacy_instant(event.get("detectedAt"), "detectedAt")
                date_status = str(event.get("dateStatus")
                                  or ("known" if detected else "unknown"))
                if date_status == "unknown":
                    detected = None
                scan.events.append((serial, ReplacementEvent(
                    event_id=event_id, printer_id=0, consumable_key=key,
                    type=str(event.get("type") or "replacement_detected"),
                    detected_at=detected,
                    registered_at=parse_legacy_instant(
                        event.get("registeredAt"), "registeredAt"),
                    date_status=date_status,
                    manual_entry=bool(event.get("manualEntry")),
                    previous_level=event.get("previousLevel"),
                    current_level=event.get("currentLevel"),
                    page_counter=event.get("pageCounter"),
                    pages_since_previous=event.get("pagesSincePreviousReplacement"),
                    pages_cycle_status=str(event.get("pagesCycleStatus") or "unknown"),
                    pages_calculation_source=str(
                        event.get("pagesCalculationSource") or "no_counter_baseline"),
                    previous_event_id=event.get("previousReplacementEventId") or None,
                    counter_reset_suspected=bool(event.get("counterResetSuspected")),
                    extra=dict(event))))
                seen_events.add(event_id)
        elif data is not None:
            scan.quarantine_file("consumable_history.json",
                                 DomainError("esperado objeto JSON"))


def scan_legacy(root) -> _Scan:
    scan = _Scan(Path(root))
    profile_ids = _scan_profiles(scan)
    _scan_settings_and_credentials(scan)
    _scan_inventory(scan, profile_ids)
    _scan_history_index(scan)
    _scan_history(scan)
    _scan_inventory_stock(scan)
    _scan_home_summary(scan)
    _scan_root_legacy(scan)
    return scan


def _expected_counts(scan: _Scan) -> dict:
    return {
        "profile": len(scan.profiles),
        "printer": len(scan.printers),
        "credential": len(scan.credentials),
        "consumable_catalog": len(scan.catalog),
        "observation": len(scan.observations),
        "replacement_event": len(scan.events),
        "stock_pool": len(scan.pools),
        "stock_unit": sum(len(units) for _, units in scan.pools),
        "derived_state": len(scan.derived),
        "counter_observation": len(scan.counter_observations),
        "quarantine": len(scan.quarantine),
    }


def _report(scan: _Scan, status: str, dry_run: bool) -> dict:
    return {
        "status": status,
        "dryRun": dry_run,
        "counts": _expected_counts(scan),
        "orphans": scan.orphans,
        "collisions": scan.collisions,
        "duplicates": scan.duplicates,
        "quarantine": scan.quarantine,
    }


def _fingerprint(scan: _Scan) -> str:
    digest = hashlib.sha256()
    for rel, path, hash_content in sorted(scan.source_files):
        digest.update(rel.encode())
        if hash_content:
            digest.update(hashlib.sha256(path.read_bytes()).digest())
        else:  # segredo: só existência/tamanho, nunca conteúdo
            digest.update(str(path.stat().st_size).encode())
    return digest.hexdigest()


def _backup(scan: _Scan, backup_dir: Optional[Path]) -> Path:
    stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
    destination = backup_dir or (scan.root / "data" / "archive" / f"legacy-json-backup-{stamp}")
    suffix = 2
    while True:
        try:
            destination.mkdir(parents=True, exist_ok=False)
            break
        except FileExistsError:
            if backup_dir is not None:
                raise
            destination = scan.root / "data" / "archive" / f"legacy-json-backup-{stamp}-{suffix}"
            suffix += 1
    for rel, path, _ in scan.source_files:
        target = destination / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, target)
    return destination


def _existing_migration_state(db_path: Path) -> Optional[dict]:
    if not db_path.is_file():
        return None
    try:
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
        try:
            row = conn.execute(
                "SELECT source_fingerprint, completed_at FROM migration_state WHERE id = 1"
            ).fetchone()
        finally:
            conn.close()
    except sqlite3.Error:
        return None
    return None if row is None else {"sourceFingerprint": row[0], "completedAt": row[1]}


def dry_run(root, db_path=None) -> dict:
    """Relatório completo sem escrever nada (nem criar o banco)."""
    root = Path(root)
    scan = scan_legacy(root)
    report = _report(scan, "dry_run", True)
    report["dbPath"] = str(db_path or canonical_db_path(root))
    report["alreadyMigrated"] = _existing_migration_state(Path(report["dbPath"]))
    report["sourceFingerprint"] = _fingerprint(scan)
    return report


def migrate(root, db_path=None, backup_dir=None, force: bool = False) -> dict:
    root = Path(root)
    db_path = Path(db_path) if db_path else canonical_db_path(root)
    scan = scan_legacy(root)
    fingerprint = _fingerprint(scan)
    already = _existing_migration_state(db_path)
    if already and not force:
        report = _report(scan, "already_migrated", False)
        report.update({"dbPath": str(db_path), "alreadyMigrated": already,
                       "sourceFingerprint": fingerprint,
                       "message": "Migração já concluída; nada foi alterado (use --force para repetir)."})
        return report

    backup_path = _backup(scan, Path(backup_dir) if backup_dir else None)
    expected = _expected_counts(scan)
    with CanonicalStore(db_path) as store:
        with store.transaction():
            for profile, extra in scan.profiles:
                store.upsert_profile(profile, extra=extra)
            printer_ids: dict = {}
            for printer in scan.printers:
                saved = store.upsert_printer(printer)
                printer_ids[printer.serial.casefold()] = saved.id
            for key, value in scan.settings.items():
                store.set_setting(key, value)
            if scan.printer_pools:
                store.set_setting("printer_pools", scan.printer_pools)
            if scan.policy_values is not None:
                store.set_policy(Policy(name="default", values=dict(scan.policy_values)))
            elif store.get_policy("default") is None:
                store.set_policy(Policy(name="default", values=dict(_LEGACY_POLICY_SEED)))
            for credential in scan.credentials:
                store.add_credential_ref(credential)
            for entry in scan.catalog.values():
                store.upsert_catalog_entry(entry)
            for serial, observation in scan.observations:
                store.add_observation(Observation(
                    **{**observation.__dict__, "printer_id": printer_ids[serial.casefold()]}))
            for serial, event in scan.events:
                store.add_replacement_event(ReplacementEvent(
                    **{**event.__dict__, "printer_id": printer_ids[serial.casefold()]}))
            for pool, units in scan.pools:
                target_id = printer_ids.get(pool.target_printer_serial.casefold()) \
                    if pool.target_printer_serial else None
                saved_pool = store.upsert_stock_pool(StockPool(
                    **{**pool.__dict__, "target_printer_id": target_id}))
                for unit in units:
                    used_serial = str(unit.get("usedByPrinterSerial") or "")
                    store.add_stock_unit(StockUnit(
                        unit_id=str(unit["id"]), pool_id=saved_pool.id,
                        brand=str(unit.get("brand") or pool.brand),
                        model=str(unit.get("model") or pool.model),
                        amount_paid_cents=price_to_cents(unit.get("amountPaid")),
                        purchase_date=parse_date(unit.get("purchaseDate")),
                        status=str(unit.get("stockStatus") or "available"),
                        used_at=parse_date(unit["usedAt"]) if unit.get("usedAt") else None,
                        used_by_printer_id=printer_ids.get(used_serial.casefold()),
                        used_by_serial=used_serial,
                        replacement_event_id=unit.get("replacementEventId") or None,
                        discarded_at=parse_date(unit["discardedAt"]) if unit.get("discardedAt") else None,
                        discard_reason=str(unit.get("discardReason") or ""),
                        movement_source=str(unit.get("stockMovementSource") or ""),
                        extra=dict(unit)))
            for serial, counter in scan.counter_observations:
                store.insert_counter_dict(printer_ids[serial.casefold()], counter)
            for operation, key, fingerprint, result in scan.idempotency:
                store.put_idempotency(operation, key, fingerprint, result)
            for kind, scope, payload in scan.derived:
                calculated = parse_legacy_instant(
                    payload.get("calculatedAt") or payload.get("updatedAt")
                    or payload.get("lastUpdate")) or datetime.now().astimezone()
                store.put_derived_state(kind, payload, scope=scope, calculated_at=calculated)
            store._conn.execute("DELETE FROM quarantine")
            for item in scan.quarantine:
                store.record_quarantine(item["source"], item["error"],
                                        {"record": item.get("record")})
            actual = store.counts()
            mismatches = {
                table: {"expected": count, "actual": actual.get(table)}
                for table, count in expected.items()
                if table != "derived_state" and actual.get(table, 0) < count
            }
            if mismatches:
                raise RuntimeError(f"Conferência pós-migração falhou: {mismatches}")
            content_hash = store.content_hash()
            store.mark_migration_completed(fingerprint, {
                "counts": expected, "contentHash": content_hash,
                "backupPath": str(backup_path)})
        # Conferência externa: exportar e recontar fora da transação.
        with tempfile.TemporaryDirectory() as tmp:
            exported = export_json(store, Path(tmp) / "export")
        final_counts = store.counts()
    report = _report(scan, "migrated", False)
    report.update({
        "dbPath": str(db_path),
        "backupPath": str(backup_path),
        "sourceFingerprint": fingerprint,
        "contentHash": content_hash,
        "verification": {
            "countsInDb": final_counts,
            "exportedCounts": exported["counts"],
            "exportContentHash": exported["contentHash"],
        },
    })
    return report


def _write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def export_json(store: CanonicalStore, out_root) -> dict:
    """Exporta JSON no formato legado (compatibilidade de leitura)."""
    out = Path(out_root)
    printers = store.list_printers()
    by_id = {p.id: p for p in printers}
    inventory = []
    for printer in printers:
        if not printer.active:
            continue
        record = dict(printer.extra) if isinstance(printer.extra, dict) else {}
        record.update({
            "id": printer.id, "name": printer.name, "serial": printer.serial,
            "model": printer.model,
            "manufacturer": printer.profile_id or record.get("manufacturer", ""),
            "location": printer.location, "nodeName": printer.node_name,
            "assetTag": printer.asset_tag, "macAddress": printer.mac_address,
            "ip": printer.ip, "baseUrl": printer.base_url,
            "maintenancePath": printer.maintenance_path,
            "maintenanceAuthRequired": printer.maintenance_auth_required,
            "printerPoolId": printer.printer_pool_id,
            "printerPoolName": printer.printer_pool_name,
        })
        if printer.short_name and printer.short_name != printer.name:
            record["shortName"] = printer.short_name
        inventory.append(record)
    _write_json(out / "config" / "printer_data.json", inventory)
    _write_json(out / "config" / "printer_selectors.json", {
        "schemaVersion": 1,
        "manufacturers": store.list_profile_records(),
    })
    settings = store.all_settings()
    for key, filename in (("service", "service_config.json"),
                          ("access", "access_config.json"),
                          ("theme", "theme_config.json"),
                          ("userThemes", "user_themes.json"),
                          ("localUsers", "local_users.json")):
        if key in settings:
            _write_json(out / "config" / filename, settings[key])
    if "notifications.chatseguro" in settings:
        _write_json(out / "config" / "notifications_config.json",
                    {"chatseguro": settings["notifications.chatseguro"]})

    observations = store.list_observations()
    events = store.list_replacement_events()
    catalog = {entry.key: entry for entry in store.list_catalog()}
    index_printers = []
    for printer in printers:
        folder = out / "data" / "history" / "printers" / safe_component(printer.serial)
        _write_json(folder / "printer.json", {
            "id": printer.id, "serial": printer.serial, "name": printer.name,
            "model": printer.model, "location": printer.location,
            "printerPoolId": printer.printer_pool_id,
            "printerPoolName": printer.printer_pool_name})
        own_obs = [o for o in observations if o.printer_id == printer.id]
        consumables = []
        for key in sorted({o.consumable_key for o in own_obs}):
            rows = []
            for obs in own_obs:
                if obs.consumable_key != key:
                    continue
                row = dict(obs.extra) if isinstance(obs.extra, dict) else {}
                row.update({"runId": obs.run_id, "collectedAt": obs.collected_at.isoformat(timespec="seconds"),
                            "serial": printer.serial, "key": key,
                            "name": row.get("name") or (catalog[key].name if key in catalog else key),
                            "level": obs.level, "pageCounter": obs.page_counter,
                            "source": obs.source})
                rows.append(row)
            filename = f"{safe_component(key)}.json"
            _write_json(folder / "readings" / filename, {
                "schemaVersion": 1,
                "printer": {"id": printer.id, "serial": printer.serial, "name": printer.name},
                "consumable": {"key": key, "name": catalog[key].name if key in catalog else key},
                "observations": rows})
            consumables.append({"key": key,
                                "name": catalog[key].name if key in catalog else key,
                                "file": f"printers/{safe_component(printer.serial)}/readings/{filename}"})
        own_events = []
        for event in events:
            if event.printer_id != printer.id:
                continue
            row = dict(event.extra) if isinstance(event.extra, dict) else {}
            row.update({
                "eventId": event.event_id, "type": event.type,
                "detectedAt": event.detected_at.isoformat(timespec="seconds") if event.detected_at else "",
                "dateStatus": event.date_status, "manualEntry": event.manual_entry,
                "registeredAt": event.registered_at.isoformat(timespec="seconds") if event.registered_at else row.get("registeredAt"),
                "serial": printer.serial, "consumableKey": event.consumable_key,
                "previousLevel": event.previous_level, "currentLevel": event.current_level,
                "pageCounter": event.page_counter,
                "pagesSincePreviousReplacement": event.pages_since_previous,
                "pagesCycleStatus": event.pages_cycle_status,
                "pagesCalculationSource": event.pages_calculation_source,
                "previousReplacementEventId": event.previous_event_id,
                "counterResetSuspected": event.counter_reset_suspected})
            own_events.append(row)
        _write_json(folder / "replacements.json", {"schemaVersion": 1, "events": own_events})
        snapshot = store.get_derived_state("printer_snapshot", scope=printer.serial)
        if snapshot is not None:
            _write_json(folder / "latest.json", dict(snapshot.payload))
        analysis = store.get_derived_state("consumables_analysis", scope=printer.serial)
        if analysis is not None:
            _write_json(folder / "consumables_analysis.json", dict(analysis.payload))
        if printer.active:
            index_printers.append({
                "id": printer.id, "serial": printer.serial, "name": printer.name,
                "model": printer.model, "location": printer.location,
                "snapshotFile": f"printers/{safe_component(printer.serial)}/latest.json",
                "replacementsFile": f"printers/{safe_component(printer.serial)}/replacements.json",
                "consumables": consumables})
    _write_json(out / "data" / "history" / "index.json", {
        "schemaVersion": 2,
        "updatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "printers": index_printers})

    pools = store.list_stock_pools()
    units = store.list_stock_units()
    index_pools = []
    for pool in pools:
        purchases = []
        for unit in units:
            if unit.pool_id != pool.id:
                continue
            row = dict(unit.extra) if isinstance(unit.extra, dict) else {}
            row.update({
                "id": unit.unit_id, "consumableKey": pool.consumable_key,
                "brand": unit.brand, "model": unit.model,
                "amountPaid": float(cents_to_decimal(unit.amount_paid_cents)),
                "purchaseDate": unit.purchase_date.isoformat(),
                "stockStatus": unit.status,
                "usedAt": unit.used_at.isoformat() if unit.used_at else row.get("usedAt"),
                "usedByPrinterSerial": unit.used_by_serial or row.get("usedByPrinterSerial"),
                "replacementEventId": unit.replacement_event_id,
                "discardedAt": unit.discarded_at.isoformat() if unit.discarded_at else row.get("discardedAt"),
                "discardReason": unit.discard_reason or row.get("discardReason"),
                "stockMovementSource": unit.movement_source or row.get("stockMovementSource")})
            purchases.append({k: v for k, v in row.items() if v is not None})
        record = dict(pool.extra) if isinstance(pool.extra, dict) else {}
        record.update({
            "schemaVersion": 1, "poolId": pool.legacy_pool_id or f"pool-{pool.id}",
            "consumableKey": pool.consumable_key,
            "consumableName": catalog[pool.consumable_key].name if pool.consumable_key in catalog else pool.consumable_key,
            "brand": pool.brand, "model": pool.model,
            "allocationType": pool.scope_type, "stockScopeType": pool.scope_type,
            "targetPrinterPoolId": pool.target_printer_pool_id,
            "targetPrinterPoolName": pool.target_printer_pool_name,
            "targetPrinterSerial": pool.target_printer_serial,
            "targetPrinterModel": pool.target_printer_model,
            "referencePrinterModel": pool.reference_printer_model,
            "compatiblePrinterModels": list(pool.compatible_printer_models),
            "purchases": purchases})
        rel = Path("data/inventory/consumables") / safe_component(pool.consumable_key) / \
            f"{safe_component(pool.legacy_pool_id or f'pool-{pool.id}')}.json"
        _write_json(out / rel, record)
        index_pools.append({
            "poolId": record["poolId"], "key": pool.consumable_key,
            "name": record["consumableName"], "brand": pool.brand, "model": pool.model,
            "compatiblePrinterModels": list(pool.compatible_printer_models),
            "allocationType": pool.scope_type, "stockScopeType": pool.scope_type,
            "targetPrinterPoolId": pool.target_printer_pool_id,
            "targetPrinterPoolName": pool.target_printer_pool_name,
            "targetPrinterSerial": pool.target_printer_serial,
            "targetPrinterModel": pool.target_printer_model,
            "purchaseCount": len(purchases),
            "stockAvailable": sum(1 for u in units if u.pool_id == pool.id and u.status == "available"),
            "path": rel.as_posix()})
    _write_json(out / "data" / "inventory" / "index.json", {
        "schemaVersion": 1,
        "updatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "pools": index_pools})
    _write_json(out / "data" / "inventory" / "printer_pools.json", {
        "schemaVersion": 1, "pools": settings.get("printer_pools", [])})
    home = store.get_derived_state("home_summary")
    if home is not None:
        _write_json(out / "data" / "home_summary.json", dict(home.payload))
    counts = Counter({
        "printer": len(inventory), "profile": len(store.list_profiles()),
        "observation": len(observations), "replacement_event": len(events),
        "stock_pool": len(pools), "stock_unit": len(units),
    })
    return {"counts": dict(counts), "contentHash": store.content_hash(),
            "exportPath": str(out)}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Migra os JSONs legados do Printers para o SQLite canônico.")
    parser.add_argument("--root", required=True, help="Raiz da instalação (config/ e data/)")
    parser.add_argument("--db", help="Caminho do SQLite (padrão: <raiz>/data/printers.sqlite3)")
    parser.add_argument("--dry-run", action="store_true", help="Só relatório, sem escrever")
    parser.add_argument("--force", action="store_true",
                        help="Repete a migração mesmo já concluída")
    parser.add_argument("--backup-dir", help="Destino do backup datado da origem")
    parser.add_argument("--export-to", help="Exporta JSON legado a partir do SQLite e sai")
    args = parser.parse_args(argv)
    try:
        if args.export_to:
            db_path = Path(args.db) if args.db else canonical_db_path(args.root)
            with CanonicalStore(db_path) as store:
                result = export_json(store, args.export_to)
            print(json.dumps(result, ensure_ascii=False, indent=2))
            return 0
        if args.dry_run:
            report = dry_run(args.root, args.db)
        else:
            report = migrate(args.root, args.db, args.backup_dir, force=args.force)
    except (OSError, RuntimeError, DomainError) as exc:
        print(f"Erro na migração: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
