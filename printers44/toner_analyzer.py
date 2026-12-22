"""Calculate the same stock and lifetime metrics for every monitored consumable."""

import json
import os
import tempfile
from datetime import date, datetime, timedelta

from .consumable_catalog import is_toner  # noqa: F401  (type do catálogo; nome só fallback legado)
from .history_storage import project_path
from .policy import default_policy, load_policy
from .register_toner import monitored_consumables
from .inventory_storage import migrate_legacy_purchases, purchases_for_printer


def read_json(path, fallback):
    if not os.path.exists(path):
        return fallback
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def write_json(path, data):
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".consumables_analysis_", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def printer_folder(root, serial):
    safe_serial = "".join(char if char.isalnum() or char in "-_" else "_" for char in str(serial))
    return os.path.join(root, "data", "history", "printers", safe_serial)


def parse_date(value):
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).date()
    except ValueError:
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError:
            return None


def workdays_between(start, end):
    """Count weekdays after the first date through the last date."""
    if not start or not end or end <= start:
        return 0
    days = 0
    current = start + timedelta(days=1)
    while current <= end:
        days += current.weekday() < 5
        current += timedelta(days=1)
    return days


def add_workdays(start, amount):
    current = start
    remaining = max(0, int(amount))
    while remaining:
        current += timedelta(days=1)
        if current.weekday() < 5:
            remaining -= 1
    return current


def classify_procurement_status(consumable, level, stock, remaining_workdays, policy=None):
    """Estado de compra segundo a política como dado (seed = atual)."""
    policy = policy or default_policy()
    if level is None:
        return "insufficient"
    level = float(level)
    stock = int(stock or 0)
    if stock == 0 and level <= policy.critical_level:
        return "critical_no_stock"
    if is_toner(consumable):
        if stock == 0:
            return "purchase_recommended"
        if remaining_workdays is None:
            return "insufficient"
        return "purchase_recommended" if float(remaining_workdays) < policy.toner_purchase_workdays else "ok"
    if level <= policy.non_toner_purchase_level:
        return "purchase_recommended"
    return "ok"


def _fmt_number(value):
    return f"{float(value):g}"


def procurement_status_reason(consumable, level, stock, remaining_workdays, status, policy=None):
    policy = policy or default_policy()
    critical = _fmt_number(policy.critical_level)
    non_toner = _fmt_number(policy.non_toner_purchase_level)
    workdays = _fmt_number(policy.toner_purchase_workdays)
    if status == "critical_no_stock":
        return f"Nível em {critical}% ou menos e nenhuma unidade disponível."
    if status == "purchase_recommended":
        if not is_toner(consumable):
            return f"Nível em {non_toner}% ou menos; compra recomendada. Estoque atual: {int(stock or 0)} unidade(s)."
        if int(stock or 0) == 0:
            return "Nenhuma unidade disponível; é necessário comprar."
        return f"Troca prevista em menos de {workdays} dias úteis; estoque atual: {int(stock)} unidade(s)."
    if status == "ok":
        if not is_toner(consumable) and level is not None and float(level) > policy.non_toner_purchase_level:
            return f"Nível acima de {non_toner}%; a recomendação para este consumível ainda não foi acionada."
        if int(stock or 0) > 0:
            return f"Há unidade em estoque e a troca está prevista em {workdays} dias úteis ou mais."
        return "Sem estoque, mas o nível ainda está acima do limite de compra."
    return "Dados insuficientes para estimar quando repor o consumível."


def recent_daily_counters(observations):
    """Use the first counter in the 14-day window and latest counter per day."""
    daily = {}
    parsed = []
    for item in observations:
        day = parse_date(item.get("collectedAt"))
        try:
            counter = int(item.get("pageCounter"))
        except (TypeError, ValueError):
            continue
        if day:
            stamp = str(item.get("collectedAt", ""))
            try:
                observed_at = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
            except ValueError:
                observed_at = datetime.combine(day, datetime.min.time())
            parsed.append((day, stamp, counter, observed_at))
    if not parsed:
        return []

    latest_at = max(parsed, key=lambda item: (item[0], item[1]))[3]
    normalized = []
    for item in parsed:
        observed_at = item[3]
        if latest_at.tzinfo and observed_at.tzinfo is None:
            observed_at = observed_at.replace(tzinfo=latest_at.tzinfo)
        elif latest_at.tzinfo is None and observed_at.tzinfo:
            observed_at = observed_at.replace(tzinfo=None)
        normalized.append((*item[:3], observed_at))

    cutoff = latest_at - timedelta(days=14)
    for day, stamp, counter, observed_at in sorted(normalized, key=lambda item: (item[0], item[3])):
        if observed_at >= cutoff:
            bucket = daily.setdefault(day, {})
            bucket.setdefault("first", (stamp, counter))
            bucket["last"] = (stamp, counter)
    ordered_days = sorted(daily)
    return [
        (day, daily[day]["last"][1] if day == ordered_days[-1] else daily[day]["first"][1])
        for day in ordered_days
    ]


