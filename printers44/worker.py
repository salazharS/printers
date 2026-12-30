"""Worker periódico de coleta (Fase 5).

Sem globais mutados: o coletor recebe um sink (callable de linha) e
escreve nele; nada de redirecionar stdout nem mutar globais do coletor.
Quem chama injeta coletor/logger para teste.
"""

import logging
import threading
from datetime import datetime, timedelta, timezone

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


def should_collect(schedule, now, last_run, was_active, started_at,
                   interval_minutes):
    """Decisão da coleta automática neste tick (agenda + intervalo)."""
    from .collection_schedule import is_active, normalize_schedule
    schedule = normalize_schedule(schedule)
    interval = timedelta(minutes=max(5, interval_minutes))
    if not schedule["enabled"]:
        return last_run is None or now - last_run >= interval
    if not is_active(schedule, now):
        return False
    if schedule["collectOnWindowStart"] and not was_active:
        return True
    if last_run is None:
        return now - started_at >= interval
    return now - last_run >= interval


def collector_loop(stop_event, interval_minutes=DEFAULT_INTERVAL_MINUTES,
                   root=None, collector=None, logger=None):
    """Coleta automática no intervalo, respeitando a agenda configurada.

    A configuração é relida do banco a cada tick (mudar a agenda não
    exige reiniciar o serviço). Fora da janela, a coleta automática
    pausa; a manual ("Coletar agora") não passa por aqui e funciona
    sempre. Backup periódico é verificado em todo tick, independente
    da agenda de coleta.
    """
    logger = logger or logging.getLogger(__name__)
    from .collection_schedule import is_active
    from .storage import ensure_storage
    root = root or app_root()
    ensure_storage(root)
    started_at = datetime.now().astimezone()
    last_run = None
    was_active = False
    while not stop_event.is_set():
        now = datetime.now().astimezone()
        try:
            service = load_settings(root)["service"]
            interval = max(5, int(service.get(
                "collectionIntervalMinutes", interval_minutes)))
        except Exception:
            logger.exception("Erro ao ler configurações da coleta")
            service, interval = {}, max(5, interval_minutes)
        schedule = service.get("collectionSchedule") or {}
        active = is_active(schedule, now)
        if should_collect(schedule, now, last_run, was_active,
                          started_at, interval):
            try:
                if run_collection_once(collector=collector, logger=logger):
                    last_run = datetime.now().astimezone()
            except Exception:
                logger.exception("Erro na coleta recorrente")
                last_run = datetime.now().astimezone()
        was_active = active
        try:
            from .database_backup import maybe_run_scheduled_backup
            maybe_run_scheduled_backup(root)
        except Exception:
            logger.exception("Erro no backup agendado do banco")
        stop_event.wait(30)
