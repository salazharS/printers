"""Serviço local Printers4.4: painel web, cadastros e coleta recorrente."""

import json
import io
import logging
from logging.handlers import RotatingFileHandler
import mimetypes
import os
import re
import sys
import contextlib
import ipaddress
import socket
import ssl
from pathlib import Path
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse


PORT = 8964
HOST = "0.0.0.0"
DEFAULT_INTERVAL_MINUTES = 60

THEME_COLOR_KEYS = ("brand", "sidebar", "accent", "background", "surface", "text", "muted", "border", "success", "warning", "danger")
THEME_EDITABLE_COLOR_KEYS = THEME_COLOR_KEYS[:-3]
THEME_FIXED_STATUS_COLORS = {"success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"}
THEME_PRESETS = {
    "printers": {"brand": "#0053a5", "sidebar": "#003972", "accent": "#2786c8", "background": "#f8f9fa", "surface": "#ffffff", "text": "#24364b", "muted": "#667788", "border": "#dfe7ef", "success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"},
    "oceano": {"brand": "#075985", "sidebar": "#082f49", "accent": "#0891b2", "background": "#f0f9ff", "surface": "#ffffff", "text": "#163247", "muted": "#567184", "border": "#cfe4ef", "success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"},
    "grafite": {"brand": "#374151", "sidebar": "#111827", "accent": "#64748b", "background": "#f3f4f6", "surface": "#ffffff", "text": "#1f2937", "muted": "#6b7280", "border": "#d1d5db", "success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"},
    "floresta": {"brand": "#166534", "sidebar": "#14532d", "accent": "#16a34a", "background": "#f0fdf4", "surface": "#ffffff", "text": "#1f3b2d", "muted": "#5f7669", "border": "#d1e7d7", "success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"},
    "roxo": {"brand": "#6b21a8", "sidebar": "#3b0764", "accent": "#7e22ce", "background": "#faf5ff", "surface": "#ffffff", "text": "#2e1065", "muted": "#6b5b7d", "border": "#e9d5ff", "success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"},
    "amarelo": {"brand": "#8a6d00", "sidebar": "#594700", "accent": "#8a6d00", "background": "#fffdf2", "surface": "#ffffff", "text": "#3d3518", "muted": "#746c48", "border": "#eadfae", "success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"},
    "laranja": {"brand": "#b93800", "sidebar": "#6f2200", "accent": "#b93800", "background": "#fff7ed", "surface": "#ffffff", "text": "#431407", "muted": "#8c5a3c", "border": "#fed7aa", "success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"},
}
THEME_DEFAULT = {"preset": "printers", "colors": THEME_PRESETS["printers"]}


def app_root():
    return os.path.dirname(sys.executable) if getattr(sys, "frozen", False) else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def static_root():
    return os.path.join(getattr(sys, "_MEIPASS", app_root()), "web")


def read_json(path, fallback):
    try:
        with open(path, "r", encoding="utf-8") as source:
            return json.load(source)
    except FileNotFoundError:
        return fallback


