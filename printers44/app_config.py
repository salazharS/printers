"""Configuração, tema e caminhos da aplicação (Fase 5).

Extraído do god module printers_app: constantes, leitura/escrita JSON,
validação de tema/settings e logging. Sem regra de rota nem de coleta.
"""
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import re
import ssl
import sys
from pathlib import Path
from urllib.parse import urlparse


PORT = 8964
# Sem webHost configurado, o painel escuta só neste computador. Expor na rede
# é decisão explícita em config/service_config.json, nunca omissão.
HOST = "127.0.0.1"
DEFAULT_INTERVAL_MINUTES = 60

THEME_COLOR_KEYS = ("brand", "sidebar", "accent", "background", "surface", "text", "muted", "border", "success", "warning", "danger")
THEME_EDITABLE_COLOR_KEYS = THEME_COLOR_KEYS[:-3]
THEME_FIXED_STATUS_COLORS = {"success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"}
THEME_PRESETS = {
    "printers": {"brand": "#0053a5", "sidebar": "#003972", "accent": "#1767a8", "background": "#f8f9fa", "surface": "#ffffff", "text": "#24364b", "muted": "#5b6b7c", "border": "#dfe7ef", "success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"},
    "oceano": {"brand": "#075985", "sidebar": "#082f49", "accent": "#0e7490", "background": "#f0f9ff", "surface": "#ffffff", "text": "#163247", "muted": "#567184", "border": "#cfe4ef", "success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"},
    "grafite": {"brand": "#374151", "sidebar": "#111827", "accent": "#5b6b7c", "background": "#f3f4f6", "surface": "#ffffff", "text": "#1f2937", "muted": "#5b6b7c", "border": "#d1d5db", "success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"},
    "floresta": {"brand": "#166534", "sidebar": "#14532d", "accent": "#15803d", "background": "#f0fdf4", "surface": "#ffffff", "text": "#1f3b2d", "muted": "#5f7669", "border": "#d1e7d7", "success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"},
    "roxo": {"brand": "#6b21a8", "sidebar": "#3b0764", "accent": "#7e22ce", "background": "#faf5ff", "surface": "#ffffff", "text": "#2e1065", "muted": "#6b5b7d", "border": "#e9d5ff", "success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"},
    "amarelo": {"brand": "#8a6d00", "sidebar": "#594700", "accent": "#8a6d00", "background": "#fffdf2", "surface": "#ffffff", "text": "#3d3518", "muted": "#746c48", "border": "#eadfae", "success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"},
    "laranja": {"brand": "#b93800", "sidebar": "#6f2200", "accent": "#b93800", "background": "#fff7ed", "surface": "#ffffff", "text": "#431407", "muted": "#8c5a3c", "border": "#fed7aa", "success": "#16845b", "warning": "#f39c12", "danger": "#c43d3d"},
}
THEME_MODES = ("system", "light", "dark")
THEME_DEFAULT = {"preset": "printers", "mode": "system", "colors": THEME_PRESETS["printers"]}
# Tokens do modo escuro: superfícies/texto fixos legíveis; marca, lateral e
# destaque (clareado) continuam vindo da paleta escolhida.
# Status NÃO entra aqui: sucesso/atenção/erro são imutáveis também no escuro
# (#16845b/#f39c12/#c43d3d); legibilidade vem de badge sólido, não de variante.
THEME_DARK_TOKENS = {"background": "#0f1720", "surface": "#16222e", "text": "#e6eef6",
                     "muted": "#a8bdd1", "border": "#2b3d4f"}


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
    except (json.JSONDecodeError, UnicodeDecodeError, OSError):
        # Arquivo derivado corrompido/ilegível não derruba a API inteira:
        # quem chama decide reconstruir ou mostrar indisponível.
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
        if os.path.basename(directory) == "config":
            # A troca atômica perde a ACL específica; arquivos de config/
            # voltam à ACL restrita (serviço + SYSTEM + Administradores).
            try:
                from .secret_storage import restrict_sensitive_file
                restrict_sensitive_file(path)
            except (OSError, RuntimeError):
                logging.exception("Falha ao restringir a ACL de %s", os.path.basename(path))
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


