"""Histórico de consumíveis no SQLite (v5).

Observações, contador, trocas e snapshots vivem no banco canônico.
Este módulo mantém os contratos de domínio usados pelo coletor e pelas
telas, sem ler nem escrever JSON de instalação. JSON antigo só entra
pelo importador único em ``migrate_json``.
"""

from __future__ import annotations

import os
import re
import threading
from contextlib import contextmanager
from datetime import datetime, timezone

from .consumable_catalog import consumable_identity as canonical_consumable_identity
from .storage import open_store

SCHEMA_VERSION = 2


def project_path(path=None):
    if path is not None:
        return os.path.abspath(path)
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_LOCKS = {}
_LOCKS_GUARD = threading.Lock()


def _storage_path(root=None):
    """Compatibilidade: caminho histórico vira raiz do projeto."""
    return project_path(root)


def _root_from_storage(storage):
    text = str(storage or "")
    normalized = text.replace("\\", "/").rstrip("/")
    for suffix in ("/data/history", "/data/inventory"):
        if normalized.endswith(suffix):
            return normalized[: -len(suffix)] or "."
    return text or str(project_path())


@contextmanager
def _storage_lock(storage):
    key = os.path.abspath(_root_from_storage(storage))
    with _LOCKS_GUARD:
        lock = _LOCKS.setdefault(key, threading.RLock())
    with lock:
        yield


def _safe_component(value):
    return re.sub(r"[^A-Za-z0-9._-]+", "-", str(value or "")).strip("-.") or "sem-serial"


