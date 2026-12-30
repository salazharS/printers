"""Bootstrap de armazenamento da v5: SQLite como fonte única.

Na primeira subida sobre uma instalação legada, os JSONs são migrados
uma única vez para ``data/printers.sqlite3`` (backup datado antes,
transação, conferência de contagens) e depois arquivados em
``data/archive/legacy-json-<carimbo>/`` — fora do caminho quente, só
para rollback manual de versão. O runtime não lê nem escreve JSON de
domínio migrado; segredos continuam no cofre DPAPI (arquivos .dpapi/.txt
em config/, nunca no banco em texto claro).

Se a migração falhar ou houver registro em quarentena, o comportamento
é falhar fechado: o serviço não sobe em modo legado silencioso. A
mensagem de erro diz onde está o backup e como restaurar.
"""

from __future__ import annotations

import logging
import os
import shutil
import threading
from datetime import datetime
from pathlib import Path

from .canonical_store import CanonicalStore, canonical_db_path

STORAGE_VERSION = 5

_lock = threading.Lock()
_ensured: dict = {}

# JSONs de domínio que a v5 abandona (fonte da migração única + arquivo).
_LEGACY_FILES = (
    "collected_data.json",
    "consumable_history.json",
    "config/printer_data.json",
    "config/printer_selectors.json",
    "config/service_config.json",
    "config/access_config.json",
    "config/theme_config.json",
    "config/user_themes.json",
    "config/local_users.json",
    "config/policy.json",
    "config/notifications_config.json",
    "config/config.json",
    "data/home_summary.json",
    "data/notifications_state.json",
    "data/pipeline_state.json",
    "data/idempotency.json",
)
_LEGACY_DIRS = ("data/history", "data/inventory", "config/backups")


class StorageMigrationError(RuntimeError):
    """Migração v5 não concluída: serviço não sobe (falha fechada)."""


def project_root(path=None) -> Path:
    if path is not None:
        return Path(path).resolve()
    from .history_storage import project_path

    return Path(project_path()).resolve()


def legacy_json_paths(root) -> list:
    """JSONs legados ainda presentes no caminho quente."""
    root = Path(root)
    found = []
    for relative in _LEGACY_FILES:
        if (root / relative).is_file():
            found.append(relative)
    for relative in _LEGACY_DIRS:
        directory = root / relative
        if directory.is_dir():
            for path in sorted(directory.rglob("*.json")):
                found.append(path.relative_to(root).as_posix())
    return found


def _archive_legacy_json(root: Path, backup_path=None) -> Path:
    """Move os JSONs legados para o arquivo datado (rollback manual)."""
    stamp = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S")
    destination = Path(backup_path) if backup_path else (
        root / "data" / "archive" / f"legacy-json-{stamp}")
    suffix = 2
    while destination.exists() and backup_path is None:
        destination = root / "data" / "archive" / f"legacy-json-{stamp}-{suffix}"
        suffix += 1
    for relative in legacy_json_paths(root):
        source = root / relative
        target = destination / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            target.unlink()
        shutil.move(str(source), str(target))
    # Diretórios legados vazios saem do caminho quente; qualquer arquivo
    # não-JSON (log, certificado) é preservado onde está.
    for relative in _LEGACY_DIRS:
        directory = root / relative
        if directory.is_dir():
            for current, dirs, files in os.walk(directory, topdown=False):
                if not dirs and not files:
                    try:
                        os.rmdir(current)
                    except OSError:
                        pass
    return destination


def _db_state(db_path: Path):
    """(pronto, quarentena, contagens) ou StorageMigrationError se ilegível."""
    if not db_path.is_file():
        return False, 0, {}
    try:
        with CanonicalStore(db_path) as store:
            marker = store.migration_completed()
            return (marker, len(store.list_quarantine()), store.counts())
    except Exception as exc:
        raise StorageMigrationError(
            "O banco SQLite da v5 existe mas não pôde ser aberto "
            f"({exc}). O serviço não vai subir em modo legado. Restaure "
            "data/printers.sqlite3 do backup ou a versão anterior com os "
            "JSONs arquivados em data/archive/.") from exc


def _prior_install_evidence(root) -> bool:
    archive_dir = root / "data" / "archive"
    backups_dir = root / "data" / "backups"
    return bool(
        (archive_dir.is_dir() and any(archive_dir.iterdir()))
        or (backups_dir.is_dir() and any(
            backups_dir.glob("printers-backup-*.sqlite3"))))


def _db_stamp(root, db_path):
    # Inclui o WAL: escrita recente pode não tocar o arquivo principal.
    parts = []
    for suffix in ("", "-wal"):
        try:
            stat = Path(str(db_path) + suffix).stat()
            parts.append((stat.st_mtime_ns, stat.st_size))
        except OSError:
            parts.append(None)
    return (*parts, _prior_install_evidence(root))


