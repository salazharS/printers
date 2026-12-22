"""Estado operacional único, calculado uma vez no backend (Fase 3).

Entradas são dado: estados normais vêm do perfil
(``home.normalMonitorStatusPattern``) e limiares/exceções da ``Policy``.
Coletor grava o resultado no snapshot (``operationalState``); home/resumo
consome esse campo e só recalcula para snapshot antigo sem o campo.
Frontend renderiza o estado resultante, sem limiar nem lista de estados.
"""

from __future__ import annotations

import re

from .consumable_catalog import consumable_type
from .policy import default_policy
from .seeds import initial_profile_seed


def _seed_normal_pattern():
    profile = initial_profile_seed() or {}
    home = (profile.get("selectors") or {}).get("home") or {}
    return home.get("normalMonitorStatusPattern")


def normal_pattern_for(root, profile_id):
    """Padrão de estados normais do perfil (dado), ou None sem perfil.

    Fonte única para home, catálogo e status: sem isto, telas que
    recalculam snapshot legado caíam no padrão do seed inicial e uma
    impressora de outro perfil (ex.: monitor "Ready") virava alerta
    numa tela e normal em outra.
    """
    profile_id = str(profile_id or "").strip()
    if not profile_id or root is None:
        return None
    from pathlib import Path

    if not (Path(root) / "config" / "printer_selectors.json").is_file():
        return None
    try:
        from .printer_profiles import get_profile

        profile = get_profile(profile_id, root)
    except Exception:
        return None
    if not profile:
        return None
    home = (profile.get("selectors") or {}).get("home") or {}
    return home.get("normalMonitorStatusPattern")


def monitor_is_alert(status, normal_status_pattern=None):
    """True se o texto do monitor não é um estado normal do perfil.

    Sem padrão do perfil (snapshot legado/sem perfil), usa o padrão do
    seed inicial como dado legado — nunca uma lista no código.
    """
    normalized = " ".join(str(status or "").split()).casefold()
    if not normalized:
        return False
    pattern = normal_status_pattern or _seed_normal_pattern()
    if not pattern:
        return True
    try:
        return not re.search(pattern, normalized, re.IGNORECASE)
    except re.error:
        return True


OFFLINE_ERROR_KINDS = frozenset({"offline", "connection", "timeout"})


def snapshot_is_offline(snapshot):
    """Offline derivado: status gravado ou errorKind de não-conexão.

    Retrato legado pode vir ``online``/``alerta`` com
    ``errorKind=connection|timeout`` (gravado antes da regra
    web-não-conectou=offline); toda tela/caminho deriva por aqui,
    nunca só pelo status bruto, para painel, home e stale não
    divergirem sobre a mesma impressora.
    """
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    status = str(snapshot.get("status") or "").strip().casefold()
    kind = str(snapshot.get("errorKind") or "").strip().casefold()
    return status == "offline" or kind in OFFLINE_ERROR_KINDS


def level_tone(level, policy=None):
    """Tom de exibição do nível segundo a política (danger/alert/ok)."""
    policy = policy or default_policy()
    level = float(level)
    if level <= policy.alert_level:
        return "danger"
    if level <= policy.display_warning_level:
        return "alert"
    return "ok"


def _supply_percentage(item):
    for field in ("percentage", "level", "currentLevel"):
        value = item.get(field)
        if value is None:
            continue
        try:
            number = float(value)
        except (TypeError, ValueError):
            continue
        if 0 <= number <= 100:
            return number
    return None


def operational_state(snapshot, supplies=None, policy=None,
                      normal_status_pattern=None, apply_alert_exclusions=False):
    """Estado único: critical | alert | operating | no_response.

    ``supplies``: itens com name + percentage/level (+ type quando houver).
    Exceções da política (ex.: kit fora do alerta de nível baixo do
    coletor) só valem com ``apply_alert_exclusions`` — a home mantém o
    comportamento histórico de alertar qualquer item baixo.
    """
    policy = policy or default_policy()
    snapshot = snapshot if isinstance(snapshot, dict) else {}
    status = str(snapshot.get("status") or "").strip().casefold()
    items = []
    for item in supplies or []:
        percentage = _supply_percentage(item)
        if percentage is not None:
            items.append({**item, "percentage": percentage,
                          "name": str(item.get("name") or "Consumível")})
    empty = [item for item in items if item["percentage"] <= 0]
    monitor_alert = monitor_is_alert(snapshot.get("monitorStatus"), normal_status_pattern)
    excluded = set(policy.alert_excluded_types) if apply_alert_exclusions else set()
    low = [item for item in items
           if 0 < item["percentage"] <= policy.alert_level
           and consumable_type(item) not in excluded]
    base = {"monitorAlert": monitor_alert,
            "lowSupplies": [{"name": i["name"], "percentage": i["percentage"]} for i in low],
            "emptySupplies": [{"name": i["name"], "percentage": i["percentage"]} for i in empty]}
    if snapshot_is_offline(snapshot):
        # Web nao conectou = offline (ping respondendo nao muda):
        # estado proprio, fora do critico. Niveis exibidos sao os
        # ultimos conhecidos (stale) e nao geram alerta novo.
        return {**base, "kind": "offline",
                "detail": "Offline: interface web não respondeu na última coleta",
                "lowSupplies": [], "emptySupplies": []}
    if status == "error" or empty:
        reasons = []
        if status == "error":
            reasons.append("Falha na última coleta")
        if status != "error":
            reasons.extend(f"{item['name']} esgotado" for item in empty)
        return {**base, "kind": "critical",
                "detail": " · ".join(reasons) or "Falha operacional",
                **({"lowSupplies": [], "emptySupplies": []}
                   if status == "error" else {})}
    if status == "alerta" or monitor_alert or low:
        reasons = []
        if monitor_alert:
            reasons.append(f"Equipamento: {str(snapshot.get('monitorStatus')).strip()}")
        reasons.extend(f"{item['name']} em {item['percentage']:g}%" for item in low)
        return {**base, "kind": "alert",
                "detail": " · ".join(reasons) or "Alerta do equipamento"}
    if status in {"online", "alerta"} and not snapshot.get("errorMessage"):
        return {**base, "kind": "operating", "detail": ""}
    return {**base, "kind": "no_response", "detail": ""}
