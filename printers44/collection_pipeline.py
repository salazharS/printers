"""Pipeline de coleta com etapas, estado e pendências (Fase 4).

Etapas: coletar → registrar → reconciliar estoque → analisar → resumir
(+ retenção opcional). Cada etapa tem resultado próprio persistido em
tabela settings do banco; falha em reconciliar/analisar/resumir vira
pendência registrada e o resultado geral é ``partial`` — nunca sucesso
silencioso. Reexecutar o mesmo ``run_id`` pula etapas já concluídas
(retomável) e tenta de novo só as pendentes/falhas; as escritas em si
são idempotentes (``record_collection`` deduplica por ``runId`` e a
baixa de estoque por ``replacementEventId``).

Concorrência/deadline: ``collect_fleet`` roda no máximo ``workers``
impressoras por vez e cada uma tem orçamento total; quem estoura vira
erro de timeout daquela impressora sem atrasar as demais. ``fetch``
aplica timeouts connect/read, retry só em erro transitório com backoff,
teto de bytes da resposta e fecha a resposta.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

import requests

STAGES = ("collect", "record", "reconcile", "analyze", "summarize", "notify", "retention")
# Falha nestas etapas não invalida o que já commitou: vira pendência.
PENDING_STAGES = ("reconcile", "analyze", "summarize", "notify", "retention")


@dataclass(frozen=True)
class CollectionSettings:
    workers: int = 4
    connect_timeout: float = 5.0
    read_timeout: float = 15.0
    printer_budget_seconds: float = 90.0
    attempts: int = 2
    retry_backoff_seconds: float = 0.5
    max_response_bytes: int = 5_000_000
    retention_days: int = 0  # 0 = retenção desligada (padrão seguro)
    tls_verify: object = True
    tls_ca_path: str = ""

    @classmethod
    def from_sources(cls, policy=None, config=None):
        """Política (``values.collection``) + ``config.json`` (``collection``).

        ``config`` vence a política; valores fora de faixa são limitados a
        faixas seguras em vez de derrubar a coleta.
        """
        merged = {}
        values = getattr(policy, "values", None) or {}
        if isinstance(values.get("collection"), dict):
            merged.update(values["collection"])
        if isinstance(config, dict) and isinstance(config.get("collection"), dict):
            merged.update(config["collection"])

        def num(key, default, low, high):
            try:
                value = float(merged.get(key, default))
            except (TypeError, ValueError):
                value = float(default)
            return max(low, min(high, value))

        tls_verify = merged.get("tlsVerify", True)
        if isinstance(tls_verify, str) and tls_verify.strip().casefold() in ("", "system", "true"):
            tls_verify = True
        elif isinstance(tls_verify, str) and tls_verify.strip().casefold() == "false":
            tls_verify = False
        return cls(
            workers=int(num("workers", 4, 1, 32)),
            connect_timeout=num("connectTimeoutSeconds", 5, 0.1, 60),
            read_timeout=num("readTimeoutSeconds", 15, 0.1, 120),
            printer_budget_seconds=num("printerBudgetSeconds", 90, 1, 1800),
            attempts=int(num("attempts", 2, 1, 5)),
            retry_backoff_seconds=num("retryBackoffSeconds", 0.5, 0, 30),
            max_response_bytes=int(num("maxResponseBytes", 5_000_000, 1024, 50_000_000)),
            retention_days=int(num("retentionDays", 0, 0, 3650)),
            tls_verify=tls_verify,
            tls_ca_path=str(merged.get("tlsCaPath") or "").strip(),
        )


def deterministic_run_id(when=None, interval_minutes=60):
    """run_id estável dentro da janela do ciclo (repetir = mesmo ciclo)."""
    when = when or datetime.now().astimezone()
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    window = max(60, int(interval_minutes) * 60)
    start = int(when.timestamp()) // window * window
    stamp = datetime.fromtimestamp(start, tz=when.tzinfo).isoformat(timespec="seconds")
    return f"cycle:{stamp}"


class ResponseTooLarge(requests.exceptions.RequestException):
    """Resposta acima do teto de bytes: erro de perfil/equipamento, sem retry."""


class PrinterDeadlineExceeded(requests.exceptions.Timeout):
    """Orçamento total da impressora estourado."""


@dataclass
class FetchedPage:
    text: str
    url: str
    status_code: int = 200

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(
                f"HTTP {self.status_code}", response=self)


_TRANSIENT = (requests.exceptions.ConnectTimeout, requests.exceptions.ReadTimeout,
              requests.exceptions.ConnectionError)


def _remaining(deadline):
    return None if deadline is None else deadline - time.monotonic()


def _read_capped(response, max_bytes):
    iter_content = getattr(response, "iter_content", None)
    if callable(iter_content):
        chunks, total = [], 0
        for chunk in iter_content(chunk_size=65536):
            if not chunk:
                continue
            total += len(chunk)
            if total > max_bytes:
                raise ResponseTooLarge(
                    f"Resposta excedeu o teto de {max_bytes} bytes.")
            chunks.append(chunk)
        raw = b"".join(chunks)
        encoding = getattr(response, "encoding", None)
        if encoding:
            return raw.decode(encoding, errors="replace")
        # Sem charset no header (comum em painel embarcado): UTF-8 estrito e,
        # se falhar, latin-1 — como o response.text do baseline detectava.
        # Forçar utf-8/replace garblava acentos e quebrava seletor/status.
        try:
            return raw.decode("utf-8")
        except UnicodeDecodeError:
            return raw.decode("latin-1")
    text = getattr(response, "text", "") or ""
    if len(text.encode("utf-8", errors="ignore")) > max_bytes:
        raise ResponseTooLarge(f"Resposta excedeu o teto de {max_bytes} bytes.")
    return text


def _call_session(session, method, url, timeout, verify, auth, data=None, params=None):
    kwargs = {"timeout": timeout}
    if verify is not True:
        kwargs["verify"] = verify
    if auth is not None:
        kwargs["auth"] = auth
    if method == "get":
        kwargs["stream"] = True
    if data is not None:
        kwargs["data"] = data
    if params is not None:
        kwargs["params"] = params
    try:
        return getattr(session, method)(url, **kwargs)
    except TypeError:
        # Sessões fake/legadas com assinatura mínima (url, timeout[, data]).
        minimal = {"timeout": timeout[1] if isinstance(timeout, tuple) else timeout}
        if data is not None:
            minimal["data"] = data
        if params is not None:
            minimal["params"] = params
        return getattr(session, method)(url, **minimal)


def fetch(session, url, settings=None, deadline=None, verify=True, auth=None,
          method="get", data=None, params=None):
    """GET/POST com deadline, retry transitório, teto de bytes e fechamento."""
    settings = settings or CollectionSettings()
    attempts = settings.attempts if method == "get" else 1
    last_error = None
    for attempt in range(attempts):
        remaining = _remaining(deadline)
        if remaining is not None and remaining <= 0:
            raise PrinterDeadlineExceeded("Orçamento da impressora esgotado.")
        connect = settings.connect_timeout
        read = settings.read_timeout
        if remaining is not None:
            connect = min(connect, remaining)
            read = min(read, remaining)
        try:
            response = _call_session(session, method, url, (connect, read),
                                     verify, auth, data=data, params=params)
            try:
                text = _read_capped(response, settings.max_response_bytes)
                return FetchedPage(text=text,
                                   url=getattr(response, "url", url) or url,
                                   status_code=int(getattr(response, "status_code", 200) or 200))
            finally:
                close = getattr(response, "close", None)
                if callable(close):
                    close()
        except requests.exceptions.SSLError:
            raise  # subclasse de ConnectionError, mas nunca transitório
        except _TRANSIENT as exc:
            last_error = exc
            if attempt + 1 >= attempts:
                raise
            backoff = settings.retry_backoff_seconds * (2 ** attempt)
            remaining = _remaining(deadline)
            if remaining is not None:
                if remaining <= 0:
                    raise PrinterDeadlineExceeded(
                        "Orçamento da impressora esgotado.") from exc
                backoff = min(backoff, remaining)
            if backoff > 0:
                time.sleep(backoff)
    raise last_error  # pragma: no cover


def collect_fleet(printers, collect_one, settings=None, on_done=None):
    """Coleta concorrente limitada; ordem preservada; morta não atrasa frota.

    ``collect_one(printer, deadline_monotonic)`` deve respeitar o deadline
    (o ``fetch`` faz isso); mesmo se ignorar, o resultado dela é descartado
    como timeout ao fim do orçamento e as demais já terminaram.
    """
    settings = settings or CollectionSettings()
    printers = list(printers)
    results = [None] * len(printers)
    if not printers:
        return results
    budget = settings.printer_budget_seconds
    executor = ThreadPoolExecutor(max_workers=min(settings.workers, len(printers)),
                                  thread_name_prefix="printers-collect")
    started_at = {}

    def run(index, printer):
        # Orçamento conta da vez da impressora, não da fila.
        started_at[index] = time.monotonic()
        return collect_one(printer, started_at[index] + budget)

    try:
        futures = {executor.submit(run, index, printer): index
                   for index, printer in enumerate(printers)}
        pending = dict(futures)
        while pending:
            for future, index in list(pending.items()):
                start = started_at.get(index)
                expired = start is not None and time.monotonic() - start > budget
                if not future.done() and not expired:
                    continue
                if expired and not future.done():
                    results[index] = ("timeout", printers[index])
                else:
                    try:
                        results[index] = future.result()
                    except Exception as exc:  # collect_one normalmente trata
                        results[index] = ("error", printers[index], exc)
                del pending[future]
                if on_done:
                    on_done(index, results[index])
            if pending:
                time.sleep(0.005)
    finally:
        executor.shutdown(wait=False, cancel_futures=True)
    return results

# ---------------------------------------------------------------- pipeline

@dataclass
class StageResult:
    name: str
    status: str  # ok | failed | pending | skipped
    detail: object = None
    error: str = ""

    def as_dict(self):
        return {"name": self.name, "status": self.status,
                "detail": _jsonable(self.detail), "error": self.error}


@dataclass
class PipelineResult:
    run_id: str
    stages: list = field(default_factory=list)
    context: dict = field(default_factory=dict)

    @property
    def pendencies(self):
        return [s.name for s in self.stages if s.status in ("pending", "failed")]

    @property
    def status(self):
        if any(s.status == "failed" for s in self.stages):
            return "failed"
        if any(s.status == "pending" for s in self.stages):
            return "partial"
        return "ok"

    def as_dict(self):
        return {"runId": self.run_id, "status": self.status,
                "pendencies": self.pendencies,
                "stages": [s.as_dict() for s in self.stages]}


def _jsonable(value):
    try:
        json.dumps(value)
        return value
    except (TypeError, ValueError):
        return str(value)


def _load_state(root):
    from .storage import get_document
    data = get_document(str(root), "pipelineState", {})
    return data if isinstance(data, dict) else {}


def _save_state(root, state):
    from .storage import set_document
    set_document(str(root), "pipelineState", state)


def run_pipeline(root, run_id, stage_functions, context=None):
    """Executa etapas em ordem, persistindo estado/pendências por run_id.

    ``stage_functions``: dict nome→callable(context) (retorno vira detalhe e
    fica em ``context[nome]``). Etapa já ``ok`` para este run_id é pulada
    (retomada idempotente) — quem retoma fornece o contexto já produzido.
    Falha em collect/record interrompe (``failed``); falha nas demais vira
    pendência e as seguintes ainda tentam, sem esconder o problema.
    """
    context = dict(context or {})
    state = _load_state(root)
    previous = state.get("runs", {}).get(run_id, {}) if isinstance(state.get("runs"), dict) else {}
    previous_ok = {s["name"] for s in previous.get("stages", [])
                   if isinstance(s, dict) and s.get("status") in ("ok", "skipped")}
    result = PipelineResult(run_id=run_id, context=context)
    for name in STAGES:
        function = stage_functions.get(name)
        if function is None:
            continue
        if name in previous_ok and name in context:
            result.stages.append(StageResult(name, "skipped", "já concluída neste ciclo"))
            continue
        try:
            detail = function(context)
            context[name] = detail
            result.stages.append(StageResult(name, "ok", detail))
        except Exception as exc:
            if name in PENDING_STAGES:
                result.stages.append(StageResult(name, "pending", None, str(exc)))
                continue
            result.stages.append(StageResult(name, "failed", None, str(exc)))
            break
    runs = state.get("runs") if isinstance(state.get("runs"), dict) else {}
    runs[run_id] = {**result.as_dict(),
                    "updatedAt": datetime.now().astimezone().isoformat(timespec="seconds")}
    # Mantém só os ciclos recentes; pendência antiga continua visível no log.
    for old in sorted(runs)[:-20]:
        runs.pop(old, None)
    state = {"schemaVersion": 1, "runs": runs,
             "lastRunId": run_id, "pendencies": result.pendencies}
    try:
        _save_state(root, state)
    except Exception:
        pass  # estado é diagnóstico; não derruba o ciclo já executado
    result.context = context
    return result


def pending_stages(root):
    """Pendências do último ciclo registrado (para diagnóstico/API)."""
    state = _load_state(root)
    return {"runId": state.get("lastRunId", ""),
            "pendencies": state.get("pendencies", [])}


# ---------------------------------------------------------------- retenção

def apply_retention(root, retention_days, now=None):
    """Compacta observações antigas no banco (desligada por padrão).

    Remove só observações anteriores ao corte, preservando por
    impressora+consumível: a mais recente anterior ao corte (baseline),
    qualquer observação de um run referenciado por evento de troca e a
    última observação. Nada é apagado sem ``retention_days`` positivo
    explícito. O histórico migrado não é compactado nesta etapa sem
    essa configuração.
    """
    if not retention_days or int(retention_days) <= 0:
        return {"enabled": False, "removed": 0, "files": 0}
    from .storage import open_store
    now = now or datetime.now().astimezone()
    cutoff = (now - timedelta(days=int(retention_days))).isoformat(timespec="seconds")
    with open_store(root) as store:
        conn = store.connection
        protected = {str(row[0]).split("|")[0] for row in conn.execute(
            "SELECT event_id FROM replacement_event")}
        rows = conn.execute(
            "SELECT id, printer_id, consumable_key, collected_at, run_id"
            " FROM observation ORDER BY printer_id, consumable_key, collected_at, id"
        ).fetchall()
        groups = {}
        for row in rows:
            groups.setdefault((row[1], row[2]), []).append(row)
        remove_ids = []
        for group in groups.values():
            if len(group) <= 1:
                continue
            old = [r for r in group if str(r[3]) < cutoff]
            if len(old) <= 1:
                continue
            baseline_id = old[-1][0]
            last_id = group[-1][0]
            for row in old:
                if row[0] in (baseline_id, last_id):
                    continue
                if str(row[4] or "") in protected:
                    continue
                remove_ids.append(row[0])
        if remove_ids:
            with conn:
                conn.executemany("DELETE FROM observation WHERE id = ?",
                                 [(i,) for i in remove_ids])
    return {"enabled": True, "removed": len(remove_ids), "files": 0,
            "cutoff": cutoff}
