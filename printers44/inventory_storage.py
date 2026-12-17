"""Shared consumable pools with model compatibility and attributed usage."""

import hashlib
import json
import os
import re
import unicodedata
import uuid
from datetime import datetime

from .history_storage import _read_json, _storage_lock, _write_json, project_path


SCHEMA_VERSION = 1


def _normalized(value):
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode("ascii")
    return "".join(char.casefold() for char in text if char.isalnum())


def _slug(value, fallback="item"):
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode("ascii")
    text = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").lower()
    return (text or fallback)[:64]


def _printer_folder_component(serial):
    """Match history_storage's serial folder sanitizer, including case."""
    text = re.sub(r"[^A-Za-z0-9_-]+", "_", str(serial or "")).strip("_")
    return text[:100] or "unknown"


def _inventory_root(root=None):
    return os.path.join(project_path(root), "data", "inventory")


def _history_root(root=None):
    return os.path.join(project_path(root), "data", "history")


def _pool_identity(consumable_key, brand, model, reference_model="", allocation_type="shared", target_printer_pool_id="", target_printer_serial=""):
    key = str(consumable_key or "").strip()
    brand_text = str(brand or "").strip()
    model_text = str(model or "").strip()
    # A product with no recorded model stays isolated to its reference model.
    model_identity = model_text or f"sem-modelo-{reference_model}"
    identity_parts = [_normalized(key), _normalized(brand_text), _normalized(model_identity)]
    if allocation_type == "model_specific":
        identity_parts.extend(["model_specific", _normalized(reference_model)])
    elif allocation_type == "printer_pool":
        identity_parts.extend(["printer_pool", _normalized(target_printer_pool_id)])
    elif allocation_type == "printer_specific":
        identity_parts.extend(["printer_specific", _normalized(target_printer_serial)])
    digest = hashlib.sha256("|".join(identity_parts).encode("utf-8")).hexdigest()[:10]
    # Use the same canonical spelling used for identity so cosmetic SKU variants
    # (for example TN-B021 and TNB021) cannot create parallel files for one pool.
    filename = f"{_slug(_normalized(brand_text), 'marca')}_{_slug(_normalized(model_identity), 'modelo')}_{digest}.json"
    return _slug(key, "consumivel"), filename, f"{_slug(key)}:{digest}"


def _pool_path(root, consumable_key, brand, model, reference_model="", allocation_type="shared", target_printer_pool_id="", target_printer_serial=""):
    key_folder, filename, _ = _pool_identity(consumable_key, brand, model, reference_model, allocation_type, target_printer_pool_id, target_printer_serial)
    return os.path.join(_inventory_root(root), "consumables", key_folder, filename)


def _relative_path(root, path):
    return os.path.relpath(path, project_path(root)).replace(os.sep, "/")


def _pool_paths(root, consumable_key=None):
    base = os.path.join(_inventory_root(root), "consumables")
    if not os.path.isdir(base):
        return []
    folder = os.path.join(base, _slug(consumable_key, "consumivel")) if consumable_key else base
    if not os.path.isdir(folder):
        return []
    return sorted(
        os.path.join(directory, filename)
        for directory, _, filenames in os.walk(folder)
        for filename in filenames
        if filename.lower().endswith(".json")
    )


def load_pools(root=None, consumable_key=None):
    pools = []
    for path in _pool_paths(root, consumable_key):
        pool = _read_json(path, {})
        if not isinstance(pool, dict) or not isinstance(pool.get("purchases"), list):
            raise RuntimeError(f"Arquivo de pool inválido: {path}")
        pool["path"] = _relative_path(root, path)
        pools.append(pool)
    return pools


