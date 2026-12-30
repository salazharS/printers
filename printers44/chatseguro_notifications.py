"""Notificações de estado das impressoras via API do ChatSeguro.

Integração genérica (qualquer empresa com ChatSeguro): a instalação
configura em Configurações → Notificações a conta remetente (com a
opção API liberada no admin do ChatSeguro), a senha (protegida por
DPAPI, fora do banco) e os destinatários (pessoa ou sala/grupo).
Nenhum dado de empresa/frota mora no código.

API (documento ChatSeguro 2.0): só envio.
- ``POST {baseUrl}/chat/token`` com ``{jid, password}`` devolve token
  Bearer válido por 24h (``expires_at``); enquanto válido, nova
  chamada devolve o mesmo token; token novo invalida o anterior.
- ``POST {baseUrl}/chat/mensagem/{jid}`` com ``Authorization: Bearer``
  e corpo ``{to, message}`` (máx. 8000 caracteres) responde 201.
Erros: 400 payload inválido, 401 credencial/token, 403 sem API,
firewall de IP ou fora do horário de acesso, 502/503 XMPP.

Disparo: ao fim de cada coleta, compara o ``displayStatus`` atual
(critico/error/offline/alerta/online) com o estado persistido e só
notifica na transição — crítico, erro de coleta e offline são
eventos próprios, com recuperação opcional. A primeira observação de
cada impressora é linha de base silenciosa (ativar não gera enxurrada
do estado atual). Falha de envio não avança o estado: a transição é
tentada de novo no próximo ciclo.
"""

import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://www.chatseguro.net/api2"
MAX_MESSAGE_CHARS = 8000
EVENT_KEYS = ("critico", "error", "offline", "recovery")
DEFAULT_MESSAGE_TEMPLATE = (
    "🖨️ Printers · {empresa}\n{eventos}\nColeta de {data} {hora}")
TEMPLATE_PLACEHOLDERS = ("empresa", "eventos", "impressora", "local",
                         "estado", "detalhe", "icone", "data", "hora")
_JID_RE = re.compile(r"^[^@\s/]+@[^@\s/]+\.[^@\s/]+$")


class ChatSeguroError(RuntimeError):
    """Falha de envio com mensagem segura para tela/log (sem segredo)."""


def default_config():
    return {
        "enabled": False,
        "baseUrl": DEFAULT_BASE_URL,
        "companyLabel": "",
        "senderJid": "",
        "recipients": [],
        "events": {"critico": True, "error": False,
                   "offline": False, "recovery": True},
        "offlineAfterCollections": 2,
        "messageTemplate": DEFAULT_MESSAGE_TEMPLATE,
    }


def load_config(root):
    """Configuração efetiva (defaults + banco), sem a senha."""
    from .storage import get_document
    config = default_config()
    stored = get_document(root, "notifications.chatseguro", {})
    if isinstance(stored, dict):
        for key in config:
            if key in stored:
                config[key] = stored[key]
        events = dict(default_config()["events"])
        if isinstance(stored.get("events"), dict):
            for key in EVENT_KEYS:
                if key in stored["events"]:
                    events[key] = bool(stored["events"][key])
        config["events"] = events
    config["enabled"] = bool(config["enabled"])
    if not isinstance(config["recipients"], list):
        config["recipients"] = []
    return config


def _validate_jid(value, label):
    jid = str(value or "").strip()
    if not _JID_RE.match(jid) or len(jid) > 254:
        raise ValueError(
            f"{label} inválido: use o login do ChatSeguro, "
            "como usuario@empresa.com ou sala@conference.chatseguro.net.")
    return jid