def ensure_storage(root=None) -> dict:
    """Garante o banco v5 pronto; migra+arquiva o legado na 1ª subida.

    Retorna o estado do armazenamento. Levanta StorageMigrationError
    (falha fechada) se a migração não puder ser concluída/conferida.
    """
    root = project_root(root)
    db_path = canonical_db_path(root)
    cache_key = str(root)
    stamp = None
    if db_path.is_file():
        stamp = _db_stamp(root, db_path)
    with _lock:
        # Cache quente: banco inalterado desde a última verificação
        # completa devolve o status guardado sem reabrir conexão, sem
        # contar tabelas e sem varrer JSON legado. Era o gargalo pós-v5:
        # cada open_store pagava ensure completo (dezenas por request).
        cached = _ensured.get(cache_key)
        if cached is not None and stamp is not None and cached[0] == stamp:
            return dict(cached[1])
        legacy = legacy_json_paths(root)
        marker, quarantine_count, counts = _db_state(db_path)
        fresh = bool(marker) and marker.get("sourceFingerprint") == "fresh-install-v5"
        ready = bool(marker) and not (fresh and legacy)
        if fresh and not legacy and _prior_install_evidence(root) and not any(
                counts.get(table, 0) for table in
                ("printer", "observation", "replacement_event",
                 "stock_unit", "counter_observation")):
            raise StorageMigrationError(
                "O banco SQLite está vazio (instalação nova), mas há "
                "backup de uma instalação anterior em data/archive/ ou "
                "data/backups/. O serviço não vai operar com banco "
                "zerado sobre uma instalação que tinha dados. Restaure "
                "o backup mais recente como data/printers.sqlite3 "
                "(serviço parado) ou remigre os JSONs de data/archive/.")
        if ready and not quarantine_count:
            if legacy:
                # Banco já migrado e JSON legado reapareceu (restauração
                # manual parcial?): arquiva sem ler — o banco manda.
                archive = _archive_legacy_json(root)
                logging.warning(
                    "JSONs legados arquivados sem leitura (banco v5 já "
                    "migrado): %s", archive)
        elif legacy:
            from .migrate_json import migrate

            try:
                report = migrate(root, force=True)
            except Exception as exc:
                raise StorageMigrationError(
                    "A migração dos JSONs para o SQLite (v5) falhou e o "
                    "serviço não vai subir em modo legado. Nenhum dado foi "
                    "apagado: os JSONs originais continuam no lugar e o "
                    "backup datado fica em data/archive/. Corrija a causa "
                    f"e suba de novo, ou restaure a versão anterior. Causa: {exc}"
                ) from exc
            if report.get("quarantine"):
                raise StorageMigrationError(
                    "A migração v5 encontrou registros ilegíveis "
                    f"({len(report['quarantine'])} em quarentena) e o serviço "
                    "não vai subir perdendo dado em silêncio. Os JSONs "
                    "originais continuam no lugar; backup em "
                    f"{report.get('backupPath')}. Detalhes na tabela "
                    "quarantine do banco e no log. Corrija os arquivos "
                    "legados e suba de novo, ou restaure a versão anterior.")
            archive = _archive_legacy_json(root, report.get("backupPath"))
            logging.info(
                "Migração v5 concluída: %s observações, %s trocas, %s "
                "unidades de estoque; JSONs arquivados em %s",
                report["counts"].get("observation"),
                report["counts"].get("replacement_event"),
                report["counts"].get("stock_unit"), archive)
        elif quarantine_count:
            raise StorageMigrationError(
                "A migração v5 deixou registros em quarentena e os JSONs "
                "legados não estão mais no caminho quente para corrigir. "
                "Restaure os JSONs de data/archive/ para os caminhos "
                "originais, corrija os registros e suba de novo, ou "
                "restaure a versão anterior.")
        else:
            if any(counts.get(table, 0) for table in
                   ("printer", "observation", "replacement_event",
                    "stock_unit", "counter_observation")):
                raise StorageMigrationError(
                    "Existe um banco SQLite com dados mas sem marca de "
                    "migração concluída e sem JSONs legados para conferir. "
                    "O serviço não vai presumir instalação nova. Restaure "
                    "o backup ou a versão anterior.")
            # Banco ausente/vazio mas há evidência de instalação anterior
            # (backup da migração arquivado ou backups do banco): falhar
            # fechado. Sumir o SQLite pós-v5 nunca vira "instalação nova"
            # silenciosa — foi assim que um banco zerado subiu em
            # 2026-12-30 sem ninguém perceber na hora.
            if _prior_install_evidence(root):
                raise StorageMigrationError(
                    "O banco SQLite (data/printers.sqlite3) está ausente "
                    "ou vazio, mas há backup de uma instalação anterior "
                    "em data/archive/ ou data/backups/. O serviço não "
                    "vai subir com banco zerado. Restaure o backup mais "
                    "recente como data/printers.sqlite3 (serviço parado) "
                    "ou remigre os JSONs de data/archive/.")
            # Instalação nova: banco nasce vazio, sem JSON nenhum.
            with CanonicalStore(db_path) as store:
                if store.migration_completed() is None:
                    store.mark_migration_completed(
                        "fresh-install-v5", {"counts": store.counts()})
        status = storage_status(root, ensure=False)
        if db_path.is_file():
            _ensured[cache_key] = (_db_stamp(root, db_path), status)
        return dict(status)


def storage_status(root=None, ensure: bool = True) -> dict:
    root = project_root(root)
    if ensure:
        return ensure_storage(root)
    db_path = canonical_db_path(root)
    status = {"backend": "sqlite", "storageVersion": STORAGE_VERSION,
              "dbPath": str(db_path), "schemaVersion": None,
              "counts": {}, "migration": None}
    if db_path.is_file():
        with CanonicalStore(db_path) as store:
            status["schemaVersion"] = store.schema_version
            status["counts"] = store.counts()
            status["migration"] = store.migration_completed()
    return status


def open_store(root=None) -> CanonicalStore:
    """Abre o banco garantindo a migração v5 (falha fechada)."""
    root = project_root(root)
    ensure_storage(root)
    return CanonicalStore(canonical_db_path(root))


def get_document(root, key, default=None):
    with open_store(root) as store:
        return store.get_setting(key, default)


def set_document(root, key, value) -> None:
    with open_store(root) as store:
        store.set_setting(key, value)
