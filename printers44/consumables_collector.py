"""Normaliza suprimentos lidos pelo coletor de páginas dos equipamentos."""

import re
import unicodedata
import sys


def normalize_name(value):
    value = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^a-z0-9]+", " ", value.lower()).strip()


def extract_consumables(printer_sample):
    """Extrai toner e itens de vida útil em um formato comum para o histórico."""
    readings = {}
    toners = printer_sample.get("toners") or []
    for toner in toners:
        name = str(toner.get("name") or "Toner").strip()
        key = normalize_name(name) or "toner"
        level = toner.get("level")
        if level is not None:
            readings[key] = {"key": key, "name": name, "level": float(level),
                             "source": toner.get("source") or "toner"}

    maintenance = printer_sample.get("maintenance") or {}
    for section in maintenance.get("sections", []):
        if section.get("kind") != "consumables":
            continue
        for item in section.get("items", []):
            name = str(item.get("label") or "").strip().rstrip("* ")
            level = item.get("percentage")
            if not name or level is None:
                continue
            key = normalize_name(name)
            if not key:
                continue
            # Alguns painéis identificam o suprimento por cor na página
            # inicial e repetem o nível na manutenção; não duplicar.
            if "toner" in key and readings:
                continue
            readings.setdefault(key, {"key": key, "name": name, "level": float(level), "source": "maintenance"})
    from .consumable_catalog import with_catalog_fields
    return [with_catalog_fields(item) for item in readings.values()]


def _printer_key(printer):
    return str(printer.get("serial") or printer.get("id") or printer.get("ip") or printer.get("name"))


def _merge_fast_sample(previous, current):
    """Atualiza suprimentos/manutenção sem incorporar estado de disponibilidade."""
    merged = dict(previous or {})
    merged.update({key: value for key, value in current.items() if key not in ("maintenance", "maintenanceError", "ping", "pingStatus")})
    merged["webStatus"] = current.get("status", "error")

    if merged["webStatus"] == "error":
        merged["toners"] = previous.get("toners", []) if previous else []
        merged["deviceMonitorStatus"] = previous.get("deviceMonitorStatus", previous.get("monitorStatus")) if previous else None
    else:
        merged["toners"] = current.get("toners", [])
        merged["deviceMonitorStatus"] = current.get("monitorStatus")

    current_maintenance = current.get("maintenance") or {}
    if current_maintenance.get("sections") or current_maintenance.get("errorHistory"):
        merged["maintenance"] = current_maintenance
        merged["maintenanceError"] = current.get("maintenanceError")
    elif previous:
        merged["maintenance"] = previous.get("maintenance", {"sections": [], "errorHistory": []})
        merged["maintenanceError"] = current.get("maintenanceError") or previous.get("maintenanceError")
    else:
        merged["maintenance"] = current_maintenance or {"sections": [], "errorHistory": []}
        merged["maintenanceError"] = current.get("maintenanceError")

    merged.pop("ping", None)
    merged.pop("pingStatus", None)
    if not previous:
        merged["maintenance"] = {"sections": [], "errorHistory": []}
        merged["maintenanceError"] = None

    merged["status"] = merged["webStatus"]
    merged["monitorStatus"] = merged.get("deviceMonitorStatus")
    return merged


def main():
    """Faz uma única leitura de suprimentos/manutenção; o agendador fica fora."""
    from datetime import datetime

    from .consumable_history import record_collection
    from .printer_collector import collect_printer_data, get_app_path, load_collected_data, load_config, load_printer_data, save_collected_data

    app_path = get_app_path()
    printers = load_printer_data("printer_data.json")
    if not printers:
        print("Nenhuma impressora cadastrada. Execute register_printer.py para cadastrar a primeira.", file=sys.stderr)
        return 1

    from .history_storage import ensure_history_structure

    ensure_history_structure(printers=printers, root=app_path)
    config = load_config()
    previous_snapshot = load_collected_data()
    previous_by_key = {_printer_key(printer): printer for printer in previous_snapshot}
    fresh = collect_printer_data(
        printers,
        config,
        progress_bar=None,
        collect_maintenance=True,
    )

    merged = []
    for record in fresh:
        key = _printer_key(record)
        merged.append(_merge_fast_sample(previous_by_key.get(key), record))

    if not save_collected_data(merged):
        return 1

    result = record_collection(
        merged,
        app_path,
        collected_at=datetime.now().astimezone().isoformat(timespec="seconds"),
        min_observation_interval_seconds=3600,
    )
    if result["eventsAdded"] or result["stockUnitsConsumed"]:
        print(
            f"Troca(s) detectada(s): {result['eventsAdded']}; "
            f"leitura(s) registrada(s): {result['observationsAdded']}; "
            f"unidade(s) baixada(s) automaticamente do estoque: {result['stockUnitsConsumed']}."
        )
    try:
        from .toner_analyzer import main as analyze_consumables

        analyze_consumables()
    except Exception as analysis_exception:
        print(f"Não foi possível atualizar a análise de consumíveis: {analysis_exception}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
