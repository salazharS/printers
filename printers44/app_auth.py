"""Helpers puros de sessão/host/origem para as rotas (Fase 5).

Sem estado: recebem valores (headers, configuração, bind) e devolvem
decisões. O handler em app_routes só aplica o resultado. A gestão de
sessões/contas continua em authentication.AuthenticationManager.
"""

import ipaddress
import socket
from urllib.parse import urlparse


def session_cookie_name(scheme):
    return "__Host-printers_session" if scheme == "https" else "printers_session"


def session_token_from_cookie(cookie_header, scheme):
    name = session_cookie_name(scheme)
    for part in str(cookie_header or "").split(";"):
        key, separator, value = part.strip().partition("=")
        if separator and key == name:
            return value
    return ""


def set_session_cookie_header(scheme, token):
    base = f"{session_cookie_name(scheme)}={token}; Path=/; HttpOnly; SameSite=Strict"
    return base + "; Secure" if scheme == "https" else base


def clear_session_cookie_header(scheme):
    base = f"{session_cookie_name(scheme)}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict"
    return base + "; Secure" if scheme == "https" else base


def client_is_loopback(client_address):
    try:
        return ipaddress.ip_address(str(client_address).split("%", 1)[0]).is_loopback
    except ValueError:
        return False


def _host_name(host_header):
    return (urlparse("//" + str(host_header or "")).hostname or "").lower().rstrip(".")


def request_host_is_loopback(host_header):
    host_name = _host_name(host_header)
    if host_name == "localhost":
        return True
    try:
        return ipaddress.ip_address(host_name).is_loopback
    except ValueError:
        return False


def allowed_host_names(service_config, bind_host="", server_address_host=""):
    """Nomes/IPs pelos quais este painel pode ser chamado.

    Vêm da configuração (webHost/tlsServerName), do bind real e da
    própria máquina — nunca do header Host recebido.
    """
    configured = service_config or {}
    allowed = {
        str(bind_host or "").lower().rstrip("."),
        str(server_address_host or "").lower().rstrip("."),
        str(configured.get("webHost") or "").lower().rstrip("."),
        str(configured.get("tlsServerName") or "").lower().rstrip("."),
        "localhost",
    }
    allowed.discard("")
    allowed.discard("0.0.0.0")
    allowed.discard("::")
    try:
        allowed.add(socket.gethostname().lower().rstrip("."))
        allowed.add(socket.getfqdn().lower().rstrip("."))
        allowed.update(
            address[4][0].lower().rstrip(".")
            for address in socket.getaddrinfo(socket.gethostname(), None)
            if address[0] in (socket.AF_INET, socket.AF_INET6)
        )
    except OSError:
        pass
    allowed.discard("")
    return allowed


def host_name_is_allowed(host_name, allowed):
    host_name = str(host_name or "").lower().rstrip(".")
    if not host_name:
        return False
    if host_name in allowed:
        return True
    try:
        return ipaddress.ip_address(host_name).is_loopback
    except ValueError:
        return False


def request_host_is_allowed(host_header, allowed):
    return host_name_is_allowed(_host_name(host_header), allowed)


def request_origin_matches(origin_header, host_header, scheme, server_port, allowed):
    """Origem = nome permitido, mesmo esquema/porta do servidor e igual ao Host.

    Comparar só com o header Host aceitaria qualquer nome forjado.
    """
    try:
        origin = urlparse(str(origin_header or ""))
        host_name = _host_name(host_header)
        origin_host = (origin.hostname or "").lower().rstrip(".")
        if origin.scheme != scheme:
            return False
        if not origin_host or origin_host != host_name:
            return False
        if origin.path not in ("", "/") or origin.query or origin.fragment:
            return False
        origin_port = origin.port or (443 if origin.scheme == "https" else 80)
        if origin_port != server_port:
            return False
        return host_name_is_allowed(origin_host, allowed)
    except (TypeError, ValueError):
        return False


def safe_next_path(value, fallback="/home.html"):
    """Destino pós-login: somente caminho local, sem host nem backslash."""
    next_path = str(value or fallback)
    if not next_path.startswith("/") or next_path.startswith("//") or "\\" in next_path:
        return fallback
    return next_path