def _purchase_key(item, legacy_key):
    return str(item.get("consumableKey") or legacy_key)


def calculate_consumable(root, printer, consumable, replacements, purchases, policy=None):
    folder = printer_folder(root, printer.get("serial", ""))
    key = consumable["key"]
    reading_path = os.path.join(folder, "readings", "".join(char if char.isalnum() or char in "-_" else "_" for char in key) + ".json")
    observations = read_json(reading_path, {}).get("observations", [])
    from .consumable_catalog import consumable_identity
    identity = consumable_identity(consumable)
    # Eventos/compras podem estar na chave alias da outra fonte
    # (home "black" × manutenção "toner"): mesma identidade, mesmo ciclo.
    own_events = [event for event in replacements
                  if consumable_identity(
                      {"key": event.get("consumableKey"),
                       "name": event.get("consumableName") or event.get("consumableKey")}) == identity]
    cycles = [
        float(event["pagesSincePreviousReplacement"])
        for event in own_events
        if event.get("pagesCycleStatus") == "complete"
        and event.get("pagesSincePreviousReplacement") is not None
        and float(event["pagesSincePreviousReplacement"]) > 0
    ]
    daily = recent_daily_counters(observations)
    valid_levels = [item for item in observations if item.get("level") is not None]
    level = float(valid_levels[-1]["level"]) if valid_levels else None
    # Unidades descartadas continuam no pool para auditoria, mas não representam
    # estoque utilizável nem devem distorcer o preço médio dos ciclos analisados.
    supply_purchases = [
        item for item in purchases
        if consumable_identity(
            {"key": _purchase_key(item, "black"),
             "name": item.get("consumableName") or _purchase_key(item, "black")}) == identity
        and item.get("stockStatus", "available") != "discarded"
    ]
    prices = []
    for item in supply_purchases:
        try:
            amount = float(item.get("amountPaid"))
            if amount > 0:
                prices.append(amount)
        except (TypeError, ValueError):
            continue
    average_cycle = sum(cycles) / len(cycles) if cycles else None
    average_price = sum(prices) / len(prices) if prices else None
    pages_per_day = None
    if len(daily) >= 2:
        elapsed = workdays_between(daily[0][0], daily[-1][0])
        if elapsed and daily[-1][1] >= daily[0][1]:
            pages_per_day = (daily[-1][1] - daily[0][1]) / elapsed

    stock = sum(item.get("stockStatus", "available") == "available" for item in supply_purchases)
    from .consumable_catalog import consumable_type_color
    consumable_type, consumable_color = consumable_type_color(consumable)
    result = {
        "key": key,
        "name": consumable["name"],
        "type": consumable_type,
        "color": consumable_color,
        "cycleMeasurements": len(cycles),
        "dailyCounterMeasurements": len(daily),
        "levelMeasurements": len(valid_levels),
        "averagePagesPerCycle": average_cycle,
        "averagePagesPerWorkday": pages_per_day,
        "currentLevel": level,
        "levelAt": valid_levels[-1].get("collectedAt") if valid_levels else None,
        "stockAvailable": stock,
        "purchaseCount": len(supply_purchases),
        "averagePrice": average_price,
        "costPerPage": None,
        "estimatedWorkdaysRemaining": None,
        "estimatedReplacementDate": None,
        "recommendedPurchaseDate": None,
        "procurementStatus": classify_procurement_status(consumable, level, stock, None, policy),
        "procurementStatusReason": "",
        "dataStatus": "insufficient",
    }
    result["procurementStatusReason"] = procurement_status_reason(
        consumable, level, stock, None, result["procurementStatus"], policy
    )
    if result["procurementStatus"] in {"purchase_recommended", "critical_no_stock"} and valid_levels:
        result["recommendedPurchaseDate"] = parse_date(valid_levels[-1].get("collectedAt")).isoformat() if parse_date(valid_levels[-1].get("collectedAt")) else None

    # All types use the same formula and minimum sample requirements.
    if (
        len(cycles) < 2
        or len(daily) < 2
        or len(valid_levels) < 2
        or not average_cycle
        or not pages_per_day
        or level is None
    ):
        return result

    if average_price is not None:
        result["costPerPage"] = average_price / average_cycle
    remaining_pages = average_cycle * max(0, level) / 100
    remaining_days = int((remaining_pages / pages_per_day) + 0.999999)
    latest_date = daily[-1][0]
    result["estimatedWorkdaysRemaining"] = remaining_days
    result["estimatedReplacementDate"] = add_workdays(latest_date, remaining_days).isoformat()
    result["procurementStatus"] = classify_procurement_status(
        consumable, level, stock, remaining_days, policy
    )
    result["procurementStatusReason"] = procurement_status_reason(
        consumable, level, stock, remaining_days, result["procurementStatus"], policy
    )
    if result["procurementStatus"] in {"purchase_recommended", "critical_no_stock"}:
        result["recommendedPurchaseDate"] = latest_date.isoformat()
    result["dataStatus"] = "ok"
    return result


