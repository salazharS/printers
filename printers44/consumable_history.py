"""Compatibilidade de histórico sobre o SQLite (v5)."""


def load_history(directory=None):
    from .history_storage import read_all_history
    return read_all_history(directory)


def record_collection(samples, directory=None, run_id=None, collected_at=None,
                      bootstrap=False, min_observation_interval_seconds=None):
    from .history_storage import record_collection as save_collection
    return save_collection(
        samples, root=directory, run_id=run_id, collected_at=collected_at,
        bootstrap=bootstrap,
        min_observation_interval_seconds=min_observation_interval_seconds)
