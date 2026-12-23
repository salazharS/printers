"""Build the read-only dashboard summary from persisted printer history."""

from __future__ import annotations

import json
import os
import re
import tempfile
from datetime import date, datetime
from pathlib import Path

from .consumable_catalog import consumable_identity, is_toner
from .operational_state import level_tone, operational_state, snapshot_is_offline
from .policy import load_policy, policy_payload


def _read_json(path: Path, fallback):
    try:
        with path.open(encoding="utf-8") as handle:
            return json.load(handle)
    except (OSError, json.JSONDecodeError):
        return fallback


def _parse_datetime(value):
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.astimezone()
        return parsed
    except (TypeError, ValueError):
        return None


def _daily_page_result(observations, today=None):
    """Sum valid consecutive counter deltas ending today, as in the reports."""
    today = today or datetime.now().astimezone().date()
    points_by_time = {}
    for observation in observations:
        collected_at = _parse_datetime(observation.get("collectedAt"))
        counter = observation.get("pageCounter")
        if collected_at is None or counter is None:
            continue
        try:
            number = int(counter)
        except (TypeError, ValueError):
            continue
        moment = collected_at.astimezone()
        point = points_by_time.setdefault(collected_at.timestamp(), {"moment": moment, "counters": set()})
        point["counters"].add(number)

    points = sorted(points_by_time.items())
    today_indexes = [index for index, (_, point) in enumerate(points) if point["moment"].date() == today]
    if not today_indexes:
        return None
    first_today = today_indexes[0]
    relevant_indexes = set(today_indexes)
    if first_today:
        relevant_indexes.add(first_today - 1)
    if any(len(points[index][1]["counters"]) != 1 for index in relevant_indexes):
        return None

    total = 0
    valid_intervals = 0
    baseline_at = measured_at = None
    for index in today_indexes:
        if index == 0:
            continue
        previous_time, previous = points[index - 1]
        measured_time, measured = points[index]
        previous_counter = next(iter(previous["counters"]))
        current_counter = next(iter(measured["counters"]))
        delta = current_counter - previous_counter
        if delta < 0:
            continue
        total += delta
        valid_intervals += 1
        if baseline_at is None:
            baseline_at = previous["moment"]
        measured_at = measured["moment"]

    if not valid_intervals:
        return None
    return {
        "pages": total,
        "baselineAt": baseline_at.isoformat(timespec="seconds"),
        "measuredAt": measured_at.isoformat(timespec="seconds"),
    }


def daily_page_total(observations, today=None):
    """Return today's valid report-style counter total, or None when unknown."""
    result = _daily_page_result(observations, today)
    return result["pages"] if result else None


def page_delta_since_previous_reading(observations, today=None):
    """Return today's latest counter delta against the immediately previous valid reading."""
    today = today or datetime.now().astimezone().date()
    points_by_time = {}
    today_timestamps = set()
    for observation in observations:
        collected_at = _parse_datetime(observation.get("collectedAt"))
        counter = observation.get("pageCounter")
        if collected_at is None or counter is None:
            continue
        try:
            number = int(counter)
        except (TypeError, ValueError):
            continue
        timestamp = collected_at.timestamp()
        points_by_time.setdefault(timestamp, set()).add(number)
        if collected_at.astimezone().date() == today:
            today_timestamps.add(timestamp)

    if not today_timestamps:
        return None
    measured_at = max(today_timestamps)
    measured_values = points_by_time[measured_at]
    previous_timestamps = [timestamp for timestamp in points_by_time if timestamp < measured_at]
    if len(measured_values) != 1 or not previous_timestamps:
        return None
    baseline_at = max(previous_timestamps)
    baseline_values = points_by_time[baseline_at]
    if len(baseline_values) != 1:
        return None
    current_counter = next(iter(measured_values))
    baseline_counter = next(iter(baseline_values))
    if current_counter < baseline_counter:
        return None
    return {
        "pages": current_counter - baseline_counter,
        "baselineAt": datetime.fromtimestamp(baseline_at).astimezone().isoformat(timespec="seconds"),
        "measuredAt": datetime.fromtimestamp(measured_at).astimezone().isoformat(timespec="seconds"),
    }


