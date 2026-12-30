"""Serviços de aplicação consumidos pelas rotas (Fase 5).

Catálogo, estoque, cadastro de compra, remoção e agregações de tela
(home/status/séries mensais) calculadas no backend. As rotas HTTP só
traduzem pedido/resposta; regra e agregação moram aqui (ou no domínio).
"""

import json
import logging
import os
from pathlib import Path

from .app_config import app_root

_aggregate_cache = {}


def _cached_aggregate(name, root, compute):
    """Cache de agregação por carimbo do banco (+WAL).

    Agregados de contador varrem o histórico inteiro; sem escrita no
    banco o resultado é idêntico. Escrita muda o carimbo e invalida.
    """
    import copy as _copy
    from .canonical_store import canonical_db_path, db_file_stamp
    db_path = canonical_db_path(Path(root))
    key = (name, str(db_path), db_file_stamp(db_path))
    cached = _aggregate_cache.get(key)
    if cached is not None:
        return _copy.deepcopy(cached)
    result = compute()
    _aggregate_cache.clear()
    _aggregate_cache[key] = _copy.deepcopy(result)
    return result


def get_catalog(root=None):
    root = root or app_root()
    from .printer_connection import sanitized_base_url
    from .register_toner import load_printers, monitored_consumables
    try:
        printers = load_printers(root)
    except (ValueError, FileNotFoundError):
        # Instalação nova, sem impressora cadastrada: catálogo vazio é
        # estado válido da tela, não erro 500.
        printers = []
    from .printer_profiles import manufacturer_display_name
    result = []
    for printer in printers:
        consumables = monitored_consumables(root, printer)
        result.append({
            "id": printer.get("id"), "name": printer.get("name"), "shortName": printer.get("shortName", ""), "serial": printer.get("serial"),
            "model": printer.get("model"), "manufacturer": printer.get("manufacturer", ""),
            "manufacturerName": manufacturer_display_name(
                printer.get("manufacturer", ""), root),
            "ip": printer.get("ip"),
            "assetTag": printer.get("assetTag", ""), "location": printer.get("location", ""),
            "macAddress": printer.get("macAddress", ""), "baseUrl": sanitized_base_url(printer.get("baseUrl")),
            "maintenancePath": printer.get("maintenancePath", ""),
            "maintenanceAuthRequired": bool(printer.get("maintenanceAuthRequired", False)),
            "nodeName": printer.get("nodeName", ""),
            "printerPoolId": printer.get("printerPoolId", ""),
            "printerPoolName": printer.get("printerPoolName", ""),
            "consumables": consumables,
        })
    from .printer_pools import read_printer_pools
    try:
        from .history_storage import read_latest_snapshots
        snapshots = {str(item.get("serial")): item
                     for item in read_latest_snapshots(root)
                     if isinstance(item, dict)}
    except Exception:
        snapshots = {}
    from .operational_state import normal_pattern_for
    patterns = {}
    for entry in result:
        snapshot = snapshots.get(str(entry.get("serial")))
        if snapshot:
            manufacturer = str(entry.get("manufacturer") or "")
            if manufacturer not in patterns:
                patterns[manufacturer] = normal_pattern_for(root, manufacturer)
            enriched = enrich_snapshot(
                snapshot, normal_status_pattern=patterns[manufacturer])
            entry["operationalState"] = enriched["operationalState"]
            entry["displayStatus"] = enriched["displayStatus"]
            entry["tone"] = enriched["tone"]
    return {"printers": result, "printerPools": read_printer_pools(root)}


def register_consumable_purchase(payload, root=None):
    root = root or app_root()
    from .idempotency import run_idempotent
    return run_idempotent(str(root), "consumable-purchase", payload,
                          lambda: _register_consumable_purchase(payload, root))


def _register_consumable_purchase(payload, root=None):
    root = root or app_root()
    from .inventory_storage import add_purchase_units
    from .register_toner import load_printers, monitored_consumables

    printers = load_printers(root)
    printer = next((item for item in printers if str(item.get("serial")) == str(payload.get("printerSerial", ""))), None)
    if printer is None:
        raise ValueError("Selecione uma impressora cadastrada.")
    consumable = next((item for item in monitored_consumables(root, printer) if item["key"] == payload.get("consumableKey")), None)
    if consumable is None:
        raise ValueError("O consumível selecionado não está monitorado nessa impressora.")

    brand = str(payload.get("brand") or "").strip()
    model = str(payload.get("model") or "").strip()
    from .printer_pools import read_printer_pools
    scope_value = str(payload.get("stockScope") or "")
    allocation = ""
    compatible = []
    target_pool_id = ""
    target_pool_name = ""
    target_serial = ""
    if scope_value.startswith("pool:"):
        target_pool_id = scope_value[5:]
        selected_pool = next((pool for pool in read_printer_pools(root) if str(pool.get("id")) == target_pool_id), None)
        if not selected_pool:
            raise ValueError("O pool selecionado não existe. Atualize o painel.")
        members = [item for item in printers if str(item.get("printerPoolId") or "") == target_pool_id]
        if not members:
            raise ValueError("Este pool ainda não tem impressoras associadas.")
        allocation = "printer_pool"
        target_pool_name = str(selected_pool.get("name") or "")
        compatible = sorted({str(item.get("model") or "").strip() for item in members
                             if item.get("model") and any(c["key"] == payload.get("consumableKey") for c in monitored_consumables(root, item))})
    elif scope_value.startswith("printer:"):
        target_serial = scope_value[8:]
        target = next((item for item in printers if str(item.get("serial")) == target_serial), None)
        if not target or not any(c["key"] == payload.get("consumableKey") for c in monitored_consumables(root, target)):
            raise ValueError("A impressora exclusiva selecionada não monitora esse consumível.")
        allocation = "printer_specific"
        compatible = [str(target.get("model") or "").strip()] if target.get("model") else []
    elif not scope_value:
        # Backward compatibility for clients predating named printer pools.
        allocation = str(payload.get("allocationType") or "shared")
    else:
        raise ValueError("Selecione um pool ou uma impressora para armazenar este consumível.")
    try:
        from .register_toner import build_purchase_record
        normalized = build_purchase_record({"brand": brand, "model": model, "amountPaid": payload.get("amountPaid")}, printer, consumable)
        price = normalized["amountPaid"]
        quantity = int(payload.get("quantity", 0))
    except (TypeError, ValueError) as exc:
        raise ValueError("Informe preço e quantidade válidos.") from exc
    if not brand or not model or price <= 0 or quantity <= 0:
        raise ValueError("Marca, SKU, preço positivo e quantidade maior que zero são obrigatórios.")

    models = sorted({str(item.get("model") or "").strip() for item in printers if any(c["key"] == consumable["key"] for c in monitored_consumables(root, item)) and item.get("model")})
    if allocation == "model_specific":
        target = str(payload.get("targetPrinterModel") or "")
        compatible = [target]
    elif allocation == "shared":
        compatible = payload.get("compatiblePrinterModels") or []
        if not isinstance(compatible, list):
            raise ValueError("Selecione os modelos compatíveis.")
        compatible = [str(model_name) for model_name in compatible]
    elif allocation not in {"printer_pool", "printer_specific"}:
        raise ValueError("Tipo de estoque inválido.")
    if not compatible or any(model_name not in models for model_name in compatible):
        raise ValueError("A compatibilidade precisa usar modelos cadastrados que monitoram esse consumível.")
    added = add_purchase_units(
        root, printer, consumable, brand, model, price, quantity, compatible,
        stock_scope_type=allocation if allocation in {"printer_pool", "printer_specific"} else None,
        allocation_type=allocation,
        target_printer_pool_id=target_pool_id,
        target_printer_pool_name=target_pool_name,
        target_printer_serial=target_serial,
    )
    analysis_updated = True
    try:
        from .toner_analyzer import analyze_root
        analyze_root(root, print_summary=False)
    except Exception:
        analysis_updated = False
        logging.exception("Compra registrada, mas não foi possível atualizar a análise")
    return {"committed": True, "analysisUpdated": analysis_updated, "added": added, "consumable": consumable.get("name"), "compatiblePrinterModels": compatible,
            "stockScopeType": allocation, "targetPrinterPoolId": target_pool_id,
            "targetPrinterPoolName": target_pool_name, "targetPrinterSerial": target_serial}