def rebuild_inventory_index(root=None, locked=False):
    root = project_path(root)

    def rebuild():
        pools = []
        for path in _pool_paths(root):
            pool = _read_json(path, {})
            purchases = pool.get("purchases", [])
            pools.append({
                "poolId": pool.get("poolId"),
                "key": pool.get("consumableKey"),
                "name": pool.get("consumableName"),
                "brand": pool.get("brand"),
                "model": pool.get("model"),
                "compatiblePrinterModels": pool.get("compatiblePrinterModels", []),
                "allocationType": pool.get("allocationType", "shared"),
                "targetPrinterModel": pool.get("targetPrinterModel", ""),
                "stockScopeType": pool.get("stockScopeType", ""),
                "targetPrinterPoolId": pool.get("targetPrinterPoolId", ""),
                "targetPrinterPoolName": pool.get("targetPrinterPoolName", ""),
                "targetPrinterSerial": pool.get("targetPrinterSerial", ""),
                "purchaseCount": len(purchases),
                "stockAvailable": sum(item.get("stockStatus", "available") == "available" for item in purchases),
                "path": _relative_path(root, path),
            })
        index = {
            "schemaVersion": SCHEMA_VERSION,
            "updatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
            "pools": pools,
        }
        _write_json(os.path.join(_inventory_root(root), "index.json"), index)
        return index

    if locked:
        return rebuild()
    with _storage_lock(_history_root(root)):
        return rebuild()


def _write_pool(root, pool, locked=False):
    root = project_path(root)
    identity_model = pool.get("targetPrinterModel") if pool.get("allocationType") == "model_specific" else pool.get("referencePrinterModel")
    key_folder, filename, pool_id = _pool_identity(
        pool.get("consumableKey"), pool.get("brand"), pool.get("model"), identity_model, pool.get("allocationType", "shared"),
        pool.get("targetPrinterPoolId"), pool.get("targetPrinterSerial"),
    )
    pool["schemaVersion"] = SCHEMA_VERSION
    pool["poolId"] = pool.get("poolId") or pool_id
    pool["updatedAt"] = datetime.now().astimezone().isoformat(timespec="seconds")
    path = os.path.join(_inventory_root(root), "consumables", key_folder, filename)

    def write():
        _write_json(path, pool)
        rebuild_inventory_index(root, locked=True)

    if locked:
        write()
    else:
        with _storage_lock(_history_root(root)):
            write()
    return path


def _printer_models(root):
    models_by_serial = {}
    printers_root = os.path.join(_history_root(root), "printers")
    if os.path.isdir(printers_root):
        for directory in sorted(os.listdir(printers_root)):
            metadata = _read_json(os.path.join(printers_root, directory, "printer.json"), {})
            serial = str(metadata.get("serial") or "")
            if serial:
                models_by_serial[serial] = metadata
    inventory_path = os.path.join(project_path(root), "config", "printer_data.json")
    for printer in _read_json(inventory_path, []):
        serial = str(printer.get("serial") or "")
        if not serial:
            continue
        previous = models_by_serial.get(serial, {})
        models_by_serial[serial] = {**previous, **{key: value for key, value in printer.items() if value not in (None, "")}}
    return models_by_serial


def _legacy_toner_key(directory):
    readings = os.path.join(directory, "readings")
    if os.path.isdir(readings):
        for filename in sorted(os.listdir(readings)):
            if not filename.lower().endswith(".json"):
                continue
            data = _read_json(os.path.join(readings, filename), {})
            consumable = data.get("consumable", {})
            key = str(consumable.get("key") or os.path.splitext(filename)[0])
            label = _normalized(consumable.get("name") or key)
            if "toner" in label or key.casefold() in {"black", "preto", "cyan", "ciano", "magenta", "yellow", "amarelo"}:
                return key, str(consumable.get("name") or key)
    return "black", "Toner preto"


def _migration_key(serial, source_file, item, position):
    original_id = str(item.get("id") or "")
    if original_id:
        source = f"{serial}|{source_file}|{original_id}"
    else:
        source = f"{serial}|{source_file}|{position}|{json.dumps(item, sort_keys=True, ensure_ascii=False)}"
    return hashlib.sha256(source.encode("utf-8")).hexdigest()


def _model_list(values):
    result = []
    seen = set()
    for value in values or []:
        text = str(value or "").strip()
        key = _normalized(text)
        if text and key and key not in seen:
            result.append(text)
            seen.add(key)
    return result


def _pool_allows_printer(pool, printer):
    scope = pool.get("stockScopeType") or pool.get("allocationType", "shared")
    if scope == "printer_pool":
        return bool(printer.get("printerPoolId")) and str(printer.get("printerPoolId")) == str(pool.get("targetPrinterPoolId") or "")
    if scope == "printer_specific":
        return str(printer.get("serial") or "").casefold() == str(pool.get("targetPrinterSerial") or "").casefold()
    model = _normalized(printer.get("model"))
    return bool(model and model in {_normalized(value) for value in pool.get("compatiblePrinterModels", [])})