def _read_printer_history(root: Path, printer):
    history_root = root / "data" / "history"
    observations = []
    for consumable in printer.get("consumables", []):
        relative = consumable.get("file")
        if not relative:
            continue
        payload = _read_json(history_root / relative, {})
        observations.extend(payload.get("observations", []))
    # Contador próprio: tanque sem nível não gera leitura de
    # consumível, mas a produção dele existe.
    counter_rel = printer.get("counterFile")
    if not counter_rel and printer.get("replacementsFile"):
        counter_rel = (str(printer["replacementsFile"]).rsplit("/", 1)[0]
                       + "/counter_observations.json")
    if counter_rel and (history_root / counter_rel).is_file():
        payload = _read_json(history_root / counter_rel, {})
        observations.extend(payload.get("observations", []))

    replacements_path = printer.get("replacementsFile")
    events = _read_json(history_root / replacements_path, {}).get("events", []) if replacements_path else []
    return observations, events


def _recent_records(records, limit=5):
    unique = {}
    for record in records:
        moment = _parse_datetime(record.get("date"))
        if moment is None:
            continue
        record["_moment"] = moment
        # The same collection is recorded alongside each consumable partition.
        key = record.get("eventId") or (record.get("serial"), moment.timestamp(), record.get("kind"), record.get("consumable"))
        unique[key] = record
    ordered = sorted(unique.values(), key=lambda record: record["_moment"], reverse=True)[:limit]
    for record in ordered:
        record["date"] = record.pop("date")
        record.pop("_moment", None)
    return ordered


def _recent_replacements(records, limit=5):
    replacements = []
    for record in records:
        if record.get("kind") != "replacement":
            continue
        entry = dict(record)
        if not entry.get("date"):
            entry["date"] = entry.get("registeredAt")
        replacements.append(entry)
    return _recent_records(replacements, limit)


def _page_count(value):
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if number >= 0 and number.is_integer() else None


def _last_toner_cycle(printer, events):
    toner_keys = {
        str(item.get("key") or "")
        for item in printer.get("consumables", [])
        if is_toner(item)
    }
    candidates = []
    for event in events:
        if event.get("type") not in {"replacement_detected", "replacement_registered"}:
            continue
        key = str(event.get("consumableKey") or "")
        if key not in toner_keys:
            continue
        moment = _parse_datetime(event.get("detectedAt") or event.get("registeredAt"))
        if moment is not None:
            candidates.append((moment, event))

    base = {
        "printer": printer.get("name") or "Impressora",
        "serial": printer.get("serial"),
        "consumable": None,
        "pages": None,
        "cycleStatus": "no_cycle",
        "dateStatus": "unknown",
    }
    if not candidates:
        return base

    _, event = max(candidates, key=lambda entry: entry[0])
    status = str(event.get("pagesCycleStatus") or "unknown")
    pages = _page_count(event.get("pagesSincePreviousReplacement")) if status == "complete" else None
    if status == "complete" and pages is None:
        status = "unknown"
    return {
        **base,
        "consumable": event.get("consumableName") or event.get("consumableKey"),
        "pages": pages,
        "cycleStatus": status,
        "dateStatus": event.get("dateStatus") or ("known" if event.get("detectedAt") else "unknown"),
    }


