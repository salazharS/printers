"""Migração única de estoque para pools nomeados, sobre o SQLite (v5)."""

from .history_storage import _storage_lock, ensure_history_structure, project_path
from .inventory_storage import SCHEMA_VERSION, _identity_of_pool, load_pools, save_pools
from .printer_pools import _slug, write_printer_pools
from .storage import open_store


def migrate_inventory_to_printer_pools(root=None, serial_to_pool=None):
    """Atribui pools nomeados à frota ativa e reparte o estoque no banco."""
    root = project_path(root)
    serial_to_pool = {str(serial): str(name).strip()
                      for serial, name in (serial_to_pool or {}).items()}
    with open_store(root) as store:
        inventory = [item for item in store.list_printer_records()
                     if item.get("active", True)]
    if not inventory:
        raise ValueError("O inventário ativo de impressoras está vazio.")
    active_serials = {str(item.get("serial") or "") for item in inventory}
    if active_serials != set(serial_to_pool):
        missing = sorted(active_serials - set(serial_to_pool))
        unknown = sorted(set(serial_to_pool) - active_serials)
        raise ValueError(
            "O mapeamento precisa cobrir exatamente a frota ativa. "
            f"Sem pool: {missing}; seriais desconhecidos: {unknown}.")
    pool_ids_by_name = {}
    for name in serial_to_pool.values():
        if not name:
            raise ValueError("O nome de cada pool é obrigatório.")
        if name not in pool_ids_by_name:
            pool_ids_by_name[name] = _slug(name) or f"pool-{len(pool_ids_by_name) + 1}"
    if len(set(pool_ids_by_name.values())) != len(pool_ids_by_name):
        raise ValueError("Dois nomes de pool produzem o mesmo identificador.")
    pools = [{"id": pool_id, "name": name, "printerSerials": []}
             for name, pool_id in pool_ids_by_name.items()]
    for printer in inventory:
        name = serial_to_pool[str(printer["serial"])]
        pool_id = pool_ids_by_name[name]
        printer["printerPoolId"] = pool_id
        printer["printerPoolName"] = name
        next(item for item in pools if item["id"] == pool_id)[
            "printerSerials"].append(str(printer["serial"]))
    active_by_serial = {str(item.get("serial")): item for item in inventory}
    from .register_toner import monitored_consumables
    stock_by_destination = {}
    for source_pool in load_pools(root):
        key = str(source_pool.get("consumableKey") or "").strip()
        if not key:
            raise ValueError("Pool sem chave de consumível no banco.")
        compatible_old = source_pool.get("compatiblePrinterModels") or []
        for unit in source_pool.get("purchases", []):
            serial = str(unit.get("usedByPrinterSerial")
                         or unit.get("referencePrinterSerial") or "")
            if serial not in active_by_serial:
                raise ValueError(
                    f"Unidade {unit.get('id')} sem impressora de referência ativa.")
            printer = active_by_serial[serial]
            group_name = serial_to_pool[serial]
            group_id = pool_ids_by_name[group_name]
            brand = str(unit.get("brand") or source_pool.get("brand") or "").strip()
            product_model = str(unit.get("model") or source_pool.get("model") or "").strip()
            reference_model = str(
                unit.get("referencePrinterModel")
                or source_pool.get("referencePrinterModel")
                or printer.get("model") or "")
            destination_key = (key, brand.casefold(), product_model.casefold(), group_id)
            current = stock_by_destination.setdefault(destination_key, {
                "schemaVersion": SCHEMA_VERSION,
                "consumableKey": key,
                "consumableName": source_pool.get("consumableName")
                or unit.get("consumableName") or key,
                "brand": brand,
                "model": product_model,
                "referencePrinterModel": reference_model,
                "allocationType": "printer_pool",
                "stockScopeType": "printer_pool",
                "targetPrinterPoolId": group_id,
                "targetPrinterPoolName": group_name,
                "targetPrinterSerial": "",
                "compatiblePrinterModels": [],
                "purchases": [],
            })
            if str(unit.get("id")) in {str(item.get("id")) for item in current["purchases"]}:
                continue
            current["purchases"].append({
                **unit,
                "stockScopeType": "printer_pool",
                "targetPrinterPoolId": group_id,
                "targetPrinterPoolName": group_name,
                "targetPrinterSerial": "",
            })
            group_printers = [item for item in inventory
                              if str(item.get("printerPoolId")) == group_id]
            current["compatiblePrinterModels"] = sorted({
                str(member.get("model") or "").strip()
                for member in group_printers
                if member.get("model") and any(
                    str(consumable.get("key")) == key
                    for consumable in monitored_consumables(root, member))})
            if not current["compatiblePrinterModels"]:
                current["compatiblePrinterModels"] = sorted({
                    str(member.get("model") or "").strip()
                    for member in group_printers
                    if member.get("model")
                    and str(member.get("model")) in compatible_old})
            if not current["compatiblePrinterModels"]:
                raise ValueError(
                    f"O consumível {key} não é monitorado por nenhuma "
                    f"impressora do pool {group_name}.")
    if not stock_by_destination:
        raise ValueError("O estoque não continha unidades para migrar.")
    stock_pools = list(stock_by_destination.values())
    for pool in stock_pools:
        pool["poolId"] = _identity_of_pool(pool)
    with _storage_lock(root):
        ensure_history_structure(printers=inventory, root=root)
        write_printer_pools(root, pools)
        save_pools(root, stock_pools)
    from .toner_analyzer import analyze_root
    analyze_root(root, print_summary=False)
    return {
        "printers": len(inventory),
        "printerPools": len(pools),
        "stockPools": len(stock_pools),
        "stockUnits": sum(len(pool["purchases"]) for pool in stock_pools),
        "archivedFiles": 0,
        "archive": "",
    }
