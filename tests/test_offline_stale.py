"""OFFLINE x ERRO e consumíveis stale (pedido do Felipe, 2026-12-22)."""

import json
import socket
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from printers44 import ping_checker, printer_collector
from printers44.app_services import display_status, enrich_snapshot
from printers44.history_storage import read_latest_snapshots, write_latest_snapshots
from printers44.operational_state import operational_state

ROOT = Path(__file__).resolve().parent.parent


def _winerror_oserror():
    exc = OSError("recusado")
    exc.winerror = 10061
    return exc


class ProbeTests(unittest.TestCase):
    def test_tcp_accepted_is_reachable(self):
        server = socket.socket()
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        try:
            port = server.getsockname()[1]
            result = ping_checker.probe_reachability(f"http://127.0.0.1:{port}")
        finally:
            server.close()
        self.assertTrue(result["reachable"])
        self.assertEqual(result["method"], "tcp")

    def test_tcp_refused_still_answers(self):
        probe = socket.socket()
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
        probe.close()
        result = ping_checker.probe_reachability(f"http://127.0.0.1:{port}")
        # Contrato: respondeu na rede. O método exato depende do SO
        # (no Windows dele a porta fechada não vira recusa reconhecível
        # e quem responde é o ping); tcp-refused determinístico fica
        # nos testes mockados abaixo.
        self.assertTrue(result["reachable"])
        self.assertIn(result["method"], {"tcp-refused", "ping"})

    def test_connection_refused_error_still_answers(self):
        with mock.patch.object(ping_checker.socket, "create_connection",
                               side_effect=ConnectionRefusedError), \
                mock.patch.object(ping_checker, "check_printer") as ping:
            result = ping_checker.probe_reachability("http://192.0.2.10")
        self.assertTrue(result["reachable"])
        self.assertEqual(result["method"], "tcp-refused")
        ping.assert_not_called()

    def test_windows_refused_errno_10061_still_answers(self):
        # Windows: recusa pode vir como OSError genérico, errno/winerror
        # 10061 (WSAECONNREFUSED), sem ConnectionRefusedError.
        for make in (lambda: OSError(10061, "recusado"),
                     lambda: _winerror_oserror()):
            with mock.patch.object(ping_checker.socket, "create_connection",
                                   side_effect=make()), \
                    mock.patch.object(ping_checker, "check_printer") as ping:
                result = ping_checker.probe_reachability("http://192.0.2.10")
            self.assertTrue(result["reachable"])
            self.assertEqual(result["method"], "tcp-refused")
            ping.assert_not_called()

    def test_no_tcp_no_ping_is_offline(self):
        with mock.patch.object(ping_checker.socket, "create_connection",
                               side_effect=TimeoutError), \
                mock.patch.object(ping_checker, "check_printer",
                                  return_value={"reachable": False}):
            result = ping_checker.probe_reachability("http://192.0.2.10")
        self.assertFalse(result["reachable"])
        self.assertEqual(result["tcpError"]["type"], "TimeoutError")

    def test_ping_answer_is_reachable(self):
        with mock.patch.object(ping_checker.socket, "create_connection",
                               side_effect=TimeoutError), \
                mock.patch.object(ping_checker, "check_printer",
                                  return_value={"reachable": True, "latencyMs": 2.0}):
            result = ping_checker.probe_reachability("http://192.0.2.10")
        self.assertTrue(result["reachable"])
        self.assertEqual(result["method"], "ping")
        # Diagnóstico do erro TCP acompanha o fallback (suporte).
        self.assertEqual(result["tcpError"],
                         {"type": "TimeoutError", "errno": None,
                          "winerror": None})

    def test_host_injection_is_rejected(self):
        for host in ("-c", "127.0.0.1; rm -rf /", "$(id)", ""):
            result = ping_checker.probe_reachability(ip=host)
            self.assertFalse(result["reachable"])
            self.assertEqual(result["method"], "none")


