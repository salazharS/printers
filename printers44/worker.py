"""Worker periódico de coleta (Fase 5).

Sem globais mutados: o coletor recebe um sink (callable de linha) e
escreve nele; nada de redirecionar stdout nem mutar globais do coletor.
Quem chama injeta coletor/logger para teste.
"""

import logging
import threading
from datetime import datetime, timezone

from .app_config import DEFAULT_INTERVAL_MINUTES, app_root, load_settings


def _default_collector(sink):
    from .printer_collector import main as collect
    return collect(sink=sink)


# Trava única de coleta: ciclo periódico e disparo manual nunca rodam
# juntos. O estado alimenta o feedback da tela de configurações.
_collection_lock = threading.Lock()
_collection_state = {
    "running": False,
    "trigger": None,
    "startedAt": None,
    "lastFinishedAt": None,
    "lastError": None,
}


def collection_status():
    return dict(_collection_state)


def run_collection_once(collector=None, sink=None, logger=None, trigger="scheduled", _lock_held=False):
    """Um ciclo de coleta; linhas do coletor vão para o log via sink.

    Retorna False sem coletar se já houver coleta em andamento.
    """
    if not _lock_held and not _collection_lock.acquire(blocking=False):
        return False
    logger = logger or logging.getLogger(__name__)
    if sink is None:
        def sink(line):
            if str(line).strip():
                logger.info("%s", str(line).strip())
    _collection_state.update(
        running=True, trigger=trigger,
        startedAt=datetime.now(timezone.utc).isoformat(), lastError=None)
    try:
        logger.info("Iniciando coleta completa")
        (collector or _default_collector)(sink)
        logger.info("Coleta completa finalizada")
    except Exception as exc:
        _collection_state["lastError"] = str(exc)
        raise
    finally:
        _collection_state.update(
            running=False,
            lastFinishedAt=datetime.now(timezone.utc).isoformat())
        _collection_lock.release()
    return True


def request_collection(collector=None, logger=None):
    """Dispara coleta manual em segundo plano; retorno imediato.

    Se já houver coleta em andamento, não dispara outra.
    """
    if _collection_state["running"]:
        return {"started": False, **collection_status()}

    # Adquire a trava aqui e transfere a posse para a thread: a
    # segunda chamada enxerga "em andamento" sem janela de corrida.
    if not _collection_lock.acquire(blocking=False):
        return {"started": False, **collection_status()}
    _collection_state.update(running=True, trigger="manual", lastError=None)

    def _run():
        try:
            run_collection_once(collector=collector, logger=logger,
                                trigger="manual", _lock_held=True)
        except Exception:
            (logger or logging.getLogger(__name__)).exception(
                "Erro na coleta manual")

    threading.Thread(target=_run, daemon=True, name="coleta-manual").start()
    return {"started": True, "running": True, "trigger": "manual",
            "startedAt": _collection_state["startedAt"],
            "lastFinishedAt": _collection_state["lastFinishedAt"],
            "lastError": None}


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
