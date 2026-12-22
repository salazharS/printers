"""Register consumable purchases in shared, model-compatible inventory pools."""

import json
import os
import unicodedata

from .history_storage import project_path
from .inventory_storage import (
    add_purchase_units,
    consume_manual_units,
    discard_manual_units,
    load_pools,
    migrate_legacy_purchases,
    purchases_for_printer,
)


def read_json(path, fallback):
    if not os.path.exists(path):
        return fallback
    with open(path, "r", encoding="utf-8") as handle:
        return json.load(handle)


def printer_folder(root, serial):
    safe_serial = "".join(char if char.isalnum() or char in "-_" else "_" for char in str(serial))
    return os.path.join(root, "data", "history", "printers", safe_serial)


def _purchase_path(root, printer):
    """Compatibility path for installers upgrading from the previous layout."""
    return os.path.join(printer_folder(root, printer.get("serial", "")), "consumable_purchases.json")


def _legacy_toner_path(root, printer):
    return os.path.join(printer_folder(root, printer.get("serial", "")), "toner_purchases.json")


def monitored_consumables(root, printer):
    """Consumíveis monitorados: leituras + catálogo declarado do perfil.

    Itens de manutenção pré-coleta vêm do catálogo como dado (perfil ou
    seed do perfil correspondente) — nunca injetados para toda impressora.
    """
    folder = printer_folder(root, printer.get("serial", ""))
    readings = os.path.join(folder, "readings")
    items = []
    if os.path.isdir(readings):
        for filename in sorted(os.listdir(readings)):
            if not filename.lower().endswith(".json"):
                continue
            try:
                data = read_json(os.path.join(readings, filename), {})
            except (OSError, ValueError):
                # Quarentena (Fase 2/7): leitura corrompida fica no disco,
                # fora do catálogo/análise, sem derrubar a frota.
                continue
            if not isinstance(data, dict):
                continue
            consumable = data.get("consumable", {})
            key = str(consumable.get("key") or os.path.splitext(filename)[0])
            name = str(consumable.get("name") or key)
            item = {"key": key, "name": name}
            for field in ("type", "color"):
                if consumable.get(field):
                    item[field] = consumable[field]
            # Recência da partição: troca de fonte (home "black" ×
            # manutenção "toner") abriu duas partições do mesmo toner;
            # vale a leitura mais recente, a outra sai da análise/home.
            stamps = [str(obs.get("collectedAt") or "")
                      for obs in data.get("observations", [])
                      if isinstance(obs, dict)]
            item["_latestAt"] = max(stamps) if stamps else ""
            items.append(item)
    catalog = _profile_catalog(root, printer)
    from .consumable_catalog import consumable_identity, with_catalog_fields
    deduped = {}
    for item in items:
        item = with_catalog_fields(item, catalog)
        identity = consumable_identity(item, catalog)
        current = deduped.get(identity)
        if current is None or item["_latestAt"] >= current["_latestAt"]:
            deduped[identity] = item
    items = list(deduped.values())
    for item in items:
        item.pop("_latestAt", None)
    known = {consumable_identity(item, catalog) for item in items}
    for entry in catalog:
        key = str(entry.get("key") or "")
        candidate = with_catalog_fields(
            {"key": key, "name": str(entry.get("name") or key),
             **({"type": entry["type"]} if entry.get("type") else {}),
             **({"color": entry["color"]} if entry.get("color") else {})}, catalog)
        if key and consumable_identity(candidate, catalog) not in known:
            items.append(candidate)
    return items


def _profile_catalog(root, printer):
    profile_id = str(printer.get("manufacturer") or printer.get("profileId") or "").strip()
    if not profile_id:
        return []
    profile = None
    try:
        from .printer_profiles import get_profile, profile_consumables, profile_path
        # Leitura de catálogo não semeia arquivo: sem config, vale o seed.
        if os.path.isfile(profile_path(root)):
            profile = get_profile(profile_id, root)
    except Exception:
        profile = None
    if profile:
        return profile_consumables(profile)
    from .seeds import catalog_seed_for
    return catalog_seed_for(profile_id)