class ClassifyTests(unittest.TestCase):
    def _info(self, kind="connection"):
        return {"status": "error", "errorKind": kind,
                "baseUrl": "http://192.0.2.10",
                "errorMessage": "Não foi possível conectar à impressora."}

    def test_unreachable_becomes_offline(self):
        with mock.patch.object(printer_collector, "probe_reachability",
                               return_value={"reachable": False, "method": "none"}):
            info = printer_collector._classify_reachability(
                self._info(), {"ip": "192.0.2.10"})
        self.assertEqual(info["status"], "offline")
        self.assertEqual(info["errorKind"], "offline")
        self.assertIn("offline", info["errorMessage"].casefold())

    def test_ping_answer_still_offline_when_web_does_not_connect(self):
        # Regra do Felipe: web nao conectou = OFFLINE mesmo com ping
        # respondendo; a sonda fica so como diagnostico.
        with mock.patch.object(printer_collector, "probe_reachability",
                               return_value={"reachable": True, "method": "ping"}):
            info = printer_collector._classify_reachability(
                self._info("timeout"), {"ip": "192.0.2.10"})
        self.assertEqual(info["status"], "offline")
        self.assertEqual(info["errorKind"], "offline")
        self.assertEqual(info["reachability"]["method"], "ping")

    def test_probe_detail_goes_to_collection_log(self):
        # A tela não justifica mais; o detalhe da sonda tem que ficar
        # registrado no log de coleta (coleta-erros.txt).
        with mock.patch.object(printer_collector, "probe_reachability",
                               return_value={"reachable": True,
                                             "method": "ping",
                                             "latencyMs": 3.2}), \
             mock.patch.object(printer_collector,
                               "_log_collection_error") as log:
            printer_collector._classify_reachability(
                self._info("timeout"),
                {"name": "Sintética", "ip": "192.0.2.10"})
        log.assert_called_once()
        stage, detail = log.call_args.args[1], log.call_args.args[2]
        self.assertEqual(stage, "alcançabilidade")
        self.assertIn("method=ping", detail)
        self.assertIn("interface web não respondeu", detail)

    def test_http_failure_is_not_probed(self):
        with mock.patch.object(printer_collector, "probe_reachability") as probe:
            info = printer_collector._classify_reachability(
                self._info("http"), {"ip": "192.0.2.10"})
        probe.assert_not_called()
        self.assertEqual(info["status"], "error")


