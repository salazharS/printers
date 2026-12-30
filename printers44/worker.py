"""Worker periódico de coleta (Fase 5).

Sem globais mutados: o coletor recebe um sink (callable de linha) e
escreve nele; nada de redirecionar stdout nem mutar globais do coletor.
Quem chama injeta coletor/logger para teste.
"""

import logging

from .app_config import DEFAULT_INTERVAL_MINUTES, app_root, load_settings


def _default_collector(sink):
    from .printer_collector import main as collect
    return collect(sink=sink)


def run_collection_once(collector=None, sink=None, logger=None):
    """Um ciclo de coleta; linhas do coletor vão para o log via sink."""
    logger = logger or logging.getLogger(__name__)
    if sink is None:
        def sink(line):
            if str(line).strip():
                logger.info("%s", str(line).strip())
    logger.info("Iniciando coleta completa")
    (collector or _default_collector)(sink)
    logger.info("Coleta completa finalizada")


def collector_loop(stop_event, interval_minutes=DEFAULT_INTERVAL_MINUTES,
                   root=None, collector=None, logger=None):
    logger = logger or logging.getLogger(__name__)
    from .storage import ensure_storage
    ensure_storage(root or app_root())
    interval_config = load_settings(root or app_root())["service"]
    try:
        interval_minutes = max(5, int(interval_config.get("collectionIntervalMinutes", interval_minutes)))
    except (TypeError, ValueError):
        interval_minutes = DEFAULT_INTERVAL_MINUTES
    while not stop_event.is_set():
        try:
            run_collection_once(collector=collector, logger=logger)
        except Exception:
            logger.exception("Erro na coleta recorrente")
        try:
            from .database_backup import maybe_run_scheduled_backup
            maybe_run_scheduled_backup(root or app_root())
        except Exception:
            logger.exception("Erro no backup agendado do banco")
        stop_event.wait(max(5, interval_minutes) * 60)
