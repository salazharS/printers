"""Regressões de coleta (2026-12-21): impressoras fake, sem rede real.

Cobre o que a Fase 0/4 mudou em relação ao baseline e quebrou frota:
login GET de firmware, HTTPS autoassinado, charset latin-1 sem header,
timeouts mais curtos que o baseline e página parcial virando online.
"""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import requests
from bs4 import BeautifulSoup

from printers44 import printer_collector
from printers44.collection_pipeline import CollectionSettings, fetch
from printers44.seeds import initial_profile_seed

HOME = '<div id="moni_data"><span class="moni">Pronta</span></div>'
LOGIN_GET = ('<form method="get" action="/login">'
             '<input type="password" name="pwd"></form>')


class Resp:
    def __init__(self, text, url="http://printer/", status_code=200):
        self.text = text
        self.url = url
        self.status_code = status_code
        self.encoding = "utf-8"

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(str(self.status_code))


def collect(session, printer=None, config=None):
    profile = initial_profile_seed()
    printer = printer or {"id": 1, "name": "Fake", "ip": "127.0.0.1",
                          "manufacturer": "brother",
                          "maintenanceAuthRequired": True}
    config = config or {"auth": {"username": "op", "password": "segredo"}}
    with tempfile.TemporaryDirectory() as root, \
            patch.object(printer_collector, "get_app_path", return_value=root), \
            patch("printers44.printer_profiles.load_profiles_isolated",
                  return_value=([profile], {})), \
            patch.object(printer_collector, "create_printer_session",
                         return_value=session):
        return printer_collector.collect_printer_data(
            [printer], config, collect_maintenance=False)[0]


class LoginGetTests(unittest.TestCase):
    def test_firmware_que_so_aceita_get_autentica_no_fallback(self):
        calls = []

        class Session:
            def get(self, url, params=None, timeout=None, **kw):
                calls.append(("get", url, params))
                if params and params.get("pwd") == "segredo":
                    return Resp(HOME, url)
                return Resp(LOGIN_GET, url)

            def post(self, url, data=None, timeout=None, **kw):
                calls.append(("post", url, data))
                return Resp(LOGIN_GET, url)  # firmware ignora POST

            def close(self):
                pass

        result = collect(Session())
        self.assertEqual("online", result["status"], result)
        self.assertEqual("post", calls[1][0])  # POST tentado primeiro
        self.assertTrue(any(c[0] == "get" and c[2] for c in calls))

    def test_post_que_funciona_nao_usa_get_com_senha(self):
        calls = []

        class Session:
            def get(self, url, params=None, timeout=None, **kw):
                calls.append(("get", params))
                return Resp(LOGIN_GET, url)

            def post(self, url, data=None, timeout=None, **kw):
                calls.append(("post", data))
                return Resp(HOME, url)

            def close(self):
                pass

        result = collect(Session())
        self.assertEqual("online", result["status"], result)
        self.assertFalse(any(c[0] == "get" and c[1] for c in calls))


class HttpsAutoassinadoTests(unittest.TestCase):
    def test_https_self_signed_coleta_sem_rebaixar_para_http(self):
        seen = []

        class Session:
            def get(self, url, timeout=None, verify=True, **kw):
                seen.append((url, verify))
                if verify is not False:
                    raise requests.exceptions.SSLError("self-signed")
                return Resp(HOME, url)

            def close(self):
                pass

        printer = {"id": 1, "name": "Fake", "ip": "127.0.0.1",
                   "manufacturer": "brother", "maintenanceAuthRequired": False,
                   "baseUrl": "https://127.0.0.1/"}
        result = collect(Session(), printer=printer)
        self.assertEqual("online", result["status"], result)
        self.assertTrue(result.get("tlsUnverified"))
        self.assertTrue(all(u.startswith("https://") for u, _ in seen))


class EncodingTests(unittest.TestCase):
    def test_pagina_latin1_sem_charset_nao_garbla(self):
        raw = '<div id="moni_data"><span class="moni">Atenção</span></div>'.encode("latin-1")

        class Raw:
            url = "http://printer/"
            status_code = 200
            encoding = None

            def iter_content(self, chunk_size=65536):
                yield raw

            def close(self):
                pass

        class Session:
            def get(self, url, **kw):
                return Raw()

        page = fetch(Session(), "http://printer/")
        self.assertIn("Atenção", page.text)


class DefaultsTests(unittest.TestCase):
    def test_timeouts_nao_sao_mais_curtos_que_o_baseline(self):
        s = CollectionSettings.from_sources()
        self.assertGreaterEqual(s.connect_timeout, 5)
        self.assertGreaterEqual(s.read_timeout, 15)  # manutenção era 15s
        self.assertGreaterEqual(s.printer_budget_seconds, 90)
        self.assertGreaterEqual(s.max_response_bytes, 5_000_000)


class PaginaParcialTests(unittest.TestCase):
    def test_200_sem_dado_e_erro_de_perfil_nao_online(self):
        class Session:
            def get(self, url, timeout=None, **kw):
                return Resp("<html><body>portal</body></html>", url)

            def close(self):
                pass

        printer = {"id": 1, "name": "Fake", "ip": "127.0.0.1",
                   "manufacturer": "brother", "maintenanceAuthRequired": False}
        result = collect(Session(), printer=printer)
        self.assertEqual("error", result["status"])
        self.assertEqual("profile", result["errorKind"])

    def test_sem_login_coleta_direto(self):
        class Session:
            def get(self, url, timeout=None, **kw):
                return Resp(HOME, url)

            def close(self):
                pass

        printer = {"id": 1, "name": "Fake", "ip": "127.0.0.1",
                   "manufacturer": "brother", "maintenanceAuthRequired": False}
        result = collect(Session(), printer=printer)
        self.assertEqual("online", result["status"], result)


class BasicDigestTests(unittest.TestCase):
    def _run(self, scheme):
        seen = {}

        class Session:
            def get(self, url, timeout=None, auth=None, **kw):
                seen["auth"] = auth
                return Resp(HOME, url)

            def close(self):
                pass

        printer = {"id": 1, "name": "Fake", "ip": "127.0.0.1",
                   "manufacturer": "brother", "maintenanceAuthRequired": True,
                   "authScheme": scheme}
        result = collect(Session(), printer=printer)
        self.assertEqual("online", result["status"], result)
        return seen["auth"]

    def test_basic_e_digest_passam_credencial(self):
        self.assertEqual(("op", "segredo"), self._run("basic"))
        self.assertIsInstance(self._run("digest"), requests.auth.HTTPDigestAuth)


if __name__ == "__main__":
    unittest.main()