def load_purchases(root, printer, consumables=None):
    """Return the shared-pool units available to a printer (old API shape)."""
    return {"schemaVersion": 1, "purchases": purchases_for_printer(root, printer, consumables)}


def build_purchase_record(values, printer, consumable):
    """Validate and normalize a purchase using a reference printer/model."""
    model = str(values.get("model", "")).strip()
    brand = str(values.get("brand", "")).strip()
    raw_amount = str(values.get("amountPaid", "")).replace("R$", "").replace(" ", "")
    if "," in raw_amount and "." in raw_amount:
        raw_amount = raw_amount.replace(".", "").replace(",", ".")
    else:
        raw_amount = raw_amount.replace(",", ".")
    try:
        amount = float(raw_amount)
    except ValueError as exc:
        raise ValueError("Informe um valor pago válido.") from exc
    if not model or not brand or amount <= 0:
        raise ValueError("Modelo, marca e valor pago maior que zero são obrigatórios.")
    return {
        "consumableKey": consumable["key"],
        "consumableName": consumable["name"],
        "model": model,
        "brand": brand,
        "amountPaid": round(amount, 2),
        "referencePrinterName": printer.get("name", ""),
        "referencePrinterSerial": printer.get("serial", ""),
        "referencePrinterModel": printer.get("model", ""),
    }


def load_printers(root):
    printers = read_json(os.path.join(root, "config", "printer_data.json"), [])
    if not isinstance(printers, list) or not printers:
        raise ValueError("Nenhuma impressora foi encontrada em printer_data.json.")
    return printers


def _choose_many(prompt_text, entries):
    while True:
        raw = input(prompt_text).strip().lower()
        if raw in {"*", "t", "todos", "todas"}:
            return list(entries)
        try:
            indexes = sorted({int(value.strip()) - 1 for value in raw.split(",")})
            selected = [entries[index] for index in indexes]
            if selected:
                return selected
        except (ValueError, IndexError):
            pass
        print("Seleção inválida. Digite os números separados por vírgula ou * para todos.")


def _prompt(label):
    while True:
        value = input(f"{label}: ").strip()
        if value:
            return value
        print("Este campo é obrigatório.")


def _prompt_quantity(label):
    while True:
        raw = input(f"{label} (0 para pular): ").strip()
        try:
            quantity = int(raw)
            if quantity >= 0:
                return quantity
        except ValueError:
            pass
        print("Informe um número inteiro igual ou maior que zero.")


def _normalized_model(value):
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode("ascii")
    return "".join(char.casefold() for char in text if char.isalnum())


def _reference_options(root, printers):
    options = {}
    for printer in printers:
        for consumable in monitored_consumables(root, printer):
            model = str(printer.get("model") or "").strip()
            identity = (_normalized_model(model), str(consumable["key"]))
            options.setdefault(identity, {
                "printer": printer,
                "consumable": consumable,
                "model": model,
                "referenceName": printer.get("name") or model,
            })
    return list(options.values())


def _compatible_model_options(root, printers, consumable_key):
    models = {}
    for printer in printers:
        if any(item["key"] == consumable_key for item in monitored_consumables(root, printer)):
            model = str(printer.get("model") or "").strip()
            identity = _normalized_model(model)
            if identity and identity not in models:
                models[identity] = model
    return list(models.values())


def _choose_compatible_models(reference_model, models):
    print("\nModelos que monitoram este tipo de consumível:")
    for index, model in enumerate(models, 1):
        suffix = " (referência)" if _normalized_model(model) == _normalized_model(reference_model) else ""
        print(f"  {index}. {model}{suffix}")
    while True:
        raw = input("Modelos compatíveis (números, * para todos; Enter usa apenas a referência): ").strip().lower()
        if not raw:
            return [reference_model]
        if raw in {"*", "todos", "todas"}:
            return list(models)
        try:
            indexes = sorted({int(value.strip()) - 1 for value in raw.split(",")})
            selected = [models[index] for index in indexes]
            if selected:
                return selected
        except (ValueError, IndexError):
            pass
        print("Seleção inválida. Digite os números separados por vírgula ou * para todos.")


