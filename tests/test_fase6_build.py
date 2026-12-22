"""Fase 6: build reprodutivel, manifesto, rollback e contratos de script.

Os .ps1 nao executam neste ambiente (sem Windows/pwsh), entao os
contratos deles sao estruturais: presenca dos mecanismos que a fase
exige (backup datado, restauracao, CIM, finally, espelho so de codigo)
e ausencia dos padroes que ela removeu (parse de sc.exe qc, tarefa
SYSTEM em pasta do servico, instalacao global sem lock). O resto e
comportamento executavel: manifesto, versao/health e lock.
"""

import json
import re
import tempfile
import threading
import unittest
from pathlib import Path
from urllib.request import urlopen

from printers44.asset_manifest import asset_manifest
from printers44.printers_app import make_http_server
from printers44.version import APP_VERSION, BUILD_COMMIT, build_info

PROJECT_ROOT = Path(__file__).resolve().parent.parent
TOOLS = PROJECT_ROOT / "tools"


def read_tool(name):
    return (TOOLS / name).read_text(encoding="utf-8")


def parse_lock():
    """{pacote: (versao, hash)} do requirements-lock.txt."""
    text = read_tool("requirements-lock.txt")
    entries = {}
    pattern = re.compile(
        r"^([A-Za-z0-9_.-]+)==([^\s;\\]+)(?:\s*;\s*[^\\]+)?\s*\\\n"
        r"\s+--hash=sha256:([0-9a-f]{64})$",
        re.MULTILINE)
    for name, version, digest in pattern.findall(text):
        entries[name.lower().replace("_", "-")] = (version, digest)
    return text, entries


class ManifestoAssetsTests(unittest.TestCase):
    def test_manifesto_cobre_web_e_seeds_sem_sobra(self):
        entries = asset_manifest(PROJECT_ROOT)
        by_destination = {}
        for source, destination in entries:
            by_destination.setdefault(destination, set()).add(source.name)
            self.assertTrue(source.is_file(), source)
        web = {p.name for p in (PROJECT_ROOT / "web").iterdir() if p.is_file()}
        seeds = {p.name for p in (PROJECT_ROOT / "printers44" / "seeds").iterdir()
                 if p.is_file()}
        self.assertEqual(web, by_destination["web"])
        self.assertEqual(seeds, by_destination["printers44/seeds"])
        # Assets que ja faltaram em bundle historicamente:
        for name in ("icons.css", "escape.js", "login.html", "setup.html"):
            self.assertIn(name, by_destination["web"])
        self.assertTrue(seeds)

    def test_manifesto_deriva_da_pasta_nao_de_lista(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "web").mkdir()
            (root / "printers44" / "seeds").mkdir(parents=True)
            (root / "web" / "novo.html").write_text("x", encoding="utf-8")
            (root / "printers44" / "seeds" / "novo.json").write_text(
                "{}", encoding="utf-8")
            names = {source.name for source, _ in asset_manifest(root)}
            self.assertEqual({"novo.html", "novo.json"}, names)

    def test_manifesto_pasta_ausente_e_erro_de_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(FileNotFoundError):
                asset_manifest(Path(tmp))

    def test_spec_e_build_usam_a_mesma_fonte(self):
        spec = read_tool("printers44.spec")
        build = read_tool("build_printers44.ps1")
        self.assertIn("asset_manifest", spec)
        self.assertIn("printers44.spec", build)
        self.assertIn("asset_manifest", build)  # conferencia pre-build
        # Build nao monta bundle por flags paralelas ao spec:
        for flag in ("--add-data", "--collect-all", "--hidden-import"):
            self.assertNotIn(flag, build)
        self.assertIn("collect_all", spec)
        self.assertIn("upx=False", spec)