def migrate_legacy_purchases(root=None, locked=False):
    """Copy per-printer purchase ledgers into compatible shared SKU pools.

    Source files are deliberately retained. Modern per-printer records take
    precedence over same-ID legacy toner rows, and imported rows carry a stable
    migration key so this operation can be safely repeated.
    """
    root = project_path(root)

    def migrate():
        metadata_by_serial = _printer_models(root)
        known_migrations = set()
        pools_by_path = {}
        obsolete_pool_paths = []
        for path in _pool_paths(root):
            pool = _read_json(path, {})
            canonical_path = _pool_path(
                root,
                pool.get("consumableKey"),
                pool.get("brand"),
                pool.get("model"),
                pool.get("targetPrinterModel") if pool.get("allocationType") == "model_specific" else pool.get("referencePrinterModel"),
                pool.get("allocationType", "shared"),
                pool.get("targetPrinterPoolId"), pool.get("targetPrinterSerial"),
            )
            canonical = pools_by_path.setdefault(canonical_path, {
                **pool,
                "compatiblePrinterModels": [],
                "targetPrinterPoolId": pool.get("targetPrinterPoolId", ""),
                "targetPrinterPoolName": pool.get("targetPrinterPoolName", ""),
                "targetPrinterSerial": pool.get("targetPrinterSerial", ""),
                "stockScopeType": pool.get("stockScopeType", ""),
                "purchases": [],
            })
            canonical["compatiblePrinterModels"] = _model_list([
                *(canonical.get("compatiblePrinterModels") or []),
                *(pool.get("compatiblePrinterModels") or []),
            ])
            seen_units = {
                (item.get("migration") or {}).get("key") or item.get("id")
                for item in canonical.get("purchases", [])
                if (item.get("migration") or {}).get("key") or item.get("id")
            }
            for item in pool.get("purchases", []):
                unit_key = (item.get("migration") or {}).get("key") or item.get("id")
                if unit_key and unit_key in seen_units:
                    existing = next((row for row in canonical["purchases"] if ((row.get("migration") or {}).get("key") or row.get("id")) == unit_key), None)
                    if existing and item.get("stockStatus") == "used":
                        existing.update(item)
                    continue
                canonical["purchases"].append(item)
                if unit_key:
                    seen_units.add(unit_key)
            if path != canonical_path:
                obsolete_pool_paths.append(path)
        for pool in pools_by_path.values():
            _, _, stable_pool_id = _pool_identity(
                pool.get("consumableKey"),
                pool.get("brand"),
                pool.get("model"),
                pool.get("targetPrinterModel") if pool.get("allocationType") == "model_specific" else pool.get("referencePrinterModel"),
                pool.get("allocationType", "shared"),
                pool.get("targetPrinterPoolId"), pool.get("targetPrinterSerial"),
            )
            pool["schemaVersion"] = SCHEMA_VERSION
            pool["poolId"] = pool.get("poolId") or stable_pool_id
            for item in pool.get("purchases", []):
                migration = item.get("migration") or {}
                if migration.get("key"):
                    known_migrations.add(migration["key"])

        imported = 0
        skipped = 0
        sources = []
        for serial in sorted(metadata_by_serial):
            metadata = metadata_by_serial[serial]
            directory = os.path.join(_history_root(root), "printers", _printer_folder_component(serial))
            modern_path = os.path.join(directory, "consumable_purchases.json")
            legacy_path = os.path.join(directory, "toner_purchases.json")
            modern_data = _read_json(modern_path, {"purchases": []})
            legacy_data = _read_json(legacy_path, {"purchases": []})
            modern_items = modern_data.get("purchases", []) if isinstance(modern_data, dict) else []
            legacy_items = legacy_data.get("purchases", []) if isinstance(legacy_data, dict) else []
            modern_ids = {str(item.get("id")) for item in modern_items if item.get("id")}
            source_rows = [("consumable_purchases.json", item, index) for index, item in enumerate(modern_items)]
            toner_key, toner_name = _legacy_toner_key(directory)
            source_rows.extend(
                ("toner_purchases.json", item, index)
                for index, item in enumerate(legacy_items)
                if not item.get("id") or str(item.get("id")) not in modern_ids
            )
            for source_name, original, position in source_rows:
                item = dict(original)
                key = str(item.get("consumableKey") or (toner_key if source_name == "toner_purchases.json" else "")).strip()
                name = str(item.get("consumableName") or (toner_name if source_name == "toner_purchases.json" else key)).strip()
                if not key:
                    skipped += 1
                    continue
                migration_key = _migration_key(serial, source_name, item, position)
                if migration_key in known_migrations:
                    continue
                brand = str(item.get("brand") or "").strip()
                product_model = str(item.get("model") or "").strip()
                printer_model = str(metadata.get("model") or "").strip()
                printer_pool_id = str(metadata.get("printerPoolId") or "")
                scope_type = "printer_pool" if printer_pool_id else "printer_specific"
                target_printer_serial = "" if printer_pool_id else serial
                pool_path = _pool_path(root, key, brand, product_model, printer_model, scope_type, printer_pool_id, target_printer_serial)
                pool = pools_by_path.get(pool_path)
                if pool is None:
                    pool = _read_json(pool_path, {
                        "schemaVersion": SCHEMA_VERSION,
                        "consumableKey": key,
                        "consumableName": name or key,
                        "brand": brand,
                        "model": product_model,
                        "referencePrinterModel": printer_model,
                        "allocationType": scope_type,
                        "stockScopeType": scope_type,
                        "targetPrinterPoolId": printer_pool_id,
                        "targetPrinterPoolName": metadata.get("printerPoolName", ""),
                        "targetPrinterSerial": target_printer_serial,
                        "compatiblePrinterModels": [],
                        "purchases": [],
                    })
                    pools_by_path[pool_path] = pool
                pool["compatiblePrinterModels"] = _model_list([
                    *(pool.get("compatiblePrinterModels") or []),
                    *(item.get("compatiblePrinterModels") or []),
                    printer_model,
                ])
                status = item.get("stockStatus", "available")
                migrated_item = {
                    **item,
                    "id": f"migrated_{migration_key[:24]}",
                    "consumableKey": key,
                    "consumableName": name or key,
                    "brand": brand,
                    "model": product_model,
                    "purchaseDate": str(item.get("purchaseDate") or ""),
                    "stockStatus": status,
                    "referencePrinterSerial": serial,
                    "referencePrinterName": metadata.get("name") or item.get("printerName") or serial,
                    "referencePrinterModel": printer_model,
                    "stockScopeType": scope_type,
                    "targetPrinterPoolId": printer_pool_id,
                    "targetPrinterPoolName": metadata.get("printerPoolName", ""),
                    "targetPrinterSerial": target_printer_serial,
                    "migration": {"key": migration_key, "sourceFile": source_name, "sourceId": item.get("id")},
                }
                migrated_item.pop("printerSerial", None)
                migrated_item.pop("printerName", None)
                migrated_item.pop("compatiblePrinterModels", None)
                if status == "used":
                    migrated_item["usedByPrinterSerial"] = item.get("usedByPrinterSerial") or serial
                    migrated_item["usedByPrinterName"] = item.get("usedByPrinterName") or metadata.get("name") or item.get("printerName") or serial
                    migrated_item["usedByPrinterModel"] = item.get("usedByPrinterModel") or printer_model
                    migrated_item.setdefault("stockMovementSource", "legacy_printer_assignment")
                pool.setdefault("purchases", []).append(migrated_item)
                known_migrations.add(migration_key)
                imported += 1
                sources.append(pool_path)

        paths_to_write = set(sources)
        # Persist merged variants under their canonical path, then remove only
        # duplicate pool files. Per-printer source ledgers remain untouched.
        paths_to_write.update(pools_by_path)
        for path in paths_to_write:
            pool_to_write = dict(pools_by_path[path])
            pool_to_write.pop("path", None)
            _write_json(path, pool_to_write)
        for path in obsolete_pool_paths:
            if os.path.exists(path) and path not in paths_to_write:
                os.remove(path)
        # Rebuild on every idempotent migration call so the manifest always
        # points only at canonical pool files after interrupted prior runs.
        rebuild_inventory_index(root, locked=True)
        # Reconcile confirmed historical events after importing units. Date and
        # model checks prevent later or incompatible stock from being assigned.
        stock_consumed = reconcile_existing_replacements(root, metadata_by_serial, locked=True)
        return {
            "purchasesImported": imported,
            "purchasesSkipped": skipped,
            "pools": len(pools_by_path),
            "stockUnitsConsumed": stock_consumed,
        }

    if locked:
        return migrate()
    with _storage_lock(_history_root(root)):
        return migrate()


