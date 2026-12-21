"""Interactive printer registration that also provisions its report history."""

import ipaddress
import json
import os
import re
import tempfile
from .printer_connection import printer_base_url

from .history_storage import ensure_history_structure, project_path, read_latest_snapshots, write_latest_snapshots


def _read_json(path, fallback):
    if not os.path.exists(path):
        return fallback
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def _write_json(path, data):
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".register_", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, indent=4, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def _validate_ip(value):
    value = value.strip()
    try:
        ipaddress.ip_address(value)
        return value
    except ValueError:
        labels = value.rstrip(".").split(".")
        valid_host = len(value) <= 253 and all(
            re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label)
            for label in labels
        )
        if valid_host:
            return value
        raise ValueError("Informe um endereço IP ou nome de host válido.")


def _prompt(label, default=None, required=True):
    suffix = f" [{default}]" if default else ""
    while True:
        value = input(f"{label}{suffix}: ").strip()
        value = value or (str(default) if default is not None else "")
        if value or not required:
            return value
        print("Este campo é obrigatório.")


def _prompt_yes_no(label, default=False):
    suffix = "S/n" if default else "s/N"
    value = input(f"{label} [{suffix}]: ").strip().casefold()
    return default if not value else value in ("s", "sim", "y", "yes")


def create_printer_record(values, existing, root=None):
    serial = str(values.get("serial", "")).strip()
    ip = _validate_ip(str(values.get("ip", "")))
    name = str(values.get("name", "")).strip()
    if not serial or not name:
        raise ValueError("Nome e número de série são obrigatórios.")
    manufacturer = str(values.get("manufacturer", "")).strip().casefold()
    from .printer_profiles import get_profile
    profile = get_profile(manufacturer, root)
    if not profile:
        raise ValueError("Selecione um fabricante com perfil de seletores configurado.")
    for printer in existing:
        if str(printer.get("serial", "")).strip().casefold() == serial.casefold():
            raise ValueError(f"Já existe uma impressora cadastrada com o serial {serial}.")
        if str(printer.get("ip", "")).strip().casefold() == ip.casefold():
            raise ValueError(f"Já existe uma impressora cadastrada com o endereço {ip}.")
    ids = [printer.get("id") for printer in existing if isinstance(printer.get("id"), int)]
    printer_id = max(ids, default=0) + 1
    base_url = printer_base_url({"ip": ip, "baseUrl": values.get("baseUrl")})
    # TLS/auth como dado da impressora (Fase 4): exceção explícita ou CA.
    tls_verify = values.get("tlsVerify")
    if tls_verify is not None and not isinstance(tls_verify, (bool, str)):
        raise ValueError("tlsVerify precisa ser booleano ou caminho de CA.")
    tls_ca_path = str(values.get("tlsCaPath") or "").strip()
    auth_scheme = str(values.get("authScheme") or "").strip().casefold()
    if auth_scheme and auth_scheme not in ("form", "basic", "digest"):
        raise ValueError("authScheme precisa ser form, basic ou digest.")
    return {
        "id": printer_id,
        "name": name,
        "shortName": str(values.get("shortName") or "").strip(),
        "assetTag": str(values.get("assetTag", "")).strip(),
        "serial": serial,
        "model": str(values.get("model", "")).strip(),
        "manufacturer": profile["id"],
        "location": str(values.get("location", "")).strip(),
        "nodeName": str(values.get("nodeName") or name).strip(),
        "macAddress": str(values.get("macAddress", "")).strip(),
        "ip": ip,
        "baseUrl": base_url,
        "maintenancePath": str(values.get("maintenancePath") or "").strip(),
        "maintenanceAuthRequired": bool(values.get("maintenanceAuthRequired", False)),
        "printerPoolId": str(values.get("printerPoolId") or "").strip(),
        "printerPoolName": str(values.get("printerPoolName") or "").strip(),
        **({"tlsVerify": tls_verify} if tls_verify is not None else {}),
        **({"tlsCaPath": tls_ca_path} if tls_ca_path else {}),
        **({"authScheme": auth_scheme} if auth_scheme else {}),
    }


def register_printer(values, root=None):
    root = project_path(root)
    inventory_path = os.path.join(root, "config", "printer_data.json")
    inventory = _read_json(inventory_path, [])
    if not isinstance(inventory, list):
        raise ValueError("printer_data.json precisa conter uma lista de impressoras.")
    snapshot = read_latest_snapshots(root=root)
    if not isinstance(snapshot, list):
        raise ValueError("Os retratos existentes das impressoras precisam formar uma lista válida.")
    printer = create_printer_record(values, inventory, root)
    from .printer_pools import prepare_printer_pool_assignment, write_printer_pools
    inventory.append(printer)
    inventory, pools = prepare_printer_pool_assignment(
        root, inventory, printer, values.get("printerPoolId"), values.get("newPrinterPoolName")
    )
    printer = next(item for item in inventory if str(item.get("serial")) == str(printer.get("serial")))
    # Provisioning is safe to repeat; existing histories are never replaced.
    ensure_history_structure(printers=inventory, root=root)
    _write_json(inventory_path, inventory)
    write_printer_pools(root, pools)

    if not any(str(item.get("serial", "")).casefold() == printer["serial"].casefold() for item in snapshot):
        snapshot.append({
            **printer,
            "status": "error",
            "webStatus": "error",
            "monitorStatus": "Aguardando primeira coleta",
            "deviceMonitorStatus": "Aguardando primeira coleta",
            "monitorAlert": False,
            "toners": [],
            "maintenance": {"sections": [], "errorHistory": []},
            "maintenanceError": None,
            "errorMessage": "Impressora cadastrada; aguardando a primeira coleta.",
            "lastUpdate": None,
        })
        write_latest_snapshots(snapshot, root=root)
    return printer


