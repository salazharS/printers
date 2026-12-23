"""Perfis declarativos de fabricante/família para extração HTML.

Perfil é dado: o inicial vem do seed (seeds/) e é gravado como dado na
primeira execução; nenhum seletor de fabricante mora neste módulo.
Seções login/maintenance são opcionais de verdade: ausentes ou com
``enabled: false`` declaram que o equipamento não tem aquilo — sem
seletor dummy. ``family``/``modelPattern`` identificam a família de
modelo/firmware que o perfil cobre (opcionais, compatíveis com perfis
antigos que só têm id/name).
"""

import json
import os
import re

from .app_config import write_json_atomic
from .history_storage import project_path


SELECTOR_FIELDS = [
    ("home.tonerItems", "Suprimentos da página inicial", "CSS dos blocos de nível dos toners"),
    ("home.levelCandidates", "Elementos candidatos ao nível", "CSS dos elementos dentro do bloco que podem guardar o nível"),
    ("home.tonerImage", "Imagem do suprimento", "CSS da imagem que contém nome e nível"),
    ("home.tonerName", "Nome do suprimento", "CSS do elemento que contém o nome"),
    ("home.tonerMonitorContainer", "Área do monitor", "CSS do contêiner de estado operacional"),
    ("home.tonerMonitorStatus", "Texto do monitor", "CSS do elemento com a mensagem de estado"),
    ("login.passwordInput", "Campo de senha", "CSS para detectar formulário de autenticação"),
    ("login.form", "Formulário de acesso", "CSS do formulário a ser enviado"),
    ("login.inputFields", "Campos do formulário", "CSS dos campos input enviados no login"),
    ("login.selectFields", "Listas do formulário", "CSS dos campos select enviados no login"),
    ("login.selectOptions", "Opções das listas", "CSS das opções dos campos select"),
    ("login.selectedOption", "Opção selecionada", "CSS para identificar a opção marcada; vazio usa a primeira"),
    ("maintenance.navigationLinks", "Links de navegação", "CSS dos links para localizar manutenção"),
    ("maintenance.content", "Conteúdo de manutenção", "CSS da raiz dos dados de manutenção"),
    ("maintenance.sectionGroups", "Grupos de manutenção", "CSS dos grupos de informações"),
    ("maintenance.sectionTitle", "Título da seção", "CSS do título associado a um grupo"),
    ("maintenance.itemLabels", "Rótulos dos dados", "CSS dos nomes dos campos"),
    ("maintenance.itemValues", "Valores dos dados", "CSS dos valores associados aos rótulos"),
    ("maintenance.errorTable", "Tabela de erros", "CSS da tabela de histórico de erros"),
    ("maintenance.errorRows", "Linhas de erro", "CSS das linhas da tabela"),
    ("maintenance.errorCells", "Células de erro", "CSS das células e cabeçalhos"),
    ("maintenance.errorHeaderCells", "Cabeçalhos da tabela", "CSS que identifica uma linha de cabeçalho"),
]



def split_selectors(value):
    """Divide alternativas separadas por ';' fora de aspas/colchetes/parênteses.

    Cada parte é tentada em ordem (fallback). ';' dentro de atributo entre
    aspas (ex.: [title="a;b"]) não separa. Parte vazia é erro de validação,
    mas aqui é ignorada para perfil legado não derrubar a coleta.
    """
    text = str(value or "")
    parts, current, quote, depth, escaped = [], [], None, 0, False
    for char in text:
        if escaped:
            current.append(char); escaped = False; continue
        if char == "\\":
            current.append(char); escaped = True; continue
        if quote:
            current.append(char)
            if char == quote:
                quote = None
            continue
        if char in ("'", '"'):
            quote = char; current.append(char); continue
        if char in "[(":
            depth += 1
        elif char in "])":
            depth = max(0, depth - 1)
        if char == ";" and depth == 0:
            parts.append("".join(current).strip()); current = []
        else:
            current.append(char)
    parts.append("".join(current).strip())
    return [part for part in parts if part]


def select_all(node, selector):
    """Primeira alternativa com resultado; nenhuma casando = ausência []."""
    for part in split_selectors(selector):
        found = node.select(part)
        if found:
            return found
    return []


def select_one(node, selector):
    """Primeira alternativa que casa um elemento; nenhuma = None."""
    for part in split_selectors(selector):
        found = node.select_one(part)
        if found is not None:
            return found
    return None


def matches_any(selector, tag):
    from soupsieve import match as matches_css
    return any(matches_css(part, tag) for part in split_selectors(selector))


def profile_path(root=None):
    return os.path.join(project_path(root), "config", "printer_selectors.json")


def _atomic_write(path, value):
    write_json_atomic(path, value)


def load_profiles(root=None):
    path = profile_path(root)
    if not os.path.isfile(path):
        # Primeira execução: semeia o perfil inicial como dado editável,
        # sem beco sem saída na UI. Depois disso o arquivo manda.
        from .seeds import initial_profile_seed
        seed = initial_profile_seed()
        if not seed:
            raise ValueError("Arquivo config/printer_selectors.json não encontrado.")
        payload = {"schemaVersion": 1, "manufacturers": [seed]}
        validate_profiles(payload)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        _atomic_write(path, payload)
        return payload["manufacturers"]
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    validate_profiles(data)
    return data["manufacturers"]


_BOOL_STRINGS = {"true": True, "1": True, "sim": True,
                 "false": False, "0": False, "não": False, "nao": False}


