"""Resolução de credencial de impressora com escopo (Fase 3).

Precedência documentada (primeiro com senha vence):
1. escopo ``printer`` — cofre da impressora (serial);
2. escopo ``profile`` — cofre do perfil/fabricante-família;
3. escopo ``global`` — ``config/printer_credentials.txt`` legado.

Quando a base canônica existe, os registros ``credential`` (só referência
de cofre, nunca segredo) indicam os arquivos na mesma precedência; sem
banco, valem os caminhos convencionais de ``secret_storage``. Variável de
ambiente explícita continua podendo sobrepor no login (ver coletor).
Segredo nunca é logado nem devolvido fora do uso imediato no login.
"""

from __future__ import annotations

from pathlib import Path

from .secret_storage import credential_scope_path, read_credentials_file

_PRECEDENCE = ("printer", "profile", "global")


def _canonical_candidates(root, printer, profile_id):
    """(scope, path) a partir dos registros credential, se houver banco."""
    try:
        from .canonical_store import CanonicalStore, canonical_db_path
        if not canonical_db_path(root).is_file():
            return []
        with CanonicalStore.open_for_root(root) as store:
            refs = store.list_credential_refs()
            record = None
            serial = str((printer or {}).get("serial") or "")
            if serial:
                record = store.get_printer_by_serial(serial)
    except Exception:
        return []
    printer_id = record.id if record else (printer or {}).get("id")
    matched = []
    for ref in refs:
        if ref.scope == "printer" and ref.printer_id != printer_id:
            continue
        if ref.scope == "profile" and ref.profile_id.casefold() != str(profile_id or "").casefold():
            continue
        if not ref.vault_ref.startswith("dpapi:"):
            continue
        relative = ref.vault_ref[len("dpapi:"):]
        path = (Path(root) / relative).resolve()
        # Referência só pode apontar para dentro de config/ da instalação.
        if Path(root).resolve() not in path.parents:
            continue
        matched.append((ref.scope, path))
    matched.sort(key=lambda item: _PRECEDENCE.index(item[0]))
    return matched


def credential_candidates(root, printer, profile_id=None):
    """Candidatos (scope, path) na ordem de precedência, sem duplicar."""
    printer = printer or {}
    profile_id = profile_id or printer.get("manufacturer") or printer.get("profileId") or ""
    candidates = _canonical_candidates(root, printer, profile_id)
    conventional = []
    serial = str(printer.get("serial") or printer.get("id") or "")
    if serial:
        conventional.append(("printer", credential_scope_path(root, "printer", serial)))
    if profile_id:
        conventional.append(("profile", credential_scope_path(root, "profile", profile_id)))
    conventional.append(("global", credential_scope_path(root, "global")))
    seen = {str(path) for _, path in candidates}
    for scope, path in conventional:
        if str(path) not in seen:
            candidates.append((scope, path))
    # Canônicos já vêm ordenados; convencionais seguem a mesma ordem.
    return candidates


def resolve_printer_credential(root, printer, profile_id=None, reader=None):
    """Primeira credencial com senha na precedência, ou {} se nenhuma.

    ``reader(path) -> dict`` é injetável para teste sem DPAPI.
    """
    reader = reader or read_credentials_file
    for scope, path in credential_candidates(root, printer, profile_id):
        if not Path(path).is_file():
            continue
        credentials = reader(path) or {}
        if credentials.get("password"):
            return {"username": credentials.get("username", ""),
                    "password": credentials["password"], "scope": scope}
    return {}