def write_json_atomic(path, value):
    import tempfile
    directory = os.path.dirname(path)
    os.makedirs(directory, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".service_", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as output:
            json.dump(value, output, ensure_ascii=False, indent=2)
            output.write("\n")
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def validate_theme(payload):
    if not isinstance(payload, dict):
        raise ValueError("As configurações de cores precisam ser um objeto.")
    preset = payload.get("preset")
    if not isinstance(preset, str) or preset not in {*THEME_PRESETS, "custom"}:
        raise ValueError("Selecione um modelo de cores válido.")
    if preset != "custom":
        fixed = dict(THEME_PRESETS[preset])
        fixed.update(THEME_FIXED_STATUS_COLORS)
        return {"preset": preset, "colors": fixed}
    colors = payload.get("colors")
    allowed_keys = (set(THEME_COLOR_KEYS), set(THEME_EDITABLE_COLOR_KEYS))
    if not isinstance(colors, dict) or set(colors) not in allowed_keys:
        raise ValueError("Informe as oito cores editáveis do tema.")
    cleaned = {}
    for key in THEME_EDITABLE_COLOR_KEYS:
        value = colors.get(key)
        if not isinstance(value, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise ValueError("Cada cor editável deve estar no formato hexadecimal #RRGGBB.")
        cleaned[key] = value.lower()
    cleaned.update(THEME_FIXED_STATUS_COLORS)
    return {"preset": "custom", "colors": cleaned}


def load_theme(root=None):
    root = root or app_root()
    raw = read_json(os.path.join(root, "config", "theme_config.json"), THEME_DEFAULT)
    # Migra o antigo preset sem descartar as cores de identidade já salvas.
    if isinstance(raw, dict) and raw.get("preset") == "viva":
        raw = {**raw, "preset": "custom"}
    try:
        return validate_theme(raw)
    except ValueError:
        return THEME_DEFAULT


def theme_stylesheet(theme):
    palette = validate_theme(theme)["colors"]
    variables = ":root{" + ";".join(f"--theme-{key}:{palette[key]}" for key in THEME_COLOR_KEYS) + "}"
    return variables + """
body.auth-page{background:var(--theme-background)!important;color:var(--theme-text)!important}
body.auth-page .auth-header,body.auth-page .auth-card-head{background:var(--theme-brand)!important;color:#fff!important}
body.auth-page .auth-card{background:var(--theme-surface)!important;border-color:var(--theme-border)!important}
body.auth-page .auth-card-body{background:var(--theme-surface)!important}
body.auth-page .auth-field{color:var(--theme-text)!important}
body.auth-page .auth-card-head p{color:#ffffffcc!important}
body.auth-page :is(.auth-field input,.auth-field select){background:var(--theme-surface)!important;border-color:var(--theme-border)!important;color:var(--theme-text)!important}
body.auth-page :is(.auth-field input,.auth-field select):focus{border-color:var(--theme-accent)!important;box-shadow:0 0 0 3px color-mix(in srgb,var(--theme-accent) 18%,transparent)!important}
body.auth-page :is(.auth-field small,.auth-secure-note,.auth-security,.auth-footer){color:var(--theme-muted)!important}
body.auth-page :is(.auth-submit,.btn-primary){background:var(--theme-accent)!important;border-color:var(--theme-accent)!important;color:#fff!important}
body.auth-page :is(.auth-submit,.btn-primary):hover{filter:brightness(.92)}
body.auth-page :is(.auth-secure-note i,.auth-security i){color:var(--theme-success)!important}
body:not(.auth-page),body.printer-dashboard{background:var(--theme-background)!important;color:var(--theme-text)!important}
body:not(.auth-page) :is(.header,.app-header),body.printer-dashboard .header,body.has-sidebar .header{background:var(--theme-brand)!important}
html.printers-shell-pending body::before,.app-sidebar{background:var(--theme-sidebar)!important}
:root{--sidebar-bg:var(--theme-sidebar);--sidebar-hover:var(--theme-accent);--app-header-bg:var(--theme-brand)}
body:not(.auth-page) :is(.app-card,.stat-card,.filter-card,.chart-card,.data-card,.filters-section,.settings-card,.settings-category,.expansion-section,.expansion-consumable,.modal-content){background-color:var(--theme-surface)!important;border-color:var(--theme-border)!important}
body:not(.auth-page) :is(.page-heading h1,.section-title,.app-card h2,.stat-value,.expansion-heading h3,.settings-card h2){color:var(--theme-text)!important}
body:not(.auth-page) :is(.breadcrumb,.page-heading p,.section-description,.stat-title,.settings-help,.settings-category-copy span){color:var(--theme-muted)!important}
body:not(.auth-page) a:not(.logo):not(.auth-brand):not(.sidebar-link):not(.header-nav a){color:var(--theme-accent)}
body:not(.auth-page) :is(.btn-primary,.button-primary,#openAddPrinter,#openAddConsumable,#openManualExchange){background:var(--theme-accent)!important;border-color:var(--theme-accent)!important;color:#fff!important}
body:not(.auth-page) :is(.btn-primary,.button-primary,#openAddPrinter,#openAddConsumable,#openManualExchange):hover{filter:brightness(.92)}
body:not(.auth-page) :is(.settings-category-icon,.settings-card-icon){background:color-mix(in srgb,var(--theme-accent) 12%,white)!important;color:var(--theme-accent)!important}
body:not(.auth-page) :is(input,select,textarea,button,.btn):focus-visible{outline-color:var(--theme-accent)!important}
body:not(.auth-page) :is(input,select,textarea):focus{border-color:var(--theme-accent)!important;box-shadow:0 0 0 3px color-mix(in srgb,var(--theme-accent) 18%,transparent)!important}
body.has-sidebar .sidebar-link[aria-current=page]{box-shadow:inset 2px 0 var(--theme-accent)!important}
body:not(.auth-page) :is(.settings-category,.settings-card,.app-card,.stat-card,.filter-card,.chart-card,.data-card,.filters-section,.data-table th,.data-table td){border-color:var(--theme-border)}
body.printer-dashboard .status-online{background:color-mix(in srgb,var(--theme-success) 16%,white)!important;color:var(--theme-success)!important}
body.printer-dashboard .status-alerta{background:color-mix(in srgb,var(--theme-warning) 18%,white)!important;color:var(--theme-warning)!important}
body.printer-dashboard :is(.status-error,.status-critical){background:color-mix(in srgb,var(--theme-danger) 14%,white)!important;color:var(--theme-danger)!important}
body:not(.auth-page) .home-dashboard :is(.home-panel-count.critical,.home-row-icon.critical){background:color-mix(in srgb,var(--theme-danger) 10%,white)!important;color:var(--theme-danger)!important}
body:not(.auth-page) .home-dashboard :is(.home-panel-count.alert,.home-row-icon.alert){background:color-mix(in srgb,var(--theme-warning) 14%,white)!important;color:var(--theme-warning)!important}
"""


def settings_defaults():
    return {
        "service": {"collectionIntervalMinutes": DEFAULT_INTERVAL_MINUTES, "webHost": "127.0.0.1", "webPort": PORT, "tlsEnabled": False, "tlsCertificatePath": "", "tlsPrivateKeyPath": "", "tlsServerName": ""},
        "access": {"ldapEnabled": False, "isActiveDirectory": False, "ldapsUrl": "", "baseDn": "", "caCertificatePath": "", "userDomain": "", "ldapBindUsername": "", "authenticationQuery": "sAMAccountName=", "userFilter": "&(objectClass=person)", "displayNameAttribute": "displayname", "emailAttribute": "mail", "defaultRole": "viewer", "viewerMembers": [], "technicianMembers": [], "adminMembers": []},
    }


def load_settings(root=None):
    root = root or app_root()
    defaults = settings_defaults()
    service_config = read_json(os.path.join(root, "config", "service_config.json"), {})
    access_config = read_json(os.path.join(root, "config", "access_config.json"), {})
    service = {**defaults["service"], **(service_config if isinstance(service_config, dict) else {})}
    access = {**defaults["access"], **(access_config if isinstance(access_config, dict) else {})}
    for key in ("ldapEnabled", "isActiveDirectory"):
        value = access.get(key)
        if isinstance(value, str) and value.strip().casefold() in ("true", "false"):
            access[key] = value.strip().casefold() == "true"
    if "authenticationQuery" not in access_config and access_config.get("usernameAttribute"):
        access["authenticationQuery"] = str(access_config["usernameAttribute"]).rstrip("=") + "="
    access.pop("usernameAttribute", None)
    access.pop("bindFormat", None)
    for obsolete in ("allowedGroupDn", "viewerGroupDn", "technicianGroupDn", "adminGroupDn", "nestedGroups"):
        access.pop(obsolete, None)
    for secret_field in ("ldapBindPassword", "_ldapBindPassword", "clearLdapBindPassword"):
        access.pop(secret_field, None)
    return {"service": service, "access": access}


def validate_settings(payload, root=None):
    current = load_settings(root)
    service_input = payload.get("service", {})
    access_input = payload.get("access", {})
    if not isinstance(service_input, dict) or not isinstance(access_input, dict):
        raise ValueError("Os grupos de configuração enviados são inválidos.")
    service = dict(current["service"])
    access = dict(current["access"])
    service_fields = ("webHost", "webPort", "collectionIntervalMinutes", "tlsEnabled", "tlsCertificatePath", "tlsPrivateKeyPath", "tlsServerName")
    access_fields = ("ldapEnabled", "isActiveDirectory", "ldapsUrl", "baseDn", "caCertificatePath", "userDomain", "ldapBindUsername", "authenticationQuery", "userFilter", "displayNameAttribute", "emailAttribute", "defaultRole")
    role_member_fields = ("viewerMembers", "technicianMembers", "adminMembers")
    for key in service_fields:
        if key in service_input:
            service[key] = service_input[key]
    for key in access_fields:
        if key in access_input:
            access[key] = access_input[key]
    for key in role_member_fields:
        if key in access_input:
            raw_members = access_input[key]
            if isinstance(raw_members, str):
                members = raw_members.splitlines()
            elif isinstance(raw_members, list) and all(isinstance(item, str) for item in raw_members):
                members = raw_members
            else:
                raise ValueError("Informe usuários como uma lista, um login por linha.")
            cleaned = []
            seen = set()
            for member in members:
                member = member.strip()
                key_member = member.casefold()
                if not member:
                    continue
                if len(member) > 256 or any(ord(char) < 32 for char in member):
                    raise ValueError("Cada usuário dos grupos precisa ter até 256 caracteres e não conter controles.")
                if key_member not in seen:
                    cleaned.append(member)
                    seen.add(key_member)
            if len(cleaned) > 500:
                raise ValueError("Cada grupo do Printers aceita até 500 usuários.")
            access[key] = cleaned

    host = str(service.get("webHost", "")).strip()
    if not host or len(host) > 253 or any(char.isspace() for char in host) or "/" in host or "://" in host:
        raise ValueError("Informe um endereço de interface válido, como 127.0.0.1 ou 0.0.0.0.")
    try:
        port = int(service.get("webPort"))
        interval = int(service.get("collectionIntervalMinutes"))
    except (TypeError, ValueError) as exc:
        raise ValueError("Porta e intervalo precisam ser números inteiros.") from exc
    if not 1024 <= port <= 65535:
        raise ValueError("A porta deve estar entre 1024 e 65535.")
    if not 5 <= interval <= 1440:
        raise ValueError("O intervalo de coleta deve estar entre 5 e 1440 minutos.")
    if not isinstance(service.get("tlsEnabled"), bool):
        raise ValueError("A opção HTTPS precisa ser verdadeira ou falsa.")
    certificate = str(service.get("tlsCertificatePath") or "").strip()
    private_key = str(service.get("tlsPrivateKeyPath") or "").strip()
    tls_server_name = str(service.get("tlsServerName") or "").strip()
    if len(tls_server_name) > 253 or any(c.isspace() for c in tls_server_name):
        raise ValueError("O nome DNS do certificado é inválido.")
    service.update({"webHost": host, "webPort": port, "collectionIntervalMinutes": interval, "tlsCertificatePath": certificate, "tlsPrivateKeyPath": private_key, "tlsServerName": tls_server_name})
    if service["tlsEnabled"]:
        if not certificate or not private_key:
            raise ValueError("Informe o certificado e a chave privada PEM antes de ativar HTTPS.")
        settings_root = Path(root or app_root()).resolve()
        certificate_path = Path(certificate).expanduser()
        private_key_path = Path(private_key).expanduser()
        if not certificate_path.is_absolute():
            certificate_path = settings_root / certificate_path
        if not private_key_path.is_absolute():
            private_key_path = settings_root / private_key_path
        if not certificate_path.is_file() or not private_key_path.is_file():
            raise ValueError("Não encontrei o certificado ou a chave privada no caminho informado.")
        try:
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.load_cert_chain(str(certificate_path), str(private_key_path))
        except (OSError, ssl.SSLError) as exc:
            raise ValueError("O certificado e a chave PEM não puderam ser carregados.") from exc

    ldaps_url = str(access.get("ldapsUrl") or "").strip()
    if ldaps_url:
        parsed = urlparse(ldaps_url)
        if (parsed.scheme.lower() not in ("ldap", "ldaps") or not parsed.hostname or parsed.username or parsed.password
                or parsed.path not in ("", "/") or parsed.query or parsed.fragment):
            raise ValueError("Use ldap://controlador.dominio.local:389 ou ldaps://controlador.dominio.local:636.")
        try:
            ldap_port = parsed.port or (636 if parsed.scheme.lower() == "ldaps" else 389)
        except ValueError as exc:
            raise ValueError("A porta do servidor LDAP é inválida.") from exc
        if not 1 <= ldap_port <= 65535:
            raise ValueError("A porta do servidor LDAP deve estar entre 1 e 65535.")
    for key in ("ldapEnabled", "isActiveDirectory"):
        if not isinstance(access.get(key), bool):
            raise ValueError("As opções LDAP precisam ser verdadeiras ou falsas.")
    for key in access_fields:
        if key in ("ldapEnabled", "isActiveDirectory"):
            continue
        value = str(access.get(key) or "").strip()
        if len(value) > 1024 or "\n" in value or "\r" in value:
            raise ValueError("Os parâmetros do Active Directory excedem o tamanho permitido.")
        access[key] = value
    if access["caCertificatePath"] and re.match(r"^(?:ldaps?|https?)://", access["caCertificatePath"], re.IGNORECASE):
        raise ValueError("O certificado da CA deve ser o caminho de um arquivo PEM, não o endereço do servidor. Deixe vazio para usar a confiança do sistema.")
    for key in ("displayNameAttribute", "emailAttribute"):
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*", access[key]):
            raise ValueError("Use um nome simples de atributo LDAP, sem filtro ou expressão.")
    query = access["authenticationQuery"]
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9-]*=", query):
        raise ValueError("A consulta de autenticação deve ser um atributo LDAP seguido de =, como sAMAccountName=.")
    user_filter = access["userFilter"].strip()
    if user_filter.startswith("(") and user_filter.endswith(")"):
        depth = 0
        wraps_all = True
        for index, char in enumerate(user_filter):
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth == 0 and index != len(user_filter) - 1:
                    wraps_all = False
                    break
        if wraps_all and depth == 0:
            user_filter = user_filter[1:-1]
    access["userFilter"] = user_filter
    if access["userFilter"] and not access["userFilter"].startswith(("&", "|", "!", "(")):
        access["userFilter"] = f"({access['userFilter']})"
    elif access["userFilter"].startswith(("&", "|", "!")) and not access["userFilter"].endswith(")"):
        raise ValueError("Use a sintaxe de filtro do Snipe-IT, por exemplo &(objectClass=person)(cn=*), sem parênteses externos.")
    if len(access["userFilter"]) > 512:
        raise ValueError("O filtro LDAP excede 512 caracteres.")
    if access["ldapEnabled"] and (not access["ldapsUrl"] or not access["baseDn"]):
        raise ValueError("Para ativar LDAP, informe o servidor e o DN base.")
    if access["defaultRole"] not in ("viewer", "technician"):
        raise ValueError("O perfil padrão LDAP deve ser Visualização ou Técnico. Administrador exige grupo explícito.")
    access.pop("bindFormat", None)
    access.pop("usernameAttribute", None)
    return {"service": service, "access": access}


def configure_logging(root=None):
    root = root or app_root()
    folder = os.path.join(root, "data", "logs")
    os.makedirs(folder, exist_ok=True)
    handler = RotatingFileHandler(os.path.join(folder, "printers-service.txt"), maxBytes=2_000_000, backupCount=4, encoding="utf-8")
    logging.basicConfig(level=logging.INFO, handlers=[handler], format="%(asctime)s %(levelname)s %(message)s", force=True)


def get_catalog(root=None):
    root = root or app_root()
    from .register_toner import load_printers, monitored_consumables
    printers = load_printers(root)
    result = []
    for printer in printers:
        consumables = monitored_consumables(root, printer)
        result.append({
            "id": printer.get("id"), "name": printer.get("name"), "serial": printer.get("serial"),
            "model": printer.get("model"), "manufacturer": printer.get("manufacturer", ""), "ip": printer.get("ip"),
            "assetTag": printer.get("assetTag", ""), "location": printer.get("location", ""),
            "macAddress": printer.get("macAddress", ""), "baseUrl": printer.get("baseUrl", ""),
            "maintenancePath": printer.get("maintenancePath", ""),
            "maintenanceAuthRequired": bool(printer.get("maintenanceAuthRequired", False)),
            "nodeName": printer.get("nodeName", ""),
            "printerPoolId": printer.get("printerPoolId", ""),
            "printerPoolName": printer.get("printerPoolName", ""),
            "consumables": consumables,
        })
    from .printer_pools import read_printer_pools
    return {"printers": result, "printerPools": read_printer_pools(root)}


def register_consumable_purchase(payload, root=None):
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
    try:
        from .toner_analyzer import analyze_root
        analyze_root(root, print_summary=False)
    except Exception:
        logging.exception("Compra registrada, mas não foi possível atualizar a análise")
    return {"added": added, "consumable": consumable.get("name"), "compatiblePrinterModels": compatible,
            "stockScopeType": allocation, "targetPrinterPoolId": target_pool_id,
            "targetPrinterPoolName": target_pool_name, "targetPrinterSerial": target_serial}


def available_stock(root=None):
    root = root or app_root()
    from .inventory_storage import load_pools
    from .register_toner import load_printers
    printers = {str(item.get("serial")): item for item in load_printers(root)}
    units = []
    for pool in load_pools(root):
        for item in pool.get("purchases", []):
            if item.get("stockStatus", "available") == "available":
                target = printers.get(str(pool.get("targetPrinterSerial") or ""), {})
                units.append({"id": item.get("id"), "path": pool.get("path"), "name": pool.get("consumableName"), "consumableKey": pool.get("consumableKey"), "brand": item.get("brand") or pool.get("brand"), "model": item.get("model") or pool.get("model"), "amountPaid": item.get("amountPaid"), "purchaseDate": item.get("purchaseDate"), "compatiblePrinterModels": pool.get("compatiblePrinterModels", []), "allocationType": pool.get("allocationType", "shared"), "targetPrinterModel": pool.get("targetPrinterModel", ""), "stockScopeType": pool.get("stockScopeType", pool.get("allocationType", "shared")), "targetPrinterPoolId": pool.get("targetPrinterPoolId", ""), "targetPrinterPoolName": pool.get("targetPrinterPoolName", ""), "targetPrinterSerial": pool.get("targetPrinterSerial", ""), "targetPrinterName": target.get("name", "")})
    return units


def update_stock_unit(payload, root=None):
    root = root or app_root()
    from .inventory_storage import update_available_unit
    selected = next((item for item in available_stock(root)
                     if item.get("id") == payload.get("unitId")
                     and item.get("path") == payload.get("path")), None)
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
    try:
        from .toner_analyzer import analyze_root
        analyze_root(root, print_summary=False)
    except Exception:
        logging.exception("Unidade atualizada, mas não foi possível atualizar a análise")
    return result


def move_stock(payload, root=None):
    root = root or app_root()
    from .inventory_storage import consume_manual_units, discard_manual_units
    units = [
        item for item in available_stock(root)
        if item.get("id") == payload.get("unitId")
        and (not payload.get("path") or item.get("path") == payload.get("path"))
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
    from .toner_analyzer import analyze_root
    analyze_root(root, print_summary=False)
    return {"changed": changed}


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


class PrintersRequestHandler(BaseHTTPRequestHandler):
    server_version = "Printers4.4"

    def log_message(self, fmt, *args):
        logging.info("%s - %s", self.address_string(), fmt % args)

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if getattr(self.server, "scheme", "http") == "https":
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        super().end_headers()

    def send_json(self, status, payload):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _client_is_loopback(self):
        try:
            return ipaddress.ip_address(str(self.client_address[0]).split("%", 1)[0]).is_loopback
        except ValueError:
            return False

    def _request_host_is_loopback(self):
        try:
            host_name = urlparse("//" + self.headers.get("Host", "")).hostname or ""
            return host_name.lower() == "localhost" or ipaddress.ip_address(host_name).is_loopback
        except ValueError:
            return False

    def _request_host_is_allowed(self):
        host_name = (urlparse("//" + self.headers.get("Host", "")).hostname or "").lower().rstrip(".")
        if not host_name:
            return False
        configured = load_settings(self.server.project_root)["service"]
        allowed = {
            str(getattr(self.server, "bind_host", "") or "").lower().rstrip("."),
            str(getattr(self.server, "server_address", ("",))[0] or "").lower().rstrip("."),
            str(configured.get("tlsServerName") or "").lower().rstrip("."),
            "localhost",
        }
        allowed.discard("")
        try:
            allowed.update(
                address[4][0].lower().rstrip(".")
                for address in socket.getaddrinfo(socket.gethostname(), None)
                if address[0] in (socket.AF_INET, socket.AF_INET6)
            )
        except OSError:
            pass
        if host_name in allowed:
            return True
        try:
            return ipaddress.ip_address(host_name).is_loopback
        except ValueError:
            return False

    def _client_uses_local_origin(self):
        return self._client_is_loopback() and self._request_host_is_loopback()

    def _request_origin_matches(self):
        try:
            host_name = urlparse("//" + self.headers.get("Host", "")).hostname or ""
            expected = f"{getattr(self.server, 'scheme', 'http')}://{self.headers.get('Host', '')}"
            origin = self.headers.get("Origin", "").rstrip("/")
            return bool(host_name) and origin == expected.rstrip("/")
        except (TypeError, ValueError):
            return False

    def _session_token(self):
        cookie = self.headers.get("Cookie", "")
        cookie_name = "__Host-printers_session" if self.server.scheme == "https" else "printers_session"
        for part in cookie.split(";"):
            name, separator, value = part.strip().partition("=")
            if separator and name == cookie_name:
                return value
        return ""

    def _session(self):
        token = self._session_token()
        session = self.server.auth_manager.get_session(token)
        if session and session.get("provider") == "ldap":
            try:
                access = load_settings(self.server.project_root).get("access", {})
                return self.server.auth_manager.refresh_ldap_session(token, access)
            except Exception:
                self.server.auth_manager.revoke_session(token)
                logging.exception("Falha ao revalidar o perfil LDAP da sessão")
                return None
        return session

    def _set_session_cookie(self, token):
        if self.server.scheme == "https":
            self.send_header("Set-Cookie", f"__Host-printers_session={token}; Path=/; HttpOnly; SameSite=Strict; Secure")
        else:
            self.send_header("Set-Cookie", f"printers_session={token}; Path=/; HttpOnly; SameSite=Strict")

    def _clear_session_cookie(self):
        if self.server.scheme == "https":
            self.send_header("Set-Cookie", "__Host-printers_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict; Secure")
        else:
            self.send_header("Set-Cookie", "printers_session=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict")

    def _redirect(self, location):
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _authorize_request(self, mutation=False):
        session = self._session()
        request_path = self.path.split("?", 1)[0]
        settings_path = (request_path.startswith("/api/settings") or request_path == "/settings.html"
                         or (request_path.startswith("/settings_") and request_path.endswith(".html")))
        if not session:
            if self.path.startswith("/api/") or self.path.startswith("/data/"):
                self.send_json(401, {"error": "Sua sessão terminou. Entre novamente."})
            else:
                try:
                    destination = self.path if self.path.startswith("/") and not self.path.startswith("//") else "/home.html"
                    encoded = quote(destination, safe="/?=&%")
                except Exception:
                    encoded = "/home.html"
                manager = self.server.auth_manager
                if not manager.local_admin_exists() and self._client_is_loopback():
                    self._redirect("/setup.html")
                else:
                    self._redirect(f"/login.html?next={encoded}")
            return None
        if settings_path and session["role"] != "admin":
            message = "Configurações disponíveis somente para Administradores."
            if request_path.startswith("/api/"):
                self.send_json(403, {"error": message})
            else:
                self.send_error(403, message)
            return None
        if mutation:
            if not self._request_origin_matches():
                self.send_json(403, {"error": "A origem da solicitação não foi validada."})
                return None
            if session["role"] not in {"technician", "admin"}:
                self.send_json(403, {"error": "Seu perfil permite somente visualização."})
                return None
        return session

    def _read_json_payload(self, maximum=1_000_000):
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > maximum:
            raise ValueError("Corpo da solicitação inválido.")
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Os dados enviados precisam ser um objeto.")
        return payload

    def _handle_auth_post(self, path):
        manager = self.server.auth_manager
        if path == "/api/auth/logout":
            if not self._request_origin_matches():
                self.send_json(403, {"error": "A origem da solicitação não foi validada."})
                return True
            manager.revoke_session(self._session_token())
            self.send_response(200)
            self.send_header("Cache-Control", "no-store")
            self._clear_session_cookie()
            self.end_headers()
            self.wfile.write(b"{\"loggedOut\":true}")
            return True
        if path not in ("/api/auth/login", "/api/auth/setup"):
            return False
        if not self._request_origin_matches():
            self.send_json(403, {"error": "A origem da solicitação não foi validada."})
            return True
        if self.server.scheme != "https" and not self._request_host_is_allowed():
            self.send_json(403, {"error": "O nome do servidor não está autorizado para autenticação."})
            return True
        try:
            payload = self._read_json_payload(16_384)
            if path == "/api/auth/setup":
                if not self._client_uses_local_origin():
                    self.send_json(403, {"error": "A criação inicial só pode ser feita no próprio servidor."})
                    return True
                identity = manager.create_initial_admin(payload.get("username"), payload.get("password"))
                token = manager.create_session(identity)
            else:
                identity = None
                access = dict(load_settings(self.server.project_root)["access"])
                if access.get("ldapBindUsername"):
                    from .secret_storage import read_ldap_bind_credential
                    access["_ldapBindPassword"] = read_ldap_bind_credential(self.server.project_root)
                token = manager.authenticate(payload.get("provider"), payload.get("username"), payload.get("password"),
                                             str(self.client_address[0]), access)
            next_path = str(payload.get("next") or "/home.html")
            if not next_path.startswith("/") or next_path.startswith("//") or "\\" in next_path:
                next_path = "/home.html"
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self._set_session_cookie(token)
            self.end_headers()
            self.wfile.write(json.dumps({"authenticated": True, "user": identity or manager.get_session(token),
                                         "next": next_path}, ensure_ascii=False).encode("utf-8"))
        except (ValueError, json.JSONDecodeError) as exc:
            self.send_json(400, {"error": str(exc)})
        except Exception:
            logging.exception("Falha interna na autenticação")
            self.send_json(500, {"error": "Não foi possível concluir a autenticação."})
        return True

    def do_GET(self):
        parsed = urlparse(self.path)
        if parsed.path == "/api/health":
            self.send_json(200, {"status": "ok", "port": self.server.server_address[1]})
            return
        if parsed.path == "/api/auth/status":
            access = load_settings(self.server.project_root)["access"]
            ldap_ready = bool(access.get("ldapEnabled") and access.get("ldapsUrl") and access.get("baseDn"))
            if access.get("ldapBindUsername"):
                from .secret_storage import has_ldap_bind_credential
                ldap_ready = ldap_ready and has_ldap_bind_credential(self.server.project_root)
            self.send_json(200, {"setupRequired": not self.server.auth_manager.local_admin_exists(),
                                 "ldapEnabled": ldap_ready,
                                 "isLocal": self._client_uses_local_origin(),
                                 "secureRemoteRequired": False})
            return
        if parsed.path == "/api/theme.css":
            # O CSS público contém somente cores validadas, necessárias antes do login.
            content = theme_stylesheet(load_theme(self.server.project_root)).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/css; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(content)
            return
        if parsed.path == "/api/settings/theme":
            if not self._authorize_request():
                return
            self.send_json(200, load_theme(self.server.project_root))
            return
        if parsed.path == "/login.html":
            pass
        elif parsed.path == "/setup.html":
            if not self._client_uses_local_origin():
                self.send_error(403, "A configuração inicial só pode ser feita no próprio servidor.")
                return
            if self.server.auth_manager.local_admin_exists():
                self._redirect("/login.html")
                return
        elif parsed.path.rsplit(".", 1)[-1].lower() in {"css", "js", "ico", "png", "svg", "woff", "woff2"}:
            pass
        else:
            session = self._authorize_request()
            if not session:
                return
        if parsed.path == "/settings_dashboard.html":
            self._redirect("/settings.html")
            return
        if parsed.path == "/api/auth/me":
            session = self._session()
            if not session:
                self.send_json(401, {"error": "Sua sessão terminou."})
            else:
                self.send_json(200, {"user": session})
            return
        if parsed.path == "/api/settings":
            settings = load_settings(self.server.project_root)
            from .secret_storage import has_ldap_bind_credential
            settings["access"]["ldapBindPasswordConfigured"] = has_ldap_bind_credential(self.server.project_root)
            settings["access"]["adminMembersEditable"] = session["role"] == "admin"
            if session["role"] != "admin":
                settings["access"].pop("adminMembers", None)
            self.send_json(200, settings)
            return
        if parsed.path == "/api/printer-profiles":
            try:
                from .printer_profiles import SELECTOR_FIELDS, load_profiles
                self.send_json(200, {"manufacturers": load_profiles(self.server.project_root),
                                     "selectorFields": SELECTOR_FIELDS})
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                self.send_json(500, {"error": str(exc)})
            return
        if parsed.path == "/api/catalog":
            try:
                catalog = get_catalog(self.server.project_root)
                catalog["stock"] = available_stock(self.server.project_root)
                self.send_json(200, catalog)
            except Exception as exc:
                logging.exception("Falha ao carregar cadastro")
                self.send_json(500, {"error": str(exc)})
            return
        if parsed.path == "/api/stock":
            self.send_json(200, {"stock": available_stock(self.server.project_root)})
            return
        if parsed.path == "/api/replacements":
            try:
                from .history_storage import read_all_history
                self.send_json(200, {"events": read_all_history(self.server.project_root).get("events", [])})
            except Exception as exc:
                logging.exception("Falha ao carregar histórico de trocas")
                self.send_json(500, {"error": str(exc)})
            return
        requested = "home.html" if parsed.path == "/" else parsed.path.lstrip("/")
        root = Path(self.server.project_root).resolve()
        assets = Path(self.server.static_root).resolve()
        selected_root = root if requested == "data" or requested.startswith("data/") else assets
        target = (selected_root / requested).resolve()
        if selected_root not in target.parents and target != selected_root:
            self.send_error(403)
            return
        if not target.is_file():
            self.send_error(404)
            return
        content = target.read_bytes()
        if requested.lower().endswith(".html") and b"</head>" in content:
            theme_link = b'<link rel="stylesheet" href="/api/theme.css" data-printers-theme="true">'
            if b"data-printers-theme" not in content:
                content = content.replace(b"</head>", theme_link + b"</head>", 1)
            if requested.lower() not in {"login.html", "setup.html"} and b"auth_ui.js" not in content:
                loader = b'<script src="auth_ui.js"></script>'
                content = content.replace(b"</head>", loader + b"</head>", 1)
        content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in ("application/javascript", "application/json"):
            content_type += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self):
        path = urlparse(self.path).path
        if path.startswith("/api/auth/") and self._handle_auth_post(path):
            return
        session = self._authorize_request(mutation=True)
        if not session:
            return
        try:
            maximum = 1_000_000 if path == "/api/settings/printer-profiles" else (16_384 if path.startswith("/api/settings/") else 1_000_000)
            payload = self._read_json_payload(maximum)
            if path == "/api/settings/theme":
                theme = validate_theme(payload)
                write_json_atomic(os.path.join(self.server.project_root, "config", "theme_config.json"), theme)
                self.send_json(200, {"saved": True, "theme": theme})
            elif path == "/api/settings":
                settings = validate_settings(payload, self.server.project_root)
                if session["role"] != "admin":
                    settings["access"]["adminMembers"] = load_settings(self.server.project_root)["access"].get("adminMembers", [])
                config_root = os.path.join(self.server.project_root, "config")
                from .secret_storage import has_ldap_bind_credential, read_ldap_bind_credential, write_ldap_bind_credential
                access_input = payload.get("access", {})
                if (access_input.get("clearLdapBindPassword") and settings["access"].get("ldapEnabled")
                        and settings["access"].get("ldapBindUsername")):
                    raise ValueError("Desative LDAP ou remova a conta de serviço antes de apagar a senha de bind salva.")
                candidate_secret = ("" if access_input.get("clearLdapBindPassword") else
                                    access_input.get("ldapBindPassword") or read_ldap_bind_credential(self.server.project_root))
                if bool(settings["access"].get("ldapBindUsername")) != bool(candidate_secret):
                    raise ValueError("Preencha usuário e senha da conta de serviço juntos, ou deixe ambos vazios para busca anônima.")
                if access_input.get("clearLdapBindPassword"):
                    write_ldap_bind_credential(self.server.project_root, "")
                elif access_input.get("ldapBindPassword"):
                    write_ldap_bind_credential(self.server.project_root, access_input["ldapBindPassword"])
                if settings["access"].get("ldapEnabled") and settings["access"].get("ldapBindUsername") and not has_ldap_bind_credential(self.server.project_root):
                    raise ValueError("Informe e salve a senha da conta de serviço LDAP antes de ativar a autenticação.")
                write_json_atomic(os.path.join(config_root, "service_config.json"), settings["service"])
                write_json_atomic(os.path.join(config_root, "access_config.json"), settings["access"])
                self.send_json(200, {"saved": True, "restartRequired": True})
            elif path == "/api/settings/printer-profiles":
                from .printer_profiles import save_profiles
                inventory = read_json(os.path.join(self.server.project_root, "config", "printer_data.json"), [])
                requested = payload.get("manufacturers", [])
                requested_ids = {str(profile.get("id", "")).strip().casefold() for profile in requested if isinstance(profile, dict)}
                active_ids = {str(printer.get("manufacturer", "")).strip().casefold() for printer in inventory if printer.get("manufacturer")}
                if active_ids - requested_ids:
                    raise ValueError("Não remova um perfil associado a impressoras cadastradas.")
                profiles = save_profiles(payload, self.server.project_root)
                self.send_json(200, {"saved": True, "manufacturers": profiles})
            elif path == "/api/settings/ldap/connection-test":
                from .authentication import test_ldap_connection
                from .secret_storage import read_ldap_bind_credential
                access = validate_settings({"service": {}, "access": payload.get("access", {})}, self.server.project_root)["access"]
                bind_password = payload.get("ldapBindPassword") or read_ldap_bind_credential(self.server.project_root)
                result = test_ldap_connection(access, bind_password, payload.get("sampleUsername", ""))
                self.send_json(200, result)
            elif path == "/api/settings/ldap/test":
                from .authentication import authenticate_ldap
                from .secret_storage import read_ldap_bind_credential
                access = validate_settings({"service": {}, "access": payload.get("access", {})}, self.server.project_root)["access"]
                access["_ldapBindPassword"] = payload.get("ldapBindPassword") or read_ldap_bind_credential(self.server.project_root)
                identity = authenticate_ldap(payload.get("username"), payload.get("password"), access)
                identity.pop("_authorizationIds", None)
                self.send_json(200, {"tested": True, "user": identity})
            elif path == "/api/settings/tls/csr":
                from .tls_management import generate_csr
                result = generate_csr(self.server.project_root, payload.get("serverName"), payload.get("organization", ""))
                self.send_json(201, result)
            elif path == "/api/settings/tls/install":
                from .tls_management import install_certificate
                result = install_certificate(self.server.project_root, payload.get("requestId"), payload.get("certificate"))
                settings = load_settings(self.server.project_root)
                settings["service"]["tlsCertificatePath"] = result["certificatePath"]
                settings["service"]["tlsPrivateKeyPath"] = result["privateKeyPath"]
                settings["service"]["tlsServerName"] = result["serverName"]
                write_json_atomic(os.path.join(self.server.project_root, "config", "service_config.json"), settings["service"])
                self.send_json(200, {"installed": True, "restartRequired": True,
                                     "serverName": result["serverName"], "expiresAt": result["expiresAt"],
                                     "certificateCount": result["certificateCount"]})
            elif path == "/api/printers":
                from .register_printer import register_printer
                record = register_printer(payload, self.server.project_root)
                self.send_json(201, {"printer": record})
            elif path == "/api/printers/update":
                from .register_printer import update_printer
                record = update_printer(payload, self.server.project_root)
                self.send_json(200, {"printer": record})
            elif path == "/api/printers/remove":
                self.send_json(200, remove_printer(payload.get("serial"), self.server.project_root))
            elif path == "/api/consumables":
                self.send_json(201, register_consumable_purchase(payload, self.server.project_root))
            elif path == "/api/stock/movement":
                self.send_json(200, move_stock(payload, self.server.project_root))
            elif path == "/api/stock/update":
                self.send_json(200, update_stock_unit(payload, self.server.project_root))
            elif path == "/api/replacements/manual":
                from .history_storage import register_manual_replacement
                self.send_json(201, register_manual_replacement(payload, self.server.project_root))
            elif path == "/api/replacements/manual/update":
                from .history_storage import update_manual_replacement
                self.send_json(200, update_manual_replacement(payload, self.server.project_root))
            elif path == "/api/replacements/manual/delete":
                from .history_storage import delete_manual_replacement
                self.send_json(200, delete_manual_replacement(payload, self.server.project_root))
            else:
                self.send_error(404)
        except (ValueError, json.JSONDecodeError) as exc:
            self.send_json(400, {"error": str(exc)})
        except Exception as exc:
            logging.exception("Falha ao processar cadastro")
            self.send_json(500, {"error": str(exc)})


def make_http_server(root=None, host=None, port=None):
    from .authentication import AuthenticationManager

    project_root = root or app_root()
    service_config = read_json(os.path.join(project_root, "config", "service_config.json"), {})
    host = str(host or service_config.get("webHost") or HOST)
    port = int(port if port is not None else service_config.get("webPort") or PORT)
    server = ThreadingHTTPServer((host, port), PrintersRequestHandler)
    server.project_root = project_root
    server.auth_manager = AuthenticationManager(project_root)
    server.bind_host = host
    server.static_root = static_root()
    server.daemon_threads = True
    server.scheme = "http"
    if service_config.get("tlsEnabled"):
        certificate_path = Path(str(service_config.get("tlsCertificatePath") or "")).expanduser()
        private_key_path = Path(str(service_config.get("tlsPrivateKeyPath") or "")).expanduser()
        if not certificate_path.is_absolute():
            certificate_path = Path(project_root) / certificate_path
        if not private_key_path.is_absolute():
            private_key_path = Path(project_root) / private_key_path
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(str(certificate_path), str(private_key_path))
        server.socket = context.wrap_socket(server.socket, server_side=True)
        server.scheme = "https"
    return server


def run_collection_once():
    from . import printer_collector
    from .printer_collector import main as collect
    logging.info("Iniciando coleta completa")
    output = io.StringIO()
    clear_screen = printer_collector.clear_screen
    printer_collector.clear_screen = lambda: None
    try:
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            collect()
    finally:
        printer_collector.clear_screen = clear_screen
    for line in output.getvalue().splitlines():
        if line.strip():
            logging.info("%s", line.strip())
    logging.info("Coleta completa finalizada")


def collector_loop(stop_event, interval_minutes=DEFAULT_INTERVAL_MINUTES):
    interval_config = read_json(os.path.join(app_root(), "config", "service_config.json"), {})
    try:
        interval_minutes = max(5, int(interval_config.get("collectionIntervalMinutes", interval_minutes)))
    except (TypeError, ValueError):
        interval_minutes = DEFAULT_INTERVAL_MINUTES
    while not stop_event.is_set():
        try:
            run_collection_once()
        except Exception:
            logging.exception("Erro na coleta recorrente")
        stop_event.wait(max(5, interval_minutes) * 60)


def run_console():
    configure_logging()
    server = make_http_server()
    thread = threading.Thread(target=collector_loop, args=(threading.Event(),), daemon=True)
    thread.start()
    logging.info("Painel disponível em %s://%s:%s/", server.scheme, server.bind_host, server.server_address[1])
    server.serve_forever()


def run_web_only():
    configure_logging()
    server = make_http_server()
    logging.info("Painel de teste disponível em %s://%s:%s/", server.scheme, server.bind_host, server.server_address[1])
    try:
        server.serve_forever()
    finally:
        server.server_close()


try:
    import servicemanager
    import win32event
    import win32service
    import win32serviceutil

    class PrintersCollectorService(win32serviceutil.ServiceFramework):
        _svc_name_ = "printers"
        _svc_display_name_ = "printers"
        _svc_description_ = "Atualiza dados das impressoras e hospeda o painel local na porta 8964."

        def __init__(self, args):
            super().__init__(args)
            self.stop_event = win32event.CreateEvent(None, 0, 0, None)
            self.http = None

        def SvcStop(self):
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            win32event.SetEvent(self.stop_event)
            if self.http:
                threading.Thread(target=self.http.shutdown, daemon=True).start()

        def SvcDoRun(self):
            configure_logging()
            servicemanager.LogInfoMsg("Printers4.4 iniciado")
            self.http = make_http_server()
            threading.Thread(target=self.http.serve_forever, daemon=True).start()
            stop = threading.Event()
            worker = threading.Thread(target=collector_loop, args=(stop,), daemon=True)
            worker.start()
            win32event.WaitForSingleObject(self.stop_event, win32event.INFINITE)
            stop.set()
            self.http.server_close()
            worker.join(timeout=10)

except ImportError:
    PrintersCollectorService = None


def main(argv=None):
    import argparse
    import sys
    parser = argparse.ArgumentParser(description="Serviço local Printers4.4")
    parser.add_argument("--console", action="store_true", help="inicia painel e coleta no terminal")
    parser.add_argument("--web-only", action="store_true", help="inicia apenas o servidor web para validação local")
    parser.add_argument("--install-service", action="store_true", help="instala o serviço Windows (requer administrador)")
    parser.add_argument("--start-service", action="store_true", help="inicia o serviço Windows")
    parser.add_argument("--remove-service", action="store_true", help="remove o serviço Windows")
    parser.add_argument("--migrate-secrets", action="store_true", help="re-cifra o segredo LDAP no escopo de máquina (executar como SYSTEM)")
    parser.add_argument("--service", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--check-service-support", action="store_true", help="confere suporte de serviço sem alterar o Windows")
    args = parser.parse_args(argv)
    if args.console:
        run_console()
        return 0
    if args.web_only:
        run_web_only()
        return 0
    if args.migrate_secrets:
        from .secret_storage import migrate_ldap_bind_credential
        result = migrate_ldap_bind_credential(app_root())
        print(result)
        return 0 if result in ("ok", "skip") else 1
    if args.check_service_support:
        if PrintersCollectorService is None:
            print("Suporte indisponível")
            return 1
        print("Serviço disponível:", PrintersCollectorService._svc_name_)
        return 0
    if PrintersCollectorService is None:
        raise SystemExit("Suporte a serviço Windows indisponível. Reinstale o pacote completo do Printers4.4.")
    if args.service:
        import servicemanager
        servicemanager.Initialize()
        servicemanager.PrepareToHostSingle(PrintersCollectorService)
        servicemanager.StartServiceCtrlDispatcher()
        return 0
    if args.install_service:
        if not getattr(sys, "frozen", False):
            raise SystemExit("Gere o printers44.exe antes de instalar o serviço.")
        win32serviceutil.InstallService("printers44.printers_app.PrintersCollectorService", PrintersCollectorService._svc_name_, PrintersCollectorService._svc_display_name_, description=PrintersCollectorService._svc_description_, startType=win32service.SERVICE_AUTO_START, exeName=sys.executable, exeArgs="--service")
        return 0
    if args.start_service:
        win32serviceutil.StartService(PrintersCollectorService._svc_name_)
        return 0
    if args.remove_service:
        win32serviceutil.RemoveService(PrintersCollectorService._svc_name_)
        return 0
    win32serviceutil.HandleCommandLine(PrintersCollectorService)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