def purchases_for_printer(root, printer, consumables=None):
    model = _normalized(printer.get("model"))
    serial = str(printer.get("serial") or "")
    printer_pool_id = str(printer.get("printerPoolId") or "")
    keys = {str(item.get("key") or "") for item in (consumables or [])}
    results = []
    for pool in load_pools(root):
        if keys and str(pool.get("consumableKey") or "") not in keys:
            continue
        compatible = pool.get("compatiblePrinterModels") or []
        scope = pool.get("stockScopeType") or pool.get("allocationType", "shared")
        if scope == "printer_pool":
            if not printer_pool_id or printer_pool_id != str(pool.get("targetPrinterPoolId") or ""):
                continue
        elif scope == "printer_specific":
            if serial.casefold() != str(pool.get("targetPrinterSerial") or "").casefold():
                continue
        elif not model or model not in {_normalized(value) for value in pool.get("compatiblePrinterModels", [])}:
            continue
        for item in pool.get("purchases", []):
            results.append({
                **item,
                "poolId": pool.get("poolId"),
                "poolName": pool.get("consumableName"),
                "compatiblePrinterModels": compatible,
                "allocationType": pool.get("allocationType", "shared"),
                "targetPrinterModel": pool.get("targetPrinterModel", ""),
                "stockScopeType": scope,
                "targetPrinterPoolId": pool.get("targetPrinterPoolId", ""),
                "targetPrinterPoolName": pool.get("targetPrinterPoolName", ""),
                "targetPrinterSerial": pool.get("targetPrinterSerial", ""),
                "brand": item.get("brand") or pool.get("brand"),
                "model": item.get("model") or pool.get("model"),
            })
    return results