def _snapshot_consumables(snapshot):
    """Read the same persisted supply levels used by the printer dashboard."""
    items = []
    for section in (snapshot.get("maintenance") or {}).get("sections", []):
        if section.get("kind") != "consumables":
            continue
        normalized = []
        for item in section.get("items", []):
            label = str(item.get("label") or "")
            percentage = _item_percentage(item)
            if item.get("dataType") == "life_remaining" and normalized:
                if percentage is not None:
                    normalized[-1]["percentage"] = percentage
                continue
            normalized.append({"name": label or "Consumível", "percentage": percentage})
        items.extend(normalized)
    if not any(re.search(r"toner|cartucho", item["name"], re.IGNORECASE) for item in items):
        for item in snapshot.get("toners", []):
            items.append({"name": f"Toner {item.get('name') or ''}".strip(), "percentage": _number(item.get("level")),
                          **({"type": item["type"]} if item.get("type") else {})})
    return [item for item in items if item["percentage"] is not None]


def _number(value):
    try:
        result = float(value)
        return result if 0 <= result <= 100 else None
    except (TypeError, ValueError):
        return None


def _item_percentage(item):
    direct = _number(item.get("percentage"))
    if direct is not None:
        return direct
    match = re.search(r"(-?\d+(?:[.,]\d+)?)\s*%", str(item.get("value") or ""))
    return _number(match.group(1).replace(",", ".")) if match else None


def _normal_pattern_for(printer, snapshot, root=None):
    """Estados normais do perfil da impressora (dado), se houver."""
    from .operational_state import normal_pattern_for

    profile_id = str((snapshot or {}).get("manufacturer") or (printer or {}).get("manufacturer") or "")
    return normal_pattern_for(root, profile_id)


def _printer_dashboard_state(printer, snapshot, policy=None, root=None):
    """Estado operacional único (backend); snapshot novo já traz o campo."""
    if not isinstance(snapshot, dict):
        return None, ""
    stored = snapshot.get("operationalState")
    status = str(snapshot.get("status") or "").strip().casefold()
    # Legado online/alerta + errorKind connection/timeout: offline
    # derivado manda; estado gravado critico/alerta nao vale.
    if (isinstance(stored, dict) and stored.get("kind")
            and status not in {"error", "offline"}
            and not snapshot_is_offline(snapshot)
            and not snapshot.get("errorMessage")):
        kind = stored["kind"]
        if kind == "operating":
            return None, ""
        if kind in {"alert", "critical"}:
            return kind, str(stored.get("detail") or "")
    state = operational_state(snapshot, _snapshot_consumables(snapshot), policy,
                              _normal_pattern_for(printer, snapshot, root))
    if state["kind"] == "operating":
        return None, ""
    if state["kind"] in {"alert", "critical", "offline"}:
        return state["kind"], state["detail"]
    return None, ""