class DisplayStateTests(unittest.TestCase):
    def test_offline_wins_over_error_message(self):
        snapshot = {"status": "offline", "errorMessage": "sem resposta"}
        self.assertEqual(display_status(snapshot), "offline")
        enriched = enrich_snapshot({**snapshot, "toners": [
            {"name": "Black", "level": 75}]})
        self.assertEqual(enriched["displayStatus"], "offline")
        self.assertEqual(enriched["tone"], "muted")
        self.assertTrue(enriched["consumablesStale"])
        self.assertEqual(enriched["toners"][0]["tone"], "muted")
        self.assertEqual(enriched["operationalState"]["kind"], "offline")

    def test_error_with_data_is_stale(self):
        enriched = enrich_snapshot({
            "status": "error", "errorMessage": "falha",
            "consumablesStaleSince": "2026-12-22 10:00:00",
            "toners": [{"name": "Black", "level": 0}]})
        self.assertEqual(enriched["displayStatus"], "error")
        self.assertTrue(enriched["consumablesStale"])
        self.assertEqual(enriched["consumablesStaleSince"], "2026-12-22 10:00:00")
        # Stale não gera toast de esgotado/alerta novo.
        self.assertEqual(enriched["operationalState"]["emptySupplies"], [])
        self.assertEqual(enriched["operationalState"]["lowSupplies"], [])

    def test_empty_supply_is_critico_fresh_not_error(self):
        # Caso PCP (Felipe, 2026-12-30): toner em 0% com coleta
        # bem-sucedida é CRITICO com dado fresco — nao ERRO, nao
        # stale, sem "dados desatualizados".
        enriched = enrich_snapshot({
            "status": "alerta", "monitorStatus": "Pronta",
            "lastSuccessAt": "2026-12-30 10:00:00",
            "toners": [{"name": "Black", "level": 0}],
            "maintenance": {"sections": [{
                "title": "Remaining Life",
                "items": [{"name": "Drum Unit", "value": "82%"}]}]}})
        self.assertEqual(enriched["displayStatus"], "critico")
        self.assertEqual(enriched["tone"], "danger")
        self.assertFalse(enriched["consumablesStale"])
        self.assertIsNone(enriched["consumablesStaleSince"])
        self.assertEqual(
            [item["name"] for item in
             enriched["operationalState"]["emptySupplies"]], ["Black"])
        self.assertTrue(all(not item["stale"]
                            for item in enriched["displayConsumables"]))

    def test_online_is_not_stale(self):
        enriched = enrich_snapshot({
            "status": "online", "monitorStatus": "Pronta",
            "toners": [{"name": "Black", "level": 75}]})
        self.assertFalse(enriched["consumablesStale"])
        self.assertIsNone(enriched["consumablesStaleSince"])

    def test_legacy_error_connection_displays_offline(self):
        # Retrato gravado antes da regra: error + connection + ping.
        snapshot = {"status": "error", "errorKind": "connection",
                    "errorMessage": "Não foi possível conectar à impressora.",
                    "reachability": {"reachable": True, "method": "ping"},
                    "toners": [{"name": "Black", "level": 75}]}
        self.assertEqual(display_status(snapshot), "offline")
        enriched = enrich_snapshot(snapshot)
        self.assertEqual(enriched["displayStatus"], "offline")
        self.assertEqual(enriched["operationalState"]["kind"], "offline")
        self.assertTrue(enriched["consumablesStale"])

    def test_operational_offline_is_not_critical(self):
        state = operational_state({"status": "offline"},
                                  [{"name": "Toner", "percentage": 0}])
        self.assertEqual(state["kind"], "offline")
        self.assertEqual(state["emptySupplies"], [])


class StalePreservationTests(unittest.TestCase):
    def _write(self, root, record):
        write_latest_snapshots([record], root=root)
        return read_latest_snapshots(root=root)[0]

    def test_failure_keeps_last_known_consumables(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "data" / "history").mkdir(parents=True)
            (root / "data" / "history" / "index.json").write_text(json.dumps(
                {"printers": [{"serial": "SYN-1",
                               "snapshotFile": "printers/SYN-1/latest.json"}]}))
            ok = {"serial": "SYN-1", "status": "online",
                  "lastUpdate": "2026-12-22 10:00:00",
                  "toners": [{"name": "Black", "level": 75}],
                  "maintenance": {"sections": [{
                      "kind": "consumables", "title": "Vida útil",
                      "items": [{"label": "Toner", "percentage": 75}]}],
                      "errorHistory": []}}
            self._write(root, ok)
            failed = {"serial": "SYN-1", "status": "offline",
                      "errorKind": "offline", "errorMessage": "offline",
                      "lastUpdate": "2026-12-22 17:00:00", "toners": [],
                      "maintenance": {"sections": [], "errorHistory": []}}
            saved = self._write(root, failed)
            self.assertEqual(saved["status"], "offline")
            self.assertEqual(saved["toners"][0]["level"], 75)
            self.assertTrue(saved["consumablesStale"])
            self.assertEqual(saved["consumablesStaleSince"], "2026-12-22 10:00:00")
            # Segunda falha seguida mantém o "desde" original.
            saved = self._write(root, {**failed, "lastUpdate": "2026-12-22 18:00:00"})
            self.assertEqual(saved["consumablesStaleSince"], "2026-12-22 10:00:00")
            self.assertEqual(saved["toners"][0]["level"], 75)
            # Volta online: stale limpa.
            saved = self._write(root, {**ok, "lastUpdate": "2026-12-22 19:00:00"})
            self.assertFalse(saved["consumablesStale"])
            self.assertIsNone(saved["consumablesStaleSince"])

    def test_failure_without_history_has_no_data(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "data" / "history").mkdir(parents=True)
            (root / "data" / "history" / "index.json").write_text(json.dumps(
                {"printers": [{"serial": "SYN-2",
                               "snapshotFile": "printers/SYN-2/latest.json"}]}))
            saved = self._write(root, {
                "serial": "SYN-2", "status": "error", "errorMessage": "falha",
                "lastUpdate": "2026-12-22 17:00:00", "toners": [],
                "maintenance": {"sections": [], "errorHistory": []}})
            self.assertEqual(saved["toners"], [])
            self.assertFalse(saved["consumablesStale"])


