"""Named printer groups used to define shared consumable stock."""

import re
import unicodedata

from .history_storage import _read_json, _write_json, project_path


def _slug(value):
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").casefold()[:48]


def read_printer_pools(root=None):
    root = project_path(root)
    path = f"{root}/data/inventory/printer_pools.json"
    data = _read_json(path, {"schemaVersion": 1, "pools": []})
    pools = data.get("pools", []) if isinstance(data, dict) else []
    return [dict(pool) for pool in pools if isinstance(pool, dict)]


def prepare_printer_pool_assignment(root, inventory, printer, pool_id=None, new_pool_name=None):
    """Apply one printer's group selection and return updated inventory and registry."""
    pools = read_printer_pools(root)
    selected_id = str(pool_id or "").strip()
    new_name = str(new_pool_name or "").strip()
    if new_name:
        normalized_name = "".join(c for c in unicodedata.normalize("NFKD", new_name).casefold() if c.isalnum())
        existing = next((item for item in pools if "".join(c for c in unicodedata.normalize("NFKD", str(item.get("name") or "")).casefold() if c.isalnum()) == normalized_name), None)
        if existing:
            selected_id = str(existing["id"])
        else:
            base = _slug(new_name) or "pool"
            selected_id = base
            suffix = 2
            existing_ids = {str(item.get("id")) for item in pools}
            while selected_id in existing_ids:
                selected_id = f"{base}-{suffix}"
                suffix += 1
            pools.append({"id": selected_id, "name": new_name, "printerSerials": []})
    if selected_id and not any(str(item.get("id")) == selected_id for item in pools):
        raise ValueError("O pool selecionado não existe. Atualize o painel e tente novamente.")

    serial = str(printer.get("serial") or "")
    for item in inventory:
        if str(item.get("serial") or "").casefold() == serial.casefold():
            item["printerPoolId"] = selected_id
            selected = next((pool for pool in pools if str(pool.get("id")) == selected_id), None)
            item["printerPoolName"] = selected.get("name", "") if selected else ""
    for item in pools:
        item["printerSerials"] = [
            str(row.get("serial")) for row in inventory
            if str(row.get("printerPoolId") or "") == str(item.get("id")) and row.get("serial")
        ]
    return inventory, pools


def write_printer_pools(root, pools):
    root = project_path(root)
    _write_json(f"{root}/data/inventory/printer_pools.json", {
        "schemaVersion": 1,
        "pools": pools,
    })


def refresh_pool_members(root, inventory):
    pools = read_printer_pools(root)
    for pool in pools:
        pool["printerSerials"] = [
            str(printer.get("serial")) for printer in inventory
            if str(printer.get("printerPoolId") or "") == str(pool.get("id")) and printer.get("serial")
        ]
    write_printer_pools(root, pools)
    return pools


def printer_pool_name(root, pool_id):
    return next((item.get("name", "") for item in read_printer_pools(root) if str(item.get("id")) == str(pool_id)), "")
