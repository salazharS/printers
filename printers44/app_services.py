"""Serviços de aplicação consumidos pelas rotas (Fase 5).

Catálogo, estoque, cadastro de compra, remoção e agregações de tela
(home/status/séries mensais) calculadas no backend. As rotas HTTP só
traduzem pedido/resposta; regra e agregação moram aqui (ou no domínio).
"""

import json
import logging
import os
from pathlib import Path

from .app_config import app_root, write_json_atomic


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
    result = []
    for printer in printers:
        consumables = monitored_consumables(root, printer)
        result.append({
            "id": printer.get("id"), "name": printer.get("name"), "shortName": printer.get("shortName", ""), "serial": printer.get("serial"),
            "model": printer.get("model"), "manufacturer": printer.get("manufacturer", ""), "ip": printer.get("ip"),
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


def remove_printer(serial, root=None):
    """Retira a impressora da frota ativa e dos painéis, preservando seus arquivos históricos."""
    from .history_storage import _storage_lock
    root = Path(root or app_root()).resolve()
    serial = str(serial or "").strip()
    if not serial:
        raise ValueError("Informe o número de série da impressora.")
    inventory_path = root / "config" / "printer_data.json"
    index_path = root / "data" / "history" / "index.json"
    if not inventory_path.is_file():
        raise ValueError("O inventário de impressoras não foi encontrado.")
    inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
    index = json.loads(index_path.read_text(encoding="utf-8")) if index_path.is_file() else {"printers": []}
    match = next((p for p in inventory if str(p.get("serial") or "").casefold() == serial.casefold()), None)
    index_match = next((p for p in index.get("printers", []) if str(p.get("serial") or "").casefold() == serial.casefold()), None)
    if match is None and index_match is None:
        raise ValueError("Impressora não encontrada no inventário nem no painel de histórico.")
    name = (match or index_match).get("name") or serial
    with _storage_lock(str(root / "data" / "history")):
        inventory = json.loads(inventory_path.read_text(encoding="utf-8"))
        inventory = [p for p in inventory if str(p.get("serial") or "").casefold() != serial.casefold()]
        write_json_atomic(str(inventory_path), inventory)
        from .printer_pools import refresh_pool_members
        refresh_pool_members(root, inventory)
        if index_path.is_file():
            index = json.loads(index_path.read_text(encoding="utf-8"))
            index["printers"] = [p for p in index.get("printers", []) if str(p.get("serial") or "").casefold() != serial.casefold()]
            write_json_atomic(str(index_path), index)
    from .home_summary import write_summary
    write_summary(str(root))
    return {"removed": True, "name": name, "historyPreserved": True, "wasInActiveInventory": match is not None}


# ---------------------------------------------------------------------------
# Fase 5: taxonomia de erros, estado de exibição e agregações de tela.
# A tela renderiza o que vem daqui; não recalcula delta/conflito/status.
# ---------------------------------------------------------------------------

import re
from datetime import datetime

from .app_config import read_json


class ApiError(ValueError):
    """Erro de validação com código estável para a tela distinguir."""

    kind = "validation"
    status = 400

    def __init__(self, message, code="validation_error"):
        super().__init__(message)
        self.code = code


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


def _supply_levels(snapshot):
    """Níveis (nome, percentual) do retrato: toners + manutenção.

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
        entry = (name, max(0.0, min(100.0, number)))
        if identity in positions:
            # Cilindro da manutenção manda sobre o da home; os demais
            # suprimentos mantêm a fonte declarada (toners primeiro).
            if identity[0] == "drum" and source == "maintenance":
                cleaned[positions[identity]] = entry
            continue
        positions[identity] = len(cleaned)
        cleaned.append(entry)
    return cleaned


def display_status(snapshot):
    """Estado de exibição único (online|alerta|error|offline).

    Mesma semântica que a tela calculava: erro de coleta ou consumível
    esgotado é error; monitor/alerta de nível é alerta. Calculado uma
    vez aqui; o frontend só renderiza ``displayStatus``/``tone``.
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
        return "error"
    monitor_alert = state.get("monitorAlert", snapshot.get("monitorAlert"))
    if status == "alerta" or monitor_alert or state.get("lowSupplies"):
        return "alerta"
    return "online"


_DISPLAY_TONES = {"online": "ok", "alerta": "alert", "error": "danger",
                  "offline": "muted"}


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
        printers.append(enriched)
    counts = {"total": len(printers), "online": 0, "alerta": 0,
              "error": 0, "offline": 0}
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


def _read_history_json(path):
    """Mesma tolerância do navegador em Relatórios: BOM/latin-1 legado
    não pode zerar a série da home enquanto a outra tela lê o arquivo."""
    try:
        raw = Path(path).read_bytes()
    except (OSError, TypeError, ValueError):
        return None
    for encoding in ("utf-8-sig", "latin-1"):
        try:
            return json.loads(raw.decode(encoding))
        except (UnicodeDecodeError, ValueError):
            continue
    return None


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


def _history_reading_path(history_root, relative):
    """Caminho de leitura do índice, tolerando separador/prefixo legado."""
    text = str(relative or "").replace("\\", "/").strip("/")
    for prefix in ("data/history/", "history/"):
        if text.startswith(prefix):
            text = text[len(prefix):]
            break
    parts = [part for part in text.split("/") if part not in ("", ".", "..")]
    return history_root.joinpath(*parts) if parts else None


def monthly_production_series(root, summary):
    """Páginas por mês das impressoras do ranking, calculadas aqui.

    Mesma regra que a home aplicava no navegador: delta entre contadores
    consecutivos atribuído ao mês da leitura atual; mesmo instante com
    contadores divergentes é conflito e o intervalo é descartado;
    delta negativo (reset) não conta. Meses: últimos 5 com coleta.
    """
    root = Path(root or app_root())
    ranked = _ranked_serials(summary)
    # Mesma fonte de Relatórios: TODAS as impressoras do índice do
    # histórico. Antes a home só lia as do ranking casando serial exato
    # com o índice; qualquer divergência (resumo defasado, serial
    # recadastrado) zerava o gráfico mesmo com histórico desde setembro.
    ranked_rows = [row for row in (summary or {}).get("productionByPrinter") or []
                   if isinstance(row, dict)]
    history_root = root / "data" / "history"
    index = _read_history_json(history_root / "index.json")
    index_printers = [item for item in (index.get("printers") or [])
                      if isinstance(item, dict)] if isinstance(index, dict) else []
    partial = False
    observations = []

    def collect(serial, paths, mark_partial=True):
        nonlocal partial
        found = 0
        for path in paths:
            payload = _read_history_json(path) if path else None
            if not isinstance(payload, dict) or not isinstance(payload.get("observations"), list):
                if mark_partial:
                    partial = True
                logging.warning("Série mensal: leitura indisponível em %s", path)
                continue
            found += 1
            for item in payload["observations"]:
                if isinstance(item, dict):
                    observations.append({**item, "serial": serial})
        return found

    def output_key(printer):
        """Chave que a home procura: serial do ranking quando casa por
        serial ou por nome; senão o serial do índice (Relatórios)."""
        serial = str(printer.get("serial") or "")
        for row in ranked_rows:
            if _serial_key(row.get("serial")) == _serial_key(serial) and serial:
                return str(row.get("serial"))
        names = {_serial_key(printer.get("name")), _serial_key(printer.get("shortName"))}
        for row in ranked_rows:
            if names & {_serial_key(row.get("printer")), _serial_key(row.get("shortName"))} - {""}:
                return str(row.get("serial") or serial)
        return serial

    covered = set()
    for printer in index_printers:
        key = output_key(printer)
        if not key:
            continue
        covered.add(_serial_key(key))
        files = [item.get("file") for item in printer.get("consumables") or []
                 if isinstance(item, dict) and item.get("file")]
        if files:
            read = collect(key, [_history_reading_path(history_root, f) for f in files],
                           mark_partial=False)
            if read:
                if read < len(files) and _serial_key(key) in {_serial_key(r) for r in ranked}:
                    partial = True
                continue
        if _serial_key(key) in {_serial_key(r) for r in ranked}:
            partial = True
        logging.warning("Série mensal: sem leituras para uma impressora do índice")
    # Ranking sem correspondente no índice: fallback varrendo
    # printers/*/readings casando serial pelo printer.json/pasta.
    for serial in ranked:
        if _serial_key(serial) in covered:
            continue
        fallback_paths = []
        printers_dir = history_root / "printers"
        if printers_dir.is_dir():
            for folder in sorted(printers_dir.iterdir()):
                if not folder.is_dir():
                    continue
                metadata = _read_history_json(folder / "printer.json")
                folder_serial = metadata.get("serial") if isinstance(metadata, dict) else None
                if _serial_key(folder_serial or folder.name) != _serial_key(serial):
                    continue
                readings = folder / "readings"
                if readings.is_dir():
                    fallback_paths = sorted(readings.glob("*.json"))
                break
        if fallback_paths and collect(serial, fallback_paths):
            continue
        partial = True
        logging.warning("Série mensal: sem leituras para uma impressora do ranking")
    if not index_printers and not observations:
        partial = True
    months = sorted({month for item in observations
                     for _moment, month in [_observation_moment(item.get("collectedAt"))]
                     if month})[-5:]
    selected = set(months)
    snapshots = {}
    for item in observations:
        serial = str(item.get("serial") or "")
        moment, month = _observation_moment(item.get("collectedAt"))
        counter = _counter_value(item.get("pageCounter"))
        if not serial or moment is None or counter is None:
            continue
        key = (serial, moment)
        existing = snapshots.get(key)
        if existing is None:
            snapshots[key] = {"counter": counter, "month": month,
                              "conflict": False}
        elif existing["counter"] != counter:
            existing["conflict"] = True
    by_serial = {}
    grouped = {}
    for (serial, moment), record in snapshots.items():
        grouped.setdefault(serial, []).append((moment, record))
    for serial, records in grouped.items():
        records.sort(key=lambda item: item[0])
        monthly = {}
        for (_prev_moment, previous), (_moment, current) in zip(records, records[1:]):
            if previous["conflict"] or current["conflict"]:
                continue
            delta = current["counter"] - previous["counter"]
            if delta >= 0 and current["month"] in selected:
                monthly[current["month"]] = monthly.get(current["month"], 0) + delta
        if monthly:
            by_serial[serial] = monthly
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
    summary = read_json(os.path.join(str(root), "data", "home_summary.json"), None)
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
