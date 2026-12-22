"""Verificação isolada de conectividade de impressoras por ping."""

import errno
import ipaddress
import platform
import re
import socket
import subprocess
import sys
import time
from datetime import datetime
from urllib.parse import urlparse


def monitor_status_is_alert(status, normal_status_pattern=None):
    """Estados normais vêm do perfil (dado); ver operational_state."""
    from .operational_state import monitor_is_alert
    return monitor_is_alert(status, normal_status_pattern)


def check_printer(ip, timeout_ms=1500):
    """Retorna resultado do ping sem interferir nas consultas HTTP da impressora."""
    if platform.system().lower() == "windows":
        command = ["ping", "-n", "1", "-w", str(timeout_ms), str(ip)]
    else:
        timeout_seconds = max(1, (timeout_ms + 999) // 1000)
        command = ["ping", "-c", "1", "-W", str(timeout_seconds), str(ip)]

    checked_at = datetime.now().astimezone().isoformat(timespec="seconds")
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=(timeout_ms / 1000) + 2, check=False)
        output = (result.stdout or "") + " " + (result.stderr or "")
        match = re.search(r"(?:time|tempo)[=<]\s*([\d.,]+)\s*ms", output, re.IGNORECASE)
        latency = float(match.group(1).replace(",", ".")) if match else None
        return {"reachable": result.returncode == 0, "checkedAt": checked_at, "latencyMs": latency}
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"reachable": False, "checkedAt": checked_at, "latencyMs": None, "error": str(exc)}


_HOSTNAME_RE = re.compile(
    r"^(?=.{1,253}$)[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(?:\.[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$")


def _valid_host(host):
    """IP ou hostname simples; nada que vire flag/argumento do ping."""
    host = str(host or "").strip()
    if not host or host.startswith("-"):
        return None
    try:
        return str(ipaddress.ip_address(host))
    except ValueError:
        return host if _HOSTNAME_RE.match(host) else None


def probe_reachability(base_url=None, ip=None, timeout_ms=1500):
    """Sonda leve: TCP na porta web e, se preciso, ping ICMP.

    ``reachable`` True = o equipamento responde na rede (TCP aceito ou
    recusado — RST também é resposta — ou ping OK): falha de coleta
    nesse caso é ERRO. Sem nenhuma resposta é OFFLINE. Timeout curto e
    host validado; nunca usa shell.
    """
    host = None
    port = 80
    checked_at = datetime.now().astimezone().isoformat(timespec="seconds")
    if base_url:
        try:
            parsed = urlparse(str(base_url))
            host = _valid_host(parsed.hostname)
            # parsed.port levanta ValueError p/ porta fora de 0-65535
            # ou não numérica (99999, :abc): host inválido, sem sonda
            # — a exceção não pode escapar como erro de coleta.
            parsed_port = parsed.port
        except ValueError:
            return {"reachable": False, "method": "none",
                    "checkedAt": checked_at, "latencyMs": None}
        if parsed_port is not None and not 1 <= parsed_port <= 65535:
            return {"reachable": False, "method": "none",
                    "checkedAt": checked_at, "latencyMs": None}
        port = parsed_port or (443 if parsed.scheme == "https" else 80)
    if host is None:
        host = _valid_host(ip)
    if host is None:
        return {"reachable": False, "method": "none",
                "checkedAt": checked_at, "latencyMs": None}
    started = time.monotonic()
    tcp_error = None
    try:
        with socket.create_connection((host, port), timeout=timeout_ms / 1000):
            return {"reachable": True, "method": "tcp",
                    "checkedAt": checked_at,
                    "latencyMs": round((time.monotonic() - started) * 1000, 1)}
    except OSError as exc:
        # Diagnóstico p/ suporte (só tipo/códigos, nada sensível): em
        # alguns Windows a porta fechada não vira recusa reconhecível
        # (timeout/firewall) e quem responde é o ping.
        tcp_error = {"type": type(exc).__name__,
                     "errno": getattr(exc, "errno", None),
                     "winerror": getattr(exc, "winerror", None)}
        # RST: host vivo, serviço web fora do ar -> responde, é ERRO.
        # No Windows a recusa pode vir como OSError genérico com
        # WSAECONNREFUSED (10061) em errno/winerror, sem a subclasse
        # ConnectionRefusedError; reconhecer os dois formatos.
        refused = {errno.ECONNREFUSED, 10061}  # 10061 = WSAECONNREFUSED
        if (isinstance(exc, ConnectionRefusedError)
                or getattr(exc, "errno", None) in refused
                or getattr(exc, "winerror", None) in refused):
            return {"reachable": True, "method": "tcp-refused",
                    "checkedAt": checked_at,
                    "latencyMs": round((time.monotonic() - started) * 1000, 1)}
    ping = check_printer(host, timeout_ms=timeout_ms)
    if ping.get("reachable"):
        return {"reachable": True, "method": "ping",
                "checkedAt": checked_at, "latencyMs": ping.get("latencyMs"),
                "tcpError": tcp_error}
    return {"reachable": False, "method": "none",
            "checkedAt": checked_at, "latencyMs": None,
            "tcpError": tcp_error}


def apply_ping_status(printer, ping_result):
    """Atualiza os campos de ping sem perder o resultado da consulta web."""
    if "webStatus" not in printer:
        printer["webStatus"] = printer.get("status") or "error"
    if "deviceMonitorStatus" not in printer:
        printer["deviceMonitorStatus"] = printer.get("monitorStatus")

    printer["ping"] = ping_result
    printer["pingStatus"] = "online" if ping_result.get("reachable") else "offline"
    monitor_status = printer.get("deviceMonitorStatus")

    if printer["webStatus"] == "error":
        printer["status"] = "error"
        printer["monitorStatus"] = monitor_status
        printer["monitorAlert"] = monitor_status_is_alert(monitor_status)
    elif printer["pingStatus"] == "offline":
        # O painel legado não conhece pingStatus; refletimos o problema como alerta
        # sem substituir webStatus, que continua indicando a consulta HTTP.
        printer["status"] = "alerta"
        printer["monitorStatus"] = "Sem resposta ao ping"
        printer["monitorAlert"] = True
    else:
        printer["status"] = printer["webStatus"]
        printer["monitorStatus"] = monitor_status
        printer["monitorAlert"] = monitor_status_is_alert(monitor_status)
    return printer


def _printer_keys(printer):
    return {str(printer.get(field)) for field in ("serial", "id", "ip") if printer.get(field) not in (None, "")}


def main():
    """A verificação independente por ping não faz parte do fluxo da 4.4."""
    print("Na Printers4.4, a conectividade é validada durante a coleta HTTP.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