def validate_config(payload, current=None):
    """Valida a configuração enviada pela tela; devolve dict limpo.

    A senha não faz parte da configuração: quem chama trata o segredo
    (DPAPI) separadamente, como no bind LDAP.
    """
    if not isinstance(payload, dict):
        raise ValueError("A configuração de notificações é inválida.")
    config = dict(current or default_config())
    for key in config:
        if key in payload:
            config[key] = payload[key]

    if not isinstance(config["enabled"], bool):
        raise ValueError("A opção de notificações precisa ser verdadeira ou falsa.")

    base_url = str(config["baseUrl"] or "").strip().rstrip("/") \
        or DEFAULT_BASE_URL
    parsed = urllib.parse.urlparse(base_url)
    local_http = (parsed.scheme == "http"
                  and parsed.hostname in ("localhost", "127.0.0.1", "::1"))
    if (parsed.scheme != "https" and not local_http) or not parsed.hostname \
            or parsed.username or parsed.password or parsed.query \
            or parsed.fragment:
        raise ValueError(
            "Informe a URL base da API em HTTPS, sem usuário/senha, "
            f"como {DEFAULT_BASE_URL}.")
    config["baseUrl"] = base_url

    label = str(config["companyLabel"] or "").strip()
    if len(label) > 80 or any(ord(char) < 32 for char in label):
        raise ValueError("O rótulo da empresa/unidade aceita até 80 caracteres.")
    config["companyLabel"] = label

    sender = str(config["senderJid"] or "").strip()
    config["senderJid"] = _validate_jid(sender, "Remetente") if sender else ""

    raw_recipients = config["recipients"]
    if isinstance(raw_recipients, str):
        raw_recipients = raw_recipients.splitlines()
    if not isinstance(raw_recipients, list) \
            or not all(isinstance(item, str) for item in raw_recipients):
        raise ValueError("Informe os destinatários, um login por linha.")
    recipients, seen = [], set()
    for item in raw_recipients:
        if not item.strip():
            continue
        jid = _validate_jid(item, "Destinatário")
        if jid.casefold() not in seen:
            recipients.append(jid)
            seen.add(jid.casefold())
    if len(recipients) > 50:
        raise ValueError("No máximo 50 destinatários de notificação.")
    config["recipients"] = recipients

    events_input = config["events"] if isinstance(config["events"], dict) else {}
    events = {}
    for key in EVENT_KEYS:
        value = events_input.get(key, default_config()["events"][key])
        if not isinstance(value, bool):
            raise ValueError("Os eventos de notificação precisam ser verdadeiros ou falsos.")
        events[key] = value
    config["events"] = events

    try:
        offline_after = int(config["offlineAfterCollections"])
    except (TypeError, ValueError) as exc:
        raise ValueError("Offline após quantas coletas precisa ser um número inteiro.") from exc
    if not 1 <= offline_after <= 24:
        raise ValueError("Offline após quantas coletas deve ficar entre 1 e 24.")
    config["offlineAfterCollections"] = offline_after

    template = str(config.get("messageTemplate") or "").strip() \
        or DEFAULT_MESSAGE_TEMPLATE
    if len(template) > 2000:
        raise ValueError("O template da mensagem aceita até 2000 caracteres.")
    unknown = sorted(set(re.findall(r"\{([a-z_]+)\}", template))
                     - set(TEMPLATE_PLACEHOLDERS))
    if unknown:
        raise ValueError(
            "Placeholder desconhecido no template: "
            + ", ".join("{%s}" % name for name in unknown)
            + ". Válidos: "
            + ", ".join("{%s}" % name for name in TEMPLATE_PLACEHOLDERS)
            + ".")
    config["messageTemplate"] = template

    if config["enabled"]:
        if not config["senderJid"]:
            raise ValueError("Informe o remetente do ChatSeguro para ativar as notificações.")
        if not recipients:
            raise ValueError("Informe ao menos um destinatário para ativar as notificações.")
        if not any(events.values()):
            raise ValueError("Escolha ao menos um evento para notificar.")
    return config


def save_config(root, config):
    from .storage import set_document
    set_document(root, "notifications.chatseguro", config)


class ChatSeguroClient:
    """Cliente da API de envio com cache de token (24h)."""

    def __init__(self, config, password, opener=None, timeout=15):
        self.base_url = str(config["baseUrl"]).rstrip("/")
        self.sender = config["senderJid"]
        self._password = password
        self._opener = opener or urllib.request.urlopen
        self.timeout = timeout
        self._token = ""
        self._token_expires_at = None

    def _post(self, url, payload, token=None):
        headers = {"Content-Type": "application/json",
                   "Accept": "application/json"}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"),
            headers=headers, method="POST")
        try:
            with self._opener(request, timeout=self.timeout) as response:
                body = response.read(65536)
                return response.status, _parse_json(body)
        except urllib.error.HTTPError as exc:
            return exc.code, _parse_json(exc.read(65536))
        except (urllib.error.URLError, OSError) as exc:
            raise ChatSeguroError(
                "Não foi possível alcançar a API do ChatSeguro "
                f"({exc.__class__.__name__}).") from exc

    def _fetch_token(self):
        status, body = self._post(
            f"{self.base_url}/chat/token",
            {"jid": self.sender, "password": self._password})
        if status != 200 or not body.get("token"):
            raise ChatSeguroError(_error_message("autenticação", status, body))
        self._token = str(body["token"])
        self._token_expires_at = _parse_expiry(body.get("expires_at"))
        return self._token

    def _valid_token(self, force=False):
        if force or not self._token or (
                self._token_expires_at
                and datetime.now(timezone.utc)
                >= self._token_expires_at - timedelta(minutes=5)):
            return self._fetch_token()
        return self._token

    def send(self, recipient, message):
        """Envia uma mensagem; devolve o id da stanza quando houver."""
        text = str(message or "")[:MAX_MESSAGE_CHARS]
        url = (f"{self.base_url}/chat/mensagem/"
               f"{urllib.parse.quote(self.sender, safe='@.')}")
        status, body = self._post(url, {"to": recipient, "message": text},
                                  token=self._valid_token())
        if status == 401:
            # Token vencido/revogado (outro token foi emitido): renova
            # uma vez e tenta de novo, sem laço.
            status, body = self._post(url, {"to": recipient, "message": text},
                                      token=self._valid_token(force=True))
        if status not in (200, 201):
            raise ChatSeguroError(_error_message("envio", status, body))
        return str(body.get("id") or "")


