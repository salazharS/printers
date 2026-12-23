"""Portable, partitioned storage for printer consumable history."""

import json
import os
import re
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from datetime import datetime


SCHEMA_VERSION = 2


def project_path(path=None):
    if path is not None:
        return os.path.abspath(path)
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _storage_path(root):
    return os.path.join(project_path(root), "data", "history")


def _safe_component(value):
    value = re.sub(r"[^A-Za-z0-9_-]+", "_", str(value or "")).strip("_")
    return value[:100] or "unknown"


@contextmanager
def _storage_lock(storage):
    os.makedirs(storage, exist_ok=True)
    lock_path = os.path.join(storage, ".write.lock")
    handle = open(lock_path, "a+b")
    try:
        if os.name == "nt":
            import msvcrt

            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        if os.name == "nt":
            import msvcrt

            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, temporary_path = tempfile.mkstemp(prefix=".history_", suffix=".tmp", dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
    finally:
        if os.path.exists(temporary_path):
            os.remove(temporary_path)


def _read_json(path, fallback):
    if not os.path.exists(path):
        return fallback
    try:
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError(f"Não foi possível ler {path}: {exc}") from exc


def _printer_directory(storage, serial):
    return os.path.join(storage, "printers", _safe_component(serial))


def _save_printer_metadata(storage, printer):
    serial = str(printer.get("serial") or f"id:{printer.get('id')}")
    directory = _printer_directory(storage, serial)
    os.makedirs(os.path.join(directory, "readings"), exist_ok=True)
    metadata_path = os.path.join(directory, "printer.json")
    previous = _read_json(metadata_path, {})
    if previous.get("serial") not in (None, serial):
        raise RuntimeError(f"Colisão de identificador de impressora para {serial}.")
    metadata = {
        "id": printer.get("id", previous.get("id")),
        "serial": serial,
        "name": printer.get("name") or printer.get("printerName") or previous.get("name") or serial,
        "model": printer.get("model") or previous.get("model"),
        "location": printer.get("location") or previous.get("location"),
        "printerPoolId": printer.get("printerPoolId") or "",
        "printerPoolName": printer.get("printerPoolName") or "",
    }
    if metadata != previous:
        _write_json(metadata_path, metadata)
    replacements_path = os.path.join(directory, "replacements.json")
    if not os.path.exists(replacements_path):
        _write_json(replacements_path, {"schemaVersion": 1, "events": []})
    return directory


def _reading_path(directory, key):
    return os.path.join(directory, "readings", f"{_safe_component(key)}.json")


COUNTER_OBSERVATIONS_FILE = "counter_observations.json"


def _record_counter_observation(directory, printer, serial, counter,
                                collected_at, run_id,
                                min_observation_interval_seconds=None):
    """Observação do contador da impressora, fora das partições de
    consumível.

    Impressora sem nível exposto (tanque) não gera leitura de
    consumível; sem este registro o contador coletado sumia do
    histórico e produção mensal/Este mês ficavam vazios mesmo com
    coleta saudável. Retorna True se o arquivo foi criado agora.
    """
    if counter is None:
        return False
    path = os.path.join(directory, COUNTER_OBSERVATIONS_FILE)
    created = not os.path.exists(path)
    data = _read_json(path, {"schemaVersion": 1, "printer": {},
                             "observations": []})
    observations = data.get("observations") or []
    if any(entry.get("runId") == run_id for entry in observations
           if isinstance(entry, dict)):
        return False
    previous = _latest_record(observations)
    if previous and min_observation_interval_seconds is not None:
        try:
            age = (datetime.fromisoformat(collected_at)
                   - datetime.fromisoformat(
                       previous.get("collectedAt", ""))).total_seconds()
        except (TypeError, ValueError):
            age = min_observation_interval_seconds
        if (previous.get("pageCounter") == counter
                and age < min_observation_interval_seconds):
            return False
    observations.append({
        "runId": run_id,
        "collectedAt": collected_at,
        "printerId": printer.get("id"),
        "serial": serial,
        "printerName": printer.get("name"),
        "model": printer.get("model"),
        "location": printer.get("location"),
        "pageCounter": counter,
    })
    data.update({"schemaVersion": 1, "printer": printer,
                 "observations": observations})
    _write_json(path, data)
    return created


def _dedupe_records(records, identity):
    result = []
    seen = set()
    for record in records:
        marker = identity(record)
        if marker in seen:
            continue
        seen.add(marker)
        result.append(record)
    return result


def _merge_reading_file(path, printer, key, name, observations, preserve_legacy_rows=False):
    data = _read_json(path, {"schemaVersion": 1, "printer": {}, "consumable": {}, "observations": []})
    existing = data.get("observations", [])
    if preserve_legacy_rows:
        if data.get("legacyImportCount") == len(observations):
            return
        combined = [*existing, *observations]
        data["legacyImportCount"] = len(observations)
    else:
        combined = _dedupe_records(
            [*existing, *observations],
            lambda item: (item.get("runId"), item.get("collectedAt"), item.get("serial"), item.get("key")),
        )
    data.update({
        "schemaVersion": 1,
        "printer": {"serial": printer.get("serial"), "id": printer.get("id"), "name": printer.get("name"), "model": printer.get("model"), "location": printer.get("location")},
        "consumable": {"key": key, "name": name},
        "observations": combined,
    })
    _write_json(path, data)


def _merge_replacements_file(path, events, preserve_legacy_rows=False):
    data = _read_json(path, {"schemaVersion": 1, "events": []})
    existing = data.get("events", [])
    if preserve_legacy_rows:
        if data.get("legacyImportCount") == len(events):
            return
        combined = [*existing, *events]
        data["legacyImportCount"] = len(events)
    else:
        combined = _dedupe_records(
            [*existing, *events],
            lambda item: item.get("eventId") or (item.get("serial"), item.get("consumableKey"), item.get("detectedAt")),
        )
    data.update({"schemaVersion": 1, "events": combined})
    _write_json(path, data)


def _consume_stock_for_replacement(root, printer, consumable_key, consumable_name, events):
    """Consume one unit from a shared, model-compatible pool per event."""
    from .inventory_storage import consume_for_replacement

    return consume_for_replacement(
        root, printer, consumable_key, consumable_name, events, locked=True
    )


def _rebuild_index(storage, active_serials=None):
    """Rebuild the live index while retaining removed printers' files on disk."""
    printers = []
    root = os.path.join(storage, "printers")
    active_serials = None if active_serials is None else {str(serial) for serial in active_serials}
    if os.path.isdir(root):
        for folder in sorted(os.listdir(root)):
            directory = os.path.join(root, folder)
            metadata_path = os.path.join(directory, "printer.json")
            if not os.path.isdir(directory) or not os.path.isfile(metadata_path):
                continue
            try:
                metadata = _read_json(metadata_path, {})
            except RuntimeError:
                # Quarentena (Fase 2/7): arquivo corrompido fica no disco
                # para inspeção, mas não derruba índice/coleta da frota.
                continue
            if active_serials is not None and str(metadata.get("serial") or "") not in active_serials:
                continue
            consumables = []
            readings_dir = os.path.join(directory, "readings")
            if os.path.isdir(readings_dir):
                for filename in sorted(os.listdir(readings_dir)):
                    if not filename.lower().endswith(".json"):
                        continue
                    try:
                        reading = _read_json(os.path.join(readings_dir, filename), {})
                    except RuntimeError:
                        continue  # quarentena: preservado, fora do índice
                    consumable = reading.get("consumable", {})
                    consumables.append({
                        "key": consumable.get("key", os.path.splitext(filename)[0]),
                        "name": consumable.get("name", consumable.get("key", filename)),
                        **({"type": consumable["type"]} if consumable.get("type") else {}),
                        **({"color": consumable["color"]} if consumable.get("color") else {}),
                        "file": f"printers/{folder}/readings/{filename}",
                    })
            entry = {
                **metadata,
                "replacementsFile": f"printers/{folder}/replacements.json",
                "snapshotFile": f"printers/{folder}/latest.json",
                "consumables": consumables,
            }
            if os.path.isfile(os.path.join(
                    directory, COUNTER_OBSERVATIONS_FILE)):
                entry["counterFile"] = (
                    f"printers/{folder}/{COUNTER_OBSERVATIONS_FILE}")
            printers.append(entry)
    index_path = os.path.join(storage, "index.json")
    try:
        previous = _read_json(index_path, {})
    except RuntimeError:
        previous = {}  # índice corrompido é derivado: reconstrói do disco
    if previous.get("printers") == printers and previous.get("schemaVersion") == SCHEMA_VERSION:
        return previous
    index = {"schemaVersion": SCHEMA_VERSION, "updatedAt": datetime.now().astimezone().isoformat(timespec="seconds"), "printers": printers}
    _write_json(index_path, index)
    return index


def read_latest_snapshots(root=None):
    """Read the latest snapshot stored in each printer's history folder.

    The old project-root collected_data.json remains a one-time read fallback
    so existing installations can migrate on their next successful collection.
    """
    root = project_path(root)
    storage = _storage_path(root)
    index = _read_json(os.path.join(storage, "index.json"), {"printers": []})
    snapshots = []
    for printer in index.get("printers", []):
        relative = printer.get("snapshotFile")
        if not relative:
            folder = _safe_component(printer.get("serial"))
            relative = f"printers/{folder}/latest.json"
        snapshot = _read_json(os.path.join(storage, *relative.split("/")), None)
        if snapshot is not None:
            snapshots.append(snapshot)
    if snapshots:
        return snapshots
    legacy_path = os.path.join(root, "collected_data.json")
    legacy = _read_json(legacy_path, [])
    return legacy if isinstance(legacy, list) else []


def _has_consumable_data(record):
    if not isinstance(record, dict):
        return False
    if record.get("toners"):
        return True
    sections = ((record.get("maintenance") or {}).get("sections")) or []
    return any(section.get("kind") == "consumables" and section.get("items")
               for section in sections if isinstance(section, dict))


def last_known_consumables(serial, root=None):
    """Última observação de cada consumível no histórico da impressora.

    Recupera o dado conhecido mesmo quando o retrato anterior já tinha
    sido apagado por uma falha antiga (pré-stale): sem isso, impressora
    em erro/offline ficava para sempre em "Sem dados de consumíveis".
    Retorna [{key, name, level, collectedAt}] ordenado por nome.
    """
    if not serial:
        return []
    storage = _storage_path(root)
    readings_dir = os.path.join(
        _printer_directory(storage, str(serial)), "readings")
    recovered = []
    if not os.path.isdir(readings_dir):
        return recovered
    for filename in sorted(os.listdir(readings_dir)):
        if not filename.lower().endswith(".json"):
            continue
        try:
            data = _read_json(os.path.join(readings_dir, filename), {})
        except RuntimeError:
            continue  # quarentena: arquivo corrompido não derruba a tela
        if not isinstance(data, dict):
            continue
        observations = [item for item in data.get("observations", [])
                        if isinstance(item, dict)
                        and item.get("level") is not None]
        if not observations:
            continue
        latest = max(observations,
                     key=lambda item: str(item.get("collectedAt") or ""))
        consumable = data.get("consumable")
        if not isinstance(consumable, dict):
            consumable = {}
        try:
            level = float(latest["level"])
        except (TypeError, ValueError):
            continue
        recovered.append({
            "key": str(consumable.get("key") or latest.get("key") or ""),
            "name": str(consumable.get("name") or latest.get("name")
                        or "Consumível"),
            "type": consumable.get("type") or latest.get("type"),
            "color": consumable.get("color") or latest.get("color"),
            "level": max(0.0, min(100.0, level)),
            "collectedAt": latest.get("collectedAt"),
        })
    recovered = _dedupe_recovered(recovered)
    recovered.sort(key=lambda item: item["name"].casefold())
    return recovered


def _dedupe_recovered(recovered):
    """Um nível por identidade: alias legado black x toner é o mesmo
    suprimento; vale a observação mais recente (collectedAt), como
    a home faz com levelAt — nunca o nível antigo por ordem de nome."""
    from .consumable_catalog import consumable_identity
    deduped = {}
    for item in recovered or []:
        if not isinstance(item, dict):
            continue
        identity = consumable_identity(item)
        current = deduped.get(identity)
        if (current is None or str(item.get("collectedAt") or "")
                >= str(current.get("collectedAt") or "")):
            deduped[identity] = item
    return list(deduped.values())


def _recovered_maintenance(recovered):
    """Consumíveis recuperados do histórico como seção de manutenção,
    o mesmo formato que a coleta grava e a tela já renderiza."""
    items = []
    for item in _dedupe_recovered(recovered):
        name = item["name"]
        if item.get("type") == "toner" or item.get("key") in (
                "black", "cyan", "magenta", "yellow"):
            color = str(item.get("color") or item.get("key") or "")
            name = "Toner" if color in ("", "black") else f"Toner {color}"
        items.append({"label": name, "percentage": item["level"],
                      "value": f"{item['level']:g}%"})
    return {"sections": [{"kind": "consumables",
                          "title": "Vida útil dos consumíveis",
                          "items": items}],
            "errorHistory": []}


def _preserve_stale_consumables(record, previous, recovered=None):
    """Falha (erro/offline) não apaga o último dado conhecido.

    O retrato novo mantém status/erro da coleta atual, mas carrega os
    consumíveis do retrato anterior marcados como desatualizados
    (``consumablesStale``/``consumablesStaleSince``). Histórico não é
    afetado: ``record_collection`` só aceita amostras online/alerta.
    """
    record = dict(record)
    status = str(record.get("status") or "").strip().casefold()
    from .operational_state import snapshot_is_offline
    # Legado online/alerta + errorKind connection/timeout é falha
    # (offline derivado), nao sucesso: preserva e marca stale.
    failed = (status in ("error", "offline")
              or snapshot_is_offline(record)
              or bool(record.get("errorMessage")))
    if status in ("online", "alerta") and not failed:
        record.setdefault("lastSuccessAt", record.get("lastUpdate"))
        record["consumablesStale"] = False
        record["consumablesStaleSince"] = None
        return record
    if not failed:
        return record
    if _has_consumable_data(record):
        if record.get("consumablesStale"):
            # Dado carregado do retrato anterior (amostra rapida):
            # continua stale, com o "desde" original.
            record["consumablesStaleSince"] = (
                record.get("consumablesStaleSince")
                or (previous.get("consumablesStaleSince")
                    if isinstance(previous, dict) else None)
                or record.get("lastSuccessAt")
                or (previous.get("lastSuccessAt")
                    if isinstance(previous, dict) else None)
                or (previous.get("lastUpdate")
                    if isinstance(previous, dict) else None))
            if isinstance(previous, dict) and previous.get("lastSuccessAt"):
                record.setdefault("lastSuccessAt", previous["lastSuccessAt"])
            return record
        # Coleta parcial com dado fresco: não é stale.
        record["consumablesStale"] = False
        record["consumablesStaleSince"] = None
        if isinstance(previous, dict) and previous.get("lastSuccessAt"):
            record.setdefault("lastSuccessAt", previous["lastSuccessAt"])
        return record
    if not _has_consumable_data(previous):
        if recovered:
            # Retrato anterior já apagado por falha antiga: reconstrói
            # o último dado conhecido a partir do histórico.
            record["toners"] = []
            record["maintenance"] = _recovered_maintenance(recovered)
            since = max((str(item.get("collectedAt") or "")
                         for item in recovered), default="") or None
            record["consumablesStale"] = True
            record["consumablesStaleSince"] = since
            if since:
                record.setdefault("lastSuccessAt", since)
            return record
        record["consumablesStale"] = False
        record["consumablesStaleSince"] = None
        return record
    record["toners"] = previous.get("toners") or []
    record["maintenance"] = previous.get("maintenance") or {
        "sections": [], "errorHistory": []}
    since = (previous.get("consumablesStaleSince")
             or previous.get("lastSuccessAt")
             or previous.get("lastUpdate"))
    record["consumablesStale"] = True
    record["consumablesStaleSince"] = since
    if previous.get("lastSuccessAt"):
        record["lastSuccessAt"] = previous["lastSuccessAt"]
    elif since:
        record["lastSuccessAt"] = since
    return record


def write_latest_snapshots(records, root=None):
    """Atomically write one latest snapshot in each printer's own folder."""
    root = project_path(root)
    storage = _storage_path(root)
    records = list(records or [])
    with _storage_lock(storage):
        for record in records:
            serial = record.get("serial")
            if not serial:
                raise ValueError("Cada retrato coletado precisa ter o serial da impressora.")
            folder = _safe_component(serial)
            directory = os.path.join(storage, "printers", folder)
            metadata_path = os.path.join(directory, "printer.json")
            try:
                metadata = _read_json(metadata_path, {})
            except RuntimeError:
                metadata = {}  # quarentena: nao derruba a coleta
            if not isinstance(metadata, dict):
                metadata = {}
            if metadata.get("serial") and str(metadata["serial"]) != str(serial):
                raise ValueError(f"Colisão no diretório de retrato da impressora {serial}.")
            latest_path = os.path.join(directory, "latest.json")
            try:
                previous = _read_json(latest_path, None)
            except RuntimeError:
                # latest corrompido: a escrita cura sobrescrevendo,
                # sem derrubar a coleta da frota.
                previous = None
            if not isinstance(previous, dict):
                previous = None
            recovered = None
            from .operational_state import snapshot_is_offline
            if ((str(record.get("status") or "").casefold()
                    in ("error", "offline")
                    or snapshot_is_offline(record)
                    or record.get("errorMessage"))
                    and not _has_consumable_data(record)
                    and not _has_consumable_data(previous)):
                recovered = last_known_consumables(serial, root=root)
            _write_json(latest_path, _preserve_stale_consumables(
                record, previous, recovered=recovered))

        # Preserve the old combined snapshot as an archive after all per-printer
        # files have been written successfully.
        legacy_path = os.path.join(root, "collected_data.json")
        if os.path.isfile(legacy_path):
            archive_dir = os.path.join(storage, "archive")
            os.makedirs(archive_dir, exist_ok=True)
            stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
            archive_path = os.path.join(archive_dir, f"collected_data_legacy_{stamp}.json")
            suffix = 1
            while os.path.exists(archive_path):
                archive_path = os.path.join(archive_dir, f"collected_data_legacy_{stamp}_{suffix}.json")
                suffix += 1
            os.replace(legacy_path, archive_path)
    return True


def _import_legacy_no_lock(root, storage, active_serials=None):
    legacy = os.path.join(root, "consumable_history.json")
    if not os.path.isfile(legacy):
        return {"observations": 0, "events": 0, "archived": False}
    archive_dir = os.path.join(storage, "archive")
    archive = os.path.join(archive_dir, "consumable_history_v1.json")
    data = _read_json(legacy, {})
    observations = data.get("observations", [])
    events = data.get("events", [])
    grouped = {}
    printer_metadata = {}
    for observation in observations:
        serial = str(observation.get("serial") or f"id:{observation.get('printerId')}")
        key = str(observation.get("key") or observation.get("consumableKey") or "unknown")
        grouped.setdefault((serial, key), []).append(observation)
        printer_metadata[serial] = {
            "serial": serial,
            "id": observation.get("printerId"),
            "name": observation.get("printerName") or serial,
            "model": observation.get("model"),
            "location": observation.get("location"),
        }
    for event in events:
        serial = str(event.get("serial") or f"id:{event.get('printerId')}")
        printer_metadata.setdefault(serial, {
            "serial": serial,
            "id": event.get("printerId"),
            "name": event.get("printerName") or serial,
            "model": event.get("model"),
            "location": event.get("location"),
        })
    for printer in printer_metadata.values():
        _save_printer_metadata(storage, printer)
    for (serial, key), entries in grouped.items():
        directory = _printer_directory(storage, serial)
        first = entries[0]
        _merge_reading_file(
            _reading_path(directory, key),
            printer_metadata[serial],
            key,
            first.get("name") or key,
            entries,
            preserve_legacy_rows=True,
        )
    events_by_serial = {}
    for event in events:
        serial = str(event.get("serial") or f"id:{event.get('printerId')}")
        events_by_serial.setdefault(serial, []).append(event)
    for serial, entries in events_by_serial.items():
        directory = _printer_directory(storage, serial)
        _merge_replacements_file(os.path.join(directory, "replacements.json"), entries, preserve_legacy_rows=True)
    _rebuild_index(storage, active_serials)
    for (serial, key), entries in grouped.items():
        path = _reading_path(_printer_directory(storage, serial), key)
        migrated = _read_json(path, {})
        if migrated.get("legacyImportCount") != len(entries) or len(migrated.get("observations", [])) < len(entries):
            raise RuntimeError(f"A conferência da migração falhou para {serial}/{key}.")
    for serial, entries in events_by_serial.items():
        path = os.path.join(_printer_directory(storage, serial), "replacements.json")
        migrated = _read_json(path, {})
        if migrated.get("legacyImportCount") != len(entries) or len(migrated.get("events", [])) < len(entries):
            raise RuntimeError(f"A conferência de trocas falhou para {serial}.")
    os.makedirs(archive_dir, exist_ok=True)
    if os.path.exists(archive):
        archive = os.path.join(archive_dir, f"consumable_history_v1_{int(time.time())}.json")
    os.replace(legacy, archive)
    return {"observations": len(observations), "events": len(events), "archived": True}


def ensure_history_structure(printers=None, root=None):
    """Create printer folders and a browser-readable manifest without overwriting history."""
    root = project_path(root)
    storage = _storage_path(root)
    inventory_path = os.path.join(root, "config", "printer_data.json")
    inventory_available = os.path.isfile(inventory_path)
    if printers is None:
        printers = _read_json(inventory_path, [])
    if not isinstance(printers, list):
        raise ValueError("printer_data.json deve conter uma lista de impressoras.")
    with _storage_lock(storage):
        active_serials = [str(printer.get("serial") or f"id:{printer.get('id')}") for printer in printers] if inventory_available or printers else None
        imported = _import_legacy_no_lock(root, storage, active_serials)
        expected = []
        for printer in printers:
            if not printer.get("serial") and not printer.get("id"):
                raise ValueError("Cada impressora precisa de número de série ou ID para criar seu histórico.")
            _save_printer_metadata(storage, printer)
            serial = str(printer.get("serial") or f"id:{printer.get('id')}")
            expected.append({
                "serial": serial,
                "id": printer.get("id"),
                "name": printer.get("name") or serial,
                "model": printer.get("model"),
                "location": printer.get("location"),
                "printerPoolId": printer.get("printerPoolId") or "",
                "printerPoolName": printer.get("printerPoolName") or "",
            })
        _normalize_replacement_cycle_metadata(storage)
        index_path = os.path.join(storage, "index.json")
        index = _read_json(index_path, {})
        indexed_by_serial = {str(item.get("serial")): item for item in index.get("printers", [])}
        inventory_changed = any(
            any(indexed_by_serial.get(item["serial"], {}).get(field) != item.get(field) for field in ("id", "name", "model", "location", "printerPoolId", "printerPoolName"))
            for item in expected
        )
        indexed_serials = set(indexed_by_serial)
        active_serial_set = {item["serial"] for item in expected}
        stale_printers_indexed = indexed_serials != active_serial_set
        snapshot_paths_missing = any(
            not indexed_by_serial.get(item["serial"], {}).get("snapshotFile")
            for item in expected
        )
        if imported.get("archived") or index.get("schemaVersion") != SCHEMA_VERSION or inventory_changed or stale_printers_indexed or snapshot_paths_missing:
            index = _rebuild_index(storage, active_serials)
    index["legacyMigration"] = imported
    return index


def _read_reading(path):
    return _read_json(path, {"schemaVersion": 1, "printer": {}, "consumable": {}, "observations": []})


def read_all_history(root=None):
    """Return the legacy-shaped object for compatibility and the report exporter."""
    root = project_path(root)
    ensure_history_structure(root=root)
    storage = _storage_path(root)
    observations = []
    events = []
    index = _read_json(os.path.join(storage, "index.json"), {"printers": []})
    for printer in index.get("printers", []):
        for item in printer.get("consumables", []):
            reading = _read_reading(os.path.join(storage, *item["file"].split("/")))
            observations.extend(reading.get("observations", []))
        replacements = _read_json(os.path.join(storage, *printer["replacementsFile"].split("/")), {"events": []})
        events.extend(replacements.get("events", []))
    observations.sort(key=lambda entry: str(entry.get("collectedAt", "")))
    # Mesmo evento gravado em duplicidade (legado) é uma troca só na tela;
    # nome vem do índice/cadastro, não do serial cru.
    names = {str(item.get("serial")): item.get("name")
             for item in index.get("printers", []) if isinstance(item, dict)}
    registry = _read_json(os.path.join(root, "config", "printer_data.json"), [])
    if isinstance(registry, list):
        for item in registry:
            if isinstance(item, dict) and item.get("name"):
                names[str(item.get("serial"))] = item["name"]
    seen_events = set()
    unique_events = []
    for event in events:
        if not isinstance(event, dict):
            continue
        event_id = str(event.get("eventId") or "")
        if event_id and event_id in seen_events:
            continue
        seen_events.add(event_id)
        if not event.get("printerName") and names.get(str(event.get("serial"))):
            event = {**event, "printerName": names[str(event.get("serial"))]}
        unique_events.append(event)
    events = unique_events
    events.sort(key=lambda entry: str(entry.get("detectedAt", "")))
    return {"schemaVersion": SCHEMA_VERSION, "observations": observations, "events": events}


def register_manual_replacement(payload, root=None):
    """Troca manual idempotente por ``idempotencyKey`` (Fase 4)."""
    root = project_path(root)
    from .idempotency import run_idempotent
    return run_idempotent(root, "manual-replacement", payload,
                          lambda: _register_manual_replacement(payload, root))


def _register_manual_replacement(payload, root=None):
    """Register a known or undated manual replacement without inventing counters."""
    root = project_path(root)
    serial = str(payload.get("serial") or "").strip()
    key = str(payload.get("consumableKey") or "").strip()
    replacement_date = str(payload.get("replacementDate") or "").strip()
    if not serial or not key:
        raise ValueError("Selecione a impressora e o consumível.")

    inventory = _read_json(os.path.join(root, "config", "printer_data.json"), [])
    printer = next((item for item in inventory if str(item.get("serial") or "") == serial), None)
    if printer is None:
        raise ValueError("A impressora selecionada não está na frota ativa.")
    from .register_toner import monitored_consumables
    consumable = next((item for item in monitored_consumables(root, printer) if str(item.get("key")) == key), None)
    if consumable is None:
        raise ValueError("O consumível selecionado não é monitorado por essa impressora.")

    now = datetime.now().astimezone()
    if replacement_date:
        try:
            parsed_date = datetime.strptime(replacement_date, "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValueError("Informe uma data válida para a troca.") from exc
        if parsed_date > now.date():
            raise ValueError("A data da troca não pode estar no futuro.")
        detected_at = datetime.fromisoformat(f"{replacement_date}T12:00:00").astimezone().isoformat(timespec="seconds")
        date_status = "known"
    else:
        detected_at = ""
        date_status = "unknown"

    ensure_history_structure(printers=inventory, root=root)
    storage = _storage_path(root)
    stock_units_consumed = 0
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
    with _storage_lock(storage):
        directory = _save_printer_metadata(storage, printer)
        replacements_path = os.path.join(directory, "replacements.json")
        replacements = _read_json(replacements_path, {"schemaVersion": 1, "events": []})
        if detected_at:
            earlier = [
                item for item in replacements.get("events", [])
                if item.get("consumableKey") == key and item.get("detectedAt")
                and str(item.get("detectedAt")) < detected_at
            ]
            if earlier:
                previous = max(earlier, key=lambda item: str(item.get("detectedAt") or ""))
                event.update({
                    "previousReplacementEventId": previous.get("eventId"),
                    "previousReplacementDetectedAt": previous.get("detectedAt"),
                    "previousReplacementPageCounter": _page_number(previous.get("pageCounter")),
                })
        replacements.setdefault("events", []).append(event)
        _write_json(replacements_path, replacements)
        if detected_at:
            stock_units_consumed = _consume_stock_for_replacement(
                root, printer, key, event["consumableName"], [event],
            )
        _rebuild_index(storage, [str(item.get("serial") or f"id:{item.get('id')}") for item in inventory])

    analysis_updated = True
    try:
        from .toner_analyzer import analyze_root
        analyze_root(root, print_summary=False)
    except Exception:
        analysis_updated = False
        import logging
        logging.exception("Troca manual registrada, mas não foi possível atualizar as análises")
    return {"event": event, "stockUnitsConsumed": stock_units_consumed,
            "committed": True, "analysisUpdated": analysis_updated}


def _release_manual_stock_event(root, event_id):
    """Restore only the stock unit consumed by this confirmed replacement."""
    from .inventory_storage import load_pools, rebuild_inventory_index

    changed = False
    for pool in load_pools(root):
        for item in pool.get("purchases", []):
            if item.get("replacementEventId") != event_id or item.get("stockMovementSource") != "confirmed_replacement":
                continue
            item["stockStatus"] = "available"
            for field in ("usedAt", "usedByPrinterSerial", "usedByPrinterName", "usedByPrinterModel", "replacementEventId", "stockMovementSource"):
                item.pop(field, None)
            path = os.path.join(root, *pool["path"].replace("\\", "/").split("/"))
            persisted = dict(pool)
            persisted.pop("path", None)
            _write_json(path, persisted)
            changed = True
    if changed:
        rebuild_inventory_index(root, locked=True)


def _manual_event_location(storage, event_id):
    printers_root = os.path.join(storage, "printers")
    for folder in os.listdir(printers_root) if os.path.isdir(printers_root) else []:
        path = os.path.join(printers_root, folder, "replacements.json")
        data = _read_json(path, {"schemaVersion": 1, "events": []})
        for event in data.get("events", []):
            if event.get("eventId") == event_id:
                if not (event.get("manualEntry") or event.get("type") == "replacement_registered"):
                    raise ValueError("Somente trocas manuais podem ser alteradas.")
                return path, data, event
    raise ValueError("Troca manual não encontrada.")


def _validate_manual_replacement(root, serial, key, replacement_date):
    inventory = _read_json(os.path.join(root, "config", "printer_data.json"), [])
    printer = next((item for item in inventory if str(item.get("serial") or "") == serial), None)
    if printer is None:
        raise ValueError("A impressora selecionada não está na frota ativa.")
    from .register_toner import monitored_consumables
    consumable = next((item for item in monitored_consumables(root, printer) if str(item.get("key")) == key), None)
    if consumable is None:
        raise ValueError("O consumível selecionado não é monitorado por essa impressora.")
    if replacement_date:
        try:
            parsed_date = datetime.strptime(replacement_date, "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValueError("Informe uma data válida para a troca.") from exc
        if parsed_date > datetime.now().astimezone().date():
            raise ValueError("A data da troca não pode estar no futuro.")
        detected_at = datetime.fromisoformat(f"{replacement_date}T12:00:00").astimezone().isoformat(timespec="seconds")
        return inventory, printer, consumable, detected_at, "known"
    return inventory, printer, consumable, "", "unknown"


def update_manual_replacement(payload, root=None):
    """Update a manual replacement and reconcile its stock attribution."""
    from .inventory_storage import reconcile_existing_replacements

    root = project_path(root)
    event_id = str(payload.get("eventId") or "").strip()
    serial = str(payload.get("serial") or "").strip()
    key = str(payload.get("consumableKey") or "").strip()
    if not event_id or not serial or not key:
        raise ValueError("Troca, impressora e consumível são obrigatórios.")
    replacement_date = str(payload.get("replacementDate") or "").strip()
    inventory, printer, consumable, detected_at, date_status = _validate_manual_replacement(root, serial, key, replacement_date)
    ensure_history_structure(printers=inventory, root=root)
    storage = _storage_path(root)
    with _storage_lock(storage):
        old_path, old_data, event = _manual_event_location(storage, event_id)
        _release_manual_stock_event(root, event_id)
        old_data["events"].remove(event)
        _write_json(old_path, old_data)
        event.update({
            "detectedAt": detected_at, "dateStatus": date_status,
            "serial": serial, "printerId": printer.get("id"),
            "printerName": printer.get("name") or serial, "model": printer.get("model"),
            "location": printer.get("location"), "consumableKey": key,
            "consumableName": consumable.get("name") or key,
        })
        directory = _save_printer_metadata(storage, printer)
        target_path = os.path.join(directory, "replacements.json")
        target_data = old_data if target_path == old_path else _read_json(target_path, {"schemaVersion": 1, "events": []})
        target_data.setdefault("events", []).append(event)
        _write_json(target_path, target_data)
        _rebuild_index(storage, [str(item.get("serial") or f"id:{item.get('id')}") for item in inventory])
        reconcile_existing_replacements(root, locked=True)
    try:
        from .toner_analyzer import analyze_root
        analyze_root(root, print_summary=False)
    except Exception:
        import logging
        logging.exception("Troca manual atualizada, mas não foi possível atualizar as análises")
        return {"event": event, "committed": True, "analysisUpdated": False}
    return {"event": event, "committed": True, "analysisUpdated": True}


def delete_manual_replacement(payload, root=None):
    """Delete a manual replacement and reconcile any affected stock units."""
    from .inventory_storage import reconcile_existing_replacements

    root = project_path(root)
    event_id = str(payload.get("eventId") or "").strip()
    if not event_id:
        raise ValueError("Identificador da troca não informado.")
    storage = _storage_path(root)
    with _storage_lock(storage):
        path, data, event = _manual_event_location(storage, event_id)
        _release_manual_stock_event(root, event_id)
        data["events"].remove(event)
        _write_json(path, data)
        inventory = _read_json(os.path.join(root, "config", "printer_data.json"), [])
        _rebuild_index(storage, [str(item.get("serial") or f"id:{item.get('id')}") for item in inventory])
        reconcile_existing_replacements(root, locked=True)
    try:
        from .toner_analyzer import analyze_root
        analyze_root(root, print_summary=False)
    except Exception:
        import logging
        logging.exception("Troca manual excluída, mas não foi possível atualizar as análises")
        return {"deletedEventId": event_id, "committed": True, "analysisUpdated": False}
    return {"deletedEventId": event_id, "committed": True, "analysisUpdated": True}


def history_has_data(root=None):
    index = ensure_history_structure(root=root)
    return any(printer.get("consumables") for printer in index.get("printers", []))


def _latest_record(records):
    if not records:
        return None
    return max(records, key=lambda entry: str(entry.get("collectedAt", "")))


def _page_number(value):
    try:
        number = int(value)
        return number if number >= 0 else None
    except (TypeError, ValueError):
        return None


def _normalize_replacement_cycle_metadata(storage):
    """Keep only cycle counts tied to an exact replacement meter or recorded cycle."""
    printers_root = os.path.join(storage, "printers")
    if not os.path.isdir(printers_root):
        return
    for folder in os.listdir(printers_root):
        path = os.path.join(printers_root, folder, "replacements.json")
        if not os.path.isfile(path):
            continue
        data = _read_json(path, {"schemaVersion": 1, "events": []})
        changed = False
        events = data.get("events", [])
        for event in events:
            status = event.get("pagesCycleStatus")
            baseline_kind = event.get("pagesBaselineKind")
            has_unverified_baseline = (
                status == "partial"
                or event.get("pagesCalculationSource") == "first_known_counter"
                or baseline_kind == "desde_inicio_do_historico"
            )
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
                changed = True
                continue
            if status in {"complete", "unknown", "counter_reset"}:
                if (
                    status == "complete"
                    and event.get("pagesCalculationSource") == "legacy_recorded_cycle"
                    and event.get("type") != "replacement_registered"
                    and baseline_kind == "desde_troca_anterior"
                    and _page_number(event.get("pagesBaseline")) is not None
                    and _page_number(event.get("previousReplacementPageCounter")) is not None
                ):
                    event["pagesCalculationSource"] = "page_counter_delta"
                    changed = True
                if "pagesSinceFirstKnownReading" in event:
                    event.pop("pagesSinceFirstKnownReading", None)
                    changed = True
                continue
            pages = _page_number(event.get("pagesSincePreviousReplacement"))
            if event.get("counterResetSuspected"):
                status = "counter_reset"
                source = "page_counter_reset"
            elif pages is not None and baseline_kind == "desde_troca_anterior":
                status = "complete"
                source = "legacy_recorded_cycle" if event.get("type") == "replacement_registered" else "page_counter_delta"
            elif pages is not None and event.get("type") == "replacement_registered":
                status = "complete"
                source = "legacy_recorded_cycle"
            else:
                status = "unknown"
                source = "no_counter_baseline"
            event["pagesCycleStatus"] = status
            event["pagesCalculationSource"] = source
            event.setdefault("previousReplacementEventId", None)
            event.setdefault("previousReplacementDetectedAt", None)
            event.setdefault("previousReplacementPageCounter", None)
            event.pop("pagesSinceFirstKnownReading", None)
            changed = True
        for event in events:
            if event.get("previousReplacementEventId"):
                continue
            consumable_key = event.get("consumableKey")
            detected_at = str(event.get("detectedAt", ""))
            previous_events = [
                candidate for candidate in events
                if candidate is not event
                and candidate.get("consumableKey") == consumable_key
                and str(candidate.get("detectedAt", "")) < detected_at
            ]
            if previous_events:
                previous = max(previous_events, key=lambda candidate: str(candidate.get("detectedAt", "")))
                event["previousReplacementEventId"] = previous.get("eventId")
                event["previousReplacementDetectedAt"] = previous.get("detectedAt")
                event["previousReplacementPageCounter"] = _page_number(previous.get("pageCounter"))
                changed = True
        if changed:
            _write_json(path, data)


def record_collection(samples, root=None, run_id=None, collected_at=None, bootstrap=False, min_observation_interval_seconds=None):
    """Append readings to per-supply JSON files and swaps to each printer's event file."""
    from .consumables_collector import extract_consumables
    from .operational_state import snapshot_is_offline
    from .printer_info_collector import extract_printer_info

    root = project_path(root)
    ensure_history_structure(root=root)
    storage = _storage_path(root)
    collected_at = collected_at or datetime.now().astimezone().isoformat(timespec="seconds")
    run_id = run_id or collected_at
    observations_added = 0
    events_added = 0
    stock_units_consumed = 0
    index_dirty = False
    with _storage_lock(storage):
        inventory_migrated = False
        for sample in samples:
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
            }
            directory = _save_printer_metadata(storage, printer)
            if _record_counter_observation(
                    directory, printer, serial, info.get("pageCounter"),
                    collected_at, run_id,
                    min_observation_interval_seconds):
                index_dirty = True
            if not inventory_migrated:
                from .inventory_storage import migrate_legacy_purchases

                migration = migrate_legacy_purchases(root, locked=True)
                stock_units_consumed += migration["stockUnitsConsumed"]
                inventory_migrated = True
            replacements_path = os.path.join(directory, "replacements.json")
            replacements = _read_json(replacements_path, {"schemaVersion": 1, "events": []})
            new_events = []
            consumable_items = extract_consumables(sample)
            for item in consumable_items:
                if not 0 <= item["level"] <= 100:
                    continue
                key = str(item["key"])
                path = _reading_path(directory, key)
                reading_data = _read_reading(path)
                if not os.path.exists(path):
                    index_dirty = True
                prior_observations = reading_data.get("observations", [])
                if any(entry.get("runId") == run_id for entry in prior_observations):
                    continue
                previous = _latest_record(prior_observations)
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
                if previous and min_observation_interval_seconds is not None:
                    try:
                        age = (datetime.fromisoformat(collected_at) - datetime.fromisoformat(previous.get("collectedAt", ""))).total_seconds()
                    except (TypeError, ValueError):
                        age = min_observation_interval_seconds
                    if previous.get("level") == current["level"] and age < min_observation_interval_seconds:
                        continue
                from .consumable_catalog import is_toner as _is_toner_item
                is_toner = _is_toner_item(item)
                reading_data.update({
                    "schemaVersion": 1,
                    "printer": printer,
                    "consumable": {"key": key, "name": item.get("name"),
                                   **({"type": item["type"]} if item.get("type") else {}),
                                   **({"color": item["color"]} if item.get("color") else {})},
                    "observations": [*prior_observations, current],
                })
                _write_json(path, reading_data)
                observations_added += 1
                # Reconcile all stored pairs so a detector improvement can recover
                # a replacement already observed by the old logic (for example 0% -> 98%).
                observations = sorted(
                    reading_data["observations"],
                    key=lambda entry: str(entry.get("collectedAt", "")),
                )
                related_events = [
                    entry for entry in replacements.get("events", [])
                    if entry.get("consumableKey") == key
                ]
                for prior, observed in zip(observations, observations[1:]):
                    prior_level = prior.get("level", 101)
                    observed_level = observed.get("level", -1)
                    increase = observed_level - prior_level
                    detected = prior_level <= 90 and (
                        observed_level >= 100
                        or (is_toner and observed_level >= 90 and increase >= 20)
                    )
                    # A low toner can be collected more than once before it is
                    # replaced; bridge those low readings so 0% -> 98% is still
                    # recognized. Also allow replacement from a critically low
                    # level even when the prior sample was just above 90%.
                    if is_toner and observed_level >= 90:
                        low_samples = [
                            entry for entry in observations
                            if str(prior.get("collectedAt", "")) <= str(entry.get("collectedAt", "")) <= str(observed.get("collectedAt", ""))
                            and _page_number(entry.get("level")) is not None
                            and float(entry.get("level")) <= 10
                        ]
                        detected = detected or bool(low_samples)
                    if not detected:
                        continue
                    observed_at = str(observed.get("collectedAt", ""))
                    prior_at = str(prior.get("collectedAt", ""))
                    event_id = f"{observed.get('runId')}|{serial}|{key}"
                    observed_day = observed_at[:10]
                    if any(
                        entry.get("eventId") == event_id
                        or prior_at <= str(entry.get("detectedAt", "")) <= observed_at
                        or (
                            entry.get("type") == "replacement_registered"
                            and str(entry.get("detectedAt", ""))[:10] == observed_day
                        )
                        for entry in related_events
                    ):
                        continue

                    current_counter = _page_number(observed.get("pageCounter"))
                    earlier_events = [
                        entry for entry in related_events
                        if str(entry.get("detectedAt", "")) <= observed_at
                    ]
                    previous_event_id = None
                    previous_event_at = None
                    previous_replacement_counter = None
                    baseline = None
                    baseline_kind = "sem_referencia"
                    pages_since_previous_replacement = None
                    cycle_status = "unknown"
                    calculation_source = "no_counter_baseline"
                    counter_reset = False
                    if earlier_events:
                        last_event = max(earlier_events, key=lambda entry: str(entry.get("detectedAt", "")))
                        previous_event_id = last_event.get("eventId")
                        previous_event_at = last_event.get("detectedAt")
                        previous_replacement_counter = _page_number(last_event.get("pageCounter"))
                        if previous_replacement_counter is not None:
                            baseline = previous_replacement_counter
                            baseline_kind = "desde_troca_anterior"
                            pages = current_counter - baseline if current_counter is not None else None
                            if pages is not None and pages < 0:
                                cycle_status = "counter_reset"
                                calculation_source = "page_counter_reset"
                                counter_reset = True
                            elif pages is not None:
                                pages_since_previous_replacement = pages
                                cycle_status = "complete"
                                calculation_source = "page_counter_delta"
                    event = {
                        "eventId": event_id,
                        "type": "replacement_detected",
                        "detectedAt": observed_at,
                        "serial": serial,
                        "printerId": observed.get("printerId"),
                        "printerName": observed.get("printerName"),
                        "model": observed.get("model"),
                        "location": observed.get("location"),
                        "consumableKey": key,
                        "consumableName": observed.get("name"),
                        "previousLevel": prior_level,
                        "currentLevel": observed_level,
                        "pageCounter": current_counter,
                        "pagesSincePreviousReplacement": pages_since_previous_replacement,
                        "pagesCycleStatus": cycle_status,
                        "pagesCalculationSource": calculation_source,
                        "previousReplacementEventId": previous_event_id,
                        "previousReplacementDetectedAt": previous_event_at,
                        "previousReplacementPageCounter": previous_replacement_counter,
                        "pagesBaseline": baseline,
                        "pagesBaselineKind": baseline_kind,
                        "counterResetSuspected": counter_reset,
                    }
                    new_events.append(event)
                    related_events.append(event)
            if new_events:
                _merge_replacements_file(replacements_path, new_events)
                events_added += len(new_events)

            # Run stock reconciliation after observation filtering. A confirmed
            # event remains actionable even when a repeated level is skipped by
            # the minimum-observation interval.
            all_replacement_events = [*replacements.get("events", []), *new_events]
            names_by_key = {str(item.get("key")): item.get("name") for item in consumable_items}
            event_keys = {
                str(event.get("consumableKey"))
                for event in all_replacement_events
                if event.get("type") in {"replacement_detected", "replacement_registered"}
                and event.get("consumableKey")
            }
            for key in event_keys:
                matching_events = [event for event in all_replacement_events if str(event.get("consumableKey") or "") == key]
                name = names_by_key.get(key) or next(
                    (event.get("consumableName") for event in matching_events if event.get("consumableName")),
                    key,
                )
                stock_units_consumed += _consume_stock_for_replacement(
                    root,
                    printer,
                    key,
                    name,
                    matching_events,
                )
        if index_dirty:
            inventory_path = os.path.join(root, "config", "printer_data.json")
            inventory = _read_json(inventory_path, [])
            active_serials = [str(item.get("serial") or f"id:{item.get('id')}") for item in inventory] if os.path.isfile(inventory_path) else None
            _rebuild_index(storage, active_serials)
    return {
        "observationsAdded": observations_added,
        "eventsAdded": events_added,
        "stockUnitsConsumed": stock_units_consumed,
    }
