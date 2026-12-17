"""Declarative manufacturer profiles for printer HTML extraction."""

import json
import os
import re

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


def default_brother_profile():
    return {
        "id": "brother",
        "name": "Brother",
        "selectors": {
            "home": {
                "tonerItems": ".tonerremain",
                "levelCandidates": "*",
                "tonerImage": "img",
                "tonerName": "img",
                "tonerMonitorContainer": "#moni_data",
                "tonerMonitorStatus": ".moni",
                "normalMonitorStatusPattern": r"^(em espera|imprimindo|pronta|sleep)$",
                "levelAttribute": "height",
                "levelStylePattern": r"height\s*:\s*(\d+)\s*px?",
                "levelMaximum": 57,
                "nameAttributes": ["alt", "title"],
                "fallbackName": "Toner",
            },
            "login": {
                "passwordInput": 'input[type="password"]',
                "form": "form",
                "inputFields": "input",
                "selectFields": "select",
                "selectOptions": "option",
                "selectedOption": "option[selected]",
                "formActionAttribute": "action",
                "formMethodAttribute": "method",
            },
            "maintenance": {
                "path": "",
                "navigationLinks": "a[href]",
                "navigationKeywords": ["maintenance", "manutenc", "errorhistory", "error_history"],
                "content": "#pageContents",
                "sectionGroups": "dl",
                "sectionTitle": "h3",
                "itemLabels": "dt",
                "itemValues": "dd",
                "errorTable": "table.list.errorHistory",
                "errorRows": "tr",
                "errorCells": "th, td",
                "errorHeaderCells": "th",
                "percentagePattern": r"(-?\d+(?:[.,]\d+)?)\s*%",
                "lifeRemainingPattern": r"life remaining",
                "consumablesSectionPattern": r"remaining life|vida.*(?:util|útil)",
                "counterSectionPattern": r"total pages printed|total de paginas impressas",
                "counterLabelPattern": r"page counter|contador de páginas|contador de paginas|^total$",
                "sectionFallbackTitle": "Manutenção",
                "emptyMaintenanceMessage": "A página acessível não corresponde ao perfil de seletores configurado.",
            },
        },
    }


def profile_path(root=None):
    return os.path.join(project_path(root), "config", "printer_selectors.json")


def _atomic_write(path, value):
    from .printers_app import write_json_atomic
    write_json_atomic(path, value)


def load_profiles(root=None):
    path = profile_path(root)
    if not os.path.isfile(path):
        raise ValueError("Arquivo config/printer_selectors.json não encontrado.")
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    validate_profiles(data)
    return data["manufacturers"]


def validate_profiles(payload):
    if not isinstance(payload, dict) or payload.get("schemaVersion") != 1:
        raise ValueError("Estrutura de perfis inválida: schemaVersion deve ser 1.")
    profiles = payload.get("manufacturers")
    if not isinstance(profiles, list):
        raise ValueError("A lista de fabricantes é obrigatória.")
    if not profiles:
        raise ValueError("Mantenha ao menos um perfil de fabricante configurado.")
    seen_ids = set()
    seen_names = set()
    for profile in profiles:
        if not isinstance(profile, dict):
            raise ValueError("Cada fabricante precisa ser um objeto.")
        profile_id = str(profile.get("id", "")).strip().lower()
        name = str(profile.get("name", "")).strip()
        selectors = profile.get("selectors")
        if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", profile_id):
            raise ValueError("Use um identificador de fabricante com letras sem acento, números, hífen ou sublinhado.")
        if not name or len(name) > 80:
            raise ValueError("Informe um nome de fabricante com até 80 caracteres.")
        if profile_id in seen_ids or name.casefold() in seen_names:
            raise ValueError("Identificador e nome de fabricante precisam ser únicos.")
        if not isinstance(selectors, dict) or not all(isinstance(selectors.get(section), dict) for section in ("home", "login", "maintenance")):
            raise ValueError(f"O perfil {name} precisa conter seletores Home, Login e Manutenção.")
        for key, _, _ in SELECTOR_FIELDS:
            section, field = key.split(".")
            if not str(selectors[section].get(field, "")).strip() and key != "login.selectedOption":
                raise ValueError(f"Preencha o seletor '{field}' da seção {section} do fabricante {name}.")
        home = selectors["home"]
        for section, field in (("home", "levelAttribute"), ("login", "formActionAttribute"), ("login", "formMethodAttribute")):
            if not str(selectors[section].get(field, "")).strip():
                raise ValueError(f"Preencha {field} no perfil {name}.")
        if not isinstance(home.get("nameAttributes"), list) or not home["nameAttributes"]:
            raise ValueError(f"Informe ao menos um atributo de nome no perfil {name}.")
        try:
            maximum = float(home.get("levelMaximum"))
        except (TypeError, ValueError):
            raise ValueError(f"Informe o valor máximo do nível para {name}.")
        if maximum <= 0 or maximum > 100000:
            raise ValueError(f"Valor máximo do nível inválido para {name}.")
        for section, pattern_field in (("home", "levelStylePattern"), ("home", "normalMonitorStatusPattern"), ("maintenance", "percentagePattern"), ("maintenance", "lifeRemainingPattern")):
            if not str(selectors[section].get(pattern_field, "")).strip():
                raise ValueError(f"Preencha o padrão {pattern_field} no perfil {name}.")
            try:
                re.compile(str(selectors[section].get(pattern_field, "")), re.IGNORECASE)
            except re.error as exc:
                raise ValueError(f"Expressão regular inválida em {name}: {exc}")
        for section, pattern_field in (("maintenance", "consumablesSectionPattern"), ("maintenance", "counterSectionPattern"), ("maintenance", "counterLabelPattern")):
            if not str(selectors[section].get(pattern_field, "")).strip():
                raise ValueError(f"Preencha o padrão {pattern_field} no perfil {name}.")
            try:
                re.compile(str(selectors[section].get(pattern_field, "")), re.IGNORECASE)
            except re.error as exc:
                raise ValueError(f"Expressão regular inválida em {name}: {exc}")
        from soupsieve import compile as compile_css
        for key, _, _ in SELECTOR_FIELDS:
            section, field = key.split(".")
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
        toners.append({"name": name, "color": "#000000", "level": level, "rawLevel": raw_level})

    monitor_root = soup.select_one(home["tonerMonitorContainer"])
    monitor_element = monitor_root.select_one(home["tonerMonitorStatus"]) if monitor_root else None
    monitor_element = monitor_element or soup.select_one(home["tonerMonitorStatus"])
    monitor = re.sub(r"\s+", " ", (monitor_element or monitor_root).get_text(" ", strip=True)).strip() if (monitor_element or monitor_root) else None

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
                        items[-1]["percentage"] = percent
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
                    item["percentage"] = percent
                items.append(item)
            if items:
                kind = "consumables" if re.search(maintenance["consumablesSectionPattern"], title, re.IGNORECASE) else (
                    "counters" if re.search(maintenance["counterSectionPattern"], title, re.IGNORECASE) else "other"
                )
                sections.append({"title": title, "kind": kind, "items": items})
        errors = []
        table = soup.select_one(maintenance["errorTable"])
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
