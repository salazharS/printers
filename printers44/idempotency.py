"""Chaves de idempotência das escritas do usuário (Fase 4).

Compra e troca manual aceitam ``idempotencyKey`` (campo ou header
``Idempotency-Key``): repetir a mesma chave com o mesmo payload retorna o
resultado já commitado, sem duplicar; mesma chave com payload diferente é
conflito explícito. O registro fica em ``data/idempotency.json`` sob lock
próprio (não o lock de histórico, para poder envolver a operação inteira
sem deadlock com os locks internos).
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import tempfile
import threading
from contextlib import contextmanager
from datetime import datetime

_thread_lock = threading.Lock()


@contextmanager
def _file_lock(root):
    directory = os.path.join(str(root), "data")
    os.makedirs(directory, exist_ok=True)
    handle = open(os.path.join(directory, ".idempotency.lock"), "a+b")
    try:
        if os.name == "nt":
            import msvcrt
            handle.seek(0, os.SEEK_END)
            if handle.tell() == 0:
                handle.write(b"\0")
                handle.flush()
            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_LOCK, 1)
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        if os.name == "nt":
            import msvcrt
            handle.seek(0)
            try:
                msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
            except OSError:
                pass
        else:
            import fcntl
            fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
        handle.close()


def _path(root):
    return os.path.join(str(root), "data", "idempotency.json")


def _load(root):
    try:
        with open(_path(root), encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def _save(root, data):
    path = _path(root)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".idempotency_", suffix=".tmp",
                                     dir=os.path.dirname(path))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def _fingerprint(payload):
    relevant = {k: v for k, v in (payload or {}).items()
                if k not in ("idempotencyKey", "Idempotency-Key")}
    canonical = json.dumps(relevant, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def extract_key(payload):
    key = str((payload or {}).get("idempotencyKey") or "").strip()
    if len(key) > 200:
        raise ValueError("Chave de idempotência longa demais (máximo 200 caracteres).")
    return key


def run_idempotent(root, operation, payload, function):
    """Executa ``function()`` no máximo uma vez por (operação, chave).

    Sem chave, executa direto (compatibilidade). Com chave já registrada e
    mesmo payload, retorna cópia do resultado com ``idempotentReplay=True``.
    """
    key = extract_key(payload)
    if not key:
        return function()
    fingerprint = _fingerprint(payload)
    with _thread_lock, _file_lock(root):
        records = _load(root)
        record_key = f"{operation}:{key}"
        existing = records.get(record_key)
        if isinstance(existing, dict):
            if existing.get("fingerprint") != fingerprint:
                raise ValueError(
                    "Chave de idempotência já usada com dados diferentes.")
            replay = copy.deepcopy(existing.get("result") or {})
            replay["idempotentReplay"] = True
            return replay
        result = function()
        records[record_key] = {
            "fingerprint": fingerprint,
            "result": copy.deepcopy(result),
            "committedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        # Teto simples: mantém os registros mais recentes.
        if len(records) > 500:
            for old in list(records)[:-500]:
                records.pop(old, None)
        _save(root, records)
        return result