def add_purchase_units(root, printer, consumable, brand, model, amount_paid, quantity, compatible_printer_models, purchase_date=None, allocation_type="shared", stock_scope_type=None, target_printer_pool_id="", target_printer_pool_name="", target_printer_serial=""):
    root = project_path(root)
    key = str(consumable.get("key") or "").strip()
    name = str(consumable.get("name") or key).strip()
    brand = str(brand or "").strip()
    model = str(model or "").strip()
    compatible = _model_list(compatible_printer_models)
    scope = stock_scope_type or allocation_type
    if stock_scope_type is None and allocation_type == "model_specific":
        scope = "model_specific"
    if scope not in {"shared", "model_specific", "printer_pool", "printer_specific"}:
        raise ValueError("Tipo de disponibilidade inválido.")
    if scope == "model_specific" and len(compatible) != 1:
        raise ValueError("O cadastro específico deve apontar para exatamente um modelo de impressora.")
    if scope == "printer_pool" and not target_printer_pool_id:
        raise ValueError("Selecione um pool compartilhado de impressoras.")
    if scope == "printer_specific" and not (target_printer_serial or printer.get("serial")):
        raise ValueError("Selecione a impressora exclusiva do estoque.")
    if not key or not brand or not model or not compatible:
        raise ValueError("Consumível, marca, modelo e ao menos um modelo compatível são obrigatórios.")
    try:
        price = float(amount_paid)
    except (TypeError, ValueError) as exc:
        raise ValueError("Informe um valor pago válido.") from exc
    if price <= 0 or int(quantity) <= 0:
        raise ValueError("Valor e quantidade precisam ser maiores que zero.")
    reference_model = str(printer.get("model") or "").strip()
    target_model = compatible[0] if scope == "model_specific" else ""
    identity_model = target_model or reference_model
    target_printer_serial = target_printer_serial or (printer.get("serial") if scope == "printer_specific" else "")
    path = _pool_path(root, key, brand, model, identity_model, scope, target_printer_pool_id, target_printer_serial)
    with _storage_lock(_history_root(root)):
        pool = _read_json(path, {
            "schemaVersion": SCHEMA_VERSION,
            "consumableKey": key,
            "consumableName": name,
            "brand": brand,
            "model": model,
            "referencePrinterModel": reference_model,
            "allocationType": allocation_type,
            "stockScopeType": scope,
            "targetPrinterPoolId": target_printer_pool_id,
            "targetPrinterPoolName": target_printer_pool_name,
            "targetPrinterSerial": target_printer_serial,
            "targetPrinterModel": target_model,
            "compatiblePrinterModels": [],
            "purchases": [],
        })
        _, _, pool_id = _pool_identity(key, brand, model, identity_model, scope, target_printer_pool_id, target_printer_serial)
        pool["schemaVersion"] = SCHEMA_VERSION
        pool["poolId"] = pool.get("poolId") or pool_id
        pool["allocationType"] = scope
        pool["stockScopeType"] = scope
        pool["targetPrinterPoolId"] = target_printer_pool_id
        pool["targetPrinterPoolName"] = target_printer_pool_name
        pool["targetPrinterSerial"] = target_printer_serial
        if target_model:
            pool["targetPrinterModel"] = target_model
        pool["compatiblePrinterModels"] = _model_list([*(pool.get("compatiblePrinterModels") or []), *compatible])
        for _ in range(int(quantity)):
            pool.setdefault("purchases", []).append({
                "id": uuid.uuid4().hex[:16],
                "consumableKey": key,
                "consumableName": name,
                "brand": brand,
                "model": model,
                "amountPaid": round(price, 2),
                "purchaseDate": purchase_date or datetime.now().date().isoformat(),
                "stockStatus": "available",
                "referencePrinterSerial": printer.get("serial"),
                "referencePrinterName": printer.get("name"),
                "referencePrinterModel": reference_model,
            })
        pool["updatedAt"] = datetime.now().astimezone().isoformat(timespec="seconds")
        _write_json(path, pool)
        rebuild_inventory_index(root, locked=True)
    return int(quantity)


