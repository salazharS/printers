"""Página dedicada da impressora (printer.html) e GET /api/printer.

A página substitui a expansão inline da tabela: o backend entrega tudo
derivado (status/stale, consumíveis canônicos, produção mensal, ECO,
trocas, seções) e a tela só renderiza com os componentes padronizados.
"""

import json
import tempfile
import threading
import unittest
import uuid
from datetime import date
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


class DetailFixture:
    """Raiz sintética: duas impressoras, pool, histórico e análise."""

    def build(self, root):
        (root / "config").mkdir(parents=True)
        fixture = (Path(__file__).resolve().parent / "fixtures"
                   / "printer_selectors.json")
        (root / "config" / "printer_selectors.json").write_bytes(
            fixture.read_bytes())
        write_json(root / "config" / "printer_data.json", [
            {"id": 1, "name": "Financeiro", "serial": "S1",
             "model": "MFC-Exemplo", "manufacturer": "brother",
             "ip": "192.0.2.10", "assetTag": "PAT-1",
             "location": "Financeiro", "printerPoolId": "pool-1",
             "printerPoolName": "Grande porte"},
            {"id": 2, "name": "Vendas", "serial": "S2",
             "model": "MFC-Exemplo", "manufacturer": "brother",
             "ip": "192.0.2.11", "assetTag": "PAT-2",
             "location": "Vendas", "printerPoolId": "pool-1",
             "printerPoolName": "Grande porte"},
            {"id": 3, "name": "Nova", "serial": "S3",
             "model": "MFC-Exemplo", "manufacturer": "brother",
             "ip": "192.0.2.12"},
        ])
        write_json(root / "data" / "inventory" / "printer_pools.json", {
            "schemaVersion": 1,
            "pools": [{"id": "pool-1", "name": "Grande porte",
                       "printerSerials": ["S1", "S2"]}]})
        history = root / "data" / "history"
        printer_dir = history / "printers" / "S1"
        write_json(printer_dir / "latest.json", {
            "name": "Financeiro", "serial": "S1", "status": "online",
            "monitorStatus": "Pronta", "errorMessage": None,
            "pageCounter": 10000,
            "lastUpdate": "2026-12-20T10:00:00",
            "lastSuccessAt": "2026-12-20T10:00:00",
            "toners": [
                {"name": "Black", "level": 18},
                # Cilindro da home: deve perder para o da manutenção.
                {"name": "Drum Unit", "level": 10},
            ],
            "maintenance": {"sections": [
                {"title": "Remaining Life", "kind": "consumables",
                 "items": [
                     {"label": "Toner", "value": "18%", "percentage": 18},
                     {"label": "Drum Unit", "value": "66%",
                      "percentage": 66},
                     {"label": "Fuser Unit", "value": "65%",
                      "percentage": 65},
                 ]},
                {"title": "Page Counter", "kind": "counters", "items": [
                    {"label": "Total", "value": "10000"},
                    {"label": "Print", "value": "8000"},
                    {"label": "Copy", "value": "2000"},
                ]},
                {"title": "Node Information", "kind": "other", "items": [
                    {"label": "Model Name", "value": "MFC-Exemplo"},
                    {"label": "Serial no.", "value": "S1"},
                ]},
                # Equipamento repete "Replace Count" para três grupos.
                {"title": "Replace Count", "kind": "other", "items": [
                    {"label": "Toner", "value": "14"},
                    {"label": "Drum Unit", "value": "3"},
                ]},
                {"title": "Replace Count", "kind": "other", "items": [
                    {"label": "Total Paper Jams", "value": "7"},
                    {"label": "Jam Tray 1", "value": "1"},
                ]},
                {"title": "Replace Count", "kind": "other", "items": [
                    {"label": "Total Paper Jams (ADF)***", "value": "5"},
                ]},
            ], "errorHistory": [
                {"Date": "2026-12-19", "Error": "Paper Jam"},
            ]},
        })
        write_json(printer_dir / "readings" / "black.json", {
            "consumable": {"key": "black", "name": "Black"},
            "observations": [
                {"collectedAt": "2026-11-01T10:00:00", "pageCounter": 8000},
                {"collectedAt": "2026-11-20T10:00:00", "pageCounter": 9000},
                {"collectedAt": "2026-12-05T10:00:00", "pageCounter": 9500},
                {"collectedAt": "2026-12-20T10:00:00", "pageCounter": 10000},
            ]})
        write_json(printer_dir / "replacements.json", {"events": [
            {"eventId": "ev-1", "serial": "S1", "consumableName": "Black",
             "consumableKey": "black", "detectedAt": "2026-12-02T09:00:00",
             "registeredAt": "2026-12-02T09:05:00", "dateStatus": "known",
             "manualEntry": False, "type": "replacement_detected",
             "pageCounter": 9400},
            {"eventId": "ev-2", "serial": "S1", "consumableName": "Black",
             "consumableKey": "black", "detectedAt": None,
             "registeredAt": "2026-11-10T09:00:00", "dateStatus": "unknown",
             "manualEntry": True, "type": "replacement_registered"},
            {"eventId": "ev-outra", "serial": "S2",
             "consumableName": "Black", "consumableKey": "black",
             "detectedAt": "2026-12-15T09:00:00", "dateStatus": "known"},
        ]})
        write_json(printer_dir / "consumables_analysis.json", {
            "consumables": [{
                "key": "black", "name": "Black", "type": "toner",
                "color": "black", "averagePagesPerCycle": 10000,
                "estimatedReplacementDate": "2027-01-15",
                "estimatedWorkdaysRemaining": 12,
                "stockAvailable": 1, "procurementStatus": "ok",
            }]})
        other_dir = history / "printers" / "S2"
        write_json(other_dir / "latest.json", {
            "name": "Vendas", "serial": "S2", "status": "offline",
            "monitorStatus": "Sem resposta", "errorMessage": "timeout",
            "pageCounter": 5000,
            "lastUpdate": "2026-12-20T11:00:00",
            "lastSuccessAt": "2026-12-19T17:48:00",
            "consumablesStaleSince": "2026-12-19T17:48:00",
            "reachability": {"method": "none"},
            "toners": [{"name": "Black", "level": 40}],
            "maintenance": {"sections": [], "errorHistory": []},
        })
        write_json(history / "index.json", {"printers": [
            {"serial": "S1", "name": "Financeiro",
             "snapshotFile": "printers/S1/latest.json",
             "replacementsFile": "printers/S1/replacements.json",
             "consumables": [{"key": "black",
                              "file": "printers/S1/readings/black.json"}]},
            {"serial": "S2", "name": "Vendas",
             "snapshotFile": "printers/S2/latest.json",
             "consumables": []},
        ]})


class DetailServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        DetailFixture().build(self.root)

    def tearDown(self):
        self.temp.cleanup()

    def detail(self, serial="S1"):
        from printers44.app_services import get_printer_detail
        return get_printer_detail(serial, str(self.root),
                                  today=date(2026, 12, 21))

    def test_detail_derives_everything_for_one_printer(self):
        payload = self.detail()
        self.assertEqual("Financeiro", payload["printer"]["name"])
        self.assertEqual("online", payload["status"]["displayStatus"])
        self.assertFalse(payload["status"]["stale"])
        self.assertEqual(10000, payload["kpis"]["pageCounter"])
        # Dezembro: intervalos 9000->9500 e 9500->10000 = 1000 no mês.
        self.assertEqual(1000, payload["kpis"]["pagesThisMonth"])
        self.assertGreater(payload["kpis"]["pagesPerWorkday"], 0)
        self.assertEqual("Grande porte", payload["kpis"]["pool"]["name"])
        self.assertEqual(2, payload["kpis"]["pool"]["memberCount"])
        months = {item["month"]: item["pages"]
                  for item in payload["production"]["months"]}
        self.assertEqual({"2026-11": 1000, "2026-12": 1000}, months)
        self.assertEqual(2000, payload["production"]["totalPages"])
        # ECO derivado do contador com os fatores da policy.
        self.assertEqual(10000, payload["eco"]["pages"])
        self.assertGreater(payload["eco"]["treesEq"], 0)
        self.assertEqual(20, payload["eco"]["forest"]["treeCount"])
        # Trocas só desta impressora, mais recente primeiro.
        self.assertEqual(["ev-1", "ev-2"],
                         [item["eventId"] for item in payload["replacements"]])
        # Seções: contadores com participação; consumíveis fora das tabelas.
        counters = payload["counterSections"][0]["items"]
        self.assertEqual(100.0, counters[0]["sharePercent"])
        self.assertEqual(80.0, counters[1]["sharePercent"])
        titles = [section["title"]
                  for section in payload["maintenanceSections"]]
        self.assertEqual(["Node Information", "Replace Count",
                          "Replace Count", "Replace Count"], titles)
        # Título de exibição derivado dos itens: encravamentos ganham
        # nome próprio, sem repetir "Contagem de substituições".
        display_titles = [section["displayTitle"]
                          for section in payload["maintenanceSections"]]
        self.assertEqual(["Node Information", "Replace Count",
                          "Encravamentos de papel",
                          "Encravamentos no ADF"], display_titles)
        # Consumíveis do topo = vida útil completa, sem duplicar a
        # seção de manutenção nos dados brutos.
        self.assertEqual(
            {"toner", "drum", "fusor"},
            {item["type"] for item in payload["consumables"]})
        self.assertNotIn("Remaining Life", titles)
        self.assertEqual(1, payload["errorHistory"]["total"])
        self.assertEqual(["Date", "Error"],
                         payload["errorHistory"]["columns"])

    def test_production_window_is_seven_months(self):
        # Histórico sintético de 9 meses (abr–dez): a janela da
        # página dedicada é de 7 meses, corta os mais antigos e o
        # total soma só as barras exibidas.
        readings = (self.root / "data" / "history" / "printers" / "S1"
                    / "readings" / "black.json")
        observations = [
            {"collectedAt": f"2026-{month:02d}-15T10:00:00",
             "pageCounter": 1000 * (month - 3)}
            for month in range(4, 13)]
        write_json(readings, {
            "consumable": {"key": "black", "name": "Black"},
            "observations": observations})
        production = self.detail()["production"]
        self.assertEqual(
            [f"2026-{month:02d}" for month in range(6, 13)],
            [item["month"] for item in production["months"]])
        self.assertEqual([1000] * 7,
                         [item["pages"] for item in production["months"]])
        self.assertEqual(7000, production["totalPages"])

    def test_consumables_canonical_without_duplication(self):
        payload = self.detail()
        by_type = {}
        for item in payload["consumables"]:
            self.assertNotIn(item["type"], by_type,
                             f"duplicado: {item}")
            by_type[item["type"]] = item
        # Cilindro é o da manutenção (66), nunca o da home (10).
        self.assertEqual(66.0, by_type["drum"]["percentage"])
        self.assertEqual("maintenance", by_type["drum"]["source"])
        self.assertEqual(18.0, by_type["toner"]["percentage"])
        forecast = by_type["toner"]["forecast"]
        self.assertEqual(1800.0, forecast["remainingPages"])
        self.assertEqual("2027-01-15", forecast["estimatedReplacementDate"])

    def test_tank_without_maintenance_percent_keeps_home_and_counter(self):
        # Tanque sintético: manutenção sem percentual (só contador),
        # nível só na home e nenhuma leitura de consumível no
        # histórico — produção vem das observações de contador.
        printer_dir = (self.root / "data" / "history" / "printers" / "S1")
        latest = json.loads((printer_dir / "latest.json").read_text(
            encoding="utf-8"))
        latest["toners"] = [{"name": "Black", "level": 55},
                            {"name": "Cyan", "level": 70}]
        latest["maintenance"] = {"sections": [
            {"title": "Page Counter", "kind": "counters", "items": [
                {"label": "Total", "value": "10000",
                 "dataType": "page_counter"}]},
        ], "errorHistory": []}
        write_json(printer_dir / "latest.json", latest)
        write_json(printer_dir / "counter_observations.json", {
            "schemaVersion": 1,
            "observations": [
                {"collectedAt": "2026-11-01T10:00:00",
                 "pageCounter": 8000},
                {"collectedAt": "2026-12-01T10:00:00",
                 "pageCounter": 9500},
                {"collectedAt": "2026-12-20T10:00:00",
                 "pageCounter": 10000},
            ]})
        index_path = self.root / "data" / "history" / "index.json"
        index = json.loads(index_path.read_text(encoding="utf-8"))
        index["printers"][0]["consumables"] = []
        write_json(index_path, index)
        (printer_dir / "readings" / "black.json").unlink()
        payload = self.detail()
        levels = {item["name"]: item["percentage"]
                  for item in payload["consumables"]}
        self.assertEqual({"Black": 55.0, "Cyan": 70.0}, levels)
        months = {item["month"]: item["pages"]
                  for item in payload["production"]["months"]}
        self.assertEqual(2000, months["2026-12"])
        self.assertEqual(2000, payload["kpis"]["pagesThisMonth"])

    def test_tank_without_any_level_stays_empty_but_produces(self):
        # Equipamento que não expõe nível em lugar nenhum: consumível
        # vazio honesto (sem inventar %), produção pelo contador.
        printer_dir = (self.root / "data" / "history" / "printers" / "S1")
        latest = json.loads((printer_dir / "latest.json").read_text(
            encoding="utf-8"))
        latest["toners"] = []
        latest["maintenance"] = {"sections": [
            {"title": "Page Counter", "kind": "counters", "items": [
                {"label": "Total", "value": "10000",
                 "dataType": "page_counter"}]},
        ], "errorHistory": []}
        write_json(printer_dir / "latest.json", latest)
        write_json(printer_dir / "counter_observations.json", {
            "schemaVersion": 1,
            "observations": [
                {"collectedAt": "2026-12-01T10:00:00",
                 "pageCounter": 9500},
                {"collectedAt": "2026-12-20T10:00:00",
                 "pageCounter": 10000},
            ]})
        index_path = self.root / "data" / "history" / "index.json"
        index = json.loads(index_path.read_text(encoding="utf-8"))
        index["printers"][0]["consumables"] = []
        write_json(index_path, index)
        (printer_dir / "readings" / "black.json").unlink()
        payload = self.detail()
        self.assertEqual([], payload["consumables"])
        self.assertEqual(500, payload["kpis"]["pagesThisMonth"])

    def test_manufacturer_name_and_subtitle_without_duplication(self):
        from printers44.app_services import get_catalog, get_printer_status
        from printers44.printer_profiles import (
            manufacturer_display_name, manufacturer_model_subtitle)
        payload = self.detail()
        self.assertEqual("Brother", payload["printer"]["manufacturerName"])
        self.assertEqual("Brother MFC-Exemplo",
                         payload["printer"]["subtitle"])
        # Modelo já prefixado (nome ou id) não duplica o fabricante.
        self.assertEqual(
            "Brother DCP-Exemplo",
            manufacturer_model_subtitle(
                "brother", "Brother DCP-Exemplo", str(self.root)))
        self.assertEqual(
            "Brother DCP-Exemplo",
            manufacturer_model_subtitle(
                "brother", "brother DCP-Exemplo", str(self.root)))
        # Sem perfil: capitalização genérica, sem hardcode por marca.
        self.assertEqual("Acme Print",
                         manufacturer_display_name("acme-print",
                                                   str(self.root)))
        self.assertEqual("", manufacturer_model_subtitle("", "", str(self.root)))
        self.assertEqual("MFC-Exemplo", manufacturer_model_subtitle(
            "", "MFC-Exemplo", str(self.root)))
        # Catálogo e status expõem o nome para a coluna Fabricante.
        catalog = {item["serial"]: item
                   for item in get_catalog(str(self.root))["printers"]}
        self.assertEqual("Brother", catalog["S1"]["manufacturerName"])
        status = {item["serial"]: item
                  for item in get_printer_status(str(self.root))["printers"]}
        self.assertEqual("brother", status["S1"]["manufacturer"])
        self.assertEqual("Brother", status["S1"]["manufacturerName"])

    def test_missing_and_unknown_serial(self):
        from printers44.app_services import ApiError, get_printer_detail
        with self.assertRaises(ApiError) as caught:
            get_printer_detail("", str(self.root))
        self.assertEqual(400, caught.exception.status)
        self.assertEqual("missing_serial", caught.exception.code)
        with self.assertRaises(ApiError) as caught:
            get_printer_detail("NAO-EXISTE", str(self.root))
        self.assertEqual(404, caught.exception.status)
        self.assertEqual("printer_not_found", caught.exception.code)
        self.assertNotIn("Financeiro", str(caught.exception))

    def test_offline_stale_and_no_snapshot(self):
        payload = self.detail("S2")
        self.assertEqual("offline", payload["status"]["displayStatus"])
        self.assertTrue(payload["status"]["stale"])
        self.assertEqual("2026-12-19T17:48:00",
                         payload["status"]["staleSince"])
        self.assertIn("Sem resposta na rede", payload["status"]["diagnostic"])
        self.assertTrue(all(item["stale"] and item["tone"] == "muted"
                            for item in payload["consumables"]))
        # Sem análise, nenhum toner traz previsão (linha some na tela).
        self.assertTrue(all(not item.get("forecast")
                            for item in payload["consumables"]))
        fresh = self.detail("S3")
        self.assertFalse(fresh["status"]["snapshotPresent"])
        self.assertEqual("offline", fresh["status"]["displayStatus"])
        self.assertEqual([], fresh["consumables"])
        self.assertIsNone(fresh["kpis"]["pageCounter"])
        self.assertIsNone(fresh["eco"]["treesEq"])


