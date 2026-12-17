"""Regras comuns de endereço para acesso web aos equipamentos."""

from urllib.parse import urlsplit, urlunsplit


def printer_base_url(printer):
    """Retorna a URL HTTP da impressora, migrando bases HTTPS antigas."""
    ip = str(printer.get("ip") or "").strip()
    configured_url = str(printer.get("baseUrl") or f"http://{ip}").strip()
    parsed = urlsplit(configured_url)
    if parsed.scheme.lower() == "https":
        parsed = parsed._replace(scheme="http")
    elif parsed.scheme.lower() != "http":
        raise ValueError("A URL base da impressora precisa usar http://.")
    if not parsed.netloc:
        raise ValueError("A URL base da impressora precisa incluir o host.")
    return urlunsplit(parsed).rstrip("/")