def _coerce_bool(value, aliases=False):
    """bool de verdade ou texto 'true/false' (CSV/JSON manual) -> bool.

    Retorna None quando não é booleano reconhecível. Sem isso, o
    ``errorTableEnabled`` booleano vindo do import CSV caía na checagem
    genérica de texto e o perfil era rejeitado ("precisa ser texto").
    Aliases (sim/não/1/0) só no CSV; no perfil salvo, só true/false.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        key = value.strip().casefold()
        if key in ("true", "false"):
            return key == "true"
        if aliases:
            return _BOOL_STRINGS.get(key)
    return None


def section_enabled(selectors, section):
    """Seção opcional: ausente ou enabled=false declara ausência."""
    value = (selectors or {}).get(section)
    return isinstance(value, dict) and value.get("enabled") is not False


CONSUMABLES_SOURCES = ("home", "maintenance")


def consumables_source(profile):
    """Fonte dos níveis: 'home' (padrão legado) ou 'maintenance'.

    Brother exibe % de consumíveis (Remaining Life) na página de
    manutenção, não na home; o perfil declara a fonte como dado.
    """
    value = str((profile or {}).get("consumablesSource") or "home").strip().casefold()
    return value if value in CONSUMABLES_SOURCES else "home"


def profile_consumables(profile):
    """Catálogo declarado no perfil (dado), ou seed do perfil."""
    items = (profile or {}).get("consumables")
    if isinstance(items, list) and items:
        return [dict(item) for item in items if isinstance(item, dict)]
    from .seeds import catalog_seed_for
    return catalog_seed_for((profile or {}).get("id"))


def validate_profiles(payload):
    if not isinstance(payload, dict) or payload.get("schemaVersion") != 1:
        raise ValueError("Estrutura de perfis inválida: schemaVersion deve ser 1.")
    profiles = payload.get("manufacturers")
    if not isinstance(profiles, list):
        raise ValueError("A lista de perfis é obrigatória.")
    if not profiles:
        raise ValueError("Mantenha ao menos um perfil configurado.")
    seen_ids = set()
    seen_names = set()
    for profile in profiles:
        if not isinstance(profile, dict):
            raise ValueError("Cada perfil precisa ser um objeto.")
        for field in ("id", "name", "family", "modelPattern", "consumablesSource"):
            if profile.get(field) is not None and not isinstance(profile.get(field), str):
                raise ValueError(f"Campo {field} do perfil precisa ser texto.")
        profile_id = str(profile.get("id", "")).strip().lower()
        name = str(profile.get("name", "")).strip()
        selectors = profile.get("selectors")
        # Conexão como dado: TLS/authScheme validados, nunca adivinhados.
        connection = profile.get("connection")
        if connection is not None:
            if not isinstance(connection, dict):
                raise ValueError(f"connection do perfil {name} precisa ser um objeto.")
            scheme = str(connection.get("authScheme") or "").strip().casefold()
            if scheme and scheme not in ("form", "basic", "digest"):
                raise ValueError(f"authScheme inválido no perfil {name}: {scheme!r}.")
            if connection.get("tlsVerify") is not None:
                # 'true/false' em texto é booleano, não caminho de CA.
                coerced = _coerce_bool(connection["tlsVerify"])
                if coerced is not None:
                    connection["tlsVerify"] = coerced
                elif not isinstance(connection["tlsVerify"], str):
                    raise ValueError(f"tlsVerify do perfil {name} precisa ser booleano ou caminho de CA.")
            if connection.get("tlsCaPath") is not None and not isinstance(
                    connection.get("tlsCaPath"), str):
                raise ValueError(f"tlsCaPath do perfil {name} precisa ser texto.")
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", profile_id):
            raise ValueError("Use um identificador de perfil com letras sem acento, números, hífen ou sublinhado.")
        if not name or len(name) > 80:
            raise ValueError("Informe um nome de perfil com até 80 caracteres.")
        if profile_id in seen_ids or name.casefold() in seen_names:
            raise ValueError("Identificador e nome de perfil precisam ser únicos.")
        # Família de modelo/firmware: conceito explícito e opcional.
        family = str(profile.get("family") or "").strip()
        model_pattern = str(profile.get("modelPattern") or "").strip()
        if len(family) > 80:
            raise ValueError(f"Família do perfil {name} com mais de 80 caracteres.")
        if model_pattern:
            try:
                re.compile(model_pattern, re.IGNORECASE)
            except re.error as exc:
                raise ValueError(f"modelPattern inválido em {name}: {exc}")
        profile["family"] = family
        profile["modelPattern"] = model_pattern
        source = str(profile.get("consumablesSource") or "home").strip().casefold()
        if source not in CONSUMABLES_SOURCES:
            raise ValueError(
                f"consumablesSource inválido no perfil {name}: {source!r} "
                "(use home ou maintenance).")
        profile["consumablesSource"] = source
        # Catálogo declarado no perfil (opcional): type/color são dado.
        consumables = profile.get("consumables")
        if consumables is not None:
            if not isinstance(consumables, list):
                raise ValueError(f"consumables do perfil {name} precisa ser uma lista.")
            seen_keys, seen_consumable_names = set(), set()
            for item in consumables:
                if not isinstance(item, dict) or not isinstance(item.get("key"), str) \
                        or not item["key"].strip():
                    raise ValueError(f"Item de catálogo sem chave no perfil {name}.")
                if item.get("name") is not None and not isinstance(item.get("name"), str):
                    raise ValueError(f"Nome de consumível precisa ser texto no perfil {name}.")
                key = item["key"].strip().casefold()
                consumable_name = str(item.get("name") or "").strip().casefold()
                if key in seen_keys:
                    raise ValueError(f"Chave de consumível duplicada no perfil {name}: {item['key']}.")
                if consumable_name and consumable_name in seen_consumable_names:
                    raise ValueError(f"Nome de consumível duplicado no perfil {name}: {item.get('name')}.")
                seen_keys.add(key)
                if consumable_name:
                    seen_consumable_names.add(consumable_name)
                if item.get("type") is not None and str(item["type"]).casefold() not in ("toner", "drum", "fusor", "kit", "outro"):
                    raise ValueError(f"Tipo de consumível inválido no perfil {name}: {item.get('type')!r}.")
        if not isinstance(selectors, dict) or not isinstance(selectors.get("home"), dict):
            raise ValueError(f"O perfil {name} precisa conter seletores da página inicial (home).")
        for section in ("login", "maintenance"):
            if section in selectors and selectors[section] is not None and not isinstance(selectors[section], dict):
                raise ValueError(f"A seção {section} do perfil {name} precisa ser um objeto ou estar ausente.")
        login_on = section_enabled(selectors, "login")
        maintenance_on = section_enabled(selectors, "maintenance")
        if source == "maintenance" and not maintenance_on:
            raise ValueError(
                f"O perfil {name} usa consumablesSource=maintenance, mas a "
                "seção maintenance está ausente/desativada.")
        # Tipos de todos os campos conhecidos: seletor/padrão/atributo é texto,
        # enabled/errorTableEnabled são booleanos, listas são listas de texto.
        for section in ("home", "login", "maintenance"):
            values = selectors.get(section)
            if not isinstance(values, dict):
                continue
            for bool_field in ("enabled", "errorTableEnabled"):
                if values.get(bool_field) is None:
                    continue
                coerced = _coerce_bool(values[bool_field])
                if coerced is None:
                    raise ValueError(
                        f"{bool_field} da seção {section} do perfil {name} "
                        "precisa ser booleano (true/false).")
                values[bool_field] = coerced
            for field, value in values.items():
                if field in ("enabled", "errorTableEnabled", "levelMaximum",
                             "nameAttributes", "navigationKeywords"):
                    continue
                if value is not None and not isinstance(value, str):
                    raise ValueError(
                        f"Campo {section}.{field} do perfil {name} precisa ser texto.")
            keywords = values.get("navigationKeywords")
            if keywords is not None and (not isinstance(keywords, list)
                                         or not all(isinstance(k, str) for k in keywords)):
                raise ValueError(f"navigationKeywords do perfil {name} precisa ser lista de textos.")
        # Tabela de erros opcional dentro de manutenção: ausente/vazia ou
        # errorTableEnabled=false declara que não há histórico de erros.
        maintenance = selectors.get("maintenance") or {}
        error_table_on = maintenance_on and maintenance.get("errorTableEnabled") is not False \
            and bool(str(maintenance.get("errorTable") or "").strip())
        for key, _, _ in SELECTOR_FIELDS:
            section, field = key.split(".")
            if section == "login" and not login_on:
                continue
            if section == "maintenance" and not maintenance_on:
                continue
            if field.startswith("error") and not error_table_on:
                continue
            if source == "maintenance" and section == "home" and field in (
                    "tonerItems", "levelCandidates", "tonerImage", "tonerName"):
                continue  # nível vem da manutenção; home só monitor
            if not str(selectors[section].get(field, "")).strip() and key != "login.selectedOption":
                raise ValueError(f"Preencha o seletor '{field}' da seção {section} do perfil {name}.")
        home = selectors["home"]
        attribute_fields = [] if source == "maintenance" else [("home", "levelAttribute")]
        if login_on:
            attribute_fields += [("login", "formActionAttribute"), ("login", "formMethodAttribute")]
        for section, field in attribute_fields:
            if not str(selectors[section].get(field, "")).strip():
                raise ValueError(f"Preencha {field} no perfil {name}.")
        if source != "maintenance":
            if not isinstance(home.get("nameAttributes"), list) or not home["nameAttributes"] \
                    or not all(isinstance(attr, str) and attr.strip()
                               for attr in home["nameAttributes"]):
                raise ValueError(f"Informe ao menos um atributo de nome no perfil {name}.")
            if isinstance(home.get("levelMaximum"), bool) \
                    or not isinstance(home.get("levelMaximum"), (int, float)):
                raise ValueError(f"Informe o valor máximo do nível para {name} como número.")
            maximum = float(home.get("levelMaximum"))
            if maximum <= 0 or maximum > 100000:
                raise ValueError(f"Valor máximo do nível inválido para {name}.")
        patterns = [("home", "normalMonitorStatusPattern")]
        if source != "maintenance":
            patterns.insert(0, ("home", "levelStylePattern"))
        if maintenance_on:
            patterns += [("maintenance", "percentagePattern"), ("maintenance", "lifeRemainingPattern"),
                         ("maintenance", "consumablesSectionPattern"),
                         ("maintenance", "counterSectionPattern"),
                         ("maintenance", "counterLabelPattern")]
        # Padrões cujo grupo 1 é lido na extração exigem grupo de captura.
        capture_required = {"levelStylePattern", "percentagePattern"}
        for section, pattern_field in patterns:
            if not str(selectors[section].get(pattern_field, "")).strip():
                raise ValueError(f"Preencha o padrão {pattern_field} no perfil {name}.")
            try:
                compiled = re.compile(str(selectors[section].get(pattern_field, "")), re.IGNORECASE)
            except re.error as exc:
                raise ValueError(f"Expressão regular inválida em {name}: {exc}")
            if pattern_field in capture_required and compiled.groups < 1:
                raise ValueError(
                    f"O padrão {pattern_field} do perfil {name} precisa de um "
                    "grupo de captura para o valor numérico.")
        from soupsieve import compile as compile_css
        for key, _, _ in SELECTOR_FIELDS:
            section, field = key.split(".")
            if section not in selectors or not isinstance(selectors.get(section), dict):
                continue
            if not str(selectors[section].get(field, "")).strip():
                continue
            raw = str(selectors[section][field])
            parts = split_selectors(raw)
            # Parte vazia entre ';' é erro explícito, não fallback silencioso.
            if not parts or re.search(r"(^|;)\s*(;|$)", raw):
                raise ValueError(f"Seletor CSS inválido em {name} ({field}): alternativa vazia entre ';'.")
            for part in parts:
                try:
                    compile_css(part)
                except Exception as exc:
                    raise ValueError(f"Seletor CSS inválido em {name} ({field}): {exc}")
        seen_ids.add(profile_id)
        seen_names.add(name.casefold())
        profile["id"] = profile_id
        profile["name"] = name
    return payload


PROFILE_BACKUP_KEEP = 20


def _backup_profiles_file(path):
    """Copia datada do printer_selectors.json atual antes de sobrescrever.

    Import CSV com overwrite e salvamento pela tela passam por aqui:
    sobrescrever perfil nunca pode ser irreversível (incidente
    2026-12-22). Retenção: últimas PROFILE_BACKUP_KEEP cópias em
    config/backups/. Falha de backup aborta o salvamento.
    """
    if not os.path.isfile(path):
        return None
    import shutil
    from datetime import datetime
    backup_dir = os.path.join(os.path.dirname(path), "backups")
    os.makedirs(backup_dir, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
    target = os.path.join(backup_dir, f"printer_selectors-{stamp}.json")
    shutil.copy2(path, target)
    copies = sorted(
        os.path.join(backup_dir, name) for name in os.listdir(backup_dir)
        if name.startswith("printer_selectors-") and name.endswith(".json"))
    for old in copies[:-PROFILE_BACKUP_KEEP]:
        try:
            os.remove(old)
        except OSError:
            pass
    return target


def save_profiles(payload, root=None):
    validate_profiles(payload)
    path = profile_path(root)
    _backup_profiles_file(path)
    _atomic_write(path, payload)
    return payload["manufacturers"]


def get_profile(manufacturer_id, root=None):
    wanted = str(manufacturer_id or "").strip().casefold()
    return next((item for item in load_profiles(root) if item["id"].casefold() == wanted), None)


def _generic_manufacturer_name(manufacturer_id):
    """Capitaliza um id sem perfil, sem hardcode por marca."""
    words = [word for word in
             str(manufacturer_id or "").replace("_", "-").split("-") if word]
    return " ".join(word[:1].upper() + word[1:] for word in words)


def manufacturer_display_name(manufacturer_id, root=None):
    """Nome de exibição do fabricante/perfil, derivado uma vez.

    O nome vem do perfil salvo (id "brother" -> "Brother"); leitura
    sem semear arquivo. Sem perfil, capitaliza o id de forma
    genérica. Valor que já é nome (com espaço/maiúscula) passa como
    está.
    """
    raw = str(manufacturer_id or "").strip()
    if not raw:
        return ""
    path = profile_path(root)
    if os.path.isfile(path):
        try:
            with open(path, "r", encoding="utf-8") as handle:
                data = json.load(handle)
            for profile in data.get("manufacturers") or []:
                if (isinstance(profile, dict)
                        and str(profile.get("id") or "").casefold()
                        == raw.casefold()
                        and str(profile.get("name") or "").strip()):
                    return str(profile["name"]).strip()
        except (OSError, ValueError):
            pass
    if any(char.isspace() or char.isupper() for char in raw):
        return raw
    return _generic_manufacturer_name(raw)


def manufacturer_model_subtitle(manufacturer_id, model, root=None):
    """Subtítulo "Fabricante Modelo", sem duplicar o fabricante.

    Modelo que já começa pelo fabricante (nome de exibição ou id)
    não repete: "Brother DCP-..." continua uma vez só, com o nome
    de exibição. Sem fabricante ou sem modelo, devolve o que houver.
    """
    name = manufacturer_display_name(manufacturer_id, root)
    model_text = " ".join(str(model or "").split())
    if not name:
        return model_text
    if not model_text:
        return name
    for prefix in (name, str(manufacturer_id or "").strip()):
        if prefix and model_text.casefold().startswith(prefix.casefold()):
            rest = model_text[len(prefix):].strip(" -–—")
            return f"{name} {rest}".strip() if rest else name
    return f"{name} {model_text}"


def load_profiles_isolated(root=None):
    """Perfis válidos + erros por id: um fabricante inválido não derruba a frota.

    Retorna ``(validos, erros)`` onde ``erros`` mapeia id (ou posição) para a
    mensagem de validação. Arquivo ausente/ilegível continua sendo erro
    geral (``load_profiles`` semeia/levanta), não isolamento silencioso.
    """
    path = profile_path(root)
    if not os.path.isfile(path):
        return load_profiles(root), {}
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict) or data.get("schemaVersion") != 1 \
            or not isinstance(data.get("manufacturers"), list):
        raise ValueError("Estrutura de perfis inválida: schemaVersion deve ser 1.")
    valid, errors = [], {}
    seen_ids, seen_names = set(), set()
    for position, profile in enumerate(data["manufacturers"]):
        label = str(profile.get("id") or f"#{position}").strip().casefold() \
            if isinstance(profile, dict) else f"#{position}"
        try:
            validate_profiles({"schemaVersion": 1, "manufacturers": [profile]})
            if profile["id"] in seen_ids or profile["name"].casefold() in seen_names:
                raise ValueError("Identificador e nome de perfil precisam ser únicos.")
        except ValueError as exc:
            errors[label] = str(exc)
            continue
        seen_ids.add(profile["id"])
        seen_names.add(profile["name"].casefold())
        valid.append(profile)
    return valid, errors


def extract_profile(profile, soup):
    """Apply a profile's CSS selectors and constrained extraction rules."""
    selectors = profile["selectors"]
    home = selectors["home"]
    toners = []
    # Home sempre é lida quando há seletor: a fonte declarada decide
    # no coletor, e manutenção sem percentual (tanque) cai para a
    # home em vez de apagar o nível.
    home_items = [] if not str(home.get("tonerItems") or "").strip() \
        else select_all(soup, home["tonerItems"])
    for element in home_items:
        candidates = [element, *select_all(element, home["levelCandidates"])]
        raw_level = None
        for candidate in candidates:
            raw_level = candidate.get(home.get("levelAttribute", "height"))
            if raw_level is None:
                match = re.search(home["levelStylePattern"], candidate.get("style", ""), re.IGNORECASE)
                raw_level = match.group(1) if match else None
            if raw_level is not None:
                match = re.search(r"-?\d+(?:[.,]\d+)?", str(raw_level))
                if match:
                    raw_level = float(match.group(0).replace(",", "."))
                    break
                raw_level = None
        if raw_level is None:
            continue
        maximum = float(home["levelMaximum"])
        # Clamp nunca silencioso: bruto preservado + flag de anomalia.
        level_anomaly = raw_level < 0 or raw_level > maximum
        level = round(max(0, min(maximum, raw_level)) * 100 / maximum)
        image = element if select_one(element, home["tonerImage"]) is None and element.name == "img" else select_one(element, home["tonerImage"])
        name_element = select_one(element, home["tonerName"])
        name = ""
        for source in (image, name_element, element):
            if not source:
                continue
            for attr in home.get("nameAttributes", ["alt", "title"]):
                name = str(source.get(attr, "")).strip()
                if name:
                    break
            if not name:
                name = source.get_text(" ", strip=True)
            if name:
                break
        if not name:
            name = home.get("fallbackName", "Suprimento") if not toners else f"{home.get('fallbackName', 'Suprimento')} {len(toners) + 1}"
        toner = {"name": name, "color": "#000000", "level": level, "rawLevel": raw_level}
        if level_anomaly:
            toner["levelAnomaly"] = True
            toner["rawLevelMaximum"] = maximum
        if any(existing["name"].casefold() == name.casefold() for existing in toners):
            toner["duplicateName"] = True
            toner["levelAnomaly"] = True
        toners.append(toner)

    monitor_root = select_one(soup, home["tonerMonitorContainer"])
    monitor_element = select_one(monitor_root, home["tonerMonitorStatus"]) if monitor_root else None
    monitor_element = monitor_element or select_one(soup, home["tonerMonitorStatus"])
    monitor = re.sub(r"\s+", " ", (monitor_element or monitor_root).get_text(" ", strip=True)).strip() if (monitor_element or monitor_root) else None

    if not section_enabled(selectors, "maintenance"):
        return {"toners": toners, "monitorStatus": monitor or None, "maintenance": None}
    maintenance = selectors["maintenance"]
    content = select_one(soup, maintenance["content"])
    parsed = None
    if content:
        sections = []
        for group in select_all(content, maintenance["sectionGroups"]):
            title_element = next((tag for tag in group.find_all_previous(True) if matches_any(maintenance["sectionTitle"], tag)), None)
            title = title_element.get_text(" ", strip=True) if title_element else maintenance.get("sectionFallbackTitle", "Manutenção")
            items = []
            for label in select_all(group, maintenance["itemLabels"]):
                value = next((tag for tag in label.find_next_siblings() if matches_any(maintenance["itemValues"], tag)), None)
                if not value:
                    continue
                label_text = label.get_text(" ", strip=True)
                value_text = value.get_text(" ", strip=True)
                life_pattern = re.compile(maintenance["lifeRemainingPattern"], re.IGNORECASE)
                if life_pattern.search(label_text) and items:
                    percent = _percentage(value_text, maintenance["percentagePattern"])
                    if percent is not None:
                        _apply_percentage(items[-1], percent)
                        items[-1]["lifeRemainingText"] = value_text
                        items[-1]["dataType"] = "life_remaining"
                    else:
                        items.append({"label": label_text, "value": value_text})
                    continue
                item = {"label": label_text, "value": value_text}
                if re.search(maintenance["counterLabelPattern"], label_text, re.IGNORECASE):
                    item["dataType"] = "page_counter"
                percent = _percentage(value_text, maintenance["percentagePattern"])
                if percent is not None:
                    _apply_percentage(item, percent)
                items.append(item)
            if items:
                kind = "consumables" if re.search(maintenance["consumablesSectionPattern"], title, re.IGNORECASE) else (
                    "counters" if re.search(maintenance["counterSectionPattern"], title, re.IGNORECASE) else "other"
                )
                sections.append({"title": title, "kind": kind, "items": items})
        errors = []
        table = select_one(soup, maintenance["errorTable"]) if str(maintenance.get("errorTable") or "").strip() and maintenance.get("errorTableEnabled") is not False else None
        if table:
            rows = select_all(table, maintenance["errorRows"])
            first_cells = select_all(rows[0], maintenance["errorCells"]) if rows else []
            has_headers = bool(first_cells and all(matches_any(maintenance["errorHeaderCells"], cell) for cell in first_cells))
            headers = [cell.get_text(" ", strip=True) for cell in first_cells] if has_headers else []
            for row in rows[1:] if has_headers else rows:
                cells = select_all(row, maintenance["errorCells"])
                values = [cell.get_text(" ", strip=True) for cell in cells]
                if values:
                    if headers:
                        errors.append({headers[i] if i < len(headers) and headers[i] else f"Campo {i + 1}": value for i, value in enumerate(values)})
                    elif len(values) == 3 and matches_any(maintenance["errorHeaderCells"], cells[0]):
                        errors.append({"Nº": values[0], "Erro": values[1], "Página": values[2]})
                    else:
                        errors.append({f"Campo {i + 1}": value for i, value in enumerate(values)})
        parsed = {"sections": sections, "errorHistory": errors}
    return {"toners": toners, "monitorStatus": monitor or None, "maintenance": parsed}


