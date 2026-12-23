"""Política e configuração regional como dado (Fase 3).

Precedência de leitura (documentada, única):
1. registro ``policy`` da base canônica, se o banco já existir;
2. ``config/policy.json`` editável da instalação
   (``{"name": "default", "values": {...}}`` ou só o objeto de valores);
3. seed ``seeds/default_policy.json`` (limiares/regional/ECO atuais).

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
    """Carrega a política da instalação; sem dado próprio, o seed."""
    if root is not None:
        root = Path(root)
        # 1) Base canônica existente (nunca cria banco só para ler política).
        try:
            from .canonical_store import CanonicalStore, canonical_db_path
            if canonical_db_path(root).is_file():
                with CanonicalStore.open_for_root(root) as store:
                    stored = store.get_policy("default")
                if stored is not None and stored.values:
                    return _merged(dict(stored.values))
        except Exception:
            pass  # política ilegível no banco não derruba a coleta: cai p/ arquivo/seed
        # 2) Arquivo editável da instalação.
        path = root / "config" / "policy.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            data = None
        if isinstance(data, dict):
            values = data.get("values") if isinstance(data.get("values"), dict) else data
            return _merged(values)
    return default_policy()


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