def _choose_one_model(models):
    print("\nModelo de impressora que receberá a disponibilidade exclusiva:")
    for index, model in enumerate(models, 1):
        print(f"  {index}. {model}")
    while True:
        raw = input("Escolha um único modelo (número): ").strip()
        try:
            selected = models[int(raw) - 1]
            if selected:
                return selected
        except (ValueError, IndexError):
            pass
        print("Seleção inválida. Digite o número de um modelo da lista.")


def _stock_scope_options(root, printers, consumable_key):
    from .printer_pools import read_printer_pools
    supports = lambda printer: any(item["key"] == consumable_key for item in monitored_consumables(root, printer))
    options = []
    for pool in read_printer_pools(root):
        members = [printer for printer in printers if str(printer.get("printerPoolId") or "") == str(pool.get("id")) and supports(printer)]
        if members:
            options.append({"type": "printer_pool", "id": pool["id"], "name": pool.get("name") or pool["id"], "members": members})
    options.extend({"type": "printer_specific", "id": str(printer.get("serial") or ""), "name": printer.get("name") or printer.get("serial"), "members": [printer]}
                   for printer in printers if supports(printer))
    return options


def _choose_stock_scope(options):
    print("\nDestino das unidades:")
    for index, option in enumerate(options, 1):
        label = "Pool compartilhado" if option["type"] == "printer_pool" else "Impressora específica"
        names = ", ".join(printer.get("name") or printer.get("serial") for printer in option["members"])
        print(f"  {index}. {label} · {option['name']} · {names}")
    while True:
        try:
            selected = options[int(input("Escolha o destino (número): ").strip()) - 1]
            if selected:
                return selected
        except (ValueError, IndexError):
            pass
        print("Seleção inválida. Digite o número de um pool ou impressora listados.")


def register_bulk(root, printers, allocation_type=None):
    options = _reference_options(root, printers)
    if not options:
        raise ValueError("As impressoras selecionadas ainda não têm consumíveis monitorados. Execute uma coleta primeiro.")
    print("\nConsumíveis monitorados para selecionar a compra:")
    for index, item in enumerate(options, 1):
        print(f"  {index}. {item['consumable']['name']} · {item['model']} · exemplo: {item['referenceName']}")
    selected = _choose_many("Selecione um ou mais consumíveis de referência (ex.: 1,2): ", options)
    total = 0
    for option in selected:
        printer = option["printer"]
        consumable = option["consumable"]
        print(f"\n{consumable['name']} — referência: {option['model']}.")
        values = {
            "brand": _prompt("Marca do consumível"),
            "model": _prompt("Modelo/SKU do consumível"),
            "amountPaid": _prompt("Valor pago por unidade (ex.: 249,90)"),
        }
        purchase = build_purchase_record(values, printer, consumable)
        scopes = _stock_scope_options(root, printers, consumable["key"])
        if not scopes:
            print("  Nenhum pool ou impressora monitora este consumível.")
            continue
        scope = _choose_stock_scope(scopes)
        compatible = sorted({str(member.get("model") or "").strip() for member in scope["members"] if member.get("model")})
        quantity_label = "Quantidade comprada para esse destino"
        quantity = _prompt_quantity(quantity_label)
        if not quantity:
            continue
        amount = add_purchase_units(
            root,
            printer,
            consumable,
            purchase["brand"],
            purchase["model"],
            purchase["amountPaid"],
            quantity,
            compatible,
            stock_scope_type=scope["type"],
            target_printer_pool_id=scope["id"] if scope["type"] == "printer_pool" else "",
            target_printer_pool_name=scope["name"] if scope["type"] == "printer_pool" else "",
            target_printer_serial=scope["id"] if scope["type"] == "printer_specific" else "",
        )
        total += amount
        print(f"  {amount} unidade(s) adicionadas a {scope['name']} ({scope['type']}).")
    if total == 0:
        print("Nenhuma unidade foi cadastrada.")
    else:
        label = "estoque exclusivo do modelo" if allocation_type == "model_specific" else "estoque compartilhado"
        print(f"\nCadastro concluído: {total} unidade(s) adicionadas ao {label}.")