def maintenance_toners(maintenance):
    """Níveis da seção de consumíveis da manutenção, no formato de toners.

    Reaproveita a página já buscada e os seletores maintenance.* —
    nenhuma requisição extra. Item sem percentual é ausência, não zero.
    """
    toners = []
    for section in (maintenance or {}).get("sections", []):
        if section.get("kind") != "consumables":
            continue
        for item in section.get("items", []):
            if item.get("percentage") is None:
                continue
            name = str(item.get("label") or "Consumível").strip().rstrip("* ") or "Consumível"
            if any(t["name"].casefold() == name.casefold() for t in toners):
                continue
            toner = {"name": name, "color": "#000000",
                     "level": item["percentage"], "rawLevel": item["percentage"],
                     "source": "maintenance"}
            if item.get("levelAnomaly"):
                toner["levelAnomaly"] = True
                toner["rawLevel"] = item.get("rawPercentage", item["percentage"])
            toners.append(toner)
    return toners


def _percentage(value, pattern):
    match = re.search(pattern, value or "", re.IGNORECASE)
    return float(match.group(1).replace(",", ".")) if match else None


def _apply_percentage(item, percent):
    """Percentual com clamp explícito: bruto + flag quando fora de 0–100."""
    if percent < 0 or percent > 100:
        item["rawPercentage"] = percent
        item["levelAnomaly"] = True
    item["percentage"] = max(0.0, min(100.0, percent))


