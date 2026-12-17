"""Verificação isolada de conectividade de impressoras por ping."""

import platform
import re
import subprocess
import sys
from datetime import datetime


def monitor_status_is_alert(status, normal_status_pattern=None):
    """Estados normais de atividade não devem gerar alerta no monitor."""
    normalized = " ".join(str(status or "").split()).casefold()
    pattern = normal_status_pattern or r"^(em espera|imprimindo|pronta|sleep)$"
    return bool(normalized and not re.search(pattern, normalized, re.IGNORECASE))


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