def available_stock(root=None):
    root = root or app_root()
    from .inventory_storage import load_pools
    from .register_toner import load_printers
    try:
        printers = {str(item.get("serial")): item for item in load_printers(root)}
    except (ValueError, FileNotFoundError):
        printers = {}  # instalação nova: estoque vazio, não erro 500
    units = []
    for pool in load_pools(root):
        for item in pool.get("purchases", []):
            if item.get("stockStatus", "available") == "available":
                target = printers.get(str(pool.get("targetPrinterSerial") or ""), {})
                units.append({"id": item.get("id"), "poolRef": pool.get("poolId"), "path": pool.get("path"), "name": pool.get("consumableName"), "consumableName": pool.get("consumableName"), "consumableKey": pool.get("consumableKey"), "brand": item.get("brand") or pool.get("brand"), "model": item.get("model") or pool.get("model"), "amountPaid": item.get("amountPaid"), "purchaseDate": item.get("purchaseDate"), "compatiblePrinterModels": pool.get("compatiblePrinterModels", []), "allocationType": pool.get("allocationType", "shared"), "targetPrinterModel": pool.get("targetPrinterModel", ""), "stockScopeType": pool.get("stockScopeType", pool.get("allocationType", "shared")), "targetPrinterPoolId": pool.get("targetPrinterPoolId", ""), "targetPrinterPoolName": pool.get("targetPrinterPoolName", ""), "targetPrinterSerial": pool.get("targetPrinterSerial", ""), "targetPrinterName": target.get("name", "")})
    return units


def _stock_ref_matches(unit, payload, optional=False):
    """Casa unidade por poolRef opaco; path físico só como legado."""
    pool_ref = payload.get("poolRef")
    if pool_ref:
        return str(unit.get("poolRef") or "") == str(pool_ref)
    if payload.get("path"):
        return unit.get("path") == payload.get("path")
    return optional


def update_stock_unit(payload, root=None):
    root = root or app_root()
    from .inventory_storage import update_available_unit
    selected = next((item for item in available_stock(root)
                     if item.get("id") == payload.get("unitId")
                     and _stock_ref_matches(item, payload)), None)
    if not selected:
        raise ValueError("A unidade não está mais disponível no estoque.")
    selected.update({key: payload.get(key) for key in ("brand", "model", "amountPaid", "purchaseDate")})
    scope_value = str(payload.get("stockScope") or "").strip()
    if scope_value:
        from .printer_pools import read_printer_pools
        from .register_toner import load_printers, monitored_consumables
        printers = load_printers(root)
        key = str(selected.get("consumableKey") or "")
        if scope_value.startswith("pool:"):
            target_pool_id = scope_value[5:]
            target_pool = next((pool for pool in read_printer_pools(root) if str(pool.get("id")) == target_pool_id), None)
            if not target_pool:
                raise ValueError("O pool selecionado não existe. Atualize o painel.")
            members = [printer for printer in printers
                       if str(printer.get("printerPoolId") or "") == target_pool_id
                       and any(item.get("key") == key for item in monitored_consumables(root, printer))]
            compatible = sorted({str(printer.get("model") or "").strip() for printer in members if printer.get("model")})
            if not members:
                raise ValueError("O pool selecionado não tem impressoras que monitorem este consumível.")
            selected.update({
                "stockScopeType": "printer_pool", "targetPrinterPoolId": target_pool_id,
                "targetPrinterPoolName": str(target_pool.get("name") or ""),
                "targetPrinterSerial": "", "targetCompatiblePrinterModels": compatible,
            })
        elif scope_value.startswith("printer:"):
            target_serial = scope_value[8:]
            target = next((printer for printer in printers if str(printer.get("serial")) == target_serial), None)
            if not target or not any(item.get("key") == key for item in monitored_consumables(root, target)):
                raise ValueError("A impressora selecionada não monitora este consumível.")
            selected.update({
                "stockScopeType": "printer_specific", "targetPrinterPoolId": "",
                "targetPrinterPoolName": "", "targetPrinterSerial": target_serial,
                "targetCompatiblePrinterModels": [str(target.get("model") or "").strip()] if target.get("model") else [],
            })
        else:
            raise ValueError("Selecione um pool ou uma impressora específica como destino.")
    result = update_available_unit(root, selected)
    analysis_updated = True
    try:
        from .toner_analyzer import analyze_root
        analyze_root(root, print_summary=False)
    except Exception:
        analysis_updated = False
        logging.exception("Unidade atualizada, mas não foi possível atualizar a análise")
    if isinstance(result, dict):
        result = {**result, "committed": True, "analysisUpdated": analysis_updated}
    return result


def move_stock(payload, root=None):
    root = root or app_root()
    from .inventory_storage import consume_manual_units, discard_manual_units
    units = [
        item for item in available_stock(root)
        if item.get("id") == payload.get("unitId")
        and _stock_ref_matches(item, payload, optional=True)
    ]
    if not units:
        raise ValueError("A unidade não está mais disponível no estoque.")
    action = payload.get("action")
    if action == "discard":
        changed = discard_manual_units(root, units)
    elif action == "consume":
        from .register_toner import load_printers
        printer = next((p for p in load_printers(root) if str(p.get("serial")) == str(payload.get("printerSerial"))), None)
        if not printer:
            raise ValueError("Selecione a impressora que consumiu a unidade.")
        changed = consume_manual_units(root, units, printer)
    else:
        raise ValueError("Escolha consumo ou descarte.")
    analysis_updated = True
    try:
        from .toner_analyzer import analyze_root
        analyze_root(root, print_summary=False)
    except Exception:
        # Commit já feito: responder dizendo que commitou, nunca 500 mudo.
        analysis_updated = False
        logging.exception("Movimento registrado, mas não foi possível atualizar a análise")
    return {"changed": changed, "committed": True, "analysisUpdated": analysis_updated}


def reorder_printers(serials, root=None):
    """Salva a ordem de exibição da frota (arrastar linhas da tabela)."""
    from .canonical_store import DomainError
    from .history_storage import _storage_lock
    from .storage import open_store
    root = Path(root or app_root()).resolve()
    if not isinstance(serials, list) or not serials:
        raise ValueError("Informe a nova ordem das impressoras.")
    with _storage_lock(str(root)):
        with open_store(root) as store:
            try:
                order = store.reorder_printers(serials)
            except DomainError as exc:
                raise ValueError(str(exc)) from exc
    return {"saved": True, "order": order}


def delete_printer_permanently(serial, confirm_serial, root=None):
    """Exclusão definitiva: apaga impressora e todos os dados dela.

    Irreversível. Exige o serial digitado igual ao da impressora.
    Compras de estoque NÃO são apagadas: unidades usadas por ela
    perdem o vínculo (continuam no histórico de compras como usadas).
    """
    from .history_storage import _storage_lock
    from .storage import open_store
    root = Path(root or app_root()).resolve()
    serial = str(serial or "").strip()
    if not serial:
        raise ValueError("Informe o número de série da impressora.")
    if str(confirm_serial or "").strip().casefold() != serial.casefold():
        raise ValueError(
            "Confirmação não confere: digite o número de série exato "
            "para excluir definitivamente.")
    with _storage_lock(str(root)):
        with open_store(root) as store:
            result = store.delete_printer_permanently(serial)
            if result is None:
                raise ValueError("Impressora não encontrada no inventário.")
    return {"deleted": True, **result}


def remove_printer(serial, root=None):
    """Retira da frota ativa preservando histórico no banco."""
    from .history_storage import _storage_lock
    from .storage import open_store
    root = Path(root or app_root()).resolve()
    serial = str(serial or "").strip()
    if not serial:
        raise ValueError("Informe o número de série da impressora.")
    with _storage_lock(str(root)):
        with open_store(root) as store:
            records = store.list_printer_records()
            match = next((item for item in records
                          if str(item.get("serial") or "").casefold()
                          == serial.casefold()), None)
            if match is None:
                raise ValueError("Impressora não encontrada no inventário.")
            was_active = bool(match.get("active", True))
            name = match.get("name") or serial
            store.set_printer_active(str(match.get("serial")), False)
            inventory = [item for item in store.list_printer_records()
                         if item.get("active", True)]
        from .printer_pools import refresh_pool_members
        refresh_pool_members(root, inventory)
    from .home_summary import write_summary
    write_summary(str(root))
    return {"removed": True, "name": name, "historyPreserved": True,
            "wasInActiveInventory": was_active}


# ---------------------------------------------------------------------------
# Fase 5: taxonomia de erros, estado de exibição e agregações de tela.
# A tela renderiza o que vem daqui; não recalcula delta/conflito/status.
# ---------------------------------------------------------------------------

import re
from datetime import datetime



class ApiError(ValueError):
    """Erro de validação com código estável para a tela distinguir."""

    kind = "validation"
    status = 400

    def __init__(self, message, code="validation_error"):
        super().__init__(message)
        self.code = code


class NotFoundError(ApiError):
    """Recurso inexistente: 404 coerente, sem vazar dado de outro."""

    kind = "not_found"
    status = 404

    def __init__(self, message, code="not_found"):
        super().__init__(message, code=code)


def error_payload(message, kind="validation", code="validation_error"):
    """Corpo de erro único: ``error`` (compatível) + kind/code estáveis."""
    return {"error": str(message), "errorKind": kind, "errorCode": code}


def validation_error_payload(exc):
    if isinstance(exc, ApiError):
        return error_payload(str(exc), kind=exc.kind, code=exc.code)
    if isinstance(exc, json.JSONDecodeError):
        return error_payload("Os dados enviados não são JSON válido.",
                             kind="validation", code="invalid_json")
    return error_payload(str(exc), kind="validation", code="validation_error")


