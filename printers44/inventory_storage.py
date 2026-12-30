"""Estoque de consumíveis no SQLite (v5).

Pools e unidades vivem em ``stock_pool``/``stock_unit``. As regras de
compatibilidade, escopo e baixa são as mesmas do desenho anterior; só
a persistência mudou. JSON legado só entra pelo importador único.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
import uuid
from datetime import datetime

from .history_storage import _storage_lock
from .history_storage import project_path
from .storage import open_store

SCHEMA_VERSION = 1


def _normalized(value):
    text = unicodedata.normalize("NFKD", str(value or "")).encode(
        "ascii", "ignore").decode("ascii")
    return "".join(char.casefold() for char in text if char.isalnum())


def _slug(value, fallback="item"):
    text = unicodedata.normalize("NFKD", str(value or "")).encode(
        "ascii", "ignore").decode("ascii")
    text = re.sub(r"[^A-Za-z0-9]+", "_", text).strip("_").lower()
    return (text or fallback)[:64]


def _printer_folder_component(serial):
    text = re.sub(r"[^A-Za-z0-9_-]+", "_", str(serial or "")).strip("_")
    return text[:100] or "unknown"


def _pool_identity(consumable_key, brand, model, reference_model="",
                   allocation_type="shared", target_printer_pool_id="",
                   target_printer_serial=""):
    key = str(consumable_key or "").strip()
    brand_text = str(brand or "").strip()
    model_text = str(model or "").strip()
    model_identity = model_text or f"sem-modelo-{reference_model}"
    identity_parts = [_normalized(key), _normalized(brand_text),
                      _normalized(model_identity)]
    if allocation_type == "model_specific":
        identity_parts.extend(["model_specific", _normalized(reference_model)])
    elif allocation_type == "printer_pool":
        identity_parts.extend(["printer_pool", _normalized(target_printer_pool_id)])
    elif allocation_type == "printer_specific":
        identity_parts.extend(
            ["printer_specific", _normalized(target_printer_serial)])
    digest = hashlib.sha256(
        "|".join(identity_parts).encode("utf-8")).hexdigest()[:10]
    filename = (
        f"{_slug(_normalized(brand_text), 'marca')}_"
        f"{_slug(_normalized(model_identity), 'modelo')}_{digest}.json")
    return _slug(key, "consumivel"), filename, f"{_slug(key)}:{digest}"


def _pool_path(root, consumable_key, brand, model, reference_model="",
               allocation_type="shared", target_printer_pool_id="",
               target_printer_serial=""):
    """Referência opaca do pool no banco (compatibilidade de chamadores)."""
    _, _, pool_id = _pool_identity(
        consumable_key, brand, model, reference_model, allocation_type,
        target_printer_pool_id, target_printer_serial)
    return f"db://stock_pool/{pool_id}"


def _identity_of_pool(pool):
    identity_model = (
        pool.get("targetPrinterModel")
        if pool.get("allocationType") == "model_specific"
        else pool.get("referencePrinterModel"))
    return _pool_identity(
        pool.get("consumableKey"), pool.get("brand"), pool.get("model"),
        identity_model, pool.get("stockScopeType")
        or pool.get("allocationType", "shared"),
        pool.get("targetPrinterPoolId"), pool.get("targetPrinterSerial"))[2]


def load_pools(root=None, consumable_key=None):
    root = project_path(root)
    with open_store(root) as store:
        return store.load_pool_records(consumable_key)


def save_pools(root, pools):
    root = project_path(root)
    cleaned = []
    for pool in pools or []:
        record = dict(pool)
        record.pop("path", None)
        record["schemaVersion"] = SCHEMA_VERSION
        record["poolId"] = record.get("poolId") or _identity_of_pool(record)
        record["updatedAt"] = datetime.now().astimezone().isoformat(
            timespec="seconds")
        cleaned.append(record)
    with open_store(root) as store:
        store.save_pool_records(cleaned)
    return cleaned


def rebuild_inventory_index(root=None, locked=False):
    """Índice derivado em memória; não grava arquivo."""
    root = project_path(root)
    pools = []
    for pool in load_pools(root):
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
            "stockAvailable": sum(
                item.get("stockStatus", "available") == "available"
                for item in purchases),
            "path": pool.get("path"),
        })
    return {
        "schemaVersion": SCHEMA_VERSION,
        "storageBackend": "sqlite",
        "updatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "pools": pools,
    }


def _write_pool(root, pool, locked=False):
    root = project_path(root)

    def write():
        pool["schemaVersion"] = SCHEMA_VERSION
        pool["poolId"] = pool.get("poolId") or _identity_of_pool(pool)
        pools = load_pools(root)
        identity = _identity_of_pool(pool)
        replaced = False
        for index, existing in enumerate(pools):
            if (str(existing.get("poolId")) == str(pool["poolId"])
                    or _identity_of_pool(existing) == identity):
                pools[index] = dict(pool)
                replaced = True
                break
        if not replaced:
            pools.append(dict(pool))
        save_pools(root, pools)
        return f"db://stock_pool/{pool['poolId']}"

    if locked:
        return write()
    with _storage_lock(root):
        return write()


def _printer_models(root):
    root = project_path(root)
    with open_store(root) as store:
        return {str(item.get("serial")): item
                for item in store.list_printer_records()
                if item.get("serial")}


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
        return bool(printer.get("printerPoolId")) and str(
            printer.get("printerPoolId")) == str(
                pool.get("targetPrinterPoolId") or "")
    if scope == "printer_specific":
        return str(printer.get("serial") or "").casefold() == str(
            pool.get("targetPrinterSerial") or "").casefold()
    model = _normalized(printer.get("model"))
    return bool(model and model in {
        _normalized(value)
        for value in pool.get("compatiblePrinterModels", [])})


def migrate_legacy_purchases(root=None, locked=False):
    """Compatibilidade pós-v5: importação legada é do migrador único.

    Não lê JSON. Só reconcilia trocas já no banco com o estoque atual.
    """
    root = project_path(root)

    def migrate():
        consumed = reconcile_existing_replacements(root, locked=True)
        return {
            "purchasesImported": 0,
            "purchasesSkipped": 0,
            "pools": len(load_pools(root)),
            "stockUnitsConsumed": consumed,
        }

    if locked:
        return migrate()
    with _storage_lock(root):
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
            if not printer_pool_id or printer_pool_id != str(
                    pool.get("targetPrinterPoolId") or ""):
                continue
        elif scope == "printer_specific":
            if serial.casefold() != str(
                    pool.get("targetPrinterSerial") or "").casefold():
                continue
        elif not model or model not in {
                _normalized(value)
                for value in pool.get("compatiblePrinterModels", [])}:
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


def add_purchase_units(root, printer, consumable, brand, model, amount_paid,
                       quantity, compatible_printer_models,
                       purchase_date=None, allocation_type="shared",
                       stock_scope_type=None, target_printer_pool_id="",
                       target_printer_pool_name="",
                       target_printer_serial=""):
    root = project_path(root)
    key = str(consumable.get("key") or "").strip()
    name = str(consumable.get("name") or key).strip()
    brand = str(brand or "").strip()
    model = str(model or "").strip()
    compatible = _model_list(compatible_printer_models)
    scope = stock_scope_type or allocation_type
    if scope not in {"shared", "model_specific", "printer_pool",
                     "printer_specific"}:
        raise ValueError("Tipo de disponibilidade inválido.")
    if scope == "model_specific" and len(compatible) != 1:
        raise ValueError(
            "O cadastro específico deve apontar para exatamente um modelo "
            "de impressora.")
    if scope == "printer_pool" and not target_printer_pool_id:
        raise ValueError("Selecione um pool compartilhado de impressoras.")
    if scope == "printer_specific" and not (
            target_printer_serial or printer.get("serial")):
        raise ValueError("Selecione a impressora exclusiva do estoque.")
    if not key or not brand or not model or not compatible:
        raise ValueError(
            "Consumível, marca, modelo e ao menos um modelo compatível "
            "são obrigatórios.")
    try:
        price = float(amount_paid)
        quantity = int(quantity)
    except (TypeError, ValueError) as exc:
        raise ValueError("Informe um valor pago válido.") from exc
    if price <= 0 or quantity <= 0:
        raise ValueError("Valor e quantidade precisam ser maiores que zero.")
    reference_model = str(printer.get("model") or "").strip()
    target_model = compatible[0] if scope == "model_specific" else ""
    identity_model = target_model or reference_model
    target_printer_serial = target_printer_serial or (
        printer.get("serial") if scope == "printer_specific" else "")
    _, _, pool_id = _pool_identity(
        key, brand, model, identity_model, scope,
        target_printer_pool_id, target_printer_serial)
    with _storage_lock(root):
        pools = load_pools(root)
        pool = next(
            (item for item in pools
             if str(item.get("poolId")) == pool_id
             or _identity_of_pool(item) == pool_id), None)
        if pool is None:
            pool = {
                "schemaVersion": SCHEMA_VERSION,
                "poolId": pool_id,
                "consumableKey": key,
                "consumableName": name,
                "brand": brand,
                "model": model,
                "referencePrinterModel": reference_model,
                "allocationType": scope,
                "stockScopeType": scope,
                "targetPrinterPoolId": target_printer_pool_id,
                "targetPrinterPoolName": target_printer_pool_name,
                "targetPrinterSerial": target_printer_serial,
                "targetPrinterModel": target_model,
                "compatiblePrinterModels": [],
                "purchases": [],
            }
            pools.append(pool)
        pool["schemaVersion"] = SCHEMA_VERSION
        pool["poolId"] = pool.get("poolId") or pool_id
        pool["allocationType"] = scope
        pool["stockScopeType"] = scope
        pool["targetPrinterPoolId"] = target_printer_pool_id
        pool["targetPrinterPoolName"] = target_printer_pool_name
        pool["targetPrinterSerial"] = target_printer_serial
        if target_model:
            pool["targetPrinterModel"] = target_model
        pool["compatiblePrinterModels"] = _model_list([
            *(pool.get("compatiblePrinterModels") or []), *compatible])
        for _ in range(quantity):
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
        save_pools(root, pools)
    return quantity


def consume_for_replacement(root, printer, consumable_key, consumable_name,
                            events, locked=False):
    root = project_path(root)
    serial = str(printer.get("serial") or "")
    model = str(printer.get("model") or "")

    def consume():
        pools = load_pools(root)
        already_used = {
            item.get("replacementEventId")
            for pool in pools
            for item in pool.get("purchases", [])
            if item.get("replacementEventId")}
        candidates = []
        for pool in pools:
            if str(pool.get("consumableKey") or "") != str(consumable_key):
                continue
            if not _pool_allows_printer(pool, printer):
                continue
            for position, item in enumerate(pool.get("purchases", [])):
                if item.get("stockStatus", "available") != "available":
                    continue
                candidates.append((
                    str(item.get("purchaseDate") or ""),
                    str(pool.get("poolId") or ""), position, pool, item))
        ordered_events = sorted(
            (event for event in events or []
             if event.get("type") in {
                 "replacement_detected", "replacement_registered"}),
            key=lambda event: str(event.get("detectedAt", "")))
        consumed = 0
        for event in ordered_events:
            event_id = event.get("eventId")
            event_day = str(event.get("detectedAt") or "")[:10]
            if (not event_id or event_id in already_used
                    or str(event.get("consumableKey") or "")
                    != str(consumable_key)
                    or (event.get("serial") is not None
                        and str(event.get("serial")) != serial)
                    or not event_day):
                continue
            eligible = [candidate for candidate in candidates
                        if candidate[0] and candidate[0][:10] <= event_day]
            if not eligible:
                continue
            chosen = min(eligible, key=lambda row: (row[0], row[1], row[2]))
            item = chosen[4]
            item["stockStatus"] = "used"
            item["usedAt"] = event_day
            item["usedByPrinterSerial"] = serial
            item["usedByPrinterName"] = printer.get("name") or serial
            item["usedByPrinterModel"] = model
            item["replacementEventId"] = event_id
            item["stockMovementSource"] = "confirmed_replacement"
            item["consumableName"] = (
                item.get("consumableName") or consumable_name)
            candidates.remove(chosen)
            already_used.add(event_id)
            consumed += 1
        if consumed:
            save_pools(root, pools)
        return consumed

    if locked:
        return consume()
    with _storage_lock(root):
        return consume()


def reconcile_existing_replacements(root=None, metadata_by_serial=None,
                                    locked=False):
    root = project_path(root)

    def reconcile():
        metadata = metadata_by_serial or _printer_models(root)
        total = 0
        with open_store(root) as store:
            events_by_serial = {}
            for serial in metadata:
                printer = store.get_printer_by_serial(str(serial))
                events_by_serial[serial] = (
                    store.events_for(printer.id) if printer else [])
        for serial, printer in metadata.items():
            events = events_by_serial.get(serial, [])
            keys = sorted({str(event.get("consumableKey"))
                           for event in events
                           if event.get("consumableKey")})
            for key in keys:
                related = [event for event in events
                           if str(event.get("consumableKey") or "") == key]
                total += consume_for_replacement(
                    root, printer, key, key, related, locked=True)
        return total

    if locked:
        return reconcile()
    with _storage_lock(root):
        return reconcile()


def _find_unit(pools, selected):
    unit_id = str(selected.get("id") or "")
    reference = str(
        selected.get("poolRef") or selected.get("poolId")
        or selected.get("path") or "")
    matches = []
    for pool in pools:
        for item in pool.get("purchases", []):
            if str(item.get("id") or "") == unit_id:
                matches.append((pool, item))
    if not matches:
        return None, None
    if reference:
        for pool, item in matches:
            if reference in {str(pool.get("poolId") or ""),
                             str(pool.get("path") or "")}:
                return pool, item
        # Path legado só identifica pelo digest final do nome do arquivo.
        for pool, item in matches:
            pool_id = str(pool.get("poolId") or "")
            digest = pool_id.rsplit(":", 1)[-1]
            if digest and digest in reference:
                return pool, item
    return matches[0]


def consume_manual_units(root, selected_units, printer):
    root = project_path(root)
    target_serial = str(printer.get("serial") or "")
    target_model = _normalized(printer.get("model"))
    if not target_serial or not target_model:
        raise ValueError(
            "A impressora consumidora precisa ter serial e modelo cadastrados.")
    with _storage_lock(root):
        pools = load_pools(root)
        chosen = []
        for unit in selected_units or []:
            pool, current = _find_unit(pools, unit)
            if pool is None:
                continue
            if not _pool_allows_printer(pool, printer):
                raise ValueError(
                    "A impressora escolhida não é compatível com o pool "
                    "deste consumível.")
            if current.get("stockStatus", "available") != "available":
                continue
            chosen.append(current)
        for current in chosen:
            current.update({
                "stockStatus": "used",
                "usedAt": datetime.now().date().isoformat(),
                "usedByPrinterSerial": target_serial,
                "usedByPrinterName": printer.get("name") or target_serial,
                "usedByPrinterModel": printer.get("model"),
                "stockMovementSource": "manual_consumption",
            })
        if chosen:
            save_pools(root, pools)
        return len(chosen)


def discard_manual_units(
        root, selected_units,
        reason="Descarte manual sem consumo por impressora"):
    root = project_path(root)
    with _storage_lock(root):
        pools = load_pools(root)
        chosen = []
        for unit in selected_units or []:
            _pool, current = _find_unit(pools, unit)
            if current is None:
                continue
            if current.get("stockStatus", "available") != "available":
                continue
            chosen.append(current)
        for current in chosen:
            current.update({
                "stockStatus": "discarded",
                "discardedAt": datetime.now().date().isoformat(),
                "discardReason": str(reason).strip()
                or "Descarte manual sem consumo por impressora",
                "stockMovementSource": "manual_discard",
            })
            for field in ("usedAt", "usedByPrinterSerial",
                          "usedByPrinterName", "usedByPrinterModel",
                          "replacementEventId"):
                current.pop(field, None)
        if chosen:
            save_pools(root, pools)
        return len(chosen)


def update_available_unit(root, unit):
    """Atualiza unidade disponível mantendo identidade; pode mover de pool."""
    root = project_path(root)
    unit_id = str(unit.get("id") or "").strip()
    if not unit_id:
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

    with _storage_lock(root):
        pools = load_pools(root)
        pool, current = _find_unit(pools, unit)
        if current is None or current.get(
                "stockStatus", "available") != "available":
            raise ValueError("A unidade não está mais disponível no estoque.")
        key = str(pool.get("consumableKey")
                  or current.get("consumableKey") or "").strip()
        allocation = str(
            unit.get("stockScopeType") or pool.get("stockScopeType")
            or pool.get("allocationType", "shared"))
        target_model = str(pool.get("targetPrinterModel") or "")
        reference_model = target_model or str(
            current.get("referencePrinterModel")
            or pool.get("referencePrinterModel") or "")
        target_pool_id = str(
            unit.get("targetPrinterPoolId")
            or pool.get("targetPrinterPoolId") or "")
        target_pool_name = str(
            unit.get("targetPrinterPoolName")
            or pool.get("targetPrinterPoolName") or "")
        target_serial = str(
            unit.get("targetPrinterSerial")
            or pool.get("targetPrinterSerial") or "")
        compatible_models = _model_list(
            unit.get("targetCompatiblePrinterModels")
            or pool.get("compatiblePrinterModels") or [])
        if allocation not in {"printer_pool", "printer_specific",
                              "shared", "model_specific"}:
            raise ValueError("O destino de estoque selecionado não é válido.")
        _, _, destination_id = _pool_identity(
            key, brand, model, reference_model, allocation,
            target_pool_id, target_serial)
        current.update({
            "brand": brand, "model": model, "amountPaid": amount_paid,
            "purchaseDate": purchase_date, "stockScopeType": allocation,
            "targetPrinterPoolId": target_pool_id,
            "targetPrinterPoolName": target_pool_name,
            "targetPrinterSerial": target_serial,
        })
        if _identity_of_pool(pool) == destination_id:
            pool.update({
                "brand": brand, "model": model,
                "allocationType": allocation, "stockScopeType": allocation,
                "targetPrinterPoolId": target_pool_id,
                "targetPrinterPoolName": target_pool_name,
                "targetPrinterSerial": target_serial,
                "compatiblePrinterModels": compatible_models,
            })
        else:
            destination = next(
                (item for item in pools
                 if item is not pool
                 and (str(item.get("poolId")) == destination_id
                      or _identity_of_pool(item) == destination_id)), None)
            if destination is None:
                destination = {
                    "schemaVersion": SCHEMA_VERSION,
                    "poolId": destination_id,
                    "consumableKey": key,
                    "consumableName": pool.get("consumableName")
                    or current.get("consumableName") or key,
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
                }
                pools.append(destination)
            destination.update({
                "allocationType": allocation, "stockScopeType": allocation,
                "targetPrinterPoolId": target_pool_id,
                "targetPrinterPoolName": target_pool_name,
                "targetPrinterSerial": target_serial,
                "compatiblePrinterModels": _model_list([
                    *(destination.get("compatiblePrinterModels") or []),
                    *compatible_models]),
            })
            pool["purchases"].remove(current)
            destination.setdefault("purchases", []).append(current)
        save_pools(root, pools)
    return {"updated": True, "id": unit_id}
