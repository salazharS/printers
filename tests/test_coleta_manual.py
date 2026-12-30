"""Coleta manual (5.1.1): trava única, disparo assíncrono e card."""

import threading
import time
import unittest
from pathlib import Path

from printers44.worker import collection_status, request_collection, run_collection_once

ROOT = Path(__file__).resolve().parents[1]


class ColetaManualTest(unittest.TestCase):
    def test_dispara_uma_vez_e_segunda_chamada_nao_duplica(self):
        started = threading.Event()
        release = threading.Event()
        calls = []

        def slow(sink):
            calls.append(1)
            started.set()
            release.wait(5)

        first = request_collection(collector=slow)
        self.assertTrue(first["started"])
        self.assertTrue(started.wait(2))
        second = request_collection(collector=slow)
        self.assertFalse(second["started"])
        self.assertTrue(second["running"])
        # Ciclo periódico também não entra durante a manual.
        self.assertFalse(run_collection_once(collector=slow))
        release.set()
        for _ in range(50):
            if not collection_status()["running"]:
                break
            time.sleep(0.05)
        self.assertFalse(collection_status()["running"])
        self.assertIsNotNone(collection_status()["lastFinishedAt"])
        self.assertEqual(1, len(calls))

    def test_card_e_rota_presentes(self):
        html = (ROOT / "web" / "settings_servico.html").read_text("utf-8")
        self.assertIn("Coletar agora", html)
        self.assertIn('id="runCollection"', html)
        self.assertIn("fa-arrows-rotate", html)
        routes = (ROOT / "printers44" / "app_routes.py").read_text("utf-8")
        self.assertIn("/api/settings/collection/run", routes)
        # Rota sob /api/settings/: o gate de administrador existente
        # (settings_path) cobre a ação.
        self.assertIn("settings_path", routes)


if __name__ == "__main__":
    unittest.main()
