"""Seeds como dado (Fase 3): perfil inicial, catálogo e política padrão.

Fatos de fabricante/frota/política moram nos JSONs de ``seeds/``; este
módulo só descobre e carrega esses arquivos por ``kind`` — nenhum nome de
fabricante, setor ou limiar aparece no código. Seed é ponto de partida
editável: uma vez gravado na instalação (config/banco), o dado da
instalação manda e o seed não sobrescreve nada.
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

_SEEDS_DIR = Path(__file__).resolve().parent / "seeds"
_cache = None


def _all_seeds():
    global _cache
    if _cache is None:
        seeds = []
        if _SEEDS_DIR.is_dir():
            for path in sorted(_SEEDS_DIR.glob("*.json")):
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                if isinstance(data, dict) and data.get("kind"):
                    seeds.append(data)
        _cache = seeds
    return _cache


def seed_by_kind(kind):
    """Primeiro seed do tipo pedido (cópia profunda) ou None."""
    for seed in _all_seeds():
        if seed.get("kind") == kind:
            return copy.deepcopy(seed)
    return None


def initial_profile_seed():
    """Perfil inicial semeado como dado na primeira execução."""
    seed = seed_by_kind("profile")
    return copy.deepcopy(seed["profile"]) if seed and isinstance(seed.get("profile"), dict) else None


def blank_profile_seed():
    """Perfil em branco válido para a UI criar o primeiro perfil sem clone."""
    seed = seed_by_kind("blank_profile")
    return copy.deepcopy(seed["profile"]) if seed and isinstance(seed.get("profile"), dict) else None


def catalog_seed_for(profile_id):
    """Itens de catálogo semeados para um perfil específico (nunca global).

    Retorna [] para perfil sem seed correspondente: impressora de outro
    fabricante/família não recebe itens alheios.
    """
    wanted = str(profile_id or "").strip().casefold()
    if not wanted:
        return []
    for seed in _all_seeds():
        if seed.get("kind") == "catalog" and str(seed.get("profileId") or "").casefold() == wanted:
            return copy.deepcopy(seed.get("items") or [])
    return []