# ---------------------------------------------------------------------------
# CSV de perfil (import/export) — formato pensado para AGENTS preencherem.
#
# Uma linha por campo: profile_id,section,field,value,required,type,
# description,example. Linhas iniciadas por '#' são comentários/instruções
# e são ignoradas na importação. A importação valida TUDO (formato, campos
# conhecidos, tipos e validate_profiles) antes de salvar qualquer coisa;
# perfil existente só é sobrescrito com overwrite explícito.
# ---------------------------------------------------------------------------

# (section, field, type, required, description, example)
# type: text | css | regex | number | list (| separa itens) | bool
PROFILE_CSV_FIELDS = [
    ("profile", "id", "text", True, "Identificador interno único: letras sem acento, números, hífen ou sublinhado (máx. 40). Salvo na impressora.", "acme-laser"),
    ("profile", "name", "text", True, "Nome exibido do fabricante/família (máx. 80). Único.", "ACME Laser"),
    ("profile", "family", "text", False, "Família de modelo/firmware coberta (máx. 80). Vazio = fabricante inteiro.", "LaserJet X200"),
    ("profile", "consumablesSource", "text", False, "Fonte dos níveis de consumíveis: home (página inicial, padrão) ou maintenance (seção Remaining Life/vida útil da página de manutenção; exige maintenance ativa e dispensa seletores home de nível).", "home"),
    ("profile", "modelPattern", "regex", False, "Regex (case-insensitive) dos modelos cobertos. Vazio = qualquer modelo.", r"X2\d\d"),
    ("connection", "authScheme", "text", False, "Esquema de autenticação: form, basic ou digest. Vazio = form.", "form"),
    ("connection", "tlsVerify", "bool", False, "Verificar certificado TLS: true/false. Vazio = padrão do coletor.", "false"),
    ("connection", "tlsCaPath", "text", False, "Caminho de CA para TLS. Vazio = nenhum.", ""),
    ("home", "tonerItems", "css", True, "CSS de cada bloco de suprimento/nível na página inicial.", ".supply; .toner-block"),
    ("home", "levelCandidates", "css", True, "CSS dos descendentes do bloco que podem guardar o nível bruto.", "*"),
    ("home", "tonerImage", "css", True, "CSS da imagem do suprimento dentro do bloco.", "img"),
    ("home", "tonerName", "css", True, "CSS do elemento com nome do suprimento (texto ou alt/title).", ".supply-name"),
    ("home", "tonerMonitorContainer", "css", True, "CSS do contêiner de estado operacional.", "#status"),
    ("home", "tonerMonitorStatus", "css", True, "CSS do texto de status dentro ou fora do contêiner.", ".status-text"),
    ("home", "normalMonitorStatusPattern", "regex", True, "Regex de estados normais do monitor (sem alerta).", "^(ready|printing|idle)$"),
    ("home", "levelAttribute", "text", True, "Atributo HTML com o valor numérico do nível.", "data-level"),
    ("home", "levelStylePattern", "regex", True, "Regex do nível no atributo style; grupo 1 captura o número.", r"width\s*:\s*(\d+)\s*%"),
    ("home", "levelMaximum", "number", True, "Valor bruto que representa 100% (ex.: 57 pixels, 100 percentual).", "100"),
    ("home", "nameAttributes", "list", True, "Atributos de nome em ordem de tentativa, separados por |.", "data-name|alt|title"),
    ("home", "fallbackName", "text", False, "Nome reserva quando a página não informa o nome.", "Suprimento"),
    ("home", "monitorFallbackPath", "text", False, "Caminho relativo opcional da página alternativa do monitor.", "monitor.html"),
    ("login", "enabled", "bool", False, "false declara que o equipamento NÃO tem login (seção inteira ignorada). true/ausente = seção ativa e campos obrigatórios.", "false"),
    ("login", "passwordInput", "css", True, "CSS do campo de senha (detecta autenticação). Obrigatório se login ativo.", "input[type=password]"),
    ("login", "form", "css", True, "CSS do formulário a enviar. Obrigatório se login ativo.", "form"),
    ("login", "inputFields", "css", True, "CSS dos campos input enviados. Obrigatório se login ativo.", "input"),
    ("login", "selectFields", "css", True, "CSS das listas select enviadas. Obrigatório se login ativo.", "select"),
    ("login", "selectOptions", "css", True, "CSS das opções das listas. Obrigatório se login ativo.", "option"),
    ("login", "selectedOption", "css", False, "CSS da opção marcada; vazio usa a primeira.", "option[selected]"),
    ("login", "formActionAttribute", "text", True, "Atributo do formulário com a rota de envio. Obrigatório se login ativo.", "action"),
    ("login", "formMethodAttribute", "text", True, "Atributo do formulário com get/post. Obrigatório se login ativo.", "method"),
    ("maintenance", "enabled", "bool", False, "false declara que o equipamento NÃO tem página de manutenção (seção ignorada). true/ausente = ativa.", "false"),
    ("maintenance", "path", "text", False, "Rota relativa fixa de manutenção; vazio localiza por link.", "maintenance.html"),
    ("maintenance", "navigationLinks", "css", True, "CSS dos links para encontrar manutenção. Obrigatório se manutenção ativa.", "a"),
    ("maintenance", "navigationKeywords", "list", False, "Palavras do texto/href do link, separadas por |.", "manutenção|maintenance"),
    ("maintenance", "content", "css", True, "CSS da raiz dos dados de manutenção. Obrigatório se ativa.", "body"),
    ("maintenance", "sectionGroups", "css", True, "CSS dos grupos que agrupam rótulos e valores. Obrigatório se ativa.", "table"),
    ("maintenance", "sectionTitle", "css", True, "CSS do título associado ao grupo. Obrigatório se ativa.", "h2"),
    ("maintenance", "itemLabels", "css", True, "CSS de cada rótulo de dado. Obrigatório se ativa.", "td:first-child"),
    ("maintenance", "itemValues", "css", True, "CSS do valor associado ao rótulo. Obrigatório se ativa.", "td:last-child"),
    ("maintenance", "errorTableEnabled", "bool", False, "false declara sem histórico de erros (campos error* ignorados).", "true"),
    ("maintenance", "errorTable", "css", False, "CSS da tabela de erros. Obrigatório se errorTableEnabled não for false e manutenção ativa.", "table.errors"),
    ("maintenance", "errorRows", "css", False, "CSS das linhas do histórico de erros.", "tr"),
    ("maintenance", "errorCells", "css", False, "CSS das células e cabeçalhos.", "td, th"),
    ("maintenance", "errorHeaderCells", "css", False, "CSS que reconhece células de cabeçalho.", "th"),
    ("maintenance", "percentagePattern", "regex", True, "Regex percentual; grupo 1 captura o número. Obrigatório se ativa.", r"(\d+(?:[.,]\d+)?)\s*%"),
    ("maintenance", "lifeRemainingPattern", "regex", True, "Regex do rótulo de vida restante. Obrigatório se ativa.", "vida restante|life remaining"),
    ("maintenance", "consumablesSectionPattern", "regex", True, "Regex do título das seções de suprimentos. Obrigatório se ativa.", "suprimentos|consumables"),
    ("maintenance", "counterSectionPattern", "regex", True, "Regex do título da seção do contador. Obrigatório se ativa.", "contador|counter"),
    ("maintenance", "counterLabelPattern", "regex", True, "Regex do rótulo do contador de páginas. Obrigatório se ativa.", "total de páginas|page count"),
    ("maintenance", "sectionFallbackTitle", "text", False, "Título reserva quando o grupo não tem título.", "Manutenção"),
    ("maintenance", "emptyMaintenanceMessage", "text", False, "Texto quando a página não corresponde aos seletores.", ""),
]

