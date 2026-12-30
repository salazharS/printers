"""Notificações ChatSeguro: config, cliente da API e transições."""

import io
import json
import tempfile
import unittest
import urllib.error
from pathlib import Path

from printers44.chatseguro_notifications import (
    ChatSeguroClient, ChatSeguroError, default_config, detect_events,
    format_message, load_config, notify_transitions, save_config,
    validate_config)


def config(**overrides):
    base = {**default_config(), "enabled": True,
            "senderJid": "printers@empresa.com",
            "recipients": ["ti@empresa.com"]}
    base.update(overrides)
    return validate_config(base)


def snapshot(status, level=80, serial="S1"):
    snap = {"serial": serial, "name": "PCP", "location": "Produção",
            "status": status,
            "toners": [{"name": "Black", "level": level}]}
    if status == "error":
        snap["errorMessage"] = "falha de coleta"
        snap["operationalState"] = {"kind": "critical",
                                    "detail": "Falha na última coleta",
                                    "emptySupplies": [], "lowSupplies": []}
    elif level <= 0:
        snap["operationalState"] = {
            "kind": "critical", "detail": "Black esgotado",
            "emptySupplies": [{"name": "Black", "percentage": 0}],
            "lowSupplies": []}
    return snap


class ConfigTests(unittest.TestCase):
    def test_defaults_disabled(self):
        cfg = default_config()
        self.assertFalse(cfg["enabled"])
        self.assertEqual(cfg["baseUrl"], "https://www.chatseguro.net/api2")
        self.assertTrue(cfg["events"]["critico"])
        self.assertFalse(cfg["events"]["error"])

    def test_enabled_requires_sender_recipient_event(self):
        with self.assertRaises(ValueError):
            validate_config({"enabled": True})
        with self.assertRaises(ValueError):
            config(recipients=[])
        with self.assertRaises(ValueError):
            config(events={"critico": False, "error": False,
                           "offline": False, "recovery": False})

    def test_base_url_https_only_and_jids_validated(self):
        with self.assertRaises(ValueError):
            config(baseUrl="http://www.chatseguro.net/api2")
        with self.assertRaises(ValueError):
            config(baseUrl="https://user:pass@www.chatseguro.net/api2")
        with self.assertRaises(ValueError):
            config(senderJid="sem-arroba")
        with self.assertRaises(ValueError):
            config(recipients=["ok@empresa.com", "invalido"])
        cfg = config(recipients="ti@empresa.com\nsala@conference.chatseguro.net\nti@empresa.com")
        self.assertEqual(cfg["recipients"],
                         ["ti@empresa.com", "sala@conference.chatseguro.net"])

    def test_save_and_load_roundtrip_without_password(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            save_config(root, config(companyLabel="Matriz"))
            loaded = load_config(root)
            self.assertEqual(loaded["companyLabel"], "Matriz")
            self.assertTrue(loaded["enabled"])
            self.assertFalse((root / "config" / "notifications_config.json").exists())
            from printers44.storage import get_document
            raw = json.dumps(get_document(root, "notifications.chatseguro"))
            self.assertNotIn("password", raw)


class FakeResponse:
    def __init__(self, status, body):
        self.status = status
        self._body = json.dumps(body).encode("utf-8")

    def read(self, _limit=-1):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


class ClientTests(unittest.TestCase):
    def _client(self, responses):
        calls = []

        def opener(request, timeout=None):
            calls.append({
                "url": request.full_url,
                "headers": dict(request.header_items()),
                "body": json.loads(request.data.decode("utf-8")),
            })
            status, body = responses.pop(0)
            if status >= 400:
                raise urllib.error.HTTPError(
                    request.full_url, status, "erro", {},
                    io.BytesIO(json.dumps(body).encode("utf-8")))
            return FakeResponse(status, body)

        return ChatSeguroClient(config(), "segredo", opener=opener), calls

    def test_token_then_message_with_bearer(self):
        client, calls = self._client([
            (200, {"token": "abc", "token_type": "Bearer",
                   "expires_at": "2999-01-01T00:00:00-03:00"}),
            (201, {"id": "123", "from": "printers@empresa.com",
                   "to": "ti@empresa.com"}),
            (201, {"id": "124"}),
        ])
        self.assertEqual(client.send("ti@empresa.com", "oi"), "123")
        # Token em cache: segundo envio não pede token de novo.
        self.assertEqual(client.send("ti@empresa.com", "de novo"), "124")
        self.assertEqual(len(calls), 3)
        self.assertTrue(calls[0]["url"].endswith("/api2/chat/token"))
        self.assertEqual(calls[0]["body"],
                         {"jid": "printers@empresa.com", "password": "segredo"})
        self.assertTrue(calls[1]["url"].endswith(
            "/api2/chat/mensagem/printers@empresa.com"))
        self.assertEqual(calls[1]["headers"].get("Authorization"),
                         "Bearer abc")
        self.assertEqual(calls[1]["body"],
                         {"to": "ti@empresa.com", "message": "oi"})

    def test_401_renews_token_once(self):
        client, calls = self._client([
            (200, {"token": "velho", "expires_at": "2999-01-01T00:00:00Z"}),
            (401, {"detail": "token vencido"}),
            (200, {"token": "novo", "expires_at": "2999-01-01T00:00:00Z"}),
            (201, {"id": "9"}),
        ])
        self.assertEqual(client.send("ti@empresa.com", "oi"), "9")
        self.assertEqual(calls[-1]["headers"].get("Authorization"),
                         "Bearer novo")

    def test_403_explains_api_permission(self):
        client, _ = self._client([
            (200, {"token": "abc", "expires_at": "2999-01-01T00:00:00Z"}),
            (403, {"detail": "sem API"}),
        ])
        with self.assertRaises(ChatSeguroError) as ctx:
            client.send("ti@empresa.com", "oi")
        self.assertIn("403", str(ctx.exception))
        self.assertNotIn("segredo", str(ctx.exception))



class TransitionTests(unittest.TestCase):
    def test_baseline_silent_then_critico_then_recovery(self):
        cfg = config()
        events, state = detect_events([snapshot("alerta", 0)], {}, cfg)
        self.assertEqual(events, [])  # já crítica ao ativar: sem enxurrada
        events, state = detect_events([snapshot("online", 80)], state, cfg)
        self.assertEqual(events, [])  # não foi notificada, sem recuperação
        events, state = detect_events([snapshot("alerta", 0)], state, cfg)
        self.assertEqual([e["status"] for e in events], ["critico"])
        events, state = detect_events([snapshot("alerta", 0)], state, cfg)
        self.assertEqual(events, [])  # continua crítica: não repete
        events, state = detect_events([snapshot("online", 90)], state, cfg)
        self.assertEqual([e["status"] for e in events], ["recovery"])

    def test_error_and_offline_are_opt_in_with_streak(self):
        cfg = config(events={"critico": True, "error": False,
                             "offline": True, "recovery": True},
                     offlineAfterCollections=2)
        _, state = detect_events([snapshot("online")], {}, cfg)
        events, state = detect_events([snapshot("error")], state, cfg)
        self.assertEqual(events, [])  # erro de coleta desligado
        events, state = detect_events([snapshot("offline")], state, cfg)
        self.assertEqual(events, [])  # primeira offline: aguarda
        events, state = detect_events([snapshot("offline")], state, cfg)
        self.assertEqual([e["status"] for e in events], ["offline"])
        events, state = detect_events([snapshot("offline")], state, cfg)
        self.assertEqual(events, [])  # não repete

    def test_template_custom_grouped_and_per_event(self):
        events = [
            {"name": "PCP", "location": "Produção", "status": "critico",
             "detail": "Black esgotado"},
            {"name": "Expedição", "location": "", "status": "recovery",
             "detail": ""}]
        cfg = config(companyLabel="Matriz",
                     messageTemplate="ALERTA {empresa}\n{eventos}\n{data} {hora}")
        message = format_message(events, cfg)
        self.assertTrue(message.startswith("ALERTA Matriz\n"))
        self.assertIn("PCP (Produção) — Crítico: Black esgotado", message)
        self.assertIn("Expedição", message)
        # Sem {eventos}: repete o template por evento.
        cfg = config(messageTemplate="{icone} {impressora}: {estado}")
        self.assertEqual(
            format_message(events, cfg),
            "🔴 PCP: Crítico\n\n✅ Expedição: Voltou ao normal")
        # Template vazio volta ao padrão; placeholder inválido é recusado.
        self.assertIn("{eventos}", config(messageTemplate="")["messageTemplate"])
        with self.assertRaises(ValueError):
            config(messageTemplate="oi {foo}")

    def test_message_groups_events_with_label(self):
        cfg = config(companyLabel="Matriz")
        message = format_message(
            [{"name": "PCP", "location": "Produção", "status": "critico",
              "detail": "Black esgotado"},
             {"name": "Expedição", "location": "", "status": "recovery",
              "detail": ""}], cfg)
        self.assertIn("Printers · Matriz", message)
        self.assertIn("PCP (Produção) — Crítico: Black esgotado", message)
        self.assertIn("Expedição", message)


class NotifyTests(unittest.TestCase):
    class FakeClient:
        def __init__(self, fail=False):
            self.sent = []
            self.fail = fail

        def send(self, recipient, message):
            if self.fail:
                raise ChatSeguroError("HTTP 403")
            self.sent.append((recipient, message))
            return "1"

    def test_disabled_is_noop_and_failure_retries_next_cycle(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            self.assertEqual(
                notify_transitions(root, [snapshot("alerta", 0)]),
                {"enabled": False, "events": 0, "sent": 0})
            save_config(root, config())
            fake = self.FakeClient()
            # Linha de base + transição para crítico.
            notify_transitions(root, [snapshot("online", 80)], client=fake)
            result = notify_transitions(
                root, [snapshot("alerta", 0)], client=fake)
            self.assertEqual(result["events"], 1)
            self.assertEqual(len(fake.sent), 1)
            self.assertIn("Crítico", fake.sent[0][1])
            # Recuperação com falha: estado não avança, tenta de novo.
            failing = self.FakeClient(fail=True)
            with self.assertRaises(ChatSeguroError):
                notify_transitions(root, [snapshot("online", 90)],
                                   client=failing)
            result = notify_transitions(
                root, [snapshot("online", 90)], client=fake)
            self.assertEqual(result["events"], 1)
            self.assertIn("voltou ao normal", fake.sent[-1][1])


if __name__ == "__main__":
    unittest.main()