def internal_error_payload():
    return error_payload("Erro interno. Consulte o log do serviço.",
                         kind="internal", code="internal_error")


def _supply_details(snapshot):
    """Níveis do retrato: toners + manutenção, com fonte e tipo.

    Um nível por consumível (identidade canônica). Exceção de fonte:
    o cilindro exibido é o da página de manutenção, não o da home
    (Felipe, 2026-12-23) — se a seção de manutenção traz o cilindro,
    o valor dela substitui o da lista de toners, na mesma posição.
    """
    levels = []  # (nome, valor, fonte, tipo declarado)
    for toner in snapshot.get("toners") or []:
        if isinstance(toner, dict) and toner.get("level") is not None:
            levels.append((str(toner.get("name") or "Toner"),
                           toner.get("level"),
                           str(toner.get("source") or ""),
                           toner.get("type")))
    sections = ((snapshot.get("maintenance") or {}).get("sections") or [])
    for section in sections:
        if not isinstance(section, dict) or section.get("kind") != "consumables":
            continue
        for item in section.get("items") or []:
            if not isinstance(item, dict):
                continue
            percentage = item.get("percentage")
            if percentage is None:
                match = re.search(r"(-?\d+(?:[.,]\d+)?)\s*%", str(item.get("value") or ""))
                percentage = match.group(1).replace(",", ".") if match else None
            if percentage is not None:
                label = str(item.get("label") or "Consumível").strip().rstrip("* ")
                levels.append((label or "Consumível", percentage,
                               "maintenance", item.get("type")))
    cleaned = []
    positions = {}
    from .consumable_catalog import consumable_identity
    for name, value, source, declared_type in levels:
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        identity = consumable_identity(
            {"key": name, "name": name, "type": declared_type,
             "source": source})
        from .consumable_catalog import consumable_type_color
        type_, color = consumable_type_color(
            {"key": name, "name": name, "type": declared_type,
             "source": source})
        entry = {"name": name,
                 "percentage": max(0.0, min(100.0, number)),
                 "source": source or "home",
                 "type": type_, "color": color}
        if identity in positions:
            # Cilindro da manutenção manda sobre o da home; os demais
            # suprimentos mantêm a fonte declarada (toners primeiro).
            if identity[0] == "drum" and source == "maintenance":
                cleaned[positions[identity]] = entry
            continue
        positions[identity] = len(cleaned)
        cleaned.append(entry)
    return cleaned


def _supply_levels(snapshot):
    """Pares (nome, percentual) de _supply_details (compatibilidade)."""
    return [(item["name"], item["percentage"])
            for item in _supply_details(snapshot)]


def display_status(snapshot):
    """Estado de exibição único (online|alerta|critico|error|offline).

    Taxonomia do Felipe (2026-12-30): ``error`` é só erro de coleta
    (web respondeu, coleta falhou); consumível esgotado com coleta
    bem-sucedida é ``critico`` — dado fresco, não stale. Offline é a
    web não conectar. Calculado uma vez aqui; o frontend só
    renderiza ``displayStatus``/``tone``.
    """
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    status = str(snapshot.get("status") or "").strip().casefold()
    # Interface web nao conectou = offline, mesmo com ping respondendo
    # (inclusive retrato legado online/alerta com errorKind de
    # nao-conexao, gravado antes da regra).
    from .operational_state import snapshot_is_offline
    if snapshot_is_offline(snapshot):
        return "offline"
    if snapshot.get("errorMessage") or status == "error":
        return "error"
    state = snapshot.get("operationalState") or {}
    empty = state.get("emptySupplies")
    if empty is None:
        empty = [name for name, level in _supply_levels(snapshot) if level <= 0]
    if empty:
        return "critico"
    monitor_alert = state.get("monitorAlert", snapshot.get("monitorAlert"))
    if status == "alerta" or monitor_alert or state.get("lowSupplies"):
        return "alerta"
    return "online"


_DISPLAY_TONES = {"online": "ok", "alerta": "alert", "critico": "danger",
                  "error": "danger", "offline": "muted"}


def enrich_snapshot(snapshot, policy=None, normal_status_pattern=None, root=None):
    """Cópia do retrato com displayStatus/tone e tom por toner."""
    from .operational_state import level_tone, operational_state
    enriched = dict(snapshot) if isinstance(snapshot, dict) else {}
    # Retrato legado pode trazer baseUrl com credenciais: nunca sai.
    if "baseUrl" in enriched:
        from .printer_connection import sanitized_base_url
        enriched["baseUrl"] = sanitized_base_url(enriched.get("baseUrl"))
    # Deriva pelo displayStatus/errorKind, nao so pelo status bruto:
    # legado online/alerta + connection/timeout e offline aqui, na
    # home e no stale — estado gravado (critico/alerta) nao manda.
    derived = display_status(enriched)
    if not enriched.get("operationalState") or derived in ("error", "offline"):
        supplies = [{"name": name, "percentage": level}
                    for name, level in _supply_levels(enriched)]
        enriched["operationalState"] = operational_state(
            enriched, supplies, policy=policy,
            normal_status_pattern=normal_status_pattern)
    # Retrato em erro/offline sem consumíveis (apagado por falha antiga,
    # antes do stale): reconstrói do histórico para a tela mostrar o
    # último dado conhecido acinzentado em vez de "Sem dados".
    if (derived in ("error", "offline") and root is not None
            and not _supply_levels(enriched)):
        try:
            from .history_storage import (_recovered_maintenance,
                                          last_known_consumables)
            recovered = last_known_consumables(
                enriched.get("serial"), root=root)
        except Exception:
            recovered = []
        if recovered:
            enriched["maintenance"] = _recovered_maintenance(recovered)
            since = max((str(item.get("collectedAt") or "")
                         for item in recovered), default="")
            if since and not enriched.get("consumablesStaleSince"):
                enriched["consumablesStaleSince"] = since
            enriched["operationalState"] = operational_state(
                enriched, [{"name": item["name"],
                            "percentage": item["level"]}
                           for item in recovered],
                policy=policy,
                normal_status_pattern=normal_status_pattern)
    status = display_status(enriched)
    enriched["displayStatus"] = status
    enriched["tone"] = _DISPLAY_TONES[status]
    # Consumíveis exibidos em erro/offline são os últimos conhecidos:
    # marcados stale no backend (inclusive retrato legado com dado
    # presente), a tela só acinzenta e rotula.
    has_supplies = bool(_supply_levels(enriched))
    stale = status in ("error", "offline") and has_supplies
    enriched["consumablesStale"] = stale
    enriched["consumablesStaleSince"] = (
        enriched.get("consumablesStaleSince")
        or enriched.get("lastSuccessAt")) if stale else None
    # Fonte canônica do que a tela exibe: linha, expansão, modal e home
    # renderizam esta lista, sem cada um derivar do seu jeito.
    enriched["displayConsumables"] = [
        {"name": name, "percentage": level, "stale": stale}
        for name, level in _supply_levels(enriched)]
    toners = []
    for toner in enriched.get("toners") or []:
        if isinstance(toner, dict):
            toner = dict(toner)
            if stale:
                toner["tone"] = "muted"
            else:
                try:
                    toner["tone"] = level_tone(toner.get("level"), policy)
                except (TypeError, ValueError):
                    toner["tone"] = "muted"
        toners.append(toner)
    if toners:
        enriched["toners"] = toners
    return enriched


def get_printer_status(root=None):
    """Retratos enriquecidos + contagens, numa chamada só (sem baixar
    índice e snapshot por impressora no navegador)."""
    root = root or app_root()
    from .history_storage import read_latest_snapshots
    from .operational_state import normal_pattern_for
    from .policy import load_policy
    from .register_toner import load_printers
    policy = load_policy(root)
    # Fabricante é dado do cadastro; snapshot legado pode não trazê-lo.
    try:
        cadastro = load_printers(root)
    except (ValueError, OSError):
        cadastro = []  # instalação nova sem impressoras: lista vazia, não 500
    registered = {str(item.get("serial")): item
                  for item in cadastro if isinstance(item, dict)}
    manufacturers = {serial: str(item.get("manufacturer") or "")
                     for serial, item in registered.items()}
    patterns = {}
    printers = []
    for snapshot in read_latest_snapshots(root):
        if not isinstance(snapshot, dict) or not isinstance(snapshot.get("status"), str):
            continue
        manufacturer = str(snapshot.get("manufacturer")
                           or manufacturers.get(str(snapshot.get("serial"))) or "")
        if manufacturer not in patterns:
            patterns[manufacturer] = normal_pattern_for(root, manufacturer)
        try:
            enriched = enrich_snapshot(
                snapshot, policy, normal_status_pattern=patterns[manufacturer],
                root=root)
        except Exception:
            logging.exception("Snapshot ignorado no estado das impressoras")
            continue
        cadastro = registered.get(str(snapshot.get("serial")), {})
        for key in ("name", "model", "location", "printerPoolId",
                    "printerPoolName", "assetTag"):
            if not enriched.get(key) and cadastro.get(key):
                enriched[key] = cadastro[key]
        # Coluna Fabricante da tabela: id do perfil + nome de
        # exibição derivado aqui, a tela só renderiza.
        from .printer_profiles import manufacturer_display_name
        enriched["manufacturer"] = manufacturer
        enriched["manufacturerName"] = manufacturer_display_name(
            manufacturer, root)
        printers.append(enriched)
    counts = {"total": len(printers), "online": 0, "alerta": 0,
              "critico": 0, "error": 0, "offline": 0}
    for printer in printers:
        counts[printer["displayStatus"]] += 1
    return {"printers": printers, "counts": counts}


