"""Tipos de domínio e validação nas fronteiras (Fase 2 do roadmap 4.5).

Dataclasses imutáveis substituem dict solto entre camadas. Toda validação de
domínio (nível 0–100, preço finito em centavos via ``Decimal``, datas ISO-8601
com fuso comparadas por instante) acontece aqui, na construção — um objeto
existente é sempre válido. Nenhum fato de empresa/frota/fabricante mora neste
módulo: só schema e regras de forma.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Any, Mapping, Optional

__all__ = [
    "DomainError",
    "validate_level",
    "price_to_cents",
    "cents_to_decimal",
    "parse_instant",
    "parse_legacy_instant",
    "format_instant",
    "parse_date",
    "slugify",
    "safe_component",
    "infer_consumable_type_color",
    "Printer",
    "Profile",
    "CredentialRef",
    "ConsumableCatalogEntry",
    "Observation",
    "ReplacementEvent",
    "StockPool",
    "StockUnit",
    "Policy",
    "DerivedState",
    "CONSUMABLE_TYPES",
    "CREDENTIAL_SCOPES",
    "STOCK_STATUSES",
    "STOCK_SCOPES",
]


class DomainError(ValueError):
    """Valor fora do domínio (nível, preço, data, escopo...)."""


CONSUMABLE_TYPES = ("toner", "drum", "fusor", "kit", "outro")
CREDENTIAL_SCOPES = ("global", "profile", "printer")
STOCK_STATUSES = ("available", "used", "discarded")
STOCK_SCOPES = ("shared", "model_specific", "printer_pool", "printer_specific")

_COLOR_WORDS = {
    "black": "black", "preto": "black", "preta": "black",
    "cyan": "cyan", "ciano": "cyan",
    "magenta": "magenta",
    "yellow": "yellow", "amarelo": "yellow", "amarela": "yellow",
}


def _reject_bool(value: Any, label: str) -> None:
    if isinstance(value, bool):
        raise DomainError(f"{label} inválido: booleano não é número.")


def validate_level(value: Any, label: str = "Nível") -> float:
    """Nível de consumível: número finito entre 0 e 100 (inclusive)."""
    _reject_bool(value, label)
    try:
        level = float(value)
    except (TypeError, ValueError) as exc:
        raise DomainError(f"{label} inválido: {value!r} não é número.") from exc
    if not math.isfinite(level) or not 0.0 <= level <= 100.0:
        raise DomainError(f"{label} fora do intervalo 0–100: {value!r}.")
    return level


def validate_optional_level(value: Any, label: str = "Nível") -> Optional[float]:
    return None if value is None else validate_level(value, label)


def price_to_cents(value: Any, label: str = "Preço") -> int:
    """Preço monetário finito e não-negativo convertido para centavos.

    Aceita int/float/str/Decimal; float passa por ``str`` para não arrastar
    erro binário (0.1 vira Decimal('0.1')). Arredonda meio-para-cima.
    """
    _reject_bool(value, label)
    try:
        amount = value if isinstance(value, Decimal) else Decimal(str(value).strip())
    except (InvalidOperation, ValueError, AttributeError) as exc:
        raise DomainError(f"{label} inválido: {value!r}.") from exc
    if not amount.is_finite():
        raise DomainError(f"{label} não finito: {value!r}.")
    if amount < 0:
        raise DomainError(f"{label} negativo: {value!r}.")
    return int((amount * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def cents_to_decimal(cents: int) -> Decimal:
    _reject_bool(cents, "Centavos")
    if int(cents) != cents or cents < 0:
        raise DomainError(f"Centavos inválidos: {cents!r}.")
    return (Decimal(int(cents)) / 100).quantize(Decimal("0.01"))


def parse_instant(value: Any, label: str = "Data/hora") -> datetime:
    """ISO-8601 com fuso obrigatório; devolve datetime aware p/ comparação."""
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value or "").strip()
        if not text:
            raise DomainError(f"{label} vazia.")
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00").replace("z", "+00:00"))
        except ValueError as exc:
            raise DomainError(f"{label} não é ISO-8601 válida: {value!r}.") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise DomainError(f"{label} sem fuso horário: {value!r}.")
    return parsed


def parse_legacy_instant(value: Any, label: str = "Data/hora") -> Optional[datetime]:
    """Legado: aceita sem fuso assumindo o fuso local; vazio vira None.

    Só para a fronteira de migração — dado canônico novo usa parse_instant.
    """
    if value is None or str(value).strip() == "":
        return None
    if isinstance(value, datetime):
        parsed = value
    else:
        text = str(value).strip()
        try:
            parsed = datetime.fromisoformat(text.replace("Z", "+00:00").replace("z", "+00:00"))
        except ValueError:
            parsed = None
            for fmt in ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M"):
                try:
                    parsed = datetime.strptime(text, fmt)
                    break
                except ValueError:
                    continue
            if parsed is None:
                try:
                    parsed = datetime.combine(date.fromisoformat(text), datetime.min.time())
                except ValueError as exc:
                    raise DomainError(f"{label} não é ISO-8601 válida: {value!r}.") from exc
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        parsed = parsed.astimezone()
    return parsed


def format_instant(value: datetime) -> str:
    return parse_instant(value).isoformat(timespec="seconds")


def parse_date(value: Any, label: str = "Data") -> date:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value or "").strip()
    try:
        return date.fromisoformat(text[:10])
    except ValueError as exc:
        raise DomainError(f"{label} inválida (esperado AAAA-MM-DD): {value!r}.") from exc


def slugify(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode("ascii")
    return re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").casefold()[:48]


def safe_component(value: Any) -> str:
    """Mesma derivação de pasta do legado (history_storage._safe_component)."""
    return re.sub(r"[^A-Za-z0-9_-]+", "_", str(value or "")).strip("_")[:100] or "unknown"


def _normalized_words(value: Any) -> list:
    text = unicodedata.normalize("NFKD", str(value or "")).encode("ascii", "ignore").decode("ascii")
    return re.findall(r"[a-z0-9]+", text.casefold())


def infer_consumable_type_color(key: Any, name: Any = "") -> tuple:
    """Classificação inicial p/ migração; depois disso type/color são dado.

    Espelha o reconhecimento atual (is_toner) sem inventar cor: cor só quando
    a palavra de cor aparece na chave/nome.
    """
    words = _normalized_words(key) + _normalized_words(name)
    color = next((_COLOR_WORDS[w] for w in words if w in _COLOR_WORDS), None)
    # Tipo específico manda sobre a cor: "Black Drum" é cilindro preto,
    # não toner — a ordem antiga classificava pela cor primeiro.
    if any(w in words for w in ("drum", "tambor", "cilindro", "photoconductor", "fotocondutor")):
        return "drum", color
    if any(w in words for w in ("fusor", "fuser", "fusao")):
        return "fusor", color
    if "laser" in words:
        return "outro", color
    if "toner" in words or color is not None:
        return "toner", color
    if any(w in words for w in ("kit", "manutencao", "maintenance")):
        return "kit", color
    return "outro", color


def _required_text(value: Any, label: str) -> str:
    text = str(value or "").strip()
    if not text:
        raise DomainError(f"{label} é obrigatório.")
    return text


def _optional_counter(value: Any, label: str = "Contador") -> Optional[int]:
    if value is None or value == "":
        return None
    _reject_bool(value, label)
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise DomainError(f"{label} inválido: {value!r}.") from exc
    if isinstance(value, float) and not value.is_integer():
        raise DomainError(f"{label} não inteiro: {value!r}.")
    if number < 0:
        raise DomainError(f"{label} negativo: {value!r}.")
    return number


@dataclass(frozen=True)
class Printer:
    """Impressora: id interno imutável é a chave; serial é atributo único."""

    id: Optional[int]
    serial: str
    name: str
    short_name: str = ""
    model: str = ""
    profile_id: str = ""
    location: str = ""
    node_name: str = ""
    asset_tag: str = ""
    mac_address: str = ""
    ip: str = ""
    base_url: str = ""
    maintenance_path: str = ""
    maintenance_auth_required: bool = False
    printer_pool_id: str = ""
    printer_pool_name: str = ""
    active: bool = True
    display_order: int = 0
    extra: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "serial", _required_text(self.serial, "Serial"))
        object.__setattr__(self, "name", _required_text(self.name, "Nome da impressora"))
        if self.id is not None and (isinstance(self.id, bool) or int(self.id) != self.id or self.id <= 0):
            raise DomainError(f"Id interno inválido: {self.id!r}.")
        if not self.short_name:
            object.__setattr__(self, "short_name", self.name)


@dataclass(frozen=True)
class Profile:
    id: str
    name: str
    selectors: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "id", _required_text(self.id, "Id do perfil").casefold())
        object.__setattr__(self, "name", _required_text(self.name, "Nome do perfil"))


@dataclass(frozen=True)
class CredentialRef:
    """Referência a segredo no cofre — nunca o segredo em si."""

    scope: str
    vault_ref: str
    profile_id: str = ""
    printer_id: Optional[int] = None
    username_hint: str = ""
    id: Optional[int] = None

    def __post_init__(self):
        if self.scope not in CREDENTIAL_SCOPES:
            raise DomainError(f"Escopo de credencial inválido: {self.scope!r}.")
        object.__setattr__(self, "vault_ref", _required_text(self.vault_ref, "Referência do cofre"))
        if self.scope == "profile" and not self.profile_id:
            raise DomainError("Credencial de escopo profile exige profile_id.")
        if self.scope == "printer" and self.printer_id is None:
            raise DomainError("Credencial de escopo printer exige printer_id.")


@dataclass(frozen=True)
class ConsumableCatalogEntry:
    key: str
    name: str
    type: str = "outro"
    color: Optional[str] = None
    id: Optional[int] = None

    def __post_init__(self):
        object.__setattr__(self, "key", _required_text(self.key, "Chave do consumível"))
        object.__setattr__(self, "name", str(self.name or self.key).strip() or self.key)
        if self.type not in CONSUMABLE_TYPES:
            raise DomainError(f"Tipo de consumível inválido: {self.type!r}.")


@dataclass(frozen=True)
class Observation:
    printer_id: int
    consumable_key: str
    collected_at: datetime
    level: float
    run_id: str = ""
    page_counter: Optional[int] = None
    source: str = ""
    id: Optional[int] = None
    extra: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "consumable_key", _required_text(self.consumable_key, "Chave do consumível"))
        object.__setattr__(self, "collected_at", parse_instant(self.collected_at, "collectedAt"))
        object.__setattr__(self, "level", validate_level(self.level))
        object.__setattr__(self, "page_counter", _optional_counter(self.page_counter))


@dataclass(frozen=True)
class ReplacementEvent:
    event_id: str
    printer_id: int
    consumable_key: str
    type: str = "replacement_detected"
    detected_at: Optional[datetime] = None  # None = data desconhecida (manual)
    registered_at: Optional[datetime] = None
    date_status: str = "known"
    manual_entry: bool = False
    previous_level: Optional[float] = None
    current_level: Optional[float] = None
    page_counter: Optional[int] = None
    pages_since_previous: Optional[int] = None
    pages_cycle_status: str = "unknown"
    pages_calculation_source: str = "no_counter_baseline"
    previous_event_id: Optional[str] = None
    counter_reset_suspected: bool = False
    id: Optional[int] = None
    extra: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "event_id", _required_text(self.event_id, "eventId"))
        object.__setattr__(self, "consumable_key", _required_text(self.consumable_key, "Chave do consumível"))
        if self.detected_at is not None:
            object.__setattr__(self, "detected_at", parse_instant(self.detected_at, "detectedAt"))
        if self.registered_at is not None:
            object.__setattr__(self, "registered_at", parse_instant(self.registered_at, "registeredAt"))
        if self.date_status not in ("known", "unknown"):
            raise DomainError(f"dateStatus inválido: {self.date_status!r}.")
        if self.date_status == "unknown" and self.detected_at is not None:
            raise DomainError("Evento sem data conhecida não pode ter detectedAt.")
        object.__setattr__(self, "previous_level", validate_optional_level(self.previous_level, "Nível anterior"))
        object.__setattr__(self, "current_level", validate_optional_level(self.current_level, "Nível atual"))
        object.__setattr__(self, "page_counter", _optional_counter(self.page_counter))


@dataclass(frozen=True)
class StockPool:
    consumable_key: str
    brand: str = ""
    model: str = ""
    scope_type: str = "shared"
    target_printer_pool_id: str = ""
    target_printer_pool_name: str = ""
    target_printer_id: Optional[int] = None
    target_printer_serial: str = ""
    target_printer_model: str = ""
    reference_printer_model: str = ""
    compatible_printer_models: tuple = ()
    legacy_pool_id: str = ""
    id: Optional[int] = None
    extra: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "consumable_key", _required_text(self.consumable_key, "Chave do consumível"))
        if self.scope_type not in STOCK_SCOPES:
            raise DomainError(f"Escopo de estoque inválido: {self.scope_type!r}.")
        object.__setattr__(self, "compatible_printer_models", tuple(self.compatible_printer_models or ()))


@dataclass(frozen=True)
class StockUnit:
    unit_id: str
    pool_id: int
    amount_paid_cents: int
    purchase_date: date
    status: str = "available"
    brand: str = ""
    model: str = ""
    used_at: Optional[date] = None
    used_by_printer_id: Optional[int] = None
    used_by_serial: str = ""
    replacement_event_id: Optional[str] = None
    discarded_at: Optional[date] = None
    discard_reason: str = ""
    movement_source: str = ""
    id: Optional[int] = None
    extra: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self):
        object.__setattr__(self, "unit_id", _required_text(self.unit_id, "Id da unidade"))
        cents_to_decimal(self.amount_paid_cents)  # valida inteiro >= 0
        object.__setattr__(self, "purchase_date", parse_date(self.purchase_date, "Data da compra"))
        if self.status not in STOCK_STATUSES:
            raise DomainError(f"stockStatus inválido: {self.status!r}.")
        if self.used_at is not None:
            object.__setattr__(self, "used_at", parse_date(self.used_at, "usedAt"))
        if self.discarded_at is not None:
            object.__setattr__(self, "discarded_at", parse_date(self.discarded_at, "discardedAt"))

    @property
    def amount_paid(self) -> Decimal:
        return cents_to_decimal(self.amount_paid_cents)


@dataclass(frozen=True)
class Policy:
    """Política como dado (limiares etc.); valores vêm do registro, não do código."""

    name: str = "default"
    values: Mapping[str, Any] = field(default_factory=dict)
    id: Optional[int] = None

    def __post_init__(self):
        object.__setattr__(self, "name", _required_text(self.name, "Nome da política"))
        for key in ("criticalLevel", "purchaseLevel", "alertLevel",
                    "nonTonerPurchaseLevel", "displayWarningLevel"):
            if key in self.values:
                validate_level(self.values[key], key)
        if "tonerPurchaseWorkdays" in self.values:
            days = self.values["tonerPurchaseWorkdays"]
            _reject_bool(days, "tonerPurchaseWorkdays")
            if int(days) != days or days < 0:
                raise DomainError(f"tonerPurchaseWorkdays inválido: {days!r}.")

    def _number(self, key, default):
        value = self.values.get(key, default)
        return float(default if value is None else value)

    @property
    def critical_level(self) -> float:
        return self._number("criticalLevel", 10)

    @property
    def alert_level(self) -> float:
        return self._number("alertLevel", self.critical_level)

    @property
    def display_warning_level(self) -> float:
        return self._number("displayWarningLevel", 20)

    @property
    def non_toner_purchase_level(self) -> float:
        if "nonTonerPurchaseLevel" in self.values:
            return self._number("nonTonerPurchaseLevel", 20)
        return self._number("purchaseLevel", 20)

    @property
    def toner_purchase_workdays(self) -> float:
        return self._number("tonerPurchaseWorkdays", 20)

    @property
    def alert_excluded_types(self) -> tuple:
        raw = self.values.get("alertExcludedTypes") or ()
        return tuple(str(item).casefold() for item in raw)

    @property
    def regional(self) -> dict:
        raw = self.values.get("regional") or {}
        return {"locale": str(raw.get("locale") or "pt-BR"),
                "currency": str(raw.get("currency") or "BRL")}

    @property
    def eco_comparisons(self) -> dict:
        """Fatores dos comparativos ECO (dado da politica).

        Defaults documentados para instalacao antiga sem a chave:
        area por arvore 9 m2 (espacamento 3x3), campo 7.140 m2,
        piscina olimpica 2,5 mi L, banho 65 L, garrafa 0,5 L,
        carro 0,25 kg CO2/km, referencia per capita 2.000 kg/ano,
        notebook R$ 3.000 e rendimento ilustrativo de 0,8%/mes.
        """
        defaults = {"treeAreaM2": 9, "footballFieldM2": 7140,
                    "olympicPoolLiters": 2500000, "showerLiters": 65,
                    "bottleLiters": 0.5, "carCo2KgPerKm": 0.25,
                    "annualPerCapitaCo2Kg": 2000, "notebookPrice": 3000,
                    "monthlyYieldRate": 0.008}
        raw = self.values.get("ecoComparisons") or {}
        return {key: float(raw.get(key) or default)
                for key, default in defaults.items()}

    @property
    def eco_forest(self) -> dict:
        """Regra da floresta-grafico ECO (dado da politica).

        20 arvores ate 10 impressoras, +1 por impressora acima de 10,
        teto 40 (30 impressoras); cada toco = 10 arvores equivalentes.
        Defaults para instalacao antiga sem a chave.
        """
        defaults = {"baseTrees": 20, "basePrinters": 10,
                    "maxTrees": 40, "eqPerTree": 10}
        raw = self.values.get("ecoForest") or {}
        return {key: int(raw.get(key) or default)
                for key, default in defaults.items()}

    def eco_forest_state(self, printer_count, tree_eq) -> dict:
        """Floresta derivada uma vez: quantidade, tocos e degradacao."""
        rule = self.eco_forest
        fleet = max(0, int(printer_count or 0))
        tree_count = min(rule["maxTrees"],
                         rule["baseTrees"] + max(0, fleet - rule["basePrinters"]))
        eq = max(0.0, float(tree_eq or 0))
        cut = min(tree_count, int(eq // rule["eqPerTree"]))
        return {**rule, "treeCount": tree_count, "cut": cut,
                "degrade": cut / tree_count if tree_count else 0}

    @property
    def eco_factors(self) -> dict:
        raw = self.values.get("ecoFactors") or {}
        return {key: float(raw.get(key) or 0) for key in
                ("waterLitersPerPage", "co2KgPerPage", "paperCostPerPage", "treesPerPage")}


@dataclass(frozen=True)
class DerivedState:
    """Derivado calculado uma vez no backend, carimbado com geração."""

    kind: str
    payload: Mapping[str, Any]
    calculated_at: datetime
    generation: int
    scope: str = ""
    id: Optional[int] = None

    def __post_init__(self):
        object.__setattr__(self, "kind", _required_text(self.kind, "Tipo do derivado"))
        object.__setattr__(self, "calculated_at", parse_instant(self.calculated_at, "calculatedAt"))
        if isinstance(self.generation, bool) or int(self.generation) != self.generation or self.generation < 1:
            raise DomainError(f"Geração inválida: {self.generation!r}.")