def _parse_json(body):
    try:
        parsed = json.loads(bytes(body or b"").decode("utf-8", "replace"))
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def _parse_expiry(value):
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _error_message(action, status, body):
    detail = str(body.get("detail") or "").strip()
    hints = {
        400: "requisição inválida (confira remetente e destinatário)",
        401: "credencial ou token recusado (confira login e senha)",
        403: "sem permissão: opção API desligada no admin, IP fora do "
             "firewall ou fora do horário de acesso",
        502: "a mensagem não foi entregue ao servidor XMPP",
        503: "o envio XMPP está desligado no servidor",
    }
    hint = hints.get(status, "resposta inesperada da API")
    suffix = f" Detalhe: {detail}" if detail else ""
    return f"ChatSeguro recusou a {action} (HTTP {status}): {hint}.{suffix}"


# --- Transições de estado -------------------------------------------------

_EVENT_LABELS = {
    "critico": ("🔴", "Crítico"),
    "error": ("⚠️", "Erro de coleta"),
    "offline": ("⚫", "Offline"),
}


def _load_state(root):
    from .storage import open_store
    with open_store(root) as store:
        state = store.get_derived_state("notifications_state", scope="global")
    raw = state.payload if state is not None else {}
    return raw if isinstance(raw, dict) else {}


def _save_state(root, state):
    from .storage import open_store
    with open_store(root) as store:
        store.put_derived_state("notifications_state", state, scope="global")


