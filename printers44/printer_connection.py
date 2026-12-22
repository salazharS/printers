"""Regras comuns de endereço e TLS para acesso web aos equipamentos.

HTTPS é aceito como configurado — nunca rebaixado silenciosamente para
HTTP. A validação do certificado é configurável com precedência:
impressora > perfil (``connection``) > settings/política > sistema.
``tlsVerify: false`` é exceção explícita (certificado autoassinado do
equipamento); ``tlsCaPath`` aponta a CA da empresa. Sem configuração,
vale a validação padrão do sistema.
"""

from urllib.parse import urlsplit, urlunsplit


def printer_base_url(printer):
    """Retorna a URL base da impressora, preservando http/https como dado."""
    ip = str(printer.get("ip") or "").strip()
    configured_url = str(printer.get("baseUrl") or f"http://{ip}").strip()
    parsed = urlsplit(configured_url)
    if parsed.scheme.lower() not in ("http", "https"):
        raise ValueError("A URL base da impressora precisa usar http:// ou https://.")
    if not parsed.netloc or not parsed.hostname:
        raise ValueError("A URL base da impressora precisa incluir o host.")
    if parsed.username or parsed.password:
        raise ValueError("Não coloque credenciais na URL base da impressora.")
    return urlunsplit(parsed._replace(fragment="")).rstrip("/")


def sanitized_base_url(value):
    """URL base segura p/ gravar/exibir: sem credenciais, ou "".

    ``printer_base_url`` rejeita credencial na URL; o fallback que
    gravava a URL crua vazava usuário/senha no retrato e em
    /api/printer-status. Aqui o userinfo é removido (host/porta/
    caminho ficam) e esquema/host/porta inválidos viram "".
    """
    text = str(value or "").strip()
    if not text:
        return ""
    try:
        parsed = urlsplit(text)
        host = parsed.hostname
        port = parsed.port
    except ValueError:
        return ""
    if parsed.scheme.lower() not in ("http", "https") or not host:
        return ""
    if port is not None and not 1 <= port <= 65535:
        return ""
    netloc = f"[{host}]" if ":" in host else host
    if port is not None:
        netloc = f"{netloc}:{port}"
    return urlunsplit((parsed.scheme.lower(), netloc, parsed.path,
                       parsed.query, "")).rstrip("/")


def _tls_value(source):
    """(verify, ca_path) de um dict, ou (None, '') se não configurado."""
    if not isinstance(source, dict):
        return None, ""
    ca_path = str(source.get("tlsCaPath") or "").strip()
    verify = source.get("tlsVerify", None)
    if isinstance(verify, str):
        lowered = verify.strip().casefold()
        if lowered in ("", "system", "true"):
            verify = True if lowered else None
        elif lowered == "false":
            verify = False
        else:  # string não reconhecida é tratada como caminho de CA
            ca_path = ca_path or verify.strip()
            verify = None
    if ca_path:
        return ca_path, ca_path
    if verify is False:
        return False, ""
    if verify is True:
        return True, ""
    return None, ""


def resolve_tls_verify(printer=None, profile=None, settings=None):
    """Valor ``verify`` do requests: True, False (exceção) ou caminho da CA."""
    connection = (profile or {}).get("connection") if isinstance(profile, dict) else None
    for source in (printer, connection, profile):
        verify, _ = _tls_value(source)
        if verify is not None:
            return verify
    if settings is not None:
        ca_path = str(getattr(settings, "tls_ca_path", "") or "").strip()
        if ca_path:
            return ca_path
        verify = getattr(settings, "tls_verify", True)
        if verify is False or isinstance(verify, str):
            return verify
    return True


def resolve_auth_scheme(printer=None, profile=None):
    """``form`` (padrão), ``basic`` ou ``digest`` — dado, não adivinhação."""
    connection = (profile or {}).get("connection") if isinstance(profile, dict) else None
    for source in (printer, connection, profile):
        if isinstance(source, dict):
            scheme = str(source.get("authScheme") or "").strip().casefold()
            if scheme:
                if scheme not in ("form", "basic", "digest"):
                    raise ValueError(f"authScheme inválido: {scheme!r}.")
                return scheme
    return "form"