def calculate_printer(root, printer, policy=None):
    folder = printer_folder(root, printer.get("serial", ""))
    events = read_json(os.path.join(folder, "replacements.json"), {}).get("events", [])
    consumables = monitored_consumables(root, printer)
    purchases = purchases_for_printer(root, printer, consumables)
    metrics = [calculate_consumable(root, printer, item, events, purchases, policy) for item in consumables]
    return {
        "printer": printer.get("name", printer.get("serial", "Impressora")),
        "serial": printer.get("serial", ""),
        "model": printer.get("model", ""),
        "consumables": metrics,
        "calculatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
    }


def analyze_root(root=None, print_summary=True):
    root = project_path(root)
    printers = read_json(os.path.join(root, "config", "printer_data.json"), [])
    if not isinstance(printers, list):
        raise ValueError("printer_data.json precisa conter uma lista de impressoras.")
    migration = migrate_legacy_purchases(root)
    if migration["purchasesImported"] and print_summary:
        print(f"Estoque compartilhado: {migration['purchasesImported']} unidade(s) importada(s) de cadastros antigos.")
    if print_summary:
        print("Analisando histórico de todos os consumíveis monitorados...\n")
    total = 0
    status_labels = {
        "ok": "em dia",
        "purchase_recommended": "compra recomendada",
        "critical_no_stock": "crítico, sem reserva",
        "insufficient": "dados insuficientes",
    }
    policy = load_policy(root)
    for printer in printers:
        result = calculate_printer(root, printer, policy)
        output_path = os.path.join(printer_folder(root, printer.get("serial", "")), "consumables_analysis.json")
        write_json(output_path, result)
        for item in result["consumables"]:
            total += 1
            if not print_summary:
                continue
            if item["dataStatus"] != "ok":
                label = status_labels.get(item["procurementStatus"], "dados insuficientes")
                print(f"{result['printer']} · {item['name']}: previsão insuficiente; status {label}; estoque {item['stockAvailable']} un.")
                continue
            cost = "sem compras cadastradas" if item["costPerPage"] is None else f"{policy.regional['currency']} {item['costPerPage']:.4f}/página"
            label = status_labels.get(item["procurementStatus"], "dados insuficientes")
            purchase_date = item["recommendedPurchaseDate"] or "não indicada"
            print(f"{result['printer']} · {item['name']}: {cost}; média {item['averagePagesPerCycle']:.0f} páginas/ciclo; troca ~{item['estimatedReplacementDate']}; compra {purchase_date}; status {label}; estoque {item['stockAvailable']} un.")
    from .home_summary import write_summary

    summary_path = write_summary(root)
    if print_summary:
        print(f"Resumo da página inicial atualizado em {summary_path}.")
        print(f"\nAnálise concluída: {total} combinação(ões) impressora/consumível.")
    return 0


def main():
    return analyze_root()


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Erro na análise de consumíveis: {exc}")
        raise SystemExit(1)