def _ranked_serials(summary, limit=10):
    rows = []
    for row in (summary or {}).get("productionByPrinter") or []:
        pages = row.get("pages")
        if isinstance(pages, bool) or pages is None:
            continue
        try:
            pages = float(pages)
        except (TypeError, ValueError):
            continue
        if pages >= 0 and row.get("serial"):
            rows.append((row, pages))
    rows.sort(key=lambda item: (-item[1], str(item[0].get("printer") or "").casefold()))
    return [str(row.get("serial")) for row, _pages in rows[:limit]]


def _observation_moment(value):
    stamp = str(value or "").strip()
    match = re.match(r"^(\d{4})-(\d{2})-\d{2}", stamp)
    if match and 1 <= int(match.group(2)) <= 12:
        try:
            moment = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
        except ValueError:
            return None, None
        # Legado sem fuso + coleta atual com fuso: normalizar para
        # aware (fuso local, como home_summary) — misturar naive e
        # aware derrubava a ordenação e zerava a série inteira.
        if moment.tzinfo is None:
            moment = moment.astimezone()
        return moment, stamp[:7]
    # Histórico legado pode gravar data pt-BR (dd/mm/aaaa[ hh:mm[:ss]]).
    match = re.match(r"^(\d{2})/(\d{2})/(\d{4})(?:[ T](\d{2}):(\d{2})(?::(\d{2}))?)?", stamp)
    if match:
        day, month, year = (int(match.group(i)) for i in (1, 2, 3))
        hour, minute, second = (int(match.group(i) or 0) for i in (4, 5, 6))
        try:
            moment = datetime(year, month, day, hour, minute, second)
        except ValueError:
            return None, None
        return moment.astimezone(), f"{year:04d}-{month:02d}"
    return None, None


def _serial_key(value):
    return str(value or "").strip().casefold()