def _parse_moment(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _date_key(value):
    parsed = _parse_moment(value)
    return parsed.date().isoformat() if parsed else str(value or "")[:10]


def _merge_printer_record(store, printer, active=None):
    serial = str(printer.get("serial") or "").strip()
    if not serial and printer.get("id") is not None:
        serial = f"id:{printer['id']}"
    if not serial:
        raise ValueError("Impressora sem serial para gravar no banco.")
    existing = {}
    if store.get_printer_by_serial(serial) is not None:
        existing = next(
            (item for item in store.list_printer_records()
             if item.get("serial") == serial), {})
    record = dict(existing)
    for key, value in printer.items():
        if value is None or value == "":
            continue
        record[key] = value
    record["serial"] = serial
    if not record.get("name"):
        record["name"] = serial
    if not isinstance(record.get("id"), int):
        record.pop("id", None)
    return store.upsert_printer_record(record, active=active)


def _save_printer_metadata(storage, printer):
    root = _root_from_storage(storage)
    with open_store(root) as store:
        return _merge_printer_record(store, printer)


def _rebuild_index(storage, active_serials=None):
    root = _root_from_storage(storage)
    with open_store(root) as store:
        records = store.list_printer_records()
        if active_serials is not None:
            wanted = {str(item) for item in active_serials}
            records = [item for item in records
                       if str(item.get("serial")) in wanted]
        else:
            active = [item for item in records if item.get("active", True)]
            if active:
                records = active
        printers = []
        for record in records:
            printer = store.get_printer_by_serial(str(record.get("serial")))
            if printer is None:
                continue
            printers.append({
                "id": record.get("id"),
                "serial": record.get("serial"),
                "name": record.get("name") or record.get("serial"),
                "model": record.get("model") or "",
                "location": record.get("location") or "",
                "manufacturer": record.get("manufacturer") or "",
                "printerPoolId": record.get("printerPoolId") or "",
                "printerPoolName": record.get("printerPoolName") or "",
                "active": bool(record.get("active", True)),
                "consumables": store.tracked_consumables(printer.id),
                "hasCounter": bool(store.counter_observations_for(printer.id)),
            })
    return {"schemaVersion": SCHEMA_VERSION,
            "storageBackend": "sqlite", "printers": printers}


def read_latest_snapshots(root=None):
    root = project_path(root)
    with open_store(root) as store:
        records = store.list_printer_records()
        active = [item for item in records if item.get("active", True)]
        chosen = active or records
        snapshots = []
        for record in chosen:
            serial = str(record.get("serial") or "")
            derived = store.get_derived_state("printer_snapshot", serial)
            if derived is not None and isinstance(derived.payload, dict):
                snapshots.append(dict(derived.payload))
        if snapshots:
            return snapshots
        by_scope = store.latest_derived_by_scope("printer_snapshot")
        return [dict(item) for item in by_scope.values()
                if isinstance(item, dict)]


def last_known_consumables(serial, root=None):
    root = project_path(root)
    with open_store(root) as store:
        printer = store.get_printer_by_serial(str(serial))
        if printer is None:
            return []
        recovered = []
        for tracked in store.tracked_consumables(printer.id):
            latest = store.latest_observation(printer.id, tracked["key"])
            if not latest:
                continue
            item = {
                "key": tracked["key"],
                "name": latest.get("name") or tracked.get("name") or tracked["key"],
                "level": latest.get("level"),
                "collectedAt": latest.get("collectedAt"),
            }
            for field in ("type", "color", "source", "valueLabel", "statusLabel"):
                value = latest.get(field) or tracked.get(field)
                if value:
                    item[field] = value
            recovered.append(item)
    return _dedupe_recovered(recovered)


def _dedupe_recovered(items):
    chosen = {}
    for item in items or []:
        if not isinstance(item, dict):
            continue
        identity = canonical_consumable_identity(item)
        current = chosen.get(identity)
        if current is None or str(item.get("collectedAt") or "") >= str(current.get("collectedAt") or ""):
            chosen[identity] = dict(item)
    return list(chosen.values())

def _recovered_maintenance(items):
    recovered_items = []
    for item in _dedupe_recovered(items):
        name = item.get("name") or "Consumível"
        if item.get("type") == "toner" or item.get("key") in ("black", "cyan", "magenta", "yellow"):
            color = str(item.get("color") or item.get("key") or "")
            name = "Toner" if color in ("", "black") else f"Toner {color}"
        level = float(item["level"])
        recovered_items.append({"label": name, "percentage": level, "value": f"{level:g}%"})
    return {"sections": [{"kind": "consumables", "title": "Vida útil dos consumíveis", "items": recovered_items}], "errorHistory": []}

def _has_consumable_data(record):
    if not isinstance(record, dict):
        return False
    if record.get("toners") or record.get("consumables"):
        return True
    maintenance = record.get("maintenance") or {}
    if isinstance(maintenance, dict):
        return any(section.get("items") for section in maintenance.get("sections") or [] if isinstance(section, dict))
    return bool(maintenance)


def _preserve_stale_consumables(record, previous, recovered=None):
    record = dict(record)
    status = str(record.get("status") or "").strip().casefold()
    from .operational_state import snapshot_is_offline
    failed = status in ("error", "offline") or snapshot_is_offline(record) or bool(record.get("errorMessage"))
    if status in ("online", "alerta") and not failed:
        record.setdefault("lastSuccessAt", record.get("lastUpdate"))
        record["consumablesStale"] = False
        record["consumablesStaleSince"] = None
        return record
    if not failed:
        return record
    if _has_consumable_data(record):
        if record.get("consumablesStale"):
            record["consumablesStaleSince"] = (record.get("consumablesStaleSince") or (previous.get("consumablesStaleSince") if isinstance(previous, dict) else None) or record.get("lastSuccessAt") or (previous.get("lastSuccessAt") if isinstance(previous, dict) else None) or (previous.get("lastUpdate") if isinstance(previous, dict) else None))
            if isinstance(previous, dict) and previous.get("lastSuccessAt"):
                record.setdefault("lastSuccessAt", previous["lastSuccessAt"])
            return record
        record["consumablesStale"] = False
        record["consumablesStaleSince"] = None
        if isinstance(previous, dict) and previous.get("lastSuccessAt"):
            record.setdefault("lastSuccessAt", previous["lastSuccessAt"])
        return record
    if not _has_consumable_data(previous):
        if recovered:
            record["toners"] = []
            record["maintenance"] = _recovered_maintenance(recovered)
            since = max((str(item.get("collectedAt") or "") for item in recovered), default="") or None
            record["consumablesStale"] = True
            record["consumablesStaleSince"] = since
            if since:
                record.setdefault("lastSuccessAt", since)
            return record
        record["consumablesStale"] = False
        record["consumablesStaleSince"] = None
        return record
    record["toners"] = previous.get("toners") or []
    if previous.get("consumables"):
        record["consumables"] = previous.get("consumables")
    record["maintenance"] = previous.get("maintenance") or {"sections": [], "errorHistory": []}
    since = previous.get("consumablesStaleSince") or previous.get("lastSuccessAt") or previous.get("lastUpdate")
    record["consumablesStale"] = True
    record["consumablesStaleSince"] = since
    if previous.get("lastSuccessAt"):
        record["lastSuccessAt"] = previous["lastSuccessAt"]
    elif since:
        record["lastSuccessAt"] = since
    return record

def write_latest_snapshots(records, root=None):
    root = project_path(root)
    records = [dict(item) for item in records or [] if isinstance(item, dict)]
    with _storage_lock(root):
        with open_store(root) as store:
            previous_by_serial = {}
            for record in records:
                serial = str(record.get("serial") or "").strip()
                if not serial:
                    continue
                derived = store.get_derived_state("printer_snapshot", serial)
                previous_by_serial[serial] = (
                    dict(derived.payload)
                    if derived is not None and isinstance(derived.payload, dict)
                    else {})
        saved = []
        for record in records:
            serial = str(record.get("serial") or "").strip()
            if not serial:
                continue
            previous = previous_by_serial.get(serial)
            recovered = None
            from .operational_state import snapshot_is_offline
            if ((str(record.get("status") or "").casefold() in ("error", "offline") or snapshot_is_offline(record) or record.get("errorMessage")) and not _has_consumable_data(record) and not _has_consumable_data(previous)):
                recovered = last_known_consumables(serial, root=root)
            record = _preserve_stale_consumables(record, previous, recovered=recovered)
            with open_store(root) as store:
                _merge_printer_record(store, {
                    key: record.get(key) for key in (
                        "id", "serial", "name", "model", "location",
                        "manufacturer", "printerPoolId", "printerPoolName",
                        "ip", "baseUrl", "shortName", "assetTag",
                        "macAddress", "nodeName")
                    if record.get(key) not in (None, "")
                })
                store.put_derived_state(
                    "printer_snapshot", record, scope=serial)
            saved.append(record)
        return saved


def _normalize_replacement_cycle_metadata(storage):
    """Só ciclo com contador exato da troca anterior ou ciclo registrado."""
    root = _root_from_storage(storage)
    changed = 0
    with open_store(root) as store:
        for record in store.list_printer_records():
            printer = store.get_printer_by_serial(str(record.get("serial")))
            if printer is None:
                continue
            events = store.events_for(printer.id)
            for event in events:
                original = dict(event)
                status = event.get("pagesCycleStatus")
                baseline_kind = event.get("pagesBaselineKind")
                has_unverified_baseline = (
                    status == "partial"
                    or event.get("pagesCalculationSource") == "first_known_counter"
                    or baseline_kind == "desde_inicio_do_historico")
                if has_unverified_baseline:
                    event["pagesSincePreviousReplacement"] = None
                    event.pop("pagesSinceFirstKnownReading", None)
                    event["pagesBaseline"] = None
                    event["pagesBaselineKind"] = "sem_referencia"
                    if event.get("counterResetSuspected"):
                        event["pagesCycleStatus"] = "counter_reset"
                        event["pagesCalculationSource"] = "page_counter_reset"
                    else:
                        event["pagesCycleStatus"] = "unknown"
                        event["pagesCalculationSource"] = "no_counter_baseline"
                elif status in {"complete", "unknown", "counter_reset"}:
                    if (status == "complete"
                            and event.get("pagesCalculationSource") == "legacy_recorded_cycle"
                            and event.get("type") != "replacement_registered"
                            and baseline_kind == "desde_troca_anterior"
                            and _page_number(event.get("pagesBaseline")) is not None
                            and _page_number(event.get("previousReplacementPageCounter")) is not None):
                        event["pagesCalculationSource"] = "page_counter_delta"
                    event.pop("pagesSinceFirstKnownReading", None)
                else:
                    pages = _page_number(event.get("pagesSincePreviousReplacement"))
                    if event.get("counterResetSuspected"):
                        event["pagesCycleStatus"] = "counter_reset"
                        event["pagesCalculationSource"] = "page_counter_reset"
                    elif pages is not None and baseline_kind == "desde_troca_anterior":
                        event["pagesCycleStatus"] = "complete"
                        event["pagesCalculationSource"] = (
                            "legacy_recorded_cycle"
                            if event.get("type") == "replacement_registered"
                            else "page_counter_delta")
                    elif pages is not None and event.get("type") == "replacement_registered":
                        event["pagesCycleStatus"] = "complete"
                        event["pagesCalculationSource"] = "legacy_recorded_cycle"
                    else:
                        event["pagesCycleStatus"] = "unknown"
                        event["pagesCalculationSource"] = "no_counter_baseline"
                    event.setdefault("previousReplacementEventId", None)
                    event.setdefault("previousReplacementDetectedAt", None)
                    event.setdefault("previousReplacementPageCounter", None)
                    event.pop("pagesSinceFirstKnownReading", None)
                if event != original:
                    store.update_event_dict(printer.id, event)
                    changed += 1
            # Completa referência à troca anterior do mesmo consumível.
            events = store.events_for(printer.id)
            for event in events:
                if event.get("previousReplacementEventId"):
                    continue
                detected_at = str(event.get("detectedAt") or "")
                if not detected_at:
                    continue
                previous_events = [
                    candidate for candidate in events
                    if candidate.get("eventId") != event.get("eventId")
                    and candidate.get("consumableKey") == event.get("consumableKey")
                    and str(candidate.get("detectedAt") or "") < detected_at]
                if previous_events:
                    previous = max(
                        previous_events,
                        key=lambda candidate: str(candidate.get("detectedAt") or ""))
                    event["previousReplacementEventId"] = previous.get("eventId")
                    event["previousReplacementDetectedAt"] = previous.get("detectedAt")
                    event["previousReplacementPageCounter"] = _page_number(
                        previous.get("pageCounter"))
                    store.update_event_dict(printer.id, event)
                    changed += 1
    return changed


def ensure_history_structure(printers=None, root=None):
    """Garante banco/migração e sincroniza cadastro ativo quando informado."""
    root = project_path(root)
    active_serials = None
    with _storage_lock(root):
        if printers is not None:
            printers = [dict(item) for item in printers if isinstance(item, dict)]
            active_serials = []
            with open_store(root) as store:
                for printer in printers:
                    serial = str(printer.get("serial") or "").strip()
                    if not serial and printer.get("id") is not None:
                        serial = f"id:{printer['id']}"
                    if not serial:
                        continue
                    _merge_printer_record(store, printer, active=True)
                    active_serials.append(serial)
                wanted = set(active_serials)
                for record in store.list_printer_records():
                    if record.get("active", True) and str(record.get("serial")) not in wanted:
                        store.set_printer_active(str(record.get("serial")), False)
        else:
            with open_store(root):
                pass
        _normalize_replacement_cycle_metadata(root)
        index = _rebuild_index(root, active_serials=active_serials)
    index["legacyMigration"] = {"observations": 0, "events": 0}
    return index


def read_all_history(root=None):
    """Compatibilidade interna: histórico completo lido do banco.

    Páginas não usam isto; elas chamam APIs paginadas/agregadas.
    """
    root = project_path(root)
    ensure_history_structure(root=root)
    observations = []
    events = []
    seen_events = set()
    with open_store(root) as store:
        for record in store.list_printer_records():
            printer = store.get_printer_by_serial(str(record.get("serial")))
            if printer is None:
                continue
            for item in store.observations_for(printer.id):
                observation = dict(item)
                observation.setdefault("serial", record.get("serial"))
                observation.setdefault(
                    "printerName", record.get("name") or record.get("serial"))
                observation.setdefault(
                    "key", observation.get("consumableKey"))
                observations.append(observation)
            for item in store.events_for(printer.id):
                event = dict(item)
                event_id = str(event.get("eventId") or "")
                if event_id and event_id in seen_events:
                    continue
                if event_id:
                    seen_events.add(event_id)
                event.setdefault("serial", record.get("serial"))
                event.setdefault(
                    "printerName", record.get("name") or record.get("serial"))
                events.append(event)
    observations.sort(key=lambda item: str(item.get("collectedAt") or ""))
    events.sort(key=lambda item: str(
        item.get("detectedAt") or item.get("registeredAt") or ""))
    return {"schemaVersion": SCHEMA_VERSION,
            "observations": observations, "events": events}


def history_has_data(root=None):
    root = project_path(root)
    with open_store(root) as store:
        return store.counts().get("observation", 0) > 0


def _page_number(value):
    try:
        number = int(float(value))
    except (TypeError, ValueError):
        return None
    return number if number >= 0 else None


def _latest_record(records):
    return max(records or [], key=lambda item: str(item.get("collectedAt") or ""),
               default=None)


def _active_inventory(root):
    with open_store(root) as store:
        return [item for item in store.list_printer_records()
                if item.get("active", True)]


def register_manual_replacement(payload, root=None):
    """Troca manual idempotente por ``idempotencyKey``."""
    root = project_path(root)
    from .idempotency import run_idempotent
    return run_idempotent(root, "manual-replacement", payload,
                          lambda: _register_manual_replacement(payload, root))


def _validate_manual_replacement(root, serial, key, replacement_date):
    inventory = _active_inventory(root)
    printer = next((item for item in inventory
                    if str(item.get("serial") or "") == serial), None)
    if printer is None:
        raise ValueError("A impressora selecionada não está na frota ativa.")
    from .register_toner import monitored_consumables
    consumable = next(
        (item for item in monitored_consumables(root, printer)
         if str(item.get("key")) == key), None)
    if consumable is None:
        raise ValueError(
            "O consumível selecionado não é monitorado por essa impressora.")
    if replacement_date:
        try:
            parsed_date = datetime.strptime(replacement_date, "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValueError("Informe uma data válida para a troca.") from exc
        if parsed_date > datetime.now().astimezone().date():
            raise ValueError("A data da troca não pode estar no futuro.")
        detected_at = datetime.fromisoformat(
            f"{replacement_date}T12:00:00").astimezone().isoformat(timespec="seconds")
        return inventory, printer, consumable, detected_at, "known"
    return inventory, printer, consumable, "", "unknown"


def _register_manual_replacement(payload, root=None):
    root = project_path(root)
    serial = str(payload.get("serial") or "").strip()
    key = str(payload.get("consumableKey") or "").strip()
    replacement_date = str(payload.get("replacementDate") or "").strip()
    if not serial or not key:
        raise ValueError("Selecione a impressora e o consumível.")
    inventory, printer, consumable, detected_at, date_status = (
        _validate_manual_replacement(root, serial, key, replacement_date))
    now = datetime.now().astimezone()
    ensure_history_structure(printers=inventory, root=root)
    stock_units_consumed = 0
    import uuid
    event = {
        "eventId": f"manual:{uuid.uuid4().hex}|{serial}|{key}",
        "type": "replacement_registered",
        "detectedAt": detected_at,
        "dateStatus": date_status,
        "manualEntry": True,
        "registeredAt": now.isoformat(timespec="seconds"),
        "serial": serial,
        "printerId": printer.get("id"),
        "printerName": printer.get("name") or serial,
        "model": printer.get("model"),
        "location": printer.get("location"),
        "consumableKey": key,
        "consumableName": consumable.get("name") or key,
        "previousLevel": None,
        "currentLevel": None,
        "pageCounter": None,
        "pagesSincePreviousReplacement": None,
        "pagesCycleStatus": "unknown",
        "pagesCalculationSource": "no_counter_baseline",
        "previousReplacementEventId": None,
        "previousReplacementDetectedAt": None,
        "previousReplacementPageCounter": None,
        "pagesBaseline": None,
        "pagesBaselineKind": "sem_referencia",
        "counterResetSuspected": False,
    }
    with _storage_lock(root):
        with open_store(root) as store:
            printer_row = store.get_printer_by_serial(serial)
            if detected_at:
                earlier = [
                    item for item in store.events_for(printer_row.id, key)
                    if item.get("detectedAt")
                    and str(item.get("detectedAt")) < detected_at]
                if earlier:
                    previous = max(
                        earlier,
                        key=lambda item: str(item.get("detectedAt") or ""))
                    event.update({
                        "previousReplacementEventId": previous.get("eventId"),
                        "previousReplacementDetectedAt": previous.get("detectedAt"),
                        "previousReplacementPageCounter": _page_number(
                            previous.get("pageCounter")),
                    })
            store.insert_event_dict(printer_row.id, event)
        if detected_at:
            stock_units_consumed = _consume_stock_for_replacement(
                root, printer, key, event["consumableName"], [event])
    analysis_updated = True
    try:
        from .toner_analyzer import analyze_root
        analyze_root(root, print_summary=False)
    except Exception:
        analysis_updated = False
        import logging
        logging.exception(
            "Troca manual registrada, mas não foi possível atualizar as análises")
    return {"event": event, "stockUnitsConsumed": stock_units_consumed,
            "committed": True, "analysisUpdated": analysis_updated}


def _release_manual_stock_event(root, event_id):
    from .inventory_storage import load_pools, save_pools
    pools = load_pools(root)
    changed = False
    for pool in pools:
        for item in pool.get("purchases", []):
            if (item.get("replacementEventId") != event_id
                    or item.get("stockMovementSource") != "confirmed_replacement"):
                continue
            item["stockStatus"] = "available"
            for field in ("usedAt", "usedByPrinterSerial", "usedByPrinterName",
                          "usedByPrinterModel", "replacementEventId",
                          "stockMovementSource"):
                item.pop(field, None)
            changed = True
    if changed:
        save_pools(root, pools)


def _manual_event(root, event_id):
    with open_store(root) as store:
        found = store.get_event_dict(event_id)
    if found is None:
        raise ValueError("Troca manual não encontrada.")
    printer_id, event = found
    if not (event.get("manualEntry")
            or event.get("type") == "replacement_registered"):
        raise ValueError("Somente trocas manuais podem ser alteradas.")
    return printer_id, event


def update_manual_replacement(payload, root=None):
    from .inventory_storage import reconcile_existing_replacements
    root = project_path(root)
    event_id = str(payload.get("eventId") or "").strip()
    serial = str(payload.get("serial") or "").strip()
    key = str(payload.get("consumableKey") or "").strip()
    if not event_id or not serial or not key:
        raise ValueError("Troca, impressora e consumível são obrigatórios.")
    replacement_date = str(payload.get("replacementDate") or "").strip()
    inventory, printer, consumable, detected_at, date_status = (
        _validate_manual_replacement(root, serial, key, replacement_date))
    ensure_history_structure(printers=inventory, root=root)
    with _storage_lock(root):
        _old_printer_id, event = _manual_event(root, event_id)
        _release_manual_stock_event(root, event_id)
        event.update({
            "detectedAt": detected_at, "dateStatus": date_status,
            "serial": serial, "printerId": printer.get("id"),
            "printerName": printer.get("name") or serial,
            "model": printer.get("model"), "location": printer.get("location"),
            "consumableKey": key,
            "consumableName": consumable.get("name") or key,
        })
        with open_store(root) as store:
            target = store.get_printer_by_serial(serial)
            store.update_event_dict(target.id, event)
        reconcile_existing_replacements(root, locked=True)
    try:
        from .toner_analyzer import analyze_root
        analyze_root(root, print_summary=False)
    except Exception:
        import logging
        logging.exception(
            "Troca manual atualizada, mas não foi possível atualizar as análises")
        return {"event": event, "committed": True, "analysisUpdated": False}
    return {"event": event, "committed": True, "analysisUpdated": True}


def delete_manual_replacement(payload, root=None):
    from .inventory_storage import reconcile_existing_replacements
    root = project_path(root)
    event_id = str(payload.get("eventId") or "").strip()
    if not event_id:
        raise ValueError("Identificador da troca não informado.")
    with _storage_lock(root):
        _printer_id, _event = _manual_event(root, event_id)
        _release_manual_stock_event(root, event_id)
        with open_store(root) as store:
            store.delete_event(event_id)
        reconcile_existing_replacements(root, locked=True)
    try:
        from .toner_analyzer import analyze_root
        analyze_root(root, print_summary=False)
    except Exception:
        import logging
        logging.exception(
            "Troca manual excluída, mas não foi possível atualizar as análises")
        return {"deletedEventId": event_id, "committed": True,
                "analysisUpdated": False}
    return {"deletedEventId": event_id, "committed": True,
            "analysisUpdated": True}


def _consume_stock_for_replacement(root, printer, key, name, events):
    try:
        from .inventory_storage import consume_for_replacement
        return consume_for_replacement(
            root, printer, key, name, events, locked=True)
    except Exception:
        import logging
        logging.exception("Falha ao baixar estoque da troca %s/%s",
                          printer.get("serial"), key)
        return 0


def record_collection(samples, root=None, run_id=None, collected_at=None,
                      bootstrap=False, min_observation_interval_seconds=None):
    """Grava coleta no SQLite com observação enxuta.

    Observação de consumível só entra quando o nível muda ou no
    heartbeat de 1x/dia por consumível. Contador entra quando muda,
    no primeiro registro ou na virada do dia, preservando o delta
    mensal telescópico sem gravar contador igual toda hora.
    """
    from .consumable_catalog import is_toner as _is_toner_item
    from .consumables_collector import extract_consumables
    from .operational_state import snapshot_is_offline
    from .printer_info_collector import extract_printer_info

    root = project_path(root)
    ensure_history_structure(root=root)
    collected_at = collected_at or datetime.now().astimezone().isoformat(
        timespec="seconds")
    run_id = run_id or collected_at
    observations_added = 0
    events_added = 0
    stock_units_consumed = 0
    with _storage_lock(root):
        for sample in samples or []:
            if (sample.get("status") not in ("online", "alerta")
                    or sample.get("errorMessage")
                    or snapshot_is_offline(sample)):
                continue
            info = extract_printer_info(sample)
            serial = str(info.get("serial") or f"id:{sample.get('id')}")
            printer = {
                "id": sample.get("id"),
                "serial": serial,
                "name": sample.get("name") or serial,
                "model": info.get("model"),
                "location": info.get("location"),
                "manufacturer": sample.get("manufacturer"),
                "printerPoolId": sample.get("printerPoolId"),
                "printerPoolName": sample.get("printerPoolName"),
            }
            consumable_items = extract_consumables(sample)
            new_events = []
            with open_store(root) as store:
                printer_row = _merge_printer_record(store, printer)
                page_counter = _page_number(info.get("pageCounter"))
                if page_counter is not None:
                    latest_counter = store.latest_counter_observation(
                        printer_row.id)
                    same_run = bool(latest_counter) and (
                        latest_counter.get("runId") == run_id)
                    if not same_run:
                        should_record = (
                            latest_counter is None
                            or _page_number(latest_counter.get("pageCounter"))
                            != page_counter
                            or _date_key(latest_counter.get("collectedAt"))
                            != _date_key(collected_at))
                        if should_record:
                            store.insert_counter_dict(printer_row.id, {
                                "runId": run_id,
                                "collectedAt": collected_at,
                                "printerId": sample.get("id"),
                                "serial": serial,
                                "printerName": sample.get("name"),
                                "model": info.get("model"),
                                "location": info.get("location"),
                                "pageCounter": page_counter,
                            })
                for item in consumable_items:
                    level = item.get("level")
                    if not isinstance(level, (int, float)) or not 0 <= level <= 100:
                        continue
                    key = str(item["key"])
                    rows = store.observation_rows(printer_row.id, key)
                    if any(row.get("runId") == run_id for row in rows):
                        continue
                    previous = rows[-1] if rows else None
                    if previous is not None:
                        same_level = float(previous.get("level")) == float(level)
                        same_day = (
                            _date_key(previous.get("collectedAt"))
                            == _date_key(collected_at))
                        if same_level and same_day:
                            continue
                    current = {
                        "runId": run_id,
                        "collectedAt": collected_at,
                        "printerId": sample.get("id"),
                        "serial": serial,
                        "printerName": sample.get("name"),
                        "model": info.get("model"),
                        "location": info.get("location"),
                        "pageCounter": info.get("pageCounter"),
                        **item,
                    }
                    store.insert_observation_dict(printer_row.id, current)
                    observations_added += 1
                    observations = store.observation_rows(printer_row.id, key)
                    related_events = store.events_for(printer_row.id, key)
                    is_toner = _is_toner_item(item)
                    for prior, observed in zip(observations, observations[1:]):
                        prior_level = prior.get("level", 101)
                        observed_level = observed.get("level", -1)
                        increase = observed_level - prior_level
                        detected = prior_level <= 90 and (
                            observed_level >= 100
                            or (is_toner and observed_level >= 90
                                and increase >= 20))
                        if is_toner and observed_level >= 90:
                            low_samples = [
                                entry for entry in observations
                                if str(prior.get("collectedAt", ""))
                                <= str(entry.get("collectedAt", ""))
                                <= str(observed.get("collectedAt", ""))
                                and _page_number(entry.get("level")) is not None
                                and float(entry.get("level")) <= 10]
                            detected = detected or bool(low_samples)
                        if not detected:
                            continue
                        observed_at = str(observed.get("collectedAt", ""))
                        prior_at = str(prior.get("collectedAt", ""))
                        event_id = f"{observed.get('runId')}|{serial}|{key}"
                        observed_day = observed_at[:10]
                        if any(
                                entry.get("eventId") == event_id
                                or prior_at <= str(entry.get("detectedAt", ""))
                                <= observed_at
                                or (entry.get("type") == "replacement_registered"
                                    and str(entry.get("detectedAt", ""))[:10]
                                    == observed_day)
                                for entry in related_events):
                            continue
                        current_counter = _page_number(
                            observed.get("pageCounter"))
                        earlier_events = [
                            entry for entry in related_events
                            if str(entry.get("detectedAt", "")) <= observed_at]
                        previous_event_id = None
                        previous_event_at = None
                        previous_replacement_counter = None
                        baseline = None
                        baseline_kind = "sem_referencia"
                        pages_since = None
                        cycle_status = "unknown"
                        calculation_source = "no_counter_baseline"
                        counter_reset = False
                        if earlier_events:
                            last_event = max(
                                earlier_events,
                                key=lambda entry: str(entry.get("detectedAt", "")))
                            previous_event_id = last_event.get("eventId")
                            previous_event_at = last_event.get("detectedAt")
                            previous_replacement_counter = _page_number(
                                last_event.get("pageCounter"))
                            if previous_replacement_counter is not None:
                                baseline = previous_replacement_counter
                                baseline_kind = "desde_troca_anterior"
                                pages = (current_counter - baseline
                                         if current_counter is not None else None)
                                if pages is not None and pages < 0:
                                    cycle_status = "counter_reset"
                                    calculation_source = "page_counter_reset"
                                    counter_reset = True
                                elif pages is not None:
                                    pages_since = pages
                                    cycle_status = "complete"
                                    calculation_source = "page_counter_delta"
                        event = {
                            "eventId": event_id,
                            "type": "replacement_detected",
                            "detectedAt": observed_at,
                            "serial": serial,
                            "printerId": sample.get("id"),
                            "printerName": sample.get("name"),
                            "model": info.get("model"),
                            "location": info.get("location"),
                            "consumableKey": key,
                            "consumableName": observed.get("name"),
                            "previousLevel": prior_level,
                            "currentLevel": observed_level,
                            "pageCounter": current_counter,
                            "pagesSincePreviousReplacement": pages_since,
                            "pagesCycleStatus": cycle_status,
                            "pagesCalculationSource": calculation_source,
                            "previousReplacementEventId": previous_event_id,
                            "previousReplacementDetectedAt": previous_event_at,
                            "previousReplacementPageCounter":
                                previous_replacement_counter,
                            "pagesBaseline": baseline,
                            "pagesBaselineKind": baseline_kind,
                            "counterResetSuspected": counter_reset,
                        }
                        store.insert_event_dict(printer_row.id, event)
                        new_events.append(event)
                        related_events.append(event)
                events_added += len(new_events)
                all_events = store.events_for(printer_row.id)
            names_by_key = {str(item.get("key")): item.get("name")
                            for item in consumable_items}
            event_keys = {
                str(event.get("consumableKey"))
                for event in all_events
                if event.get("type") in {
                    "replacement_detected", "replacement_registered"}
                and event.get("consumableKey")}
            for key in event_keys:
                matching = [event for event in all_events
                            if str(event.get("consumableKey") or "") == key]
                name = names_by_key.get(key) or next(
                    (event.get("consumableName") for event in matching
                     if event.get("consumableName")), key)
                stock_units_consumed += _consume_stock_for_replacement(
                    root, printer, key, name, matching)
    return {
        "observationsAdded": observations_added,
        "eventsAdded": events_added,
        "stockUnitsConsumed": stock_units_consumed,
    }