def consume_for_replacement(root, printer, consumable_key, consumable_name, events, locked=False):
    root = project_path(root)
    serial = str(printer.get("serial") or "")
    model = str(printer.get("model") or "")
    normalized_model = _normalized(model)

    def consume():
        pools = load_pools(root, consumable_key)
        all_pools = load_pools(root)
        already_used = {
            item.get("replacementEventId")
            for pool in all_pools
            for item in pool.get("purchases", [])
            if item.get("replacementEventId")
        }
        candidates = []
        for pool in pools:
            if not _pool_allows_printer(pool, printer):
                continue
            for position, item in enumerate(pool.get("purchases", [])):
                if item.get("stockStatus", "available") != "available":
                    continue
                candidates.append((str(item.get("purchaseDate") or ""), str(pool.get("poolId") or ""), position, pool, item))
        ordered_events = sorted(
            (event for event in events or [] if event.get("type") in {"replacement_detected", "replacement_registered"}),
            key=lambda event: str(event.get("detectedAt", "")),
        )
        changed = {}
        consumed = 0
        for event in ordered_events:
            event_id = event.get("eventId")
            event_day = str(event.get("detectedAt") or "")[:10]
            if (
                not event_id
                or event_id in already_used
                or str(event.get("consumableKey") or "") != str(consumable_key)
                or (event.get("serial") is not None and str(event.get("serial")) != serial)
                or not event_day
            ):
                continue
            eligible = [candidate for candidate in candidates if candidate[0] and candidate[0][:10] <= event_day]
            if not eligible:
                continue
            purchase_day, _, position, pool, item = min(eligible, key=lambda row: (row[0], row[1], row[2]))
            item["stockStatus"] = "used"
            item["usedAt"] = event_day
            item["usedByPrinterSerial"] = serial
            item["usedByPrinterName"] = printer.get("name") or serial
            item["usedByPrinterModel"] = model
            item["replacementEventId"] = event_id
            item["stockMovementSource"] = "confirmed_replacement"
            item["consumableName"] = item.get("consumableName") or consumable_name
            changed[pool["path"]] = pool
            candidates.remove((purchase_day, _, position, pool, item))
            already_used.add(event_id)
            consumed += 1
        for relative_path, pool in changed.items():
            absolute = os.path.join(root, *relative_path.replace("\\", "/").split("/"))
            persisted = dict(pool)
            persisted.pop("path", None)
            _write_json(absolute, persisted)
        if changed:
            rebuild_inventory_index(root, locked=True)
        return consumed

    if locked:
        return consume()
    with _storage_lock(_history_root(root)):
        return consume()


