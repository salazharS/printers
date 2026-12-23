"""Catálogo de consumíveis como dado (Fase 3).

``type``/``color`` são fato do catálogo: quando presentes no consumível ou
na entrada de catálogo da mesma chave, mandam. A inferência por nome é só
fallback de migração/legado (dado antigo sem type), isolada neste módulo —
nenhum outro lugar reconhece consumível pelo nome.
"""

from __future__ import annotations

import re
import unicodedata

from .domain_types import CONSUMABLE_TYPES, infer_consumable_type_color


def _catalog_entry(consumable, catalog):
    if not catalog:
        return None
    key = str((consumable or {}).get("key") or "")
    if isinstance(catalog, dict):
        entry = catalog.get(key)
        return entry if isinstance(entry, dict) else None
    for entry in catalog:
        if isinstance(entry, dict) and str(entry.get("key") or "") == key:
            return entry
    return None


def consumable_type_color(consumable, catalog=None):
    """(type, color) do dado; inferência por nome só sem type declarado."""
    consumable = consumable or {}
    entry = _catalog_entry(consumable, catalog) or {}
    declared = str(consumable.get("type") or entry.get("type") or "").strip().casefold()
    color = consumable.get("color") or entry.get("color")
    # ``color`` de coleta antiga é hex de exibição, não cor do catálogo.
    if isinstance(color, str) and color.startswith("#"):
        color = None
    if declared in CONSUMABLE_TYPES:
        return declared, color
    # Fallback legado/migração: dado sem type ainda é reconhecido pelo nome
    # uma única vez aqui; ao gravar catálogo, o type passa a ser o fato.
    inferred_type, inferred_color = infer_consumable_type_color(
        consumable.get("key"), consumable.get("name"))
    if str(consumable.get("source") or "").casefold() == "toner":
        # Origem declarada pela coleta (seção de suprimentos do perfil),
        # mas nome específico manda: cilindro na lista de toners continua
        # cilindro, não vira toner preto e colide com o toner de verdade.
        if inferred_type in ("drum", "fusor", "kit"):
            return inferred_type, color or inferred_color
        return "toner", color or inferred_color
    return inferred_type, color or inferred_color


def consumable_type(consumable, catalog=None):
    return consumable_type_color(consumable, catalog)[0]


def is_toner(consumable, catalog=None):
    """Toner pelo type do catálogo; nome só no fallback legado acima."""
    return consumable_type(consumable, catalog) == "toner"


def consumable_identity(consumable, catalog=None):
    """Identidade única do consumível entre fontes (home × manutenção).

    A home chama o toner monocromático de "Black" e a manutenção de
    "Toner": são o mesmo suprimento. Toner sem cor declarada é o preto
    (único sem cor); toner colorido distingue pela cor. Demais tipos
    distinguem pela chave normalizada — tambor e fusor nunca se fundem.
    """
    consumable = consumable or {}
    type_, color = consumable_type_color(consumable, catalog)
    if type_ == "toner":
        return ("toner", str(color or "black").casefold())
    # Cilindro/fusor são únicos por impressora (por cor, quando houver):
    # "Drum", "Drum Unit*", "Unidade de tambor/Cilindro" são o mesmo
    # suprimento vindo de home × manutenção — o nome não entra na
    # identidade, senão a variante duplica na tela (Felipe, 2026-12-23).
    if type_ in ("drum", "fusor"):
        return (type_, str(color or "").casefold())
    key = str(consumable.get("key") or consumable.get("name") or "")
    normalized = unicodedata.normalize("NFKD", key).encode(
        "ascii", "ignore").decode("ascii").casefold()
    words = re.findall(r"[a-z0-9]+", normalized)
    if "laser" in words:
        return (type_, "laser")
    # Kit MP × MF é o mesmo kit (a tela já traduz os dois igual).
    words = ["mf" if word == "mp" else word for word in words]
    return (type_, " ".join(words))


def with_catalog_fields(item, catalog=None):
    """Cópia do item com type/color resolvidos do catálogo (para API/análise)."""
    type_, color = consumable_type_color(item, catalog)
    result = {**item, "type": type_}
    if color:
        result["color"] = color
    return result