_CSV_HEADER = ["profile_id", "section", "field", "value", "required", "type", "description", "example"]
_CSV_INSTRUCTIONS = [
    "# Printers - CSV de perfil de seletores (formato para AGENTS, nao para humanos).",
    "# Uma linha por campo. Preencha SOMENTE a coluna value (e profile_id, igual em todas as linhas do perfil).",
    "# Linhas comecando por # sao comentarios e sao ignoradas na importacao. Nao remova o cabecalho.",
    "# Colunas required/type/description/example sao referencia: a importacao as ignora, pode mante-las.",
    "# Varios perfis no mesmo arquivo: repita as linhas com outro profile_id.",
    "# Seletores CSS: alternativas separadas por ; sao tentadas em ordem ate uma casar (ex.: .novo; .antigo).",
    "#   ; dentro de atributo entre aspas nao separa. Alternativa vazia (;; ou ; nas pontas) e erro.",
    "# Regex: sintaxe Python, case-insensitive. levelStylePattern e percentagePattern exigem grupo 1 numerico.",
    "# list: itens separados por | (ex.: data-name|alt|title). number: decimal com ponto. bool: true/false.",
    "# Secao opcional ausente: login.enabled=false ou maintenance.enabled=false declara ausencia;",
    "#   nesse caso os demais campos da secao sao ignorados. Secao ativa exige os campos required dela.",
    "# home e obrigatoria (monitor). consumablesSource=maintenance: niveis vem da manutencao,",
    "#   seletores home de nivel podem ficar vazios; maintenance precisa estar ativa.",
    "# home e obrigatoria. Perfil existente NAO e sobrescrito sem confirmacao explicita (overwrite).",
    "# Valores com virgula, aspas ou quebra de linha: use aspas CSV padrao (campo entre aspas duplas).",
    "# Codificacao UTF-8. Ao importar, tudo e validado no servidor antes de salvar; erro cita linha e campo.",
]