def reconcile_existing_replacements(root=None, metadata_by_serial=None, locked=False):
    root = project_path(root)

    def reconcile():
        metadata = metadata_by_serial or _printer_models(root)
        total = 0
        for serial, printer in metadata.items():
            path = os.path.join(_history_root(root), "printers", _printer_folder_component(serial), "replacements.json")
            events = _read_json(path, {}).get("events", [])
            keys = sorted({str(event.get("consumableKey")) for event in events if event.get("consumableKey")})
            for key in keys:
                related = [event for event in events if str(event.get("consumableKey") or "") == key]
                total += consume_for_replacement(root, printer, key, key, related, locked=True)
        return total

    if locked:
        return reconcile()
    with _storage_lock(_history_root(root)):
        return reconcile()


def consume_manual_units(root, selected_units, printer):
    root = project_path(root)
    target_serial = str(printer.get("serial") or "")
    target_model = _normalized(printer.get("model"))
    if not target_serial or not target_model:
        raise ValueError("A impressora consumidora precisa ter serial e modelo cadastrados.")
    changed = 0
    with _storage_lock(_history_root(root)):
        for unit in selected_units:
            pool_path = os.path.join(root, *str(unit.get("path") or "").replace("\\", "/").split("/"))
            pool = _read_json(pool_path, {})
            if not _pool_allows_printer(pool, printer):
                raise ValueError("A impressora escolhida não é compatível com o pool deste consumível.")
            current = next((item for item in pool.get("purchases", []) if item.get("id") == unit.get("id")), None)
            if not current or current.get("stockStatus", "available") != "available":
                continue
            current.update({
                "stockStatus": "used",
                "usedAt": datetime.now().date().isoformat(),
                "usedByPrinterSerial": target_serial,
                "usedByPrinterName": printer.get("name") or target_serial,
                "usedByPrinterModel": printer.get("model"),
                "stockMovementSource": "manual_consumption",
            })
            _write_json(pool_path, pool)
            changed += 1
        if changed:
            rebuild_inventory_index(root, locked=True)
    return changed


def discard_manual_units(root, selected_units, reason="Descarte manual sem consumo por impressora"):
    """Remove manually discarded units from available stock without printer attribution."""
    root = project_path(root)
    changed = 0
    with _storage_lock(_history_root(root)):
        for unit in selected_units:
            pool_path = os.path.join(root, *str(unit.get("path") or "").replace("\\", "/").split("/"))
            pool = _read_json(pool_path, {})
            current = next((item for item in pool.get("purchases", []) if item.get("id") == unit.get("id")), None)
            if not current or current.get("stockStatus", "available") != "available":
                continue
            current.update({
                "stockStatus": "discarded",
                "discardedAt": datetime.now().date().isoformat(),
                "discardReason": str(reason).strip() or "Descarte manual sem consumo por impressora",
                "stockMovementSource": "manual_discard",
            })
            for field in ("usedAt", "usedByPrinterSerial", "usedByPrinterName", "usedByPrinterModel", "replacementEventId"):
                current.pop(field, None)
            _write_json(pool_path, pool)
            changed += 1
        if changed:
            rebuild_inventory_index(root, locked=True)
    return changed