def _lowest_consumables(root: Path, printers, policy=None):
    entries=[]; toner_levels=[]; fresh_count=consumable_count=purchase_count=critical_count=0; critical_items=[]
    for printer in printers:
        folder=root/"data"/"history"/"printers"/str(printer.get("serial", "")); snapshot=_read_json(folder/"latest.json", {}); analysis=_read_json(folder/"consumables_analysis.json", {})
        snapshot_time=_parse_datetime(snapshot.get("lastUpdate")); analysis_time=_parse_datetime(analysis.get("calculatedAt"))
        snap_status=str(snapshot.get("status") or "").strip().casefold()
        # Erro/offline (inclusive legado online/alerta com errorKind
        # de nao-conexao) com análise anterior: anel stale
        # (acinzentado na tela), sem contar compra/crítico de dado velho.
        stale=(snap_status in ("error", "offline")
               or snapshot_is_offline(snapshot)
               or bool(snapshot.get("errorMessage"))) and bool(analysis_time)
        if not analysis_time or not snapshot_time or (analysis_time<snapshot_time and not stale): continue
        if not stale: fresh_count+=1
        valid=[]
        # Um nível por consumível: análise legada pode trazer o mesmo
        # toner nas chaves das duas fontes (home "black" × manutenção
        # "toner"); vale a leitura mais recente (levelAt), sem duplicar
        # anel, contagem de compra nem crítico.
        deduped={}
        for item in analysis.get("consumables", []):
            status=item.get("procurementStatus"); level=_number(item.get("currentLevel"));
            if level is None: level=_number(item.get("level"))
            name=item.get("name") or item.get("key") or "Consumível"
            entry={"printer":analysis.get("printer") or printer.get("name") or "Impressora","shortName":printer.get("shortName") or "","serial":printer.get("serial"),"consumable":name,"key":item.get("key"),"type":item.get("type"),"color":item.get("color"),"level":level,"levelAt":item.get("levelAt"),"tone":level_tone(level, policy) if level is not None and 0<=level<=100 else None,"status":status,"replacementDate":item.get("estimatedReplacementDate"),"_toner":is_toner(item)}
            entry["stale"]=stale; entry["staleSince"]=(snapshot.get("consumablesStaleSince") or snapshot.get("lastSuccessAt") or entry["levelAt"]) if stale else None
            if stale: entry["tone"]="muted"
            identity=consumable_identity(item)
            current=deduped.get(identity)
            if current is None or str(entry["levelAt"] or "")>=str(current["levelAt"] or ""):
                deduped[identity]=entry
        for entry in deduped.values():
            if not stale: consumable_count+=1
            status=entry["status"] if not stale else None; level=entry["level"]
            if status=="purchase_recommended": purchase_count+=1
            elif status=="critical_no_stock":
                critical_count+=1; critical_items.append({"printer":entry["printer"],"consumable":entry["consumable"],"level":level,"detail":"Sem unidade compatível disponível"})
            if level is None or not 0<=level<=100: continue
            is_toner_entry=entry.pop("_toner")
            valid.append(entry)
            if is_toner_entry: toner_levels.append(entry)
        if valid: entries.append(min(valid,key=lambda item:item["level"]))
    entries.sort(key=lambda item:item["level"]); toner_levels.sort(key=lambda item:(item["level"],item["printer"].casefold(),item["consumable"].casefold()))
    return entries[:3],toner_levels,fresh_count,consumable_count,purchase_count,critical_count,critical_items


def _fleet_status(printers, collection_states, policy=None, root=None):
    """Aggregate the last collection state per printer for the home dashboard."""
    counts = {"operating": 0, "alert": 0, "critical": 0, "noResponse": 0}
    monitor_counts = {}
    last_collection = None
    for printer, snapshot in zip(printers, collection_states):
        kind, _ = _printer_dashboard_state(printer, snapshot, policy, root)
        if kind in ("critical", "alert"):
            counts[kind] += 1
            continue
        answered = (
            kind != "offline"
            and isinstance(snapshot, dict)
            and snapshot.get("status") in {"online", "alerta"}
            and not snapshot.get("errorMessage")
            and not snapshot_is_offline(snapshot)
        )
        if not answered:
            counts["noResponse"] += 1
            continue
        counts["operating"] += 1
        label = " ".join(str(snapshot.get("monitorStatus") or "").split())
        if label:
            monitor_counts[label] = monitor_counts.get(label, 0) + 1
        moment = _parse_datetime(snapshot.get("lastUpdate"))
        if moment is not None and (last_collection is None or moment > last_collection):
            last_collection = moment
    statuses = sorted(monitor_counts.items(), key=lambda item: (-item[1], item[0].casefold()))
    return {
        **counts,
        "monitorStatuses": [{"status": status, "count": count} for status, count in statuses],
        "lastCollectionAt": last_collection.isoformat(timespec="seconds") if last_collection else None,
    }