def _csv_value(profile, section, field):
    if section == "profile":
        value = profile.get(field, "")
    elif section == "connection":
        value = (profile.get("connection") or {}).get(field, "")
    else:
        value = ((profile.get("selectors") or {}).get(section) or {}).get(field, "")
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, list):
        return "|".join(str(item) for item in value)
    return "" if value is None else value


def profile_to_csv(profile, template=False):
    """CSV de um perfil (ou template com exemplos quando template=True)."""
    import csv
    import io
    output = io.StringIO()
    for line in _CSV_INSTRUCTIONS:
        output.write(line + "\n")
    if template:
        # Template nunca é perfil real: valores são exemplos genéricos.
        # Perfil de verdade (ex.: brother) sai por "Exportar perfil atual".
        output.write("# TEMPLATE GENERICO: os valores abaixo sao EXEMPLOS, nao um perfil real.\n")
        output.write("# Nao importe sem substituir todos os valores pelos seletores reais do equipamento.\n")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(_CSV_HEADER)
    profile_id = "exemplo-fabricante" if template else str(profile.get("id", ""))
    for section, field, kind, required, description, example in PROFILE_CSV_FIELDS:
        value = example if template else _csv_value(profile, section, field)
        writer.writerow([profile_id, section, field, value,
                         "true" if required else "false", kind, description, example])
    return output.getvalue()