def _counter_value(value):
    """Contador como número ou texto numérico (Relatórios usa Number())."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, str):
        value = value.strip().replace(".", "").replace(",", ".")
        if not value:
            return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return int(number) if number >= 0 and number.is_integer() else None


def monthly_production_series(root, summary, month_limit=5, serial=None):
    root_path = Path(root or app_root())
    ranked_key = tuple(_ranked_serials(summary)) if not serial else (str(serial),)
    return _cached_aggregate(
        f"monthly:{month_limit}:{ranked_key}", root_path,
        lambda: _monthly_production_series_uncached(
            root, summary, month_limit=month_limit, serial=serial))


def _monthly_production_series_uncached(root, summary, month_limit=5, serial=None):
    """Páginas por mês calculadas do banco.

    Delta entre contadores consecutivos atribuído ao mês da leitura
    atual; mesmo instante com contadores divergentes é conflito e o
    intervalo é descartado; delta negativo não conta.
    """
    root = Path(root or app_root())
    ranked = [str(serial)] if serial else _ranked_serials(summary)
    ranked_rows = [row for row in (summary or {}).get("productionByPrinter") or []
                   if isinstance(row, dict)]
    from .storage import open_store
    with open_store(root) as store:
        records = store.list_printer_records()
        if serial:
            records = [item for item in records
                       if _serial_key(item.get("serial")) == _serial_key(serial)]
        points = store.counter_points()
    by_serial_records = {str(item.get("serial")): item for item in records}

    def output_key(record):
        serial_value = str(record.get("serial") or "")
        for row in ranked_rows:
            if _serial_key(row.get("serial")) == _serial_key(serial_value) and serial_value:
                return str(row.get("serial"))
        names = {_serial_key(record.get("name")),
                 _serial_key(record.get("shortName"))}
        for row in ranked_rows:
            if names & {_serial_key(row.get("printer")),
                        _serial_key(row.get("shortName"))} - {""}:
                return str(row.get("serial") or serial_value)
        return serial_value

    key_by_serial = {serial_value: output_key(record)
                     for serial_value, record in by_serial_records.items()}
    observations = []
    for point in points:
        if serial and _serial_key(point.get("serial")) != _serial_key(serial):
            continue
        key = key_by_serial.get(str(point.get("serial")),
                                str(point.get("serial") or ""))
        if key:
            observations.append({**point, "serial": key})
    covered = {_serial_key(item.get("serial")) for item in observations}
    partial = any(_serial_key(item) not in covered for item in ranked)
    months = sorted({month for item in observations
                     for _moment, month in [_observation_moment(item.get("collectedAt"))]
                     if month})[-max(1, int(month_limit or 5)):]
    selected = set(months)
    snapshots = {}
    for item in observations:
        serial_value = str(item.get("serial") or "")
        moment, month = _observation_moment(item.get("collectedAt"))
        counter = _counter_value(item.get("pageCounter"))
        if not serial_value or moment is None or counter is None:
            continue
        key = (serial_value, moment)
        existing = snapshots.get(key)
        if existing is None:
            snapshots[key] = {"counter": counter, "month": month,
                              "conflict": False}
        elif existing["counter"] != counter:
            existing["conflict"] = True
    by_serial = {}
    grouped = {}
    for (serial_value, moment), record in snapshots.items():
        grouped.setdefault(serial_value, []).append((moment, record))
    for serial_value, records_group in grouped.items():
        records_group.sort(key=lambda item: item[0])
        monthly = {}
        for (_prev_moment, previous), (_moment, current) in zip(
                records_group, records_group[1:]):
            if previous["conflict"] or current["conflict"]:
                continue
            delta = current["counter"] - previous["counter"]
            if delta >= 0 and current["month"] in selected:
                monthly[current["month"]] = monthly.get(current["month"], 0) + delta
        if monthly:
            by_serial[serial_value] = monthly
    return {"months": months, "valuesBySerial": by_serial,
            "partial": partial, "rankedSerials": ranked}


def _is_home_summary(value):
    keys = ("criticalItems", "alertPrinters", "productionByPrinter",
            "pagesByPrinter", "recentRecords", "tonerLevels")
    return (isinstance(value, dict)
            and isinstance(value.get("printerCount"), int)
            and value["printerCount"] >= 0
            and all(isinstance(value.get(key), list)
                    and all(isinstance(item, dict) for item in value[key])
                    for key in keys))


def get_home_payload(root=None):
    """Tudo que a home precisa numa chamada: resumo persistido, catálogo
    e série mensal agregada (sem baixar histórico inteiro)."""
    root = root or app_root()
    summary = None
    try:
        from .storage import open_store
        with open_store(root) as store:
            derived = store.get_derived_state("home_summary")
            summary = dict(derived.payload) if derived is not None else None
    except Exception:
        logging.exception("Falha ao ler resumo da home do banco")
        summary = None
    if not _is_home_summary(summary):
        # Resumo ausente/corrompido/defasado de schema: reconstrói em
        # memória a partir dos dados persistidos em vez de home vazia.
        try:
            from .home_summary import build_summary
            rebuilt = build_summary(Path(root))
            summary = rebuilt if _is_home_summary(rebuilt) else None
        except Exception:
            logging.exception("Falha ao reconstruir resumo da home")
            summary = None
    try:
        printers = get_catalog(root)["printers"]
        catalog_available = True
    except Exception:
        printers = []
        catalog_available = False
    try:
        monthly = (monthly_production_series(root, summary) if summary
                   else {"months": [], "valuesBySerial": {}, "partial": False,
                         "rankedSerials": []})
    except Exception:
        logging.exception("Falha na série mensal da home")
        monthly = {"months": [], "valuesBySerial": {}, "partial": True,
                   "rankedSerials": []}
    return {"summary": summary, "printers": printers,
            "catalogAvailable": catalog_available,
            "monthlyProduction": monthly}


# ---------------------------------------------------------------------------
# Página dedicada da impressora: detalhe derivado numa chamada só.
# A página só renderiza; identidade/status/consumíveis/produção/ECO/trocas
# saem daqui, reusando enrich_snapshot/_supply_details/série mensal/policy.
# ---------------------------------------------------------------------------

def _detail_datetime(value):
    moment, _month = _observation_moment(value)
    return moment


def _workdays(year, month, through_day=None):
    import calendar
    from datetime import date as _date
    last = calendar.monthrange(year, month)[1]
    end = min(through_day or last, last)
    return sum(1 for day in range(1, end + 1)
               if _date(year, month, day).weekday() < 5)


def _snapshot_page_counter(snapshot):
    counter = _counter_value(snapshot.get("pageCounter"))
    if counter is not None:
        return counter
    for section in ((snapshot.get("maintenance") or {}).get("sections") or []):
        if not isinstance(section, dict):
            continue
        for item in section.get("items") or []:
            if isinstance(item, dict) and item.get("dataType") == "page_counter":
                counter = _counter_value(item.get("value"))
                if counter is not None:
                    return counter
    return None


def _normalized_section_items(items):
    """Itens de seção com percentual derivado e linha de vida útil fundida."""
    normalized = []
    for item in items or []:
        if not isinstance(item, dict):
            continue
        label = str(item.get("label") or "Informação").strip()
        percentage = item.get("percentage")
        if percentage is None:
            match = re.search(r"(-?\d+(?:[.,]\d+)?)\s*%",
                              str(item.get("value") or ""))
            percentage = (float(match.group(1).replace(",", "."))
                          if match else None)
        else:
            try:
                percentage = float(percentage)
            except (TypeError, ValueError):
                percentage = None
        if percentage is not None:
            percentage = max(0.0, min(100.0, percentage))
        if (re.match(r"^(life remaining|vida útil restante|"
                     r"vida util restante)$", label, re.IGNORECASE)
                and normalized and percentage is not None):
            normalized[-1]["percentage"] = percentage
            continue
        normalized.append({
            "label": label,
            "value": item.get("value"),
            "percentage": percentage,
            "dataType": item.get("dataType"),
        })
    return normalized


def _reachability_diagnostic(snapshot, display):
    probe = snapshot.get("reachability") or {}
    parts = []
    method = probe.get("method") if isinstance(probe, dict) else None
    if method == "ping":
        parts.append("Responde ao ping, mas a interface web não respondeu")
    elif method == "tcp-refused":
        parts.append("Responde na rede, mas a porta web recusou a conexão")
    elif method == "tcp":
        parts.append("Porta web respondeu")
    elif display == "offline":
        parts.append("Sem resposta na rede (TCP e ping)")
    if snapshot.get("errorMessage"):
        parts.append(f"Coleta: {snapshot['errorMessage']}")
    return " · ".join(parts)


def _section_display_title(section, items):
    """Título de exibição da seção bruta, derivado dos itens.

    Alguns equipamentos repetem o mesmo heading para grupos distintos
    (ex.: "Replace Count" para substituições e para os dois grupos de
    encravamento); o título que a tela mostra sai do conteúdo, numa
    fonte só, sem regra por impressora. Sem grupo reconhecido, vale o
    título que o equipamento entregou (a tela traduz).
    """
    if section.get("kind") == "counters":
        return "Contadores de páginas"
    labels = " · ".join(str(item.get("label") or "") for item in items)
    if re.search(r"jam|encravament", labels, re.IGNORECASE):
        if re.search(r"\badf\b", labels, re.IGNORECASE):
            return "Encravamentos no ADF"
        return "Encravamentos de papel"
    return section.get("title") or "Manutenção"


def get_printer_detail(serial, root=None, today=None):
    """Detalhe completo de uma impressora para ``printer.html``.

    Serial ausente é 400 e inexistente é 404 (ApiError/NotFoundError);
    nunca devolve dado de outra impressora. Impressora cadastrada sem
    coleta ainda volta com seções vazias e estado offline/sem coleta.
    """
    root = Path(root or app_root())
    serial = str(serial or "").strip()
    if not serial:
        raise ApiError("Informe o número de série da impressora.",
                       code="missing_serial")
    from .history_storage import read_latest_snapshots
    from .operational_state import level_tone, normal_pattern_for
    from .policy import load_policy, policy_payload
    from .consumable_catalog import consumable_identity

    catalog = get_catalog(root)
    registered = next(
        (item for item in catalog["printers"]
         if _serial_key(item.get("serial")) == _serial_key(serial)), None)
    if registered is None:
        raise NotFoundError("Impressora não encontrada.",
                            code="printer_not_found")
    canonical_serial = str(registered.get("serial") or serial)
    policy = load_policy(root)
    snapshot = next(
        (item for item in read_latest_snapshots(root)
         if isinstance(item, dict)
         and _serial_key(item.get("serial")) == _serial_key(serial)), None)
    snapshot_present = snapshot is not None
    if snapshot is None:
        snapshot = {"serial": canonical_serial, "status": "offline",
                    "monitorStatus": "Aguardando primeira coleta",
                    "toners": [], "maintenance": {"sections": [],
                                                  "errorHistory": []}}
    pattern = normal_pattern_for(
        root, str(registered.get("manufacturer")
                  or snapshot.get("manufacturer") or ""))
    enriched = enrich_snapshot(snapshot, policy,
                               normal_status_pattern=pattern, root=root)
    display = enriched["displayStatus"]
    stale = bool(enriched.get("consumablesStale"))
    state = enriched.get("operationalState") or {}

    printer = {
        "id": registered.get("id"),
        "name": registered.get("name") or enriched.get("name") or canonical_serial,
        "shortName": registered.get("shortName") or "",
        "serial": canonical_serial,
        "model": registered.get("model") or enriched.get("model") or "",
        "manufacturer": (registered.get("manufacturer")
                         or enriched.get("manufacturer") or ""),
        "ip": registered.get("ip") or enriched.get("ip") or "",
        "assetTag": registered.get("assetTag") or enriched.get("assetTag") or "",
        "location": registered.get("location") or enriched.get("location") or "",
        "macAddress": registered.get("macAddress") or "",
        "baseUrl": registered.get("baseUrl") or enriched.get("baseUrl") or "",
        "nodeName": registered.get("nodeName") or "",
        "printerPoolId": registered.get("printerPoolId") or "",
        "printerPoolName": registered.get("printerPoolName") or "",
    }
    from .printer_profiles import (manufacturer_display_name,
                                   manufacturer_model_subtitle)
    printer["manufacturerName"] = manufacturer_display_name(
        printer["manufacturer"], root)
    printer["subtitle"] = manufacturer_model_subtitle(
        printer["manufacturer"], printer["model"], root)
    pool_id = str(printer["printerPoolId"] or "")
    pool = next((item for item in catalog.get("printerPools") or []
                 if str(item.get("id")) == pool_id), None) if pool_id else None
    members = [item for item in catalog["printers"]
               if pool_id and str(item.get("printerPoolId") or "") == pool_id]
    pool_payload = {
        "id": pool_id,
        "name": (pool or {}).get("name") or printer["printerPoolName"] or "",
        "memberCount": len(members),
    }

    # Análise (previsão) casada por identidade canônica, sem duplicar.
    from .storage import open_store as _open_store
    with _open_store(root) as _store:
        _derived = _store.get_derived_state(
            "consumables_analysis", canonical_serial)
        analysis = dict(_derived.payload) if _derived is not None else {}
    analysis_by_identity = {}
    for item in analysis.get("consumables") or []:
        if isinstance(item, dict):
            analysis_by_identity[consumable_identity(item)] = item
    catalog_by_identity = {}
    for item in registered.get("consumables") or []:
        if isinstance(item, dict):
            catalog_by_identity[consumable_identity(item)] = item

    supply_items = _supply_details(enriched)
    if not supply_items:
        # Fallback canônico: vida útil da manutenção vazia (tanque sem
        # percentual ali) não esconde consumível que a home/display
        # já conhece. Mesma identidade tipo+cor, sem duplicidade; o
        # cilindro da manutenção, quando existe, já veio acima.
        from .consumable_catalog import consumable_type_color
        for item in enriched.get("displayConsumables") or []:
            if not isinstance(item, dict) or item.get("percentage") is None:
                continue
            name = str(item.get("name") or "Consumível")
            type_, color = consumable_type_color(
                {"key": name, "name": name, "type": item.get("type"),
                 "color": item.get("color")})
            supply_items.append({
                "name": name, "percentage": item["percentage"],
                "source": item.get("source") or "home",
                "type": type_, "color": color})
    consumables = []
    for item in supply_items:
        identity = consumable_identity(
            {"key": item["name"], "name": item["name"],
             "type": item.get("type"), "color": item.get("color"),
             "source": item.get("source")})
        monitored = catalog_by_identity.get(identity) or {}
        forecast_item = analysis_by_identity.get(identity) or {}
        forecast = None
        if forecast_item:
            average_cycle = forecast_item.get("averagePagesPerCycle")
            remaining_pages = None
            try:
                if average_cycle:
                    remaining_pages = (float(average_cycle)
                                       * item["percentage"] / 100)
            except (TypeError, ValueError):
                remaining_pages = None
            forecast = {
                "estimatedReplacementDate":
                    forecast_item.get("estimatedReplacementDate"),
                "estimatedWorkdaysRemaining":
                    forecast_item.get("estimatedWorkdaysRemaining"),
                "remainingPages": remaining_pages,
                "stockAvailable": forecast_item.get("stockAvailable"),
                "procurementStatus": forecast_item.get("procurementStatus"),
            }
            if not any(value is not None for value in forecast.values()):
                forecast = None
        consumables.append({
            **item,
            "key": monitored.get("key"),
            "type": monitored.get("type") or item.get("type"),
            "color": monitored.get("color") or item.get("color"),
            "stale": stale,
            "tone": "muted" if stale else level_tone(item["percentage"], policy),
            "forecast": forecast,
        })

    page_counter = _snapshot_page_counter(enriched)

    # Produção mensal daquela impressora, mesma regra da home.
    from datetime import datetime as _datetime
    today = today or _datetime.now().astimezone().date()
    try:
        monthly = monthly_production_series(
            root,
            {"productionByPrinter": [{
                "printer": printer["name"], "serial": canonical_serial,
                "pages": 1}]},
            month_limit=7, serial=canonical_serial)
    except Exception:
        logging.exception("Falha na série mensal da impressora")
        monthly = {"months": [], "valuesBySerial": {}, "partial": True}
    values = {}
    for key, month_values in (monthly.get("valuesBySerial") or {}).items():
        if _serial_key(key) == _serial_key(canonical_serial):
            values = month_values or {}
            break
    months = [{"month": month, "pages": values.get(month)}
              for month in monthly.get("months") or []]
    current_month = f"{today.year:04d}-{today.month:02d}"
    current_pages = values.get(current_month)
    if current_pages is None and current_month in (monthly.get("months") or []):
        current_pages = 0
    elapsed_workdays = _workdays(today.year, today.month, today.day)
    pages_per_workday = (current_pages / elapsed_workdays
                         if current_pages is not None and elapsed_workdays
                         else None)
    production = {
        "months": months,
        "totalPages": sum(value for value in values.values()
                          if isinstance(value, (int, float))),
        "currentMonth": current_month,
        "currentMonthPages": current_pages,
        "pagesPerWorkday": pages_per_workday,
        "partial": bool(monthly.get("partial")),
    }

    factors = policy.eco_factors
    eco_pages = page_counter or 0
    trees_eq = eco_pages * factors["treesPerPage"]
    eco = {
        "pages": page_counter,
        "treesEq": trees_eq if page_counter is not None else None,
        "paperCost": (eco_pages * factors["paperCostPerPage"]
                      if page_counter is not None else None),
        "waterLiters": (eco_pages * factors["waterLitersPerPage"]
                        if page_counter is not None else None),
        "co2Kg": (eco_pages * factors["co2KgPerPage"]
                  if page_counter is not None else None),
        "forest": policy.eco_forest_state(1, trees_eq),
        "regional": policy.regional,
    }

    # Trocas recentes do banco.
    from .storage import open_store as _open_store_events
    with _open_store_events(root) as _store:
        _row = _store.get_printer_by_serial(canonical_serial)
        _events = _store.events_for(_row.id) if _row is not None else []
    seen_events = set()
    replacements = []
    for event in _events:
        if not isinstance(event, dict):
            continue
        if event.get("serial") and _serial_key(event["serial"]) != _serial_key(serial):
            continue
        event_id = str(event.get("eventId") or "")
        if event_id and event_id in seen_events:
            continue
        seen_events.add(event_id)
        replacements.append({
            "eventId": event.get("eventId"),
            "consumable": (event.get("consumableName")
                           or event.get("consumableKey") or "Consumível"),
            "consumableKey": event.get("consumableKey"),
            "date": event.get("detectedAt") or None,
            "registeredAt": event.get("registeredAt"),
            "dateStatus": event.get("dateStatus")
            or ("known" if event.get("detectedAt") else "unknown"),
            "manualEntry": bool(event.get("manualEntry")
                                or event.get("type") == "replacement_registered"),
            "pageCounter": event.get("pageCounter"),
            "pagesSincePreviousReplacement":
                event.get("pagesSincePreviousReplacement"),
            "pagesCycleStatus": event.get("pagesCycleStatus"),
        })

    def _replacement_sort_key(event):
        moment = (_detail_datetime(event.get("date"))
                  or _detail_datetime(event.get("registeredAt")))
        return moment.timestamp() if moment else 0

    replacements.sort(key=_replacement_sort_key, reverse=True)
    replacements = replacements[:8]

    counter_sections = []
    maintenance_sections = []
    for section in ((enriched.get("maintenance") or {}).get("sections") or []):
        if not isinstance(section, dict):
            continue
        kind = section.get("kind") or "other"
        if kind == "consumables":
            continue  # já virou card de consumíveis, sem duplicar
        items = _normalized_section_items(section.get("items"))
        if kind == "counters":
            for item in items:
                value = _counter_value(item.get("value"))
                item["numericValue"] = value
                item["sharePercent"] = (
                    max(0.0, min(100.0, value / page_counter * 100))
                    if value is not None and page_counter else None)
            counter_sections.append({
                "title": section.get("title") or "Contadores de páginas",
                "displayTitle": _section_display_title(section, items),
                "kind": kind, "items": items})
        else:
            maintenance_sections.append({
                "title": section.get("title") or "Manutenção",
                "displayTitle": _section_display_title(section, items),
                "kind": kind, "items": items})

    errors = [item for item in
              ((enriched.get("maintenance") or {}).get("errorHistory") or [])
              if isinstance(item, dict)]
    error_columns = []
    for error in errors:
        for key in error:
            if key not in error_columns:
                error_columns.append(key)

    alert_messages = []
    if state.get("monitorAlert") and enriched.get("monitorStatus"):
        alert_messages.append(
            f"Alerta: {str(enriched['monitorStatus']).strip()}")
    for item in state.get("lowSupplies") or []:
        alert_messages.append(
            f"Alerta: {item.get('name')} em {item.get('percentage'):g}%")
    for item in state.get("emptySupplies") or []:
        alert_messages.append(f"{item.get('name')} esgotado")

    diagnostic = _reachability_diagnostic(enriched, display)
    if not snapshot_present:
        diagnostic = "Ainda não há coleta registrada para esta impressora."

    return {
        "printer": printer,
        "status": {
            "displayStatus": display,
            "tone": enriched.get("tone"),
            "monitorStatus": enriched.get("monitorStatus"),
            "monitorAlert": bool(state.get("monitorAlert")),
            "lastUpdate": enriched.get("lastUpdate"),
            "lastSuccessAt": (enriched.get("lastSuccessAt")
                              or enriched.get("consumablesStaleSince")),
            "stale": stale,
            "staleSince": enriched.get("consumablesStaleSince"),
            "diagnostic": diagnostic,
            "alertMessages": list(dict.fromkeys(alert_messages)),
            "errorMessage": enriched.get("errorMessage"),
            "maintenanceError": enriched.get("maintenanceError"),
            "snapshotPresent": snapshot_present,
        },
        "kpis": {
            "pageCounter": page_counter,
            "pagesThisMonth": current_pages,
            "pagesPerWorkday": pages_per_workday,
            "pool": pool_payload,
            "assetTag": printer["assetTag"],
            "location": printer["location"],
        },
        "consumables": consumables,
        "production": production,
        "eco": eco,
        "replacements": replacements,
        "counterSections": counter_sections,
        "maintenanceSections": maintenance_sections,
        "errorHistory": {
            "columns": error_columns,
            "rows": errors[:10],
            "total": len(errors),
        },
        "policy": policy_payload(policy),
    }


# ---------------------------------------------------------------------------
# Relatórios/ECO/estoque detalhados (v5): agregados e paginação no servidor.
# A página de Consumíveis não baixa mais o histórico inteiro.
# ---------------------------------------------------------------------------

def _report_catalogs(store):
    catalogs = store.report_catalogs()
    snapshots = []
    for record in store.list_printer_records():
        serial = str(record.get("serial") or "")
        derived = store.get_derived_state("printer_snapshot", serial)
        if derived is not None and isinstance(derived.payload, dict):
            snapshots.append(dict(derived.payload))
        else:
            snapshots.append({
                "serial": serial,
                "name": record.get("name") or serial,
                "model": record.get("model") or "",
                "location": record.get("location") or "",
                "pageCounter": None,
            })
    average_prices = {}
    for record in store.list_printer_records():
        serial = str(record.get("serial") or "")
        derived = store.get_derived_state("consumables_analysis", serial)
        if derived is None or not isinstance(derived.payload, dict):
            continue
        for item in derived.payload.get("consumables") or []:
            if not isinstance(item, dict):
                continue
            price = item.get("averagePrice")
            if isinstance(price, (int, float)) and price > 0 and item.get("key"):
                average_prices[f"{serial}|{item['key']}"] = price
    return catalogs, snapshots, average_prices


def _monthly_pages_all(store):
    """Delta mensal por impressora, mesma regra dos relatórios."""
    return _cached_aggregate(
        "monthly_pages_all", Path(store.path).parent.parent,
        lambda: _monthly_pages_all_uncached(store))


def _monthly_pages_all_uncached(store):
    points = store.counter_points()
    grouped = {}
    seen = {}
    for point in points:
        serial = str(point.get("serial") or "")
        stamp = str(point.get("collectedAt") or "")
        counter = _counter_value(point.get("pageCounter"))
        if not serial or not stamp or counter is None:
            continue
        key = (serial, stamp)
        if key in seen:
            continue
        seen[key] = counter
        grouped.setdefault(serial, []).append((stamp, counter))
    result = {}
    for serial, records in grouped.items():
        records.sort()
        months = {}
        for (_prev_stamp, previous), (stamp, current) in zip(records, records[1:]):
            delta = current - previous
            month = stamp[:7]
            if delta >= 0 and len(month) == 7:
                months[month] = months.get(month, 0) + delta
        if months:
            result[serial] = months
    return result


def _tracked_pairs(store):
    pairs = []
    for record in store.list_printer_records():
        printer = store.get_printer_by_serial(str(record.get("serial") or ""))
        if printer is None:
            continue
        for tracked in store.tracked_consumables(printer.id):
            row = store.connection.execute(
                "SELECT MIN(collected_at), MAX(collected_at) FROM observation "
                "WHERE printer_id = ? AND consumable_key = ?",
                (printer.id, tracked.get("key"))).fetchone()
            pairs.append({
                "serial": record.get("serial"),
                "printerName": record.get("name") or record.get("serial"),
                "key": tracked.get("key"),
                "name": tracked.get("name") or tracked.get("key"),
                "firstAt": row[0] if row else None,
                "lastAt": row[1] if row else None,
            })
    return pairs


def _daily_pages_all(store):
    return _cached_aggregate(
        "daily_pages_all", Path(store.path).parent.parent,
        lambda: _daily_pages_all_uncached(store))


def _daily_pages_all_uncached(store):
    points = store.counter_points()
    grouped = {}
    seen = {}
    for point in points:
        serial = str(point.get("serial") or "")
        stamp = str(point.get("collectedAt") or "")
        counter = _counter_value(point.get("pageCounter"))
        if not serial or not stamp or counter is None:
            continue
        key = (serial, stamp)
        if key in seen:
            continue
        seen[key] = counter
        grouped.setdefault(serial, []).append((stamp, counter))
    result = {}
    latest = {}
    for serial, records in grouped.items():
        records.sort()
        latest[serial] = records[-1][1]
        days = {}
        for (_prev_stamp, previous), (stamp, current) in zip(records, records[1:]):
            delta = current - previous
            day = stamp[:10]
            if delta >= 0 and len(day) == 10:
                days[day] = days.get(day, 0) + delta
        if days:
            result[serial] = days
    return result, latest


def get_consumables_report(root=None):
    root = Path(root or app_root())
    from .storage import open_store
    with open_store(root) as store:
        catalogs, snapshots, average_prices = _report_catalogs(store)
        events = []
        seen = set()
        for record in store.list_printer_records():
            printer = store.get_printer_by_serial(str(record.get("serial") or ""))
            if printer is None:
                continue
            for event in store.events_for(printer.id):
                event_id = str(event.get("eventId") or "")
                if event_id and event_id in seen:
                    continue
                seen.add(event_id)
                item = dict(event)
                item.setdefault("serial", record.get("serial"))
                item.setdefault("printerName",
                                record.get("name") or record.get("serial"))
                events.append(item)
        counts = store.counts()
        return {
            "storageBackend": "sqlite",
            "printers": catalogs["printers"],
            "supplies": catalogs["supplies"],
            "snapshots": snapshots,
            "averagePrices": average_prices,
            "events": events,
            "monthlyPagesByPrinter": _monthly_pages_all(store),
            "dailyPagesByPrinter": _daily_pages_all(store)[0],
            "latestCounters": _daily_pages_all(store)[1],
            "trackedPairs": _tracked_pairs(store),
            "observationCount": counts.get("observation", 0),
            "eventCount": counts.get("replacement_event", 0),
        }


def _observation_where(params):
    clauses = []
    values = []
    serial = str(params.get("serial") or "").strip()
    supply = str(params.get("supply") or "").strip()
    date_from = str(params.get("from") or "").strip()
    date_to = str(params.get("to") or "").strip()
    search = str(params.get("search") or "").strip()
    if serial:
        clauses.append("p.serial = ?")
        values.append(serial)
    if supply:
        clauses.append("o.consumable_key = ?")
        values.append(supply)
    if date_from:
        clauses.append("substr(o.collected_at, 1, 10) >= ?")
        values.append(date_from[:10])
    if date_to:
        clauses.append("substr(o.collected_at, 1, 10) <= ?")
        values.append(date_to[:10])
    if search:
        like = f"%{search}%"
        clauses.append(
            "(p.serial LIKE ? OR p.name LIKE ? OR o.consumable_key LIKE ? "
            "OR o.extra_json LIKE ? OR o.collected_at LIKE ?)")
        values.extend([like] * 5)
    return clauses, values


def _condition_clause(condition):
    column = str(condition.get("column") or "")
    operator = str(condition.get("operator") or "contains")
    value = str(condition.get("value") or "").strip()
    if not value:
        return None, []
    fields = {
        "Data": "o.collected_at",
        "Equipamento": "COALESCE(json_extract(o.extra_json, '$.printerName'), p.name, p.serial)",
        "Suprimento": "COALESCE(json_extract(o.extra_json, '$.name'), o.consumable_key)",
        "Nível": "o.level",
        "Contador de páginas": "o.page_counter",
    }
    field = fields.get(column)
    if field is None:
        return None, []
    numeric = column in {"Nível", "Contador de páginas"}
    if numeric:
        match = re.search(r"-?\d+(?:[.,]\d+)?", value)
        if not match:
            return "1 = 0", []
        number = float(match.group(0).replace(",", "."))
        operators = {"eq": "=", "neq": "!=", "gt": ">", "gte": ">=",
                     "lt": "<", "lte": "<=", "contains": "=", "starts": "="}
        sql_operator = operators.get(operator, "=")
        return f"{field} {sql_operator} ?", [number]
    if operator == "eq":
        return f"LOWER({field}) = LOWER(?)", [value]
    if operator == "neq":
        return f"LOWER({field}) != LOWER(?)", [value]
    if operator == "starts":
        return f"LOWER({field}) LIKE LOWER(?)", [f"{value}%"]
    if operator in {"gt", "gte", "lt", "lte"}:
        sql_operator = {"gt": ">", "gte": ">=", "lt": "<", "lte": "<="}[operator]
        return f"{field} {sql_operator} ?", [value]
    return f"LOWER({field}) LIKE LOWER(?)", [f"%{value}%"]


def get_consumables_observations(params=None, root=None):
    root = Path(root or app_root())
    params = params or {}
    try:
        page = max(1, int(params.get("page") or 1))
    except (TypeError, ValueError):
        page = 1
    try:
        page_size = min(200, max(1, int(params.get("pageSize") or 20)))
    except (TypeError, ValueError):
        page_size = 20
    clauses, values = _observation_where(params)
    conditions = params.get("conditions") or []
    if isinstance(conditions, str):
        try:
            conditions = json.loads(conditions)
        except ValueError:
            conditions = []
    for condition in conditions if isinstance(conditions, list) else []:
        if not isinstance(condition, dict):
            continue
        clause, clause_values = _condition_clause(condition)
        if clause:
            clauses.append(clause)
            values.extend(clause_values)
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    from .storage import open_store
    with open_store(root) as store:
        conn = store.connection
        total = conn.execute(
            f"SELECT COUNT(*) FROM observation o "
            f"JOIN printer p ON p.id = o.printer_id {where}", values).fetchone()[0]
        rows = conn.execute(
            f"SELECT p.serial, p.name, o.consumable_key, o.collected_at, "
            f"o.level, o.page_counter, o.extra_json "
            f"FROM observation o JOIN printer p ON p.id = o.printer_id {where} "
            f"ORDER BY o.collected_at DESC, o.id DESC LIMIT ? OFFSET ?",
            (*values, page_size, (page - 1) * page_size)).fetchall()
    items = []
    for serial, printer_name, key, collected_at, level, counter, extra_json in rows:
        try:
            extra = json.loads(extra_json or "{}")
        except ValueError:
            extra = {}
        items.append({
            "serial": serial,
            "printerName": extra.get("printerName") or printer_name or serial,
            "key": key,
            "consumableKey": key,
            "name": extra.get("name") or key,
            "collectedAt": collected_at,
            "level": level,
            "pageCounter": counter,
        })
    return {"items": items, "total": int(total), "page": page,
            "pageSize": page_size}


def get_eco_payload(root=None):
    root = Path(root or app_root())
    from .policy import load_policy, policy_payload
    from .storage import open_store
    policy = load_policy(root)
    with open_store(root) as store:
        catalogs, snapshots, _prices = _report_catalogs(store)
        monthly = _monthly_pages_all(store)
        daily, _latest_daily = _daily_pages_all(store)
        points = store.counter_points()
    latest = {}
    for point in points:
        serial = str(point.get("serial") or "")
        stamp = str(point.get("collectedAt") or "")
        counter = _counter_value(point.get("pageCounter"))
        if serial and counter is not None:
            if serial not in latest or stamp >= latest[serial][0]:
                latest[serial] = (stamp, counter)
    snapshot_counters = {}
    for snapshot in snapshots:
        serial = str(snapshot.get("serial") or "")
        counter = _snapshot_page_counter(snapshot)
        if serial and counter is not None:
            snapshot_counters[serial] = counter
    printers = []
    # ECO é da frota atual: impressora removida (soft delete, histórico
    # preservado) não aparece aqui, igual às outras telas.
    for item in catalogs["printers"]:
        if not item.get("active", True):
            continue
        serial = str(item.get("serial") or "")
        counter = snapshot_counters.get(serial)
        if counter is None and serial in latest:
            counter = latest[serial][1]
        printers.append({
            "serial": serial,
            "name": item.get("name") or serial,
            "active": bool(item.get("active", True)),
            "pageCounter": counter,
            "monthlyPages": monthly.get(serial, {}),
            "dailyPages": daily.get(serial, {}),
        })
    return {
        "storageBackend": "sqlite",
        "printers": printers,
        "policy": policy_payload(policy),
        "regional": policy.regional,
        "ecoFactors": policy.eco_factors,
        "ecoComparisons": policy.eco_comparisons,
        "ecoForest": policy.eco_forest_state(
            len(printers),
            sum(item["pageCounter"] or 0 for item in printers)
            * policy.eco_factors["treesPerPage"]),
    }


def get_stock_detail(root=None):
    """Pools/compras/análise enriquecidos para a página de Consumíveis."""
    root = Path(root or app_root())
    from .inventory_storage import load_pools
    from .storage import open_store
    pools = load_pools(root)
    purchases = []
    for pool in pools:
        for item in pool.get("purchases", []):
            purchases.append({
                **item,
                "poolId": pool.get("poolId"),
                "poolRef": pool.get("poolId"),
                "path": pool.get("path"),
                "poolName": pool.get("consumableName"),
                "consumableKey": pool.get("consumableKey"),
                "consumableName": pool.get("consumableName"),
                "brand": item.get("brand") or pool.get("brand"),
                "model": item.get("model") or pool.get("model"),
                "compatiblePrinterModels": pool.get("compatiblePrinterModels", []),
                "allocationType": pool.get("allocationType", "shared"),
                "stockScopeType": pool.get(
                    "stockScopeType", pool.get("allocationType", "shared")),
                "targetPrinterPoolId": pool.get("targetPrinterPoolId", ""),
                "targetPrinterPoolName": pool.get("targetPrinterPoolName", ""),
                "targetPrinterSerial": pool.get("targetPrinterSerial", ""),
                "targetPrinterModel": pool.get("targetPrinterModel", ""),
            })
    analysis = {}
    unavailable = []
    catalog = get_catalog(root)
    with open_store(root) as store:
        for printer in catalog.get("printers") or []:
            serial = str(printer.get("serial") or "")
            derived = store.get_derived_state("consumables_analysis", serial)
            if derived is None or not isinstance(derived.payload, dict) \
                    or not isinstance(derived.payload.get("consumables"), list):
                unavailable.append(serial)
                continue
            analysis[serial] = dict(derived.payload)
    return {"pools": pools, "purchases": purchases, "analysis": analysis,
            "analysisUnavailable": unavailable}


def _csv_cell(value):
    text = "" if value is None else str(value)
    return '"' + text.replace('"', '""') + '"' if any(
        char in text for char in ';"\n\r') else text


def consumables_export_csv(params=None, root=None):
    """CSV de consumíveis gerado no backend, com escopo/métrica.

    Corrige a divergência antiga: em ``cyclePages`` o gasto estimado
    não é preço × páginas; gasto só entra em ``cost`` (preço médio do
    evento) e em eventos quando houver preço médio conhecido.
    """
    root = Path(root or app_root())
    params = params or {}
    metric = str(params.get("metric") or "both")
    date_from = str(params.get("from") or "")[:10]
    date_to = str(params.get("to") or "")[:10]

    def _set_param(name):
        raw = params.get(name) or []
        if isinstance(raw, str):
            return {item for item in raw.split(",") if item}
        return {str(item) for item in raw if item}

    printers = _set_param("printers")
    supplies = _set_param("supplies")
    report = get_consumables_report(root)
    average_prices = report.get("averagePrices") or {}
    headers = [
        "tipo", "data", "equipamento", "serial", "consumivel",
        "nivel_anterior", "nivel_atual", "contador_na_troca",
        "contador_base", "paginas_ciclo", "status_ciclo",
        "fonte_calculo", "referencia", "valor_relatorio",
        "preco_medio_unitario", "gasto_estimado"]
    lines = [";".join(headers)]

    def in_scope(serial, key, stamp):
        if printers and str(serial) not in printers:
            return False
        if supplies and str(key) not in supplies:
            return False
        day = str(stamp or "")[:10]
        if date_from or date_to:
            if not day:
                return False
            if date_from and day < date_from:
                return False
            if date_to and day > date_to:
                return False
        return True

    if metric in {"both", "events", "cyclePages", "cost"}:
        for event in report.get("events") or []:
            serial = str(event.get("serial") or "")
            key = str(event.get("consumableKey") or event.get("key") or "")
            stamp = event.get("detectedAt") or ""
            if not in_scope(serial, key, stamp):
                continue
            price = average_prices.get(f"{serial}|{key}")
            pages = event.get("pagesSincePreviousReplacement")
            if metric == "cyclePages":
                if event.get("pagesCycleStatus") != "complete":
                    continue
                try:
                    value = float(pages)
                except (TypeError, ValueError):
                    continue
                if value < 0:
                    continue
                expense = ""
            elif metric == "cost":
                if not isinstance(price, (int, float)) or price <= 0:
                    continue
                value = 1
                expense = price
            else:
                value = 1
                expense = price if isinstance(price, (int, float)) else ""
            lines.append(";".join(_csv_cell(item) for item in [
                "troca", stamp, event.get("printerName") or serial, serial,
                event.get("consumableName") or key,
                event.get("previousLevel"), event.get("currentLevel"),
                event.get("pageCounter"), event.get("pagesBaseline"),
                pages, event.get("pagesCycleStatus"),
                event.get("pagesCalculationSource"),
                event.get("previousReplacementEventId") or "",
                value, price if isinstance(price, (int, float)) else "",
                expense]))
    if metric in {"both", "observations"}:
        from .storage import open_store
        clauses = []
        values = []
        if printers:
            clauses.append(
                f"p.serial IN ({','.join('?' * len(printers))})")
            values.extend(sorted(printers))
        if supplies:
            clauses.append(
                f"o.consumable_key IN ({','.join('?' * len(supplies))})")
            values.extend(sorted(supplies))
        if date_from:
            clauses.append("substr(o.collected_at, 1, 10) >= ?")
            values.append(date_from)
        if date_to:
            clauses.append("substr(o.collected_at, 1, 10) <= ?")
            values.append(date_to)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with open_store(root) as store:
            rows = store.connection.execute(
                f"SELECT p.serial, p.name, o.consumable_key, o.collected_at, "
                f"o.level, o.page_counter, o.extra_json FROM observation o "
                f"JOIN printer p ON p.id = o.printer_id {where} "
                f"ORDER BY o.collected_at, o.id", values).fetchall()
        for serial, name, key, stamp, level, counter, extra_json in rows:
            try:
                extra = json.loads(extra_json or "{}")
            except ValueError:
                extra = {}
            lines.append(";".join(_csv_cell(item) for item in [
                "leitura", stamp, extra.get("printerName") or name or serial,
                serial, extra.get("name") or key, "", level, counter,
                "", "", "", "", "", level, "", ""]))
    if metric == "pages":
        monthly = report.get("monthlyPagesByPrinter") or {}
        names = {str(item.get("serial")): item.get("name")
                 for item in report.get("printers") or []}
        for serial in sorted(monthly):
            if printers and serial not in printers:
                continue
            for month in sorted(monthly[serial]):
                day = f"{month}-01"
                if date_from and month < date_from[:7]:
                    continue
                if date_to and month > date_to[:7]:
                    continue
                lines.append(";".join(_csv_cell(item) for item in [
                    "paginas", day, names.get(serial) or serial, serial,
                    "", "", "", "", "", monthly[serial][month], "", "", "",
                    monthly[serial][month], "", ""]))
    return "\n".join(lines) + "\n"