class VersaoHealthTests(unittest.TestCase):
    def test_build_info_tem_versao_e_commit(self):
        info = build_info()
        self.assertEqual(APP_VERSION, info["version"])
        self.assertRegex(APP_VERSION, r"^\d+\.\d+\.\d+")
        self.assertEqual(BUILD_COMMIT, info["commit"])
        self.assertTrue(info["commit"])  # "dev" fora do build, nunca vazio
        self.assertIn("buildDate", info)
        self.assertIn("buildPython", info)

    def test_health_expoe_versao_mantendo_contrato_antigo(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "config").mkdir()
            server = make_http_server(str(root), host="127.0.0.1", port=0)
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                port = server.server_address[1]
                with urlopen(f"http://127.0.0.1:{port}/api/health",
                             timeout=5) as response:
                    health = json.loads(response.read().decode("utf-8"))
            finally:
                server.shutdown()
                server.server_close()
        self.assertEqual("ok", health["status"])
        self.assertEqual(port, health["port"])
        self.assertEqual(APP_VERSION, health["version"])
        self.assertEqual(BUILD_COMMIT, health["commit"])


class LockTests(unittest.TestCase):
    def test_lock_tudo_fixado_com_hash(self):
        text, entries = parse_lock()
        self.assertGreaterEqual(len(entries), 20)
        declared = [line for line in text.splitlines()
                    if line and not line.startswith(("#", " ", "\t"))]
        # Toda linha de pacote parseou como nome==versao + hash:
        self.assertEqual(len(declared), len(entries))
        for name, (version, digest) in entries.items():
            self.assertNotRegex(version, r"[<>~!*]", name)
            self.assertRegex(digest, r"^[0-9a-f]{64}$", name)
        for required in ("beautifulsoup4", "requests", "ldap3", "cryptography",
                         "pyinstaller", "pywin32", "pip"):
            self.assertIn(required, entries)

    def test_requirements_diretos_batem_com_lock(self):
        _, entries = parse_lock()
        for line in read_tool("requirements.txt").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            name, version = line.split("==")
            self.assertEqual(version, entries[name.lower()][0], name)

    def test_build_usa_lock_com_hashes_e_venv_isolada(self):
        build = read_tool("build_printers44.ps1")
        self.assertIn("requirements-lock.txt", build)
        self.assertIn("--require-hashes", build)
        self.assertIn("--only-binary=:all:", build)
        self.assertIn(".build\\venv", build.replace("Join-Path $buildDir 'venv'",
                                                    ".build\\venv"))
        self.assertIn("3\\.12\\.", build)  # assert de versao do Python
        self.assertNotIn("requirements-build.txt", build)

    def test_testes_antes_do_pyinstaller_e_hash_publicado(self):
        build = read_tool("build_printers44.ps1")
        self.assertLess(build.index("'-m', 'unittest'"),
                        build.index("'-m', 'PyInstaller'"))
        self.assertIn("Get-FileHash", build)
        self.assertIn(".sha256", build)
        self.assertIn("build-info.json", build)
        # Carimbo restaurado mesmo em falha:
        self.assertIn("finally", build)
        self.assertIn("BUILD_COMMIT", build)


