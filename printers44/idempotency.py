"""Chaves de idempotência das escritas do usuário (Fase 4).

Compra e troca manual aceitam ``idempotencyKey`` (campo ou header
``Idempotency-Key``): repetir a mesma chave com o mesmo payload retorna o
resultado já commitado, sem duplicar; mesma chave com payload diferente é
conflito explícito. O registro fica na tabela idempotency_record do banco (v5), sob lock
de processo para envolver a operação inteira sem duplicar.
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
    from .storage import open_store
    with _thread_lock:
        with open_store(root) as store:
            existing = store.get_idempotency(operation, key)
        if existing is not None:
            stored_fingerprint, stored_result = existing
            if stored_fingerprint != fingerprint:
                raise ValueError(
                    "Chave de idempotência já usada com dados diferentes.")
            replay = copy.deepcopy(stored_result or {})
            replay["idempotentReplay"] = True
            return replay
        result = function()
        with open_store(root) as store:
            store.put_idempotency(operation, key, fingerprint,
                                  copy.deepcopy(result))
        return result