def build_summary(root=None, today=None):
    root = Path(root or Path(__file__).resolve().parent.parent)
    today = today or datetime.now().astimezone().date()
    policy = load_policy(root)
    index = _read_json(root / "data" / "history" / "index.json", {})
    printers = index.get("printers", []) if isinstance(index, dict) else []
    # Cadastro é a fonte de nome curto/fabricante; índice antigo pode não
    # trazê-los e a home mostrava gráfico sem nome curto e estado errado.
    registry = _read_json(root / "config" / "printer_data.json", [])
    by_serial = {str(item.get("serial")): item for item in registry
                 if isinstance(item, dict)} if isinstance(registry, list) else {}
    merged = []
    for printer in printers:
        if isinstance(printer, dict):
            registered = by_serial.get(str(printer.get("serial")), {})
            printer = {**registered, **printer}
            for key in ("shortName", "manufacturer"):
                if registered.get(key):
                    printer[key] = registered[key]
        merged.append(printer)
    printers = merged
    daily_rows = []
    production_rows = []
    toner_cycle_rows = []
    lifetime_total = 0
    lifetime_known = 0
    all_known = True
    subtotal = 0
    all_records = []

    for printer in printers:
        observations, events = _read_printer_history(root, printer)
        toner_cycle_rows.append(_last_toner_cycle(printer, events))
        snapshot = _read_json(root / "data" / "history" / printer.get("snapshotFile", ""), {})
        counter = snapshot.get("pageCounter")
        if counter is None:
            for section in (snapshot.get("maintenance") or {}).get("sections", []):
                found = next((item.get("value") for item in section.get("items", []) if item.get("dataType") == "page_counter"), None)
                if found is not None: counter = found; break
        try: lifetime_total += int(counter); lifetime_known += 1
        except (TypeError, ValueError): pass
        production = _daily_page_result(observations, today)
        pages = production["pages"] if production else None
        if pages is None:
            all_known = False
        else:
            subtotal += pages
        daily_rows.append({
            "printer": printer.get("name") or "Impressora",
            "shortName": printer.get("shortName") or "",
            "serial": printer.get("serial"),
            "pages": pages,
        })
        production_rows.append({
            "printer": printer.get("name") or "Impressora",
            "shortName": printer.get("shortName") or "",
            "serial": printer.get("serial"),
            "pages": production["pages"] if production else None,
            "baselineAt": production["baselineAt"] if production else None,
            "measuredAt": production["measuredAt"] if production else None,
        })
        for observation in observations:
            all_records.append({
                "kind": "reading",
                "date": observation.get("collectedAt"),
                "printer": observation.get("printerName") or printer.get("name") or "Impressora",
                "serial": printer.get("serial"),
                "consumable": observation.get("name") or observation.get("key") or "Consumível",
                "level": observation.get("level"),
                "pageCounter": observation.get("pageCounter"),
            })
        for event in events:
            all_records.append({
                "kind": "replacement",
                "date": event.get("detectedAt") or event.get("registeredAt"),
                "dateStatus": event.get("dateStatus"),
                "manualEntry": bool(event.get("manualEntry") or event.get("type") == "replacement_registered"),
                "eventId": event.get("eventId"),
                "printer": event.get("printerName") or printer.get("name") or "Impressora",
                "serial": printer.get("serial"),
                "consumable": event.get("consumableName") or event.get("consumableKey") or "Consumível",
                "level": event.get("currentLevel"),
                "pageCounter": event.get("pageCounter"),
            })

    lowest, toner_levels, analysis_fresh_printers, analyzed_consumables, purchase_count, critical_count, critical_stock_items = _lowest_consumables(root, printers, policy)
    snapshots_available = sum(
        bool(_read_json(root / "data" / "history" / printer.get("snapshotFile", ""), None))
        for printer in printers
    )
    collection_states = [
        _read_json(root / "data" / "history" / printer.get("snapshotFile", ""), None)
        for printer in printers
    ]
    connected_count = sum(
        bool(snapshot and snapshot.get("status") in {"online", "alerta"}
             and not snapshot.get("errorMessage")
             and not snapshot_is_offline(snapshot))
        for snapshot in collection_states
    )
    critical_items = []
    alert_printers = []
    for printer, snapshot in zip(printers, collection_states):
        kind, detail = _printer_dashboard_state(printer, snapshot, policy, root)
        if not kind:
            continue
        entry = {"printer": (snapshot or {}).get("name") or printer.get("name") or "Impressora", "detail": detail, "kind": kind}
        if kind == "critical":
            critical_items.append({"type": "printer", **entry})
        else:
            # alert e offline (kind proprio, icone plug na home)
            alert_printers.append(entry)
    critical_items.extend({"type": "stock", **item} for item in critical_stock_items)
    return {
        "schemaVersion": 1,
        "updatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "today": today.isoformat(),
        "pagesPrintedToday": subtotal if printers and all_known else None,
        "lifetimePages": lifetime_total if lifetime_known else None,
        "pagesTodayKnownSubtotal": subtotal,
        "pagesTodayCoverage": sum(row["pages"] is not None for row in daily_rows),
        "productionByPrinter": production_rows,
        "tonerCycleAutonomy": toner_cycle_rows,
        "printerCount": len(printers),
        "snapshotCount": snapshots_available,
        "trackedConsumableCount": sum(len(printer.get("consumables", [])) for printer in printers),
        "connectedPrinterCount": connected_count,
        "purchaseRecommendedCount": purchase_count if analysis_fresh_printers else None,
        "criticalNoStockCount": critical_count if analysis_fresh_printers else None,
        "criticalItems": critical_items,
        "alertPrinters": alert_printers,
        "attentionTotalCount": purchase_count + critical_count if analysis_fresh_printers else None,
        "analyzedConsumableCount": analyzed_consumables if analysis_fresh_printers else None,
        "pagesByPrinter": daily_rows,
        "lowestConsumables": lowest,
        "tonerLevels": toner_levels,
        "analysisFreshPrinterCount": analysis_fresh_printers,
        "fleetStatus": _fleet_status(printers, collection_states, policy, root),
        "policy": policy_payload(policy),
        "regional": policy.regional,
        "ecoFactors": policy.eco_factors,
        "ecoForest": policy.eco_forest_state(
            len(printers),
            (lifetime_total or 0) * policy.eco_factors["treesPerPage"]
            if lifetime_known else 0),
        "ecoComparisons": policy.eco_comparisons,
        "recentRecords": _recent_records(all_records),
        "recentReplacements": _recent_replacements(all_records),
    }