class ContratosScriptsTests(unittest.TestCase):
    """Estrutura minima dos .ps1 (nao executaveis aqui)."""

    @classmethod
    def setUpClass(cls):
        cls.install = read_tool("install_service.ps1")
        cls.update = read_tool("update_service.ps1")

    def test_binpath_via_cim_sem_parse_de_sc_qc(self):
        for script in (self.install, self.update):
            self.assertIn("Win32_Service", script)
            self.assertIn("PathName", script)
            code = "\n".join(line for line in script.splitlines()
                             if not line.lstrip().startswith("#"))
            self.assertNotIn("sc.exe qc", code)
            self.assertNotIn("BINARY_PATH_NAME", code)
            # Restauracao com aspas (caminho com espacos):
            self.assertIn('binPath= $binValue', script)

    def test_rollback_restaura_exe_do_backup_datado(self):
        for script in (self.install, self.update):
            self.assertIn("update-$stamp", script)
            self.assertIn("manifest.txt", script)
            self.assertRegex(script, r"Copy-WithRetry \$backupExe \$exe")
        # Update confere hash antes de parar o servico:
        self.assertLess(self.update.index("Get-FileHash"),
                        self.update.index("Stop-ServiceAndWait $ServiceName $previousInfo"))

    def test_exe_travado_aguarda_com_retry_sem_matar(self):
        # Falha real 2026-12-22: servico parado mas exe ainda em uso;
        # abertura exclusiva era tentativa unica e derrubava o update.
        for script in (self.install, self.update):
            self.assertIn("function Wait-ExeUnlocked", script)
            self.assertIn("timeoutSeconds = 60", script)
            self.assertIn("catch [System.IO.IOException]", script)
            self.assertIn("Executavel continua travado", script)
            self.assertIn("Segurando:", script)
            self.assertNotIn("Stop-Process", script)
            # Espera vem antes de copiar por cima do exe vivo e do rollback:
            self.assertLess(script.index("Wait-ExeUnlocked $exe"),
                            script.index("Copy-WithRetry $backupExe $exe"))
        # Update: nenhuma abertura exclusiva fora do Wait-ExeUnlocked.
        self.assertEqual(self.update.count("[System.IO.File]::Open"), 1)
        self.assertLess(self.update.index("Wait-ExeUnlocked $exe"),
                        self.update.index("Copy-WithRetry $stagedExe $exe"))

    def test_servico_parado_continua_parado(self):
        for script in (self.install, self.update):
            self.assertIn("serviceWasRunning", script)
            self.assertIn("permanece parado", script)
        self.assertIn("StartAfterInstall", self.install)
        self.assertIn("-StartAfterInstall", self.update)

    def test_espelho_so_de_codigo_nunca_config_data(self):
        for script in (self.install, self.update):
            self.assertIn("/MIR", script)
            self.assertIn("Espelho recusado fora de web/printers44/tools/tests", script)
            # Nenhuma linha de robocopy espelha config/ ou data/:
            for line in script.splitlines():
                if "robocopy" in line and "/MIR" in line:
                    self.assertNotIn("config", line)
                    self.assertNotIn("data", line)
            self.assertNotIn("'config', 'data', 'web'", script)

    def test_migrate_from_com_backup_e_sem_sobrescrever_silencioso(self):
        self.assertIn("ForceMigrate", self.install)
        self.assertIn("pre-migrate-$stamp", self.install)
        self.assertIn("nada foi sobrescrito", self.install)
        # Backup do destino vem antes da copia de migracao:
        self.assertLess(self.install.index("pre-migrate-$stamp"),
                        self.install.index("robocopy (Join-Path $migrateSource"))

    def test_tarefa_system_fora_da_pasta_do_servico_com_finally(self):
        self.assertIn("PrintersMigrate-", self.install)
        self.assertIn("$env:ProgramData", self.install)
        self.assertNotIn("_migrate-secrets", self.install)
        self.assertIn("finally", self.install)
        finally_block = self.install[self.install.index("finally {"):]
        self.assertIn("schtasks.exe /Delete", finally_block)
        self.assertIn("Remove-Item -LiteralPath $migrateTempDir", finally_block)

    def test_acl_do_banco_canonico_no_instalador(self):
        for name in ("printers.sqlite3", "printers.sqlite3-wal",
                     "printers.sqlite3-shm"):
            self.assertIn(name, self.install)
        # .backup sem acesso da conta do servico:
        self.assertIn("Set-ProtectedAcl $backupRoot $null", self.install)

    def test_update_nao_toca_config_data(self):
        self.assertNotIn("Join-Path $Root 'config'", self.update)
        self.assertNotIn("Join-Path $Root 'data'", self.update)
        self.assertIn("-NoBackup", self.update)


if __name__ == "__main__":
    unittest.main()
