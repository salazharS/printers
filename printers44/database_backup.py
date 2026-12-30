"""Backup do banco SQLite canônico (v5.1).

Configuração e estado ficam no próprio banco (settings), como as
notificações. O backup usa a API online do SQLite
(``Connection.backup``): cópia consistente mesmo com o serviço
coletando, sem parar nada. Escrita em temporário no destino +
rename; retenção apaga só arquivos do padrão próprio.

Default ligado, diário, em ``data/backups`` com retenção de 7: o
incidente de 2026-12-30 (update zerou o banco) mostrou que backup
opcional desligado não protege ninguém. O administrador pode
desligar, mudar intervalo, destino e retenção na tela.
"""

from __future__ import annotations

import logging
import re
import sqlite3
import threading
from datetime import datetime, timedelta
from pathlib import Path

from .canonical_store import canonical_db_path

CONFIG_KEY = "backup.database"
STATE_KEY = "backup.database.state"
BACKUP_PATTERN = re.compile(
    r"^printers-backup-\d{8}-\d{6}(-\d+)?\.sqlite3$")
_lock = threading.Lock()


class BackupError(RuntimeError):
    """Falha de backup com mensagem segura para tela/log."""


def default_config():
    return {
        "enabled": True,
        "intervalHours": 24,
        "destination": "",
        "retention": 7,
    }


def load_config(root):
    from .storage import get_document
    config = default_config()
    stored = get_document(root, CONFIG_KEY, {})
    if isinstance(stored, dict):
        for key in config:
            if key in stored:
                config[key] = stored[key]
    try:
        return validate_config(config)
    except ValueError:
        return default_config()


def validate_config(payload, current=None):
    if not isinstance(payload, dict):
        raise ValueError("A configuração de backup é inválida.")
    merged = default_config()
    if isinstance(current, dict):
        merged.update({k: current[k] for k in merged if k in current})
    merged.update({k: payload[k] for k in merged if k in payload})
    enabled = merged["enabled"]
    if not isinstance(enabled, bool):
        raise ValueError("Ativar backup deve ser verdadeiro ou falso.")
    try:
        interval = int(merged["intervalHours"])
    except (TypeError, ValueError):
        raise ValueError("Intervalo de backup deve ser um número de horas.")
    if isinstance(merged["intervalHours"], bool) or not 1 <= interval <= 720:
        raise ValueError("Intervalo de backup deve ficar entre 1 e 720 horas.")
    try:
        retention = int(merged["retention"])
    except (TypeError, ValueError):
        raise ValueError("Retenção deve ser um número de backups.")
    if isinstance(merged["retention"], bool) or not 1 <= retention <= 365:
        raise ValueError("Retenção deve ficar entre 1 e 365 backups.")
    destination = str(merged["destination"] or "").strip()
    if len(destination) > 500 or "\n" in destination or "\r" in destination:
        raise ValueError("Pasta de destino do backup inválida.")
    return {"enabled": enabled, "intervalHours": interval,
            "destination": destination, "retention": retention}


def save_config(root, config):
    from .storage import set_document
    set_document(root, CONFIG_KEY, validate_config(config))


def load_state(root):
    from .storage import get_document
    state = get_document(root, STATE_KEY, {})
    return state if isinstance(state, dict) else {}


def _save_state(root, state):
    from .storage import set_document
    set_document(root, STATE_KEY, state)


def resolve_destination(root, config):
    destination = str(config.get("destination") or "").strip()
    if not destination:
        return Path(root) / "data" / "backups"
    path = Path(destination)
    return path if path.is_absolute() else Path(root) / path


def backup_status(root):
    config = load_config(root)
    return {**config,
            "effectiveDestination": str(resolve_destination(root, config)),
            "state": load_state(root)}


def _apply_retention(destination, retention):
    candidates = [path for path in destination.iterdir()
                  if path.is_file() and BACKUP_PATTERN.match(path.name)]
    candidates.sort(key=lambda path: path.name, reverse=True)
    removed = []
    for path in candidates[retention:]:
        try:
            path.unlink()
            removed.append(path.name)
        except OSError:
            logging.warning("Backup antigo não removido: %s", path.name)
    return removed


def run_backup(root, trigger="manual", now=None):
    """Faz um backup agora; devolve o estado gravado ou levanta BackupError."""
    now = now or datetime.now().astimezone()
    config = load_config(root)
    destination = resolve_destination(root, config)
    state = load_state(root)
    state["lastAttemptAt"] = now.isoformat(timespec="seconds")
    state["lastTrigger"] = trigger
    with _lock:
        try:
            db_path = canonical_db_path(root)
            if not db_path.is_file():
                raise BackupError("Banco de dados não encontrado para backup.")
            destination.mkdir(parents=True, exist_ok=True)
            stamp = now.strftime("%Y%m%d-%H%M%S")
            final = destination / f"printers-backup-{stamp}.sqlite3"
            suffix = 2
            while final.exists():
                final = destination / f"printers-backup-{stamp}-{suffix}.sqlite3"
                suffix += 1
            temporary = destination / f".{final.name}.tmp"
            source = sqlite3.connect(
                f"file:{db_path}?mode=ro", uri=True, timeout=30)
            try:
                target = sqlite3.connect(str(temporary), timeout=30)
                try:
                    source.backup(target)
                    check = target.execute(
                        "PRAGMA integrity_check").fetchone()
                    if not check or check[0] != "ok":
                        raise BackupError(
                            "O backup gerado não passou na verificação "
                            "de integridade.")
                finally:
                    target.close()
            finally:
                source.close()
            temporary.replace(final)
            removed = _apply_retention(destination, config["retention"])
            state.update({
                "lastSuccessAt": now.isoformat(timespec="seconds"),
                "lastFile": final.name,
                "lastDestination": str(destination),
                "lastSizeBytes": final.stat().st_size,
                "lastError": "",
                "removedByRetention": removed,
            })
            _save_state(root, state)
            logging.info("Backup do banco concluído: %s (%s bytes)",
                         final.name, state["lastSizeBytes"])
            return state
        except BackupError as exc:
            state["lastError"] = str(exc)
            _save_state(root, state)
            raise
        except (OSError, sqlite3.Error) as exc:
            message = (
                f"Não foi possível gravar o backup em {destination}: {exc}. "
                "Confira se a pasta existe e se a conta do serviço tem "
                "permissão de escrita nela.")
            state["lastError"] = message
            try:
                _save_state(root, state)
            except Exception:
                pass
            raise BackupError(message) from exc


def _parse_time(value):
    try:
        parsed = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.astimezone()


def backup_due(root, now=None):
    now = now or datetime.now().astimezone()
    config = load_config(root)
    if not config["enabled"]:
        return False
    state = load_state(root)
    last_success = _parse_time(state.get("lastSuccessAt"))
    if last_success and now - last_success < timedelta(
            hours=config["intervalHours"]):
        return False
    last_attempt = _parse_time(state.get("lastAttemptAt"))
    if state.get("lastError") and last_attempt and \
            now - last_attempt < timedelta(hours=1):
        return False  # falhou há pouco: tenta de novo em 1h, não a cada coleta
    return True


def maybe_run_scheduled_backup(root, now=None):
    """Chamado pelo worker após a coleta; nunca derruba o serviço."""
    try:
        if backup_due(root, now=now):
            return run_backup(root, trigger="agendado", now=now)
    except Exception:
        logging.exception("Backup agendado do banco falhou")
    return None