def _printers_compatible_with_pool(root, pool, printers):
    from .inventory_storage import _pool_allows_printer
    key = str(pool.get("consumableKey") or "")
    return [
        printer for printer in printers
        if _pool_allows_printer(pool, printer)
        and any(item["key"] == key for item in monitored_consumables(root, printer))
    ]


def _choose_consumer_or_discard(eligible):
    print("\nDestino da unidade:")
    print("  0. Descarte · nenhuma impressora consumidora")
    for index, printer in enumerate(eligible, 1):
        print(f"  {index}. {printer.get('name')} · {printer.get('model')}")
    while True:
        raw = input("Selecione a impressora consumidora ou 0 para descarte: ").strip()
        if raw == "0":
            return None
        try:
            return eligible[int(raw) - 1]
        except (ValueError, IndexError):
            print("Seleção inválida. Digite o número de uma impressora listada ou 0 para descarte.")


def remove_from_stock(root, printers):
    available = []
    for pool in load_pools(root):
        compatible_printers = _printers_compatible_with_pool(root, pool, printers)
        for item in pool.get("purchases", []):
            if item.get("stockStatus", "available") == "available":
                available.append({**item, "pool": pool, "path": pool["path"], "eligiblePrinters": compatible_printers})
    if not available:
        print("Não há unidades disponíveis nos pools de consumíveis.")
        return
    print("\nUnidades disponíveis em estoque:")
    for index, unit in enumerate(available, 1):
        pool = unit["pool"]
        models = ", ".join(pool.get("compatiblePrinterModels", [])) or "sem compatibilidade cadastrada"
        if pool.get("stockScopeType") == "printer_specific":
            availability = f"exclusivo para {pool.get('targetPrinterSerial')}"
        elif pool.get("stockScopeType") == "printer_pool":
            availability = f"Pool {pool.get('targetPrinterPoolName')}"
        elif pool.get("allocationType") == "model_specific":
            availability = f"exclusivo para {pool.get('targetPrinterModel') or models}"
        else:
            availability = f"pool compartilhado · compatível: {models}"
        print(f"  {index}. {pool.get('consumableName')} · {pool.get('brand')} {pool.get('model')} · compra {unit.get('purchaseDate')} · {availability}")
    selected = _choose_many("Selecione uma ou mais unidades para baixa (ex.: 1,2): ", available)
    consumed = 0
    discarded = 0
    for unit in selected:
        eligible = unit["eligiblePrinters"]
        print(f"\n{unit['pool'].get('consumableName')} {unit['pool'].get('model')}:")
        if not eligible:
            print("  Nenhuma impressora cadastrada é compatível; descarte é a única baixa disponível.")
        chosen = _choose_consumer_or_discard(eligible)
        if chosen is None:
            discarded += discard_manual_units(root, [unit])
        else:
            consumed += consume_manual_units(root, [unit], chosen)
    print(f"\nBaixa concluída: {consumed} consumida(s) por impressora e {discarded} descartada(s) sem consumo.")


def main():
    root = project_path()
    printers = load_printers(root)
    migration = migrate_legacy_purchases(root)
    if migration["purchasesImported"]:
        print(f"Migração para o pool: {migration['purchasesImported']} unidade(s); os arquivos antigos foram preservados.")
    print("Cadastro e estoque virtual de consumíveis")
    print("O grupo informado no cadastro da impressora define o pool compartilhado.\n")
    print("  1. Registrar compra em um pool ou impressora específica")
    print("  2. Baixa manual de estoque (consumo ou descarte)")
    choice = input("Escolha uma opção: ").strip()
    if choice == "1":
        register_bulk(root, printers)
    elif choice == "2":
        remove_from_stock(root, printers)
    else:
        print("Opção inválida.")
        return 1
    try:
        from .toner_analyzer import main as analyze_consumables

        analyze_consumables()
    except Exception as analysis_exception:
        print(f"Não foi possível atualizar a análise de consumíveis: {analysis_exception}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"Erro no cadastro de consumíveis: {exc}")
        raise SystemExit(1)