def profile_csv_template():
    return profile_to_csv({}, template=True)


def parse_profiles_csv(text):
    """CSV -> lista de perfis. Erros citam linha/campo; nada é salvo aqui."""
    import csv
    import io
    if not isinstance(text, str) or not text.strip():
        raise ValueError("CSV vazio: envie o arquivo preenchido a partir do template.")
    lines = [line for line in text.lstrip("\ufeff").splitlines()
             if line.strip() and not line.lstrip().startswith("#")]
    if not lines:
        raise ValueError("CSV sem linhas de dados (só comentários).")
    reader = csv.DictReader(io.StringIO("\n".join(lines)))
    header = [str(name or "").strip() for name in (reader.fieldnames or [])]
    for column in ("profile_id", "section", "field", "value"):
        if column not in header:
            raise ValueError(f"CSV sem a coluna obrigatória '{column}'. Use o template exportado.")
    known = {(section, field): (kind, required)
             for section, field, kind, required, _, _ in PROFILE_CSV_FIELDS}
    grouped, order, seen = {}, [], set()
    for row_number, row in enumerate(reader, start=2):
        profile_id = str(row.get("profile_id") or "").strip().lower()
        section = str(row.get("section") or "").strip()
        field = str(row.get("field") or "").strip()
        value = "" if row.get("value") is None else str(row["value"]).strip()
        if not profile_id and not section and not field and not value:
            continue
        where = f"linha {row_number} ({section}.{field or '?'})"
        if not profile_id:
            raise ValueError(f"CSV {where}: profile_id vazio.")
        if (section, field) not in known:
            raise ValueError(f"CSV {where}: campo desconhecido. Use somente os campos do template.")
        if (profile_id, section, field) in seen:
            raise ValueError(f"CSV {where}: campo duplicado para o perfil '{profile_id}'.")
        seen.add((profile_id, section, field))
        if profile_id not in grouped:
            grouped[profile_id] = {}
            order.append(profile_id)
        grouped[profile_id][(section, field)] = (value, row_number)
    if not grouped:
        raise ValueError("CSV sem nenhum perfil.")
    profiles = []
    for profile_id in order:
        values = grouped[profile_id]
        profile = {"id": profile_id, "name": "", "family": "", "modelPattern": "",
                   "selectors": {"home": {}, "login": {}, "maintenance": {}}}
        connection = {}
        for section, field, kind, required, _, _ in PROFILE_CSV_FIELDS:
            raw, row_number = values.get((section, field), ("", None))
            where = f"linha {row_number} ({section}.{field})" if row_number else f"campo {section}.{field}"
            if kind == "number":
                if raw == "":
                    continue
                try:
                    parsed = float(raw.replace(",", "."))
                except ValueError:
                    raise ValueError(f"CSV {where}: valor numérico inválido: {raw!r}.")
                parsed = int(parsed) if parsed == int(parsed) else parsed
            elif kind == "bool":
                if raw == "":
                    continue
                parsed = _coerce_bool(raw, aliases=True)
                if parsed is None:
                    raise ValueError(f"CSV {where}: bool inválido: {raw!r} (use true/false).")
            elif kind == "list":
                parsed = [item.strip() for item in raw.split("|") if item.strip()]
                if not parsed:
                    continue
            else:
                parsed = raw
            if parsed == "" and not required:
                continue  # opcional vazio = ausente, sem resíduo no perfil
            if section == "profile":
                if field != "id":
                    profile[field] = parsed
            elif section == "connection":
                connection[field] = parsed
            else:
                profile["selectors"][section][field] = parsed
        if connection:
            profile["connection"] = connection
        # Seção declarada ausente: só o enabled=false fica, sem resíduo.
        for section in ("login", "maintenance"):
            if profile["selectors"][section].get("enabled") is False:
                profile["selectors"][section] = {"enabled": False}
        try:
            validate_profiles({"schemaVersion": 1, "manufacturers": [profile]})
        except ValueError as exc:
            raise ValueError(f"Perfil '{profile_id}' inválido: {exc}")
        profiles.append(profile)
    return profiles