THEME_CONTRAST_PAIRS = (
    ("text", "background", "Texto principal × fundo da página"),
    ("text", "surface", "Texto principal × cartões e painéis"),
    ("muted", "background", "Texto secundário × fundo da página"),
    ("muted", "surface", "Texto secundário × cartões e painéis"),
    ("accent", "background", "Destaque e ações × fundo da página"),
    ("accent", "surface", "Destaque e ações × cartões e painéis"),
    ("#ffffff", "brand", "Texto do cabeçalho × cabeçalho principal"),
    ("#ffffff", "sidebar", "Texto do menu × navegação lateral"),
    ("#ffffff", "accent", "Texto do botão principal × destaque e ações"),
)
THEME_MIN_CONTRAST = 4.5


def _relative_luminance(hex_color):
    channels = [int(hex_color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    linear = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in channels]
    return 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2]


def contrast_ratio(foreground, background):
    first, second = _relative_luminance(foreground), _relative_luminance(background)
    lighter, darker = max(first, second), min(first, second)
    return (lighter + 0.05) / (darker + 0.05)



def dark_palette(colors):
    """Paleta efetiva do modo escuro a partir das cores escolhidas."""
    palette = dict(colors)
    palette.update(THEME_DARK_TOKENS)
    # Sem ajuste de tom: accent (e demais cores escolhidas) valem
    # exatamente como o usuário escolheu, mesmo com baixa visibilidade
    # (decisão do Felipe, 2026-12-22).
    return palette


def theme_contrast_errors(colors, mode="system"):
    """Pares críticos abaixo de 4,5:1, só para aviso informativo na UI.

    Modo Sistema valida claro E escuro: ilegível num dos dois já recusa.
    """
    errors = []
    variants = []
    if mode in ("light", "system"):
        variants.append((colors, ""))
    if mode in ("dark", "system"):
        variants.append((dark_palette(colors), " (modo escuro)"))
    for palette, suffix in variants:
        for foreground, background, label in THEME_CONTRAST_PAIRS:
            fg = foreground if foreground.startswith("#") else palette[foreground]
            bg = background if background.startswith("#") else palette[background]
            if suffix and foreground == "#ffffff" and background == "accent":
                fg = THEME_DARK_TOKENS["background"]  # texto do botão no escuro
            ratio = contrast_ratio(fg, bg)
            if ratio < THEME_MIN_CONTRAST:
                errors.append(
                    f"{label}{suffix}: contraste {ratio:.2f}:1, abaixo do mínimo de "
                    f"{THEME_MIN_CONTRAST:.1f}:1."
                )
    return errors


def validate_theme(payload):
    if not isinstance(payload, dict):
        raise ValueError("As configurações de cores precisam ser um objeto.")
    preset = payload.get("preset")
    if not isinstance(preset, str) or preset not in {*THEME_PRESETS, "custom"}:
        raise ValueError("Selecione um modelo de cores válido.")
    mode = payload.get("mode") or "system"
    if mode not in THEME_MODES:
        raise ValueError("Modo de tema inválido: use 'system', 'light' ou 'dark'.")
    if preset != "custom":
        fixed = dict(THEME_PRESETS[preset])
        fixed.update(THEME_FIXED_STATUS_COLORS)
        return {"preset": preset, "mode": mode, "colors": fixed}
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
    # Contraste baixo NÃO bloqueia: quem decide é o usuário (decisão do
    # Felipe, 2026-12-21). theme_contrast_errors segue existindo só para
    # a UI mostrar o aviso informativo com par e razão.
    return {"preset": "custom", "mode": mode, "colors": cleaned}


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


def _user_themes_path(root):
    return os.path.join(root, "config", "user_themes.json")


def load_user_theme(root, username):
    """Tema pessoal do usuário (local ou LDAP, pela identidade da sessão)."""
    if not username:
        return None
    raw = read_json(_user_themes_path(root), {})
    if not isinstance(raw, dict):
        return None
    theme = raw.get(str(username).strip().casefold())
    if not isinstance(theme, dict):
        return None
    try:
        return validate_theme(theme)
    except ValueError:
        # Tema salvo antigo/ilegível nunca tranca o usuário: cai no global.
        return None