def update_printer(values, root=None):
    """Update mutable printer settings while keeping its serial and history identity."""
    root = project_path(root)
    inventory_path = os.path.join(root, "config", "printer_data.json")
    inventory = _read_json(inventory_path, [])
    if not isinstance(inventory, list):
        raise ValueError("printer_data.json precisa conter uma lista de impressoras.")
    serial = str(values.get("serial", "")).strip()
    current = next((item for item in inventory if str(item.get("serial", "")).casefold() == serial.casefold()), None)
    if current is None:
        raise ValueError("Impressora não encontrada no inventário.")
    candidates = [item for item in inventory if item is not current]
    node_name = values.get("nodeName") or (
        values.get("name", current.get("name"))
        if current.get("nodeName") in (None, "", current.get("name"))
        else current.get("nodeName")
    )
    merged = {**current, **values, "nodeName": node_name, "serial": current["serial"], "id": current.get("id")}
    updated = create_printer_record(merged, candidates, root)
    updated["id"] = current.get("id", updated["id"])
    updated["serial"] = current["serial"]
    from .printer_pools import prepare_printer_pool_assignment, write_printer_pools
    next_inventory = [updated if item is current else item for item in inventory]
    requested_pool = values.get("printerPoolId", current.get("printerPoolId", ""))
    next_inventory, pools = prepare_printer_pool_assignment(
        root, next_inventory, updated, requested_pool, values.get("newPrinterPoolName")
    )
    updated = next(item for item in next_inventory if str(item.get("serial")) == str(current["serial"]))
    from .history_storage import _storage_lock, _write_json as write_history_json, _rebuild_index
    storage = os.path.join(root, "data", "history")
    with _storage_lock(storage):
        latest_path = os.path.join(storage, "printers", re.sub(r"[^A-Za-z0-9_-]+", "_", str(current["serial"])).strip("_")[:100] or "unknown", "latest.json")
        latest = _read_json(latest_path, None)
        if latest is not None:
            latest.update(updated)
            write_history_json(latest_path, latest)
        metadata_path = os.path.join(os.path.dirname(latest_path), "printer.json")
        metadata = _read_json(metadata_path, {})
        metadata.update(updated)
        write_history_json(metadata_path, metadata)
        _write_json(inventory_path, next_inventory)
        write_printer_pools(root, pools)
        _rebuild_index(storage, [str(item.get("serial") or f"id:{item.get('id')}") for item in next_inventory])
    from .home_summary import write_summary
    write_summary(root)
    return updated


def main():
    root = project_path()
    inventory = _read_json(os.path.join(root, "config", "printer_data.json"), [])
    print("Cadastro de nova impressora — Printers4.4")
    print("Informe o nome, serial, modelo, local e endereço usado para acessar a impressora.\n")
    ip = _validate_ip(_prompt("IP ou nome de host"))
    name = _prompt("Nome exibido no painel")
    short_name = _prompt("Nome curto (opcional, para gráficos)", required=False)
    serial = _prompt("Número de série")
    model = _prompt("Modelo", required=False)
    location = _prompt("Localização", default=name, required=False)
    asset_tag = _prompt("Patrimônio", required=False)
    mac_address = _prompt("Endereço MAC", required=False)
    base_url = _prompt("URL base", default=f"http://{ip}")
    maintenance_path = _prompt("Caminho de manutenção específico (vazio usa o perfil do fabricante)", required=False)
    auth_required = _prompt_yes_no("A manutenção exige autenticação?", default=False)
    from .printer_pools import read_printer_pools
    existing_pools = read_printer_pools(root)
    if existing_pools:
        print("\nPools de impressoras existentes:")
        for pool in existing_pools:
            print(f"  · {pool.get('name')} ({len(pool.get('printerSerials', []))} impressora(s))")
    pool_name = input("Pool compartilhado (nome existente ou novo; vazio para deixar sem pool): ").strip()
    values = {
        "ip": ip, "name": name, "shortName": short_name, "serial": serial, "model": model,
        "location": location, "assetTag": asset_tag, "macAddress": mac_address,
        "baseUrl": base_url, "maintenancePath": maintenance_path,
        "maintenanceAuthRequired": auth_required,
        "newPrinterPoolName": pool_name,
    }
    from .printer_profiles import load_profiles
    profiles = load_profiles(root)
    if not profiles:
        raise SystemExit("Cadastre um perfil de fabricante em Configurações > Seletores antes de adicionar impressoras.")
    print("Fabricantes com perfil configurado:")
    for profile in profiles:
        print(f"  · {profile['id']} — {profile['name']}")
    manufacturer = _prompt("Identificador do fabricante", default=profiles[0]["id"])
    values = {"manufacturer": manufacturer, **values}
    preview = create_printer_record(values, inventory, root)
    print("\nResumo do cadastro:")
    for field in ("id", "name", "serial", "model", "location", "ip", "baseUrl"):
        print(f"  {field}: {preview.get(field)}")
    if not _prompt_yes_no("Confirmar cadastro e criação da estrutura de histórico?", default=True):
        print("Cadastro cancelado; nenhum arquivo foi alterado.")
        return 0
    printer = register_printer(values, root)
    print(f"\nImpressora {printer['name']} cadastrada.")
    print("Pastas de histórico criadas em data/history/printers/.")
    print("Execute printer_collector.py para coletar os primeiros dados.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Erro no cadastro: {exc}")
        raise SystemExit(1)
