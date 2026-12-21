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


def section_enabled(selectors, section):
    """Seção opcional: ausente ou enabled=false declara ausência."""
    value = (selectors or {}).get(section)
    return isinstance(value, dict) and value.get("enabled") is not False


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
        for field in ("id", "name", "family", "modelPattern"):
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
            if connection.get("tlsVerify") is not None and not isinstance(
                    connection.get("tlsVerify"), (bool, str)):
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
        # Tipos de todos os campos conhecidos: seletor/padrão/atributo é texto,
        # enabled é booleano, listas são listas de texto.
        for section in ("home", "login", "maintenance"):
            values = selectors.get(section)
            if not isinstance(values, dict):
                continue
            if values.get("enabled") is not None and not isinstance(values.get("enabled"), bool):
                raise ValueError(f"enabled da seção {section} do perfil {name} precisa ser booleano.")
            for field, value in values.items():
                if field in ("enabled", "levelMaximum", "nameAttributes", "navigationKeywords"):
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
            if not str(selectors[section].get(field, "")).strip() and key != "login.selectedOption":
                raise ValueError(f"Preencha o seletor '{field}' da seção {section} do perfil {name}.")
        home = selectors["home"]
        attribute_fields = [("home", "levelAttribute")]
        if login_on:
            attribute_fields += [("login", "formActionAttribute"), ("login", "formMethodAttribute")]
        for section, field in attribute_fields:
            if not str(selectors[section].get(field, "")).strip():
                raise ValueError(f"Preencha {field} no perfil {name}.")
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
        patterns = [("home", "levelStylePattern"), ("home", "normalMonitorStatusPattern")]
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
            try:
                compile_css(str(selectors[section][field]))
            except Exception as exc:
                raise ValueError(f"Seletor CSS inválido em {name} ({field}): {exc}")
        seen_ids.add(profile_id)
        seen_names.add(name.casefold())
        profile["id"] = profile_id
        profile["name"] = name
    return payload


def save_profiles(payload, root=None):
    validate_profiles(payload)
    _atomic_write(profile_path(root), payload)
    return payload["manufacturers"]


def get_profile(manufacturer_id, root=None):
    wanted = str(manufacturer_id or "").strip().casefold()
    return next((item for item in load_profiles(root) if item["id"].casefold() == wanted), None)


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
    for element in soup.select(home["tonerItems"]):
        candidates = [element, *element.select(home["levelCandidates"])]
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
        image = element if element.select_one(home["tonerImage"]) is None and element.name == "img" else element.select_one(home["tonerImage"])
        name_element = element.select_one(home["tonerName"])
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

    monitor_root = soup.select_one(home["tonerMonitorContainer"])
    monitor_element = monitor_root.select_one(home["tonerMonitorStatus"]) if monitor_root else None
    monitor_element = monitor_element or soup.select_one(home["tonerMonitorStatus"])
    monitor = re.sub(r"\s+", " ", (monitor_element or monitor_root).get_text(" ", strip=True)).strip() if (monitor_element or monitor_root) else None

    if not section_enabled(selectors, "maintenance"):
        return {"toners": toners, "monitorStatus": monitor or None, "maintenance": None}
    maintenance = selectors["maintenance"]
    content = soup.select_one(maintenance["content"])
    parsed = None
    if content:
        from soupsieve import match as matches_css
        sections = []
        for group in content.select(maintenance["sectionGroups"]):
            title_element = next((tag for tag in group.find_all_previous(True) if matches_css(maintenance["sectionTitle"], tag)), None)
            title = title_element.get_text(" ", strip=True) if title_element else maintenance.get("sectionFallbackTitle", "Manutenção")
            items = []
            for label in group.select(maintenance["itemLabels"]):
                value = next((tag for tag in label.find_next_siblings() if matches_css(maintenance["itemValues"], tag)), None)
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
        table = soup.select_one(maintenance["errorTable"]) if str(maintenance.get("errorTable") or "").strip() and maintenance.get("errorTableEnabled") is not False else None
        if table:
            rows = table.select(maintenance["errorRows"])
            first_cells = rows[0].select(maintenance["errorCells"]) if rows else []
            has_headers = bool(first_cells and all(matches_css(maintenance["errorHeaderCells"], cell) for cell in first_cells))
            headers = [cell.get_text(" ", strip=True) for cell in first_cells] if has_headers else []
            for row in rows[1:] if has_headers else rows:
                cells = row.select(maintenance["errorCells"])
                values = [cell.get_text(" ", strip=True) for cell in cells]
                if values:
                    if headers:
                        errors.append({headers[i] if i < len(headers) and headers[i] else f"Campo {i + 1}": value for i, value in enumerate(values)})
                    elif len(values) == 3 and matches_css(maintenance["errorHeaderCells"], cells[0]):
                        errors.append({"Nº": values[0], "Erro": values[1], "Página": values[2]})
                    else:
                        errors.append({f"Campo {i + 1}": value for i, value in enumerate(values)})
        parsed = {"sections": sections, "errorHistory": errors}
    return {"toners": toners, "monitorStatus": monitor or None, "maintenance": parsed}


def _percentage(value, pattern):
    match = re.search(pattern, value or "", re.IGNORECASE)
    return float(match.group(1).replace(",", ".")) if match else None


def _apply_percentage(item, percent):
    """Percentual com clamp explícito: bruto + flag quando fora de 0–100."""
    if percent < 0 or percent > 100:
        item["rawPercentage"] = percent
        item["levelAnomaly"] = True
    item["percentage"] = max(0.0, min(100.0, percent))