def save_user_theme(root, username, theme):
    """Grava (theme) ou limpa (None) o tema pessoal, preservando os demais."""
    path = _user_themes_path(root)
    raw = read_json(path, {})
    themes = raw if isinstance(raw, dict) else {}
    key = str(username).strip().casefold()
    if theme is None:
        themes.pop(key, None)
    else:
        themes[key] = validate_theme(theme)
    write_json_atomic(path, themes)


def load_effective_theme(root, username=None):
    """Precedência: tema pessoal do usuário > tema global."""
    return load_user_theme(root, username) or load_theme(root)


def theme_stylesheet(theme):
    validated = validate_theme(theme)
    palette = validated["colors"]
    mode = validated["mode"]
    variables = ":root{" + ";".join(f"--theme-{key}:{palette[key]}" for key in THEME_COLOR_KEYS) + "}"
    # Status (ajuste fino 2026-12-22): claro = pares EXATOS do original
    # (#d5f4e6/#27ae60, #fff3cd/#f39c12, #f8d7da/#e74c3c), sem tint
    # derivado; escuro sobrescreve para o sólido imutável abaixo.
    status_vars = """:root{--status-success-bg:#d5f4e6;--status-success-fg:#27ae60;--status-warning-bg:#fff3cd;--status-warning-fg:#f39c12;--status-danger-bg:#f8d7da;--status-danger-fg:#e74c3c;--status-offline-bg:#e2e8f0;--status-offline-fg:#475569;--stale-meter:#94a3b8;--kpi-blue-bg:#d8edfa;--kpi-blue-fg:#1688c5;--kpi-purple-bg:#eee4f8;--kpi-purple-fg:#8055b8}
:root{--toner-meter:#202124}
"""
    css = variables + status_vars + """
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
body:not(.auth-page) :is(.app-card,.stat-card,.filter-card,.chart-card,.data-card,.filters-section,.settings-card,.settings-category,.expansion-consumable,.modal-content){background-color:var(--theme-surface)!important;border-color:var(--theme-border)!important}
body:not(.auth-page) :is(.page-heading h1,.section-title,.app-card h2,.stat-value,.settings-card h2){color:var(--theme-text)!important}
body:not(.auth-page) :is(.breadcrumb,.page-heading p,.section-description,.stat-title,.settings-help,.settings-category-copy span){color:var(--theme-muted)!important}
body:not(.auth-page) a:not(.logo):not(.auth-brand):not(.sidebar-link):not(.header-nav a){color:var(--theme-accent)}
body:not(.auth-page) .breadcrumb a:not(.logo):not(.auth-brand):not(.sidebar-link):not(.header-nav a),body:not(.auth-page) a.btn.btn-back:not(.logo):not(.auth-brand):not(.sidebar-link):not(.header-nav a){color:color-mix(in srgb,var(--theme-accent) 40%,var(--theme-text))}
body:not(.auth-page) :is(.btn-primary,.button-primary,#openAddPrinter,#openAddConsumable,#openManualExchange){background:var(--theme-accent)!important;border-color:var(--theme-accent)!important;color:#fff!important}
body:not(.auth-page) :is(.btn-primary,.button-primary,#openAddPrinter,#openAddConsumable,#openManualExchange):hover{filter:brightness(.92)}
body:not(.auth-page) :is(.settings-category-icon,.settings-card-icon){background:color-mix(in srgb,var(--theme-text) 8%,var(--theme-surface))!important;color:var(--theme-text)!important}
body:not(.auth-page) .settings-category strong{color:var(--theme-text)!important}
body:not(.auth-page) :is(input,select,textarea,button,.btn):focus-visible{outline-color:var(--theme-accent)!important}
body:not(.auth-page) :is(input,select,textarea):focus{border-color:var(--theme-accent)!important;box-shadow:0 0 0 3px color-mix(in srgb,var(--theme-accent) 18%,transparent)!important}
body.has-sidebar .sidebar-link[aria-current=page]{box-shadow:inset 2px 0 var(--theme-accent)!important}
body:not(.auth-page) :is(.settings-category,.settings-card,.app-card,.stat-card,.filter-card,.chart-card,.data-card,.filters-section,.data-table th,.data-table td){border-color:var(--theme-border)}
body.printer-dashboard .status-online{background:var(--status-success-bg)!important;color:var(--status-success-fg)!important}
body.printer-dashboard .status-alerta{background:var(--status-warning-bg)!important;color:var(--status-warning-fg)!important}
body.printer-dashboard :is(.status-error,.status-critico,.status-critical){background:var(--status-danger-bg)!important;color:var(--status-danger-fg)!important}
body.printer-dashboard .status-offline{background:var(--status-offline-bg)!important;color:var(--status-offline-fg)!important}
body:not(.auth-page) .home-dashboard :is(.home-panel-count.critical,.home-row-icon.critical){background:var(--status-danger-bg)!important;color:var(--status-danger-fg)!important}
body:not(.auth-page) .home-dashboard :is(.home-panel-count.alert,.home-row-icon.alert){background:var(--status-warning-bg)!important;color:var(--status-warning-fg)!important}
body:not(.auth-page) :is(.table-container,.table-section,.table-header,.printers-table,.toner-all-table,.toner-purchase-table,.eco-table-card,.eco-table-scroll,.toast,.modal-content,.columns-dialog){background-color:var(--theme-surface)!important;color:var(--theme-text)!important;border-color:var(--theme-border)!important}
body:not(.auth-page) :is(table,.data-table,.printers-table,.toner-all-table,.eco-printer-table){background-color:var(--theme-surface)!important;color:var(--theme-text)!important}
body:not(.auth-page) :is(thead th,.data-table th){background-color:color-mix(in srgb,var(--theme-text) 8%,var(--theme-surface))!important;color:var(--theme-text)!important;border-color:var(--theme-border)!important}
body:not(.auth-page) :is(tbody td,.data-table td){background-color:var(--theme-surface)!important;color:var(--theme-text)!important;border-color:var(--theme-border)!important}
body:not(.auth-page) tbody tr:hover td{background-color:color-mix(in srgb,var(--theme-accent) 8%,var(--theme-surface))!important}
body:not(.auth-page) :is(.toast-title,.toast-message,.toast-text,.table-title){color:var(--theme-text)!important}
body:not(.auth-page) :is(.pagination button,.pagination-controls button,.action-buttons button,.table-actions button,.row-actions button,.icon-btn,.btn-icon){background-color:var(--theme-surface)!important;color:var(--theme-text)!important;border-color:var(--theme-border)!important}
body:not(.auth-page) .made-by,body:not(.auth-page) footer .made-by p{color:color-mix(in srgb,var(--theme-text) 16%,var(--theme-background))!important}
"""
    dark = dark_palette(palette)
    dark_vars = ":root{" + ";".join(
        f"--theme-{key}:{dark[key]}" for key in THEME_COLOR_KEYS if key in dark) + "}"
    dark_css = dark_vars + """
:root{--status-success-bg:var(--theme-success);--status-success-fg:#fff;--status-warning-bg:var(--theme-warning);--status-warning-fg:#111;--status-danger-bg:var(--theme-danger);--status-danger-fg:#fff;--status-offline-bg:#475569;--status-offline-fg:#fff;--stale-meter:#8b949e;--kpi-blue-bg:#1767a8;--kpi-blue-fg:#fff;--kpi-purple-bg:#8055b8;--kpi-purple-fg:#fff;--toner-meter:#c9ced6}
body:not(.auth-page) :is(.btn-primary,.button-primary,#openAddPrinter,#openAddConsumable,#openManualExchange),body.auth-page :is(.auth-submit,.btn-primary){color:#0f1720!important}
:root{--eco-night:1}
body:not(.auth-page) .home-badge{background:color-mix(in srgb,var(--theme-accent) 18%,var(--theme-surface))!important;border-color:var(--theme-border)!important}
"""
    if mode == "dark":
        return css + dark_css
    if mode == "system":
        # Sistema: a media query reage à troca do aparelho sem reload; o CSS
        # já vem resolvido no <head>, sem flash de tema errado.
        return css + "@media (prefers-color-scheme: dark){" + dark_css + "}"
    return css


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
    if not isinstance(service_config, dict):
        service_config = {}
    if not isinstance(access_config, dict):
        access_config = {}
    service = {**defaults["service"], **service_config}
    access = {**defaults["access"], **access_config}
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
    # Fail-closed: perfil padrão desconhecido (inclusive "admin" gravado à mão
    # no JSON) vira Visualização. Administrador só por lista explícita.
    if access.get("defaultRole") not in ("viewer", "technician"):
        access["defaultRole"] = "viewer"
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