class DetailHttpTests(unittest.TestCase):
    def setUp(self):
        from printers44.printers_app import make_http_server
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        DetailFixture().build(self.root)
        self.server = make_http_server(str(self.root), host="127.0.0.1",
                                       port=0)
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       daemon=True)
        self.thread.start()
        self.base = "http://127.0.0.1:%s" % self.server.server_address[1]
        identity = self.server.auth_manager.create_initial_admin(
            "admin-detail", uuid.uuid4().hex + uuid.uuid4().hex)
        self.admin = self.server.auth_manager.create_session(identity)
        self.viewer = self.server.auth_manager.create_session({
            "username": "leitor", "displayName": "Leitor",
            "role": "viewer", "provider": "local"})

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.temp.cleanup()

    def request(self, path, payload=None, session=None):
        data = (json.dumps(payload).encode("utf-8")
                if payload is not None else None)
        headers = {"Content-Type": "application/json", "Origin": self.base}
        if session:
            headers["Cookie"] = "printers_session=" + session
        request = Request(self.base + path, data=data, headers=headers)
        try:
            with urlopen(request, timeout=5) as response:
                return response.status, response.read()
        except HTTPError as response:
            return response.code, response.read()

    def test_endpoint_status_codes(self):
        status, body = self.request("/api/printer?serial=S1",
                                    session=self.admin)
        self.assertEqual(200, status)
        self.assertEqual("S1", json.loads(body)["printer"]["serial"])
        status, body = self.request("/api/printer", session=self.admin)
        self.assertEqual(400, status)
        self.assertEqual("missing_serial", json.loads(body)["errorCode"])
        status, body = self.request("/api/printer?serial=NAO-EXISTE",
                                    session=self.admin)
        self.assertEqual(404, status)
        self.assertNotIn(b"Financeiro", body)
        status, _body = self.request("/api/printer?serial=S1")
        self.assertEqual(401, status)

    def test_viewer_reads_detail_but_cannot_write(self):
        status, _body = self.request("/api/printer?serial=S1",
                                     session=self.viewer)
        self.assertEqual(200, status)
        status, _body = self.request("/printer.html?serial=S1",
                                     session=self.viewer)
        self.assertEqual(200, status)
        for path, payload in (
                ("/api/replacements/manual",
                 {"serial": "S1", "consumableKey": "black",
                  "replacementDate": "2026-12-20"}),
                ("/api/printers/update", {"serial": "S1", "name": "X"}),
                ("/api/printers/remove", {"serial": "S1"})):
            status, _body = self.request(path, payload, session=self.viewer)
            self.assertEqual(403, status, path)

    def test_update_from_edit_page_persists_all_form_fields(self):
        # Payload espelha o formulário de printer_add.html em modo edição.
        payload = {
            "name": "Financeiro 2", "shortName": "Fin",
            "ip": "192.0.2.10", "serial": "S1", "model": "MFC-Exemplo",
            "location": "Financeiro", "assetTag": "PAT-1",
            "macAddress": "00:11:22:33:44:55", "baseUrl": "",
            "maintenancePath": "", "manufacturer": "brother",
            "printerPoolId": "pool-1", "newPrinterPoolName": "",
            "maintenanceAuthRequired": True,
        }
        status, body = self.request("/api/printers/update", payload,
                                    session=self.admin)
        self.assertEqual(200, status, body)
        printer = json.loads(body)["printer"]
        self.assertEqual("Financeiro 2", printer["name"])
        self.assertEqual("Fin", printer["shortName"])
        self.assertEqual("00:11:22:33:44:55", printer["macAddress"])
        self.assertTrue(printer["maintenanceAuthRequired"])
        self.assertEqual("pool-1", printer["printerPoolId"])
        self.assertEqual("S1", printer["serial"])
        status, body = self.request("/api/catalog", session=self.admin)
        catalog = {item["serial"]: item
                   for item in json.loads(body)["printers"]}
        self.assertEqual("Fin", catalog["S1"]["shortName"])
        # Serial inexistente: erro e nada é salvo/criado.
        payload["serial"] = "NAO-EXISTE"
        status, _body = self.request("/api/printers/update", payload,
                                     session=self.admin)
        self.assertEqual(400, status)
        status, body = self.request("/api/catalog", session=self.admin)
        serials = [item["serial"]
                   for item in json.loads(body)["printers"]]
        self.assertNotIn("NAO-EXISTE", serials)
        self.assertEqual(3, len(serials))


class DetailFrontendContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.page = (WEB / "printer.html").read_text(encoding="utf-8")
        cls.dashboard = (WEB / "printer_dashboard.html").read_text(
            encoding="utf-8")
        cls.css = (WEB / "app_theme.css").read_text(encoding="utf-8")
        cls.home = (WEB / "home.html").read_text(encoding="utf-8")
        cls.auth = (WEB / "auth_ui.js").read_text(encoding="utf-8")

    def test_page_uses_standard_components(self):
        # Página minimalista aprovada em protótipo: componentes
        # padronizados com parcimônia, sem despejo de dashboard.
        for marker in ("home-card", "detail-meter", "expansion-table",
                       "status-badge", "btn-icon", "btn-back",
                       "settings-detail-toolbar", "breadcrumb",
                       "Made by Felps", "Consumíveis", "Resumo",
                       "Folhas impressas", "Últimas trocas",
                       "Dados brutos", "Histórico de dados",
                       "Previsão de troca do toner",
                       "exchange_add.html?serial=${encodeURIComponent",
                       "/api/printer?serial=", "maintenance_display.js",
                       "panel_management.js", 'id="openExchange"',
                       "Registrar troca", "pd-columns", "pd-raw-grid",
                       "displayTitle"):
            self.assertIn(marker, self.page, marker)
        # Fora: KPIs, ECO, notice de offline, alerta/previsão em
        # páginas, subtítulo/cabeçalho do Consumíveis, erros no título.
        for gone in ("stat-card", "home-eco-forest", "home-eco-tile",
                     "home-timeline", "report-detail-row",
                     "expansion-consumable", "statusNotice",
                     "Impacto ambiental", "Histórico de erros",
                     "páginas desde a instalação", "páginas por dia útil",
                     "Últimos registros do equipamento",
                     "Vida útil restante", "páginas restantes",
                     "Crítico · trocar agora", "Alerta · troca em breve",
                     "Impressora offline", "kpiCounter",
                     "productionMode", "exchangeModal"):
            self.assertNotIn(gone, self.page, gone)
        # Status ao lado do nome; subtítulo Fabricante + modelo
        # embaixo (sem IP no cabeçalho; IP vai para o Resumo) e
        # Voltar abaixo do subtítulo, à esquerda.
        self.assertNotIn('id="printerIp"', self.page)
        self.assertIn('class="pd-title-row"', self.page)
        self.assertLess(self.page.index('id="printerName"'),
                        self.page.index('id="statusBadge"'))
        self.assertLess(self.page.index('id="statusBadge"'),
                        self.page.index('id="printerSubtitle"'))
        self.assertLess(self.page.index('id="printerSubtitle"'),
                        self.page.index('class="settings-detail-toolbar"'))
        self.assertIn("printer.subtitle", self.page)
        # Voltar e ações na mesma fileira abaixo do subtítulo.
        self.assertIn('class="pd-toolbar"', self.page)
        self.assertIn(".pd-toolbar{display:flex;align-items:center;"
                      "justify-content:space-between", self.css)
        # Coluna Fabricante na tabela, antes de Modelo, com busca e
        # larguras fixas sem sobreposição serial/modelo.
        self.assertIn("<th>Fabricante</th>", self.dashboard)
        self.assertLess(self.dashboard.index("<th>Fabricante</th>"),
                        self.dashboard.index("<th>Modelo</th>"))
        self.assertIn("printer.manufacturerName", self.dashboard)
        self.assertIn("cell.colSpan = 10", self.dashboard)
        self.assertIn('th[data-column-key="fabricante"]{width:125px}',
                      self.css)
        self.assertIn("table-layout:fixed", self.css)
        self.assertNotIn("printers-table{table-layout:auto}", self.css)
        self.assertIn("td.printer-serial-cell", self.css)
        columns_js = (WEB / "table_columns.js").read_text(encoding="utf-8")
        self.assertIn("Coluna nova", columns_js)
        self.assertIn("['IP', printer.ip]", self.page)
        display_js = (WEB / "maintenance_display.js").read_text(
            encoding="utf-8")
        self.assertIn("return 'Saudável'", display_js)
        dashboard = (WEB / "printer_dashboard.html").read_text(
            encoding="utf-8")
        self.assertIn('<option value="online">Saudável</option>', dashboard)
        self.assertNotIn('Conectada', dashboard)
        self.assertNotIn('Conectada', display_js)
        self.assertLess(self.page.index('class="settings-detail-toolbar"'),
                        self.page.index('id="printerActions"'))
        self.assertIn("> Voltar</a>", self.page)
        self.assertNotIn("Voltar para Impressoras", self.page)
        # Botões brancos na mesma altura do azul; barras animadas.
        self.assertIn(".page-heading .button-row .btn-icon{width:44px",
                      self.css)
        self.assertIn("min-height:44px", self.css)
        self.assertIn("animation:printers-fill-grow", self.css)
        self.assertIn("@keyframes pd-bar-grow", self.css)
        # Resumo sem descrições secundárias; unidade junto do valor.
        self.assertIn("Páginas`", self.page)
        self.assertIn("pages(kpis.pageCounter)", self.page)
        self.assertIn("pages(kpis.pagesThisMonth)", self.page)
        # Gráfico flexível: corpo estica, coluna em % da área.
        self.assertIn("pd-bar-track", self.page)
        self.assertIn("100 * Number(item.pages) / max", self.page)
        self.assertNotIn("84 * Number(item.pages)", self.page)
        self.assertIn("#productionBody{flex:1", self.css)
        self.assertIn(".pd-bar-track{flex:1", self.css)
        self.assertIn(".pd-bars{display:flex;align-items:stretch",
                      self.css)
        self.assertNotIn("gap:1.4rem;height:132px", self.css)
        # Largura/cabeçalho no padrão das outras páginas: sem
        # contenção própria, breadcrumb/page-heading filhos diretos
        # do main-content (seletores compartilhados valem).
        self.assertNotIn("pd-min", self.page)
        self.assertNotIn("pd-min", self.css)
        self.assertNotIn("max-width:1180px", self.css)
        self.assertIn('<main class="main-content home-dashboard">\n'
                      '      <nav class="breadcrumb"', self.page)
        self.assertIn("Últimos 7 meses", self.page)
        self.assertNotIn("Últimos 6 meses", self.page)
        self.assertIn("prefers-reduced-motion", self.css)
        exchange_js = (WEB / "exchange_add.js").read_text(encoding="utf-8")
        self.assertIn("params.get('serial')", exchange_js)
        self.assertIn("preselectedSerial", exchange_js)
        self.assertIn("params.get('eventId')", exchange_js)
        self.assertIn('body class="printer-detail"', self.page)
        self.assertIn("main-content home-dashboard", self.page)
        self.assertNotIn("http://", self.page)

    def test_edit_is_page_not_modal(self):
        # Editar (tabela e detalhe) é link para printer_add.html?serial=...;
        # remover continua modal de confirmação em panel_management.js.
        self.assertIn(
            "printer_add.html?serial=${encodeURIComponent(printer.serial"
            " || '')}&from=list", self.dashboard)
        self.assertIn("printer_add.html?serial=${encodeURIComponent("
                      "printer.serial)}", self.page)
        self.assertIn('id="editPrinter"', self.page)
        panel = (WEB / "panel_management.js").read_text(encoding="utf-8")
        self.assertNotIn("printerEditModal", panel)
        self.assertNotIn("printerForm", panel)
        self.assertIn("printerRemoveModal", panel)
        add_page = (WEB / "printer_add.html").read_text(encoding="utf-8")
        for marker in ('id="printerFormTitle"', 'id="serialHint"',
                       'name="shortName"', 'name="maintenanceAuthRequired"'):
            self.assertIn(marker, add_page, marker)
        add_js = (WEB / "printer_add.js").read_text(encoding="utf-8")
        for marker in ("params.get('serial')", "Editar impressora",
                       "Salvar alterações", "/api/printers/update",
                       "readOnly=true", "params.get('from')!=='list'",
                       "Impressora não encontrada no inventário ativo"):
            self.assertIn(marker, add_js, marker)
        # Viewer não vê o botão de editar (link ou botão).
        self.assertIn(".printer-edit", self.css)

    def test_table_links_to_detail_without_expansion(self):
        self.assertIn("printer.html?serial=${encodeURIComponent",
                      self.dashboard)
        self.assertIn("printer-name-link", self.dashboard)
        self.assertIn("printer-details-link", self.dashboard)
        # Ações: impressorazinha (fa-print), não setinha.
        self.assertIn("detailButton.innerHTML = "
                      "'<i class=\"fas fa-print\"", self.dashboard)
        for gone in ("buildPrinterExpansion", "togglePrinterDetails",
                     "collapsePrinterDetails", "printer-expansion-row",
                     "expandedPrinterId", "printer-details-toggle"):
            self.assertNotIn(gone, self.dashboard, gone)
        # Voltar preserva filtros/página/scroll da lista.
        self.assertIn("printers-list-state-v1", self.dashboard)
        self.assertIn("sessionStorage", self.dashboard)
        # Consumível da linha vem da fonte canônica do backend.
        self.assertIn("displayConsumables", self.dashboard)

    def test_shared_css_without_dashboard_reset(self):
        # Componentes promovidos: sem escopo body.printer-dashboard.
        for selector in (".home-card{", ".home-eco-tile{", ".home-timeline{",
                         ".expansion-consumable{", ".expansion-table{",
                         ".detail-meter{", ".status-badge{", ".btn-icon{",
                         ".stat-card{"):
            self.assertIn(selector, self.css, selector)
            self.assertNotIn(f"body.printer-dashboard {selector}",
                             self.css, selector)
        # Reset da tabela com especificidade zero: não zera componente.
        self.assertIn(":where(body.printer-dashboard", self.css)
        # Home não carrega mais o CSS dos componentes inline.
        self.assertNotIn(".home-card{", self.home)
        # CSS órfão da expansão removido.
        for gone in (".printer-expansion", ".expansion-section",
                     ".expansion-heading", ".stale-note"):
            self.assertNotIn(gone, self.css, gone)
        # Viewer não vê Registrar troca na página dedicada.
        self.assertIn("#openExchange", self.css)

    def test_shell_route_and_safe_next(self):
        self.assertIn("'printer.html'", self.auth)
        self.assertIn("current === 'printer.html'", self.auth)
        from printers44 import app_auth
        self.assertEqual("/printer.html?serial=S1",
                         app_auth.safe_next_path("/printer.html?serial=S1"))

    def test_asset_manifest_includes_detail_page(self):
        from printers44.asset_manifest import asset_manifest
        names = {source.name for source, _dest in asset_manifest()}
        self.assertIn("printer.html", names)


if __name__ == "__main__":
    unittest.main()