def detect_events(snapshots, state, config):
    """Eventos de transição deste ciclo + estado proposto.

    ``state`` é o persistido por serial; o estado proposto só deve ser
    gravado após o envio (ou quando não há evento), para a transição
    ser tentada de novo se o envio falhar.
    """
    from .app_services import display_status

    events = []
    proposed = dict(state)
    for snapshot in snapshots or []:
        if not isinstance(snapshot, dict) or not snapshot.get("serial"):
            continue
        serial = str(snapshot["serial"])
        current = display_status(snapshot)
        previous = state.get(serial) if isinstance(state.get(serial), dict) else None
        streak = (int(previous.get("offlineStreak") or 0) + 1
                  if current == "offline" and previous else
                  1 if current == "offline" else 0)
        entry = {
            "status": current,
            "offlineStreak": streak,
            "notifiedStatus": (previous or {}).get("notifiedStatus"),
            **({"baseline": True} if (previous or {}).get("baseline")
               and (previous or {}).get("status") == current else {}),
            "updatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        }
        proposed[serial] = entry
        if previous is None:
            # Linha de base silenciosa só na primeira observação real:
            # estado já presente não dispara, mas fica marcado como
            # "já visto" apenas se o evento estava habilitado. Habilitar
            # o evento depois dispara uma vez (não fica mudo para sempre).
            if current in _EVENT_LABELS and config["events"].get(current):
                entry["notifiedStatus"] = current
                entry["baseline"] = True
            continue
        detail = str((snapshot.get("operationalState") or {}).get("detail") or "")
        base = {"serial": serial,
                "name": str(snapshot.get("name") or serial),
                "location": str(snapshot.get("location") or ""),
                "detail": detail, "status": current}
        if current in _EVENT_LABELS and config["events"].get(current):
            ready = (current != "offline"
                     or streak >= config["offlineAfterCollections"])
            # Dispara uma vez por estado ainda não notificado — inclusive
            # quando o evento foi habilitado com a impressora já offline
            # há muitas coletas (streak acima do limiar), caso em que a
            # regra antiga de "cruzou agora" nunca disparava.
            if ready and previous.get("notifiedStatus") != current:
                events.append(base)
                entry["notifiedStatus"] = current
                entry.pop("baseline", None)
        if (config["events"].get("recovery")
                and not previous.get("baseline")
                and previous.get("notifiedStatus") in _EVENT_LABELS
                and current in ("online", "alerta")):
            events.append({**base, "status": "recovery"})
        if current in ("online", "alerta"):
            entry["notifiedStatus"] = None
    return events, proposed


def _event_line(event):
    where = f" ({event['location']})" if event.get("location") else ""
    if event["status"] == "recovery":
        return f"✅ {event['name']}{where} voltou ao normal"
    icon, title = _EVENT_LABELS[event["status"]]
    detail = f": {event['detail']}" if event.get("detail") else ""
    return f"{icon} {event['name']}{where} — {title}{detail}"


def _event_values(event):
    if event["status"] == "recovery":
        icon, title = "✅", "Voltou ao normal"
    else:
        icon, title = _EVENT_LABELS[event["status"]]
    return {"impressora": str(event.get("name") or ""),
            "local": str(event.get("location") or ""),
            "estado": title,
            "detalhe": str(event.get("detail") or ""),
            "icone": icon}


def format_message(events, config, when=None):
    """Renderiza o template configurado com os eventos do ciclo.

    Placeholders: {empresa} {eventos} {impressora} {local} {estado}
    {detalhe} {icone} {data} {hora}. Com {eventos}, uma mensagem só
    com uma linha por evento; sem {eventos}, o template é renderizado
    uma vez por evento e as partes são unidas por linha em branco.
    """
    template = str(config.get("messageTemplate") or "").strip() \
        or DEFAULT_MESSAGE_TEMPLATE
    moment = when or datetime.now().astimezone()
    label = str(config.get("companyLabel") or "").strip()
    common = {"empresa": label,
              "data": moment.strftime("%d/%m/%Y"),
              "hora": moment.strftime("%H:%M"),
              "eventos": "\n".join(_event_line(event) for event in events)}

    def render(values):
        text = template
        for key, value in {**common, **values}.items():
            text = text.replace("{%s}" % key, value)
        if not label:
            # Sem rótulo, não deixa o separador do cabeçalho pendurado.
            text = re.sub(r"[ \t]*·[ \t]*(?=\n|$)", "", text)
        return text.strip()

    if "{eventos}" in template or len(events) <= 1:
        first = _event_values(events[0]) if events else {}
        message = render(first)
    else:
        message = "\n\n".join(render(_event_values(event))
                                 for event in events)
    return message[:MAX_MESSAGE_CHARS]


def _client_for(root, config, password=None):
    if password is None:
        from .secret_storage import read_chatseguro_credential
        password = read_chatseguro_credential(root)
    if not password:
        raise ChatSeguroError(
            "A senha do remetente do ChatSeguro não está salva. "
            "Informe-a em Configurações → Notificações.")
    return ChatSeguroClient(config, password)


def send_test(root, config, password=None):
    """Mensagem de teste para todos os destinatários configurados."""
    client = _client_for(root, config, password)
    message = format_message(
        [{"name": "Impressora de teste", "location": "Teste",
          "status": "critico", "detail": "Toner esgotado"}], config)
    message += ("\n\nMensagem de teste da integração com o ChatSeguro "
                "— nenhuma impressora real.")
    sent = []
    for recipient in config["recipients"]:
        sent.append({"to": recipient, "id": client.send(recipient, message)})
    return {"tested": True, "sent": sent}


def notify_transitions(root, snapshots, client=None):
    """Etapa pós-coleta: notifica transições; devolve resumo do ciclo.

    Desligado/sem destinatário é no-op silencioso. Falha de envio
    levanta ChatSeguroError (pendência do pipeline) sem avançar o
    estado, para tentar de novo no próximo ciclo.
    """
    config = load_config(root)
    if not config["enabled"] or not config["recipients"] \
            or not config["senderJid"]:
        return {"enabled": False, "events": 0, "sent": 0}
    state = _load_state(root)
    events, proposed = detect_events(snapshots, state, config)
    if not events:
        _save_state(root, proposed)
        return {"enabled": True, "events": 0, "sent": 0}
    client = client or _client_for(root, config)
    message = format_message(events, config)
    failures = []
    sent = 0
    for recipient in config["recipients"]:
        try:
            client.send(recipient, message)
            sent += 1
        except ChatSeguroError as exc:
            failures.append(f"{recipient}: {exc}")
    if failures:
        # Mantém o estado anterior (só a sequência offline avança) para
        # a transição ser reenviada no próximo ciclo.
        for serial, entry in proposed.items():
            previous = state.get(serial)
            if isinstance(previous, dict):
                entry["status"] = previous.get("status")
                entry["notifiedStatus"] = previous.get("notifiedStatus")
        _save_state(root, proposed)
        logger.warning(
            "ChatSeguro: falha ao notificar %d evento(s): %s",
            len(events), "; ".join(failures))
        raise ChatSeguroError(
            "Falha ao notificar pelo ChatSeguro: " + "; ".join(failures))
    _save_state(root, proposed)
    logger.info("ChatSeguro: %d evento(s) notificado(s) para %d destinatário(s)",
                len(events), sent)
    return {"enabled": True, "events": len(events), "sent": sent}