def import_profiles_csv(text, root=None, overwrite=False):
    """Importa perfis do CSV validando tudo antes de salvar.

    Perfil com id ou nome já existente só é substituído com
    ``overwrite=True``; sem isso, erro nomeando os conflitos e nada salvo.
    """
    incoming = parse_profiles_csv(text)
    existing = load_profiles(root)
    by_id = {item["id"].casefold(): item for item in existing}
    by_name = {item["name"].casefold(): item for item in existing}
    conflicts = []
    for profile in incoming:
        clash = by_id.get(profile["id"].casefold()) or by_name.get(profile["name"].casefold())
        if clash:
            conflicts.append(clash["id"])
    if conflicts and not overwrite:
        raise ValueError(
            "Perfil(is) já existente(s): " + ", ".join(sorted(set(conflicts))) +
            ". Confirme a substituição para sobrescrever; nada foi salvo.")
    replaced = {item["id"].casefold() for item in incoming} | {
        by_name[item["name"].casefold()]["id"].casefold()
        for item in incoming if item["name"].casefold() in by_name}
    merged = [item for item in existing if item["id"].casefold() not in replaced] + incoming
    save_profiles({"schemaVersion": 1, "manufacturers": merged}, root)
    return {"imported": [item["id"] for item in incoming],
            "overwritten": sorted(set(conflicts)), "manufacturers": merged}
