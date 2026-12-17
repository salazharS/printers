"""One-time migration of printer stock to named printer pools."""

import json
import os
import zipfile
from datetime import datetime

from .history_storage import _read_json, _storage_lock, _write_json, ensure_history_structure, project_path
from .inventory_storage import SCHEMA_VERSION, _pool_identity, _pool_path, _printer_folder_component, rebuild_inventory_index
from .printer_pools import _slug, write_printer_pools


def migrate_inventory_to_printer_pools(root=None, serial_to_pool=None):
    """Assign the active fleet and split stock by the explicitly supplied printer groups."""
    root = project_path(root)
    serial_to_pool = {str(serial): str(name).strip() for serial, name in (serial_to_pool or {}).items()}
    inventory_path = os.path.join(root, "config", "printer_data.json")
    inventory = _read_json(inventory_path, [])
    if not isinstance(inventory, list) or not inventory:
        raise ValueError("O inventário ativo de impressoras está vazio ou inválido.")
    active_serials = {str(item.get("serial") or "") for item in inventory}
    if active_serials != set(serial_to_pool):
        missing = sorted(active_serials - set(serial_to_pool))
        unknown = sorted(set(serial_to_pool) - active_serials)
        raise ValueError(f"O mapeamento precisa cobrir exatamente a frota ativa. Sem pool: {missing}; seriais desconhecidos: {unknown}.")

    pool_ids_by_name = {}
    for name in serial_to_pool.values():
        if not name:
            raise ValueError("O nome de cada pool é obrigatório.")
        if name not in pool_ids_by_name:
            pool_ids_by_name[name] = _slug(name) or f"pool-{len(pool_ids_by_name) + 1}"
    ids = list(pool_ids_by_name.values())
    if len(ids) != len(set(ids)):
        raise ValueError("Dois nomes de pool produzem o mesmo identificador normalizado.")
    pools = [{"id": pool_id, "name": name, "printerSerials": []} for name, pool_id in pool_ids_by_name.items()]
    for printer in inventory:
        name = serial_to_pool[str(printer["serial"])]
        pool_id = pool_ids_by_name[name]
        printer["printerPoolId"] = pool_id
        printer["printerPoolName"] = name
        next(item for item in pools if item["id"] == pool_id)["printerSerials"].append(str(printer["serial"]))

    source_files = []
    inventory_dir = os.path.join(root, "data", "inventory")
    for directory, _, filenames in os.walk(os.path.join(inventory_dir, "consumables")) if os.path.isdir(os.path.join(inventory_dir, "consumables")) else []:
        source_files.extend(os.path.join(directory, name) for name in filenames if name.lower().endswith(".json"))
    histories_dir = os.path.join(root, "data", "history", "printers")
    legacy_files = []
    if os.path.isdir(histories_dir):
        for directory, _, filenames in os.walk(histories_dir):
            legacy_files.extend(
                os.path.join(directory, name) for name in filenames
                if name.lower() in {"consumable_purchases.json", "toner_purchases.json", "toner_analysis.json"}
            )
    files_to_backup = []
    for base in (inventory_dir, histories_dir):
        for directory, _, filenames in os.walk(base) if os.path.isdir(base) else []:
            files_to_backup.extend(os.path.join(directory, name) for name in filenames if name.lower().endswith(".json"))
    files_to_backup.extend([
        inventory_path,
        os.path.join(root, "data", "history", "index.json"),
        os.path.join(root, "data", "home_summary.json"),
    ])
    files_to_backup = sorted({path for path in files_to_backup if os.path.isfile(path)})
    if not files_to_backup:
        raise ValueError("Nenhum arquivo de estoque atual foi encontrado para reconciliar.")

    stock_by_destination = {}
    from .register_toner import monitored_consumables
    active_by_serial = {str(item.get("serial")): item for item in inventory}
    for source in source_files:
        source_pool = _read_json(source, {})
        key = str(source_pool.get("consumableKey") or "").strip()
        if not key:
            raise ValueError(f"Pool sem chave de consumível: {source}")
        compatible_old = source_pool.get("compatiblePrinterModels") or []
        for unit in source_pool.get("purchases", []):
            serial = str(unit.get("usedByPrinterSerial") or unit.get("referencePrinterSerial") or "")
            if serial not in active_by_serial:
                raise ValueError(f"Unidade {unit.get('id')} não pode ser vinculada a um pool: impressora de referência ausente.")
            printer = active_by_serial[serial]
            group_name = serial_to_pool[serial]
            group_id = pool_ids_by_name[group_name]
            scope = "printer_pool"
            brand = str(unit.get("brand") or source_pool.get("brand") or "").strip()
            product_model = str(unit.get("model") or source_pool.get("model") or "").strip()
            reference_model = str(unit.get("referencePrinterModel") or source_pool.get("referencePrinterModel") or printer.get("model") or "")
            destination = _pool_path(root, key, brand, product_model, reference_model, scope, group_id)
            current = stock_by_destination.setdefault(destination, {
                "schemaVersion": SCHEMA_VERSION,
                "consumableKey": key,
                "consumableName": source_pool.get("consumableName") or unit.get("consumableName") or key,
                "brand": brand,
                "model": product_model,
                "referencePrinterModel": reference_model,
                "allocationType": scope,
                "stockScopeType": scope,
                "targetPrinterPoolId": group_id,
                "targetPrinterPoolName": group_name,
                "targetPrinterSerial": "",
                "compatiblePrinterModels": [],
                "purchases": [],
            })
            seen_ids = {str(item.get("id")) for item in current["purchases"]}
            if str(unit.get("id")) in seen_ids:
                continue
            current["purchases"].append({
                **unit,
                "stockScopeType": scope,
                "targetPrinterPoolId": group_id,
                "targetPrinterPoolName": group_name,
                "targetPrinterSerial": "",
            })
            group_printers = [item for item in inventory if str(item.get("printerPoolId")) == group_id]
            current["compatiblePrinterModels"] = sorted({
                str(member.get("model") or "").strip()
                for member in group_printers
                if member.get("model")
                and any(str(consumable.get("key")) == key for consumable in monitored_consumables(root, member))
            })
            if not current["compatiblePrinterModels"]:
                current["compatiblePrinterModels"] = sorted({
                    str(member.get("model") or "").strip() for member in group_printers
                    if member.get("model") and str(member.get("model")) in compatible_old
                })
            if not current["compatiblePrinterModels"]:
                raise ValueError(f"O consumível {key} não é monitorado por nenhuma impressora do pool {group_name}.")

    if not stock_by_destination:
        raise ValueError("Os arquivos de estoque não continham unidades para migrar.")

    archive_dir = os.path.join(root, "data", "history", "archive")
    os.makedirs(archive_dir, exist_ok=True)
    archive_path = os.path.join(archive_dir, f"stock-before-printer-pools-{datetime.now().strftime('%Y%m%d-%H%M%S')}.zip")
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for path in files_to_backup:
            archive.write(path, os.path.relpath(path, root))

    history_root = os.path.join(root, "data", "history")
    try:
        _write_json(inventory_path, inventory)
        write_printer_pools(root, pools)
        ensure_history_structure(printers=inventory, root=root)
        with _storage_lock(history_root):
            for serial, printer in active_by_serial.items():
                latest_path = os.path.join(history_root, "printers", _printer_folder_component(serial), "latest.json")
                latest = _read_json(latest_path, None)
                if latest is not None:
                    latest.update({"printerPoolId": printer["printerPoolId"], "printerPoolName": printer["printerPoolName"]})
                    _write_json(latest_path, latest)
            written_paths = set()
            for destination, pool in stock_by_destination.items():
                _, _, stable_pool_id = _pool_identity(
                    pool["consumableKey"], pool["brand"], pool["model"], pool["referencePrinterModel"],
                    pool["stockScopeType"], pool["targetPrinterPoolId"],
                )
                pool["poolId"] = stable_pool_id
                _write_json(destination, pool)
                written_paths.add(os.path.abspath(destination))
            for source in source_files:
                if os.path.abspath(source) not in written_paths and os.path.exists(source):
                    os.remove(source)
            for path in legacy_files:
                if os.path.exists(path):
                    os.remove(path)
            rebuild_inventory_index(root, locked=True)
        from .toner_analyzer import analyze_root
        analyze_root(root, print_summary=False)
    except Exception:
        # Restore every JSON touched by history initialization, pool rewriting,
        # and analysis from the just-created archive before exposing the error.
        for base in (inventory_dir, histories_dir):
            for directory, _, filenames in os.walk(base) if os.path.isdir(base) else []:
                for name in filenames:
                    if name.lower().endswith(".json"):
                        os.remove(os.path.join(directory, name))
        for relative in ("config/printer_data.json", "data/history/index.json", "data/home_summary.json"):
            path = os.path.join(root, relative)
            if os.path.exists(path):
                os.remove(path)
        with zipfile.ZipFile(archive_path, "r") as archive:
            archive.extractall(root)
        raise

    return {
        "printers": len(inventory),
        "printerPools": len(pools),
        "stockPools": len(stock_by_destination),
        "stockUnits": sum(len(pool["purchases"]) for pool in stock_by_destination.values()),
        "archivedFiles": len(files_to_backup),
        "archive": os.path.relpath(archive_path, root).replace(os.sep, "/"),
    }