def update_available_unit(root, unit):
    """Update purchase details for one available unit while retaining its identity."""
    root = project_path(root)
    unit_id = str(unit.get("id") or "").strip()
    relative = str(unit.get("path") or "").replace("\\", "/")
    pool_path = os.path.abspath(os.path.join(root, *relative.split("/")))
    inventory_root = os.path.abspath(_inventory_root(root))
    if not unit_id or not relative or os.path.commonpath([pool_path, inventory_root]) != inventory_root:
        raise ValueError("A unidade de estoque selecionada é inválida.")
    brand = str(unit.get("brand") or "").strip()
    model = str(unit.get("model") or "").strip()
    if not brand or not model:
        raise ValueError("Marca e modelo/SKU são obrigatórios.")
    try:
        amount_paid = round(float(unit.get("amountPaid")), 2)
    except (TypeError, ValueError) as exc:
        raise ValueError("Informe um preço válido.") from exc
    if amount_paid <= 0:
        raise ValueError("O preço precisa ser maior que zero.")
    purchase_date = str(unit.get("purchaseDate") or "").strip()
    try:
        datetime.strptime(purchase_date, "%Y-%m-%d")
    except ValueError as exc:
        raise ValueError("Informe uma data de compra válida.") from exc

    with _storage_lock(_history_root(root)):
        pool = _read_json(pool_path, {})
        current = next((item for item in pool.get("purchases", []) if item.get("id") == unit_id), None)
        if not current or current.get("stockStatus", "available") != "available":
            raise ValueError("A unidade não está mais disponível no estoque.")
        key = str(pool.get("consumableKey") or current.get("consumableKey") or "").strip()
        allocation = str(unit.get("stockScopeType") or pool.get("stockScopeType") or pool.get("allocationType", "shared"))
        target_model = str(pool.get("targetPrinterModel") or "")
        reference_model = target_model or str(current.get("referencePrinterModel") or pool.get("referencePrinterModel") or "")
        target_pool_id = str(unit.get("targetPrinterPoolId") or pool.get("targetPrinterPoolId") or "")
        target_pool_name = str(unit.get("targetPrinterPoolName") or pool.get("targetPrinterPoolName") or "")
        target_serial = str(unit.get("targetPrinterSerial") or pool.get("targetPrinterSerial") or "")
        compatible_models = _model_list(unit.get("targetCompatiblePrinterModels") or pool.get("compatiblePrinterModels") or [])
        if allocation not in {"printer_pool", "printer_specific", "shared", "model_specific"}:
            raise ValueError("O destino de estoque selecionado não é válido.")
        destination = _pool_path(root, key, brand, model, reference_model, allocation, target_pool_id, target_serial)
        current.update({
            "brand": brand, "model": model, "amountPaid": amount_paid, "purchaseDate": purchase_date,
            "stockScopeType": allocation, "targetPrinterPoolId": target_pool_id,
            "targetPrinterPoolName": target_pool_name, "targetPrinterSerial": target_serial,
        })
        if os.path.abspath(destination) == pool_path:
            pool.update({
                "allocationType": allocation, "stockScopeType": allocation,
                "targetPrinterPoolId": target_pool_id, "targetPrinterPoolName": target_pool_name,
                "targetPrinterSerial": target_serial, "compatiblePrinterModels": compatible_models,
            })
            _write_json(pool_path, pool)
        else:
            destination_pool = _read_json(destination, {
                "schemaVersion": SCHEMA_VERSION,
                "consumableKey": key,
                "consumableName": pool.get("consumableName") or current.get("consumableName") or key,
                "brand": brand,
                "model": model,
                "referencePrinterModel": reference_model,
                "allocationType": allocation,
                "stockScopeType": allocation,
                "targetPrinterPoolId": target_pool_id,
                "targetPrinterPoolName": target_pool_name,
                "targetPrinterSerial": target_serial,
                "targetPrinterModel": target_model,
                "compatiblePrinterModels": compatible_models,
                "purchases": [],
            })
            destination_pool.update({
                "allocationType": allocation, "stockScopeType": allocation,
                "targetPrinterPoolId": target_pool_id, "targetPrinterPoolName": target_pool_name,
                "targetPrinterSerial": target_serial,
                "compatiblePrinterModels": _model_list([*(destination_pool.get("compatiblePrinterModels") or []), *compatible_models]),
            })
            _, _, destination_pool["poolId"] = _pool_identity(
                key, brand, model, reference_model, allocation, target_pool_id, target_serial,
            )
            destination_pool.setdefault("purchases", []).append(current)
            pool["purchases"].remove(current)
            _write_json(destination, destination_pool)
            _write_json(pool_path, pool)
        rebuild_inventory_index(root, locked=True)
    return {"updated": True, "id": unit_id}