def write_summary(root=None):
    root = Path(root or Path(__file__).resolve().parent.parent)
    output_dir = root / "data"
    output_dir.mkdir(parents=True, exist_ok=True)
    output = output_dir / "home_summary.json"
    summary = build_summary(root)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=output_dir,
            prefix=".home_summary_", suffix=".tmp", delete=False,
        ) as handle:
            temporary_path = handle.name
            json.dump(summary, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
        os.replace(temporary_path, output)
    finally:
        if temporary_path and os.path.exists(temporary_path):
            os.remove(temporary_path)
    _mirror_derived_state(root, summary)
    return output


def _mirror_derived_state(root: Path, summary: dict) -> None:
    """Espelha o resumo como derived_state carimbado (Fase 2, baixo risco).

    Só quando a base canônica já existe (pós-migração): sem ela, nada muda —
    nenhum banco é criado e a saída JSON é idêntica. Falha no espelho não
    derruba o resumo já gravado; fica registrada em log.
    """
    from .canonical_store import CanonicalStore, canonical_db_path

    if not canonical_db_path(root).is_file():
        return
    try:
        calculated_at = _parse_datetime(summary.get("updatedAt"))
        with CanonicalStore.open_for_root(root) as store:
            store.put_derived_state("home_summary", summary, calculated_at=calculated_at)
            store.put_derived_state("operational_state",
                                    {"fleetStatus": summary.get("fleetStatus"),
                                     "criticalItems": summary.get("criticalItems"),
                                     "alertPrinters": summary.get("alertPrinters")},
                                    calculated_at=calculated_at)
    except Exception:
        import logging

        logging.exception("Não foi possível espelhar home_summary na base canônica")


if __name__ == "__main__":
    path = write_summary()
    print(f"Resumo da página inicial salvo em {path}.")
