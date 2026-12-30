"""Política e configuração regional como dado (Fase 3).

Precedência de leitura (v5, fonte única):
1. registro ``policy`` do banco canônico;
2. seed ``seeds/default_policy.json`` (limiares/regional/ECO atuais).

Valores parciais são completados pelo seed, então editar um limiar não
exige repetir os demais. Nenhum limiar mora neste módulo.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from .domain_types import Policy
from .seeds import seed_by_kind


def default_policy() -> Policy:
    """Política padrão vinda do seed (comportamento atual, como dado)."""
    seed = seed_by_kind("policy") or {}
    return Policy(name=str(seed.get("name") or "default"),
                  values=copy.deepcopy(seed.get("values") or {}))


def _merged(values) -> Policy:
    base = dict(default_policy().values)
    if isinstance(values, dict):
        for key, value in values.items():
            if isinstance(value, dict) and isinstance(base.get(key), dict):
                base[key] = {**base[key], **value}
            else:
                base[key] = value
    return Policy(name="default", values=base)


def load_policy(root=None) -> Policy:
    """Política do banco canônico; sem registro próprio, o seed."""
    if root is not None:
        from .storage import open_store
        with open_store(root) as store:
            stored = store.get_policy("default")
        if stored is not None and stored.values:
            return _merged(dict(stored.values))
    return default_policy()


def save_policy(root, values) -> Policy:
    from .storage import open_store
    with open_store(root) as store:
        return store.set_policy(Policy(name="default", values=dict(values)))


def policy_payload(policy: Policy) -> dict:
    """Forma pública (API/resumo) da política: frontend só renderiza."""
    return {
        "criticalLevel": policy.critical_level,
        "alertLevel": policy.alert_level,
        "displayWarningLevel": policy.display_warning_level,
        "nonTonerPurchaseLevel": policy.non_toner_purchase_level,
        "tonerPurchaseWorkdays": policy.toner_purchase_workdays,
        "regional": policy.regional,
        "ecoFactors": policy.eco_factors,
        "ecoComparisons": policy.eco_comparisons,
        "ecoForest": policy.eco_forest,
    }