class HistoryRecoveryTests(unittest.TestCase):
    """Print do Felipe: retrato já apagado por falha antiga, mas o
    histórico tem as leituras — stale tem que voltar do histórico."""

    def _root_with_history(self, temporary):
        root = Path(temporary)
        readings = (root / "data" / "history" / "printers" / "SYN-9"
                    / "readings")
        readings.mkdir(parents=True)
        (root / "data" / "history" / "index.json").write_text(json.dumps(
            {"printers": [{"serial": "SYN-9",
                           "snapshotFile": "printers/SYN-9/latest.json"}]}))
        for key, name, level in (("black", "Black", 100),
                                 ("drumunit", "Drum Unit", 75),
                                 ("fuserunit", "Fuser Unit", 63)):
            (readings / f"{key}.json").write_text(json.dumps({
                "consumable": {"key": key, "name": name},
                "observations": [{
                    "key": key, "name": name, "level": level,
                    "collectedAt": "2026-12-21T10:00:00-03:00"}]}))
        return root

    def test_wiped_snapshot_recovers_stale_from_history_on_write(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self._root_with_history(temporary)
            wiped = {"serial": "SYN-9", "status": "error",
                     "errorMessage": "falha",
                     "lastUpdate": "2026-12-22 17:00:00", "toners": [],
                     "maintenance": {"sections": [], "errorHistory": []}}
            write_latest_snapshots([wiped], root=root)
            saved = read_latest_snapshots(root=root)[0]
            self.assertTrue(saved["consumablesStale"])
            self.assertEqual(saved["consumablesStaleSince"],
                             "2026-12-21T10:00:00-03:00")
            items = saved["maintenance"]["sections"][0]["items"]
            self.assertEqual({item["label"]: item["percentage"]
                              for item in items},
                             {"Toner": 100.0, "Drum Unit": 75.0,
                              "Fuser Unit": 63.0})

    def test_enrich_recovers_and_derives_display_consumables(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = self._root_with_history(temporary)
            enriched = enrich_snapshot(
                {"serial": "SYN-9", "status": "error", "toners": [],
                 "maintenance": {"sections": [], "errorHistory": []},
                 "errorMessage": "falha"}, root=root)
            self.assertTrue(enriched["consumablesStale"])
            self.assertEqual(
                {item["name"]: item["percentage"]
                 for item in enriched["displayConsumables"]},
                {"Toner": 100.0, "Drum Unit": 75.0, "Fuser Unit": 63.0})
            self.assertTrue(all(item["stale"]
                                for item in enriched["displayConsumables"]))

    def test_display_consumables_maintenance_only_and_toners_only(self):
        maintenance_only = enrich_snapshot({
            "status": "offline", "toners": [],
            "maintenance": {"sections": [{
                "kind": "consumables",
                "items": [{"label": "Drum Unit", "value": "75%"}]}],
                "errorHistory": []}})
        self.assertEqual(maintenance_only["displayConsumables"],
                         [{"name": "Drum Unit", "percentage": 75.0,
                           "stale": True}])
        toners_only = enrich_snapshot({
            "status": "error",
            "toners": [{"name": "Black", "level": 20}]})
        self.assertEqual(toners_only["displayConsumables"],
                         [{"name": "Black", "percentage": 20.0,
                           "stale": True}])


class RenderingTests(unittest.TestCase):
    def test_dashboard_and_theme_render_offline_stale(self):
        dashboard = (ROOT / "web" / "printer_dashboard.html").read_text(encoding="utf-8")
        detail = (ROOT / "web" / "printer.html").read_text(encoding="utf-8")
        shared = (ROOT / "web" / "maintenance_display.js").read_text(encoding="utf-8")
        # Texto de status mora no módulo compartilhado (tabela + detalhe).
        self.assertIn("case 'offline': return 'Offline';", shared)
        self.assertIn("consumables-stale", dashboard)
        self.assertIn("Dados desatualizados desde", dashboard)
        self.assertIn("offlinePrinters", dashboard)
        self.assertIn("displayConsumables", dashboard)
        # Modal offline/com problemas enxuto: só o stale na tela; o
        # diagnóstico da sonda/coleta fica no log, sem justificativa
        # técnica no modal, no tooltip do badge nem no toast.
        self.assertNotIn("Responde ao ping", dashboard)
        self.assertNotIn("reachabilityDiagnostic", dashboard)
        self.assertNotIn("Sem resposta na rede (TCP e ping)", dashboard)
        self.assertIn("['offline', 'error'].includes(getStatusColor(printer))",
                      dashboard)
        self.assertIn("return 'Dados desatualizados';", dashboard)
        # Sem expansão: detalhe é a página dedicada minimalista, com
        # stale acinzentado e sem banner de offline (status ao lado do
        # nome basta; última coleta válida fica no Resumo).
        self.assertNotIn("buildPrinterExpansion", dashboard)
        self.assertIn("printer.html?serial=", dashboard)
        self.assertIn("Dados brutos", detail)
        self.assertIn("Última coleta válida", detail)
        self.assertIn("consumables-stale", detail)
        self.assertNotIn("Impressora offline", detail)
        self.assertNotIn("dados desatualizados desde", detail)
        # Cards KPI abrem o modal (inclusive Com Problemas/Offline) e
        # getPrinterAlertMessages nao referencia root inexistente.
        # Com Problemas é guarda-chuva: erro de coleta + critico.
        self.assertIn("data-status-filter=\"problemas\"", dashboard)
        self.assertIn("['error', 'critico'].includes(getStatusColor(p))",
                      dashboard)
        self.assertIn('<option value="critico">Crítico</option>', dashboard)
        self.assertIn('<option value="error">Erro de coleta</option>',
                      dashboard)
        self.assertIn("data-status-filter=\"offline\"", dashboard)
        self.assertIn("showPrintersByStatus(card.dataset.statusFilter)",
                      dashboard)
        alert_fn = dashboard.split("function getPrinterAlertMessages")[1].split("function hasPrinterAlert")[0]
        self.assertNotIn("root.appendChild", alert_fn)
        # Toasts curtos, sem frase de diagnostico.
        self.assertIn("`${printer.name} não responde na rede`", dashboard)
        self.assertIn("`${printer.name}: coleta falhou`", dashboard)
        self.assertNotIn("${printer.errorMessage", dashboard)
        theme = (ROOT / "web" / "app_theme.css").read_text(encoding="utf-8")
        self.assertIn("--status-offline-bg", theme)
        self.assertIn("--stale-meter", theme)
        self.assertIn(".consumables-stale .consumable-fill", theme)
        home = (ROOT / "web" / "home.html").read_text(encoding="utf-8")
        self.assertIn("item.stale", home)
        self.assertIn("Desatualizado", home)


if __name__ == "__main__":
    unittest.main()
