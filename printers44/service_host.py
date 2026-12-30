"""Hospedagem do serviço (Fase 5): servidor HTTP, console e Windows.

O nome da classe do serviço continua re-exportado por printers_app
(InstallService aponta para printers44.printers_app.PrintersCollectorService).
"""

import logging
import os
import ssl
import sys
import threading
from http.server import ThreadingHTTPServer
from pathlib import Path

from .app_config import (
    HOST, PORT, app_root, configure_logging,
    load_settings, static_root,
)
from .app_routes import PrintersRequestHandler
from .worker import collector_loop


def make_http_server(root=None, host=None, port=None):
    from .authentication import AuthenticationManager

    project_root = root or app_root()
    from .storage import ensure_storage
    ensure_storage(project_root)
    # Leitura única, já com os padrões de settings_defaults(): sem webHost
    # no arquivo, vale o loopback padrão, não 0.0.0.0.
    service_config = load_settings(project_root)["service"]
    host = str(host or service_config.get("webHost") or HOST).strip()
    if not host or len(host) > 253 or any(char.isspace() for char in host) or "/" in host or "://" in host:
        logging.warning("webHost inválido na configuração; usando %s.", HOST)
        host = HOST
    try:
        port = int(port if port is not None else service_config.get("webPort") or PORT)
    except (TypeError, ValueError):
        logging.warning("webPort inválida na configuração; usando %s.", PORT)
        port = PORT
    if not 0 <= port <= 65535:  # 0 = porta efêmera, só via parâmetro (testes)
        logging.warning("webPort fora do intervalo na configuração; usando %s.", PORT)
        port = PORT
    server = ThreadingHTTPServer((host, port), PrintersRequestHandler)
    server.project_root = project_root
    server.auth_manager = AuthenticationManager(project_root)
    server.bind_host = host
    server.static_root = static_root()
    server.daemon_threads = True
    server.scheme = "http"
    if service_config.get("tlsEnabled"):
        certificate_path = Path(str(service_config.get("tlsCertificatePath") or "")).expanduser()
        private_key_path = Path(str(service_config.get("tlsPrivateKeyPath") or "")).expanduser()
        if not certificate_path.is_absolute():
            certificate_path = Path(project_root) / certificate_path
        if not private_key_path.is_absolute():
            private_key_path = Path(project_root) / private_key_path
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        context.load_cert_chain(str(certificate_path), str(private_key_path))
        server.socket = context.wrap_socket(server.socket, server_side=True)
        server.scheme = "https"
    return server


def run_console():
    configure_logging()
    server = make_http_server()
    thread = threading.Thread(target=collector_loop, args=(threading.Event(),), daemon=True)
    thread.start()
    logging.info("Painel disponível em %s://%s:%s/", server.scheme, server.bind_host, server.server_address[1])
    server.serve_forever()


def run_web_only():
    configure_logging()
    server = make_http_server()
    logging.info("Painel de teste disponível em %s://%s:%s/", server.scheme, server.bind_host, server.server_address[1])
    try:
        server.serve_forever()
    finally:
        server.server_close()


try:
    import servicemanager
    import win32event
    import win32service
    import win32serviceutil

    class PrintersCollectorService(win32serviceutil.ServiceFramework):
        _svc_name_ = "printers"
        _svc_display_name_ = "printers"
        _svc_description_ = "Atualiza dados das impressoras e hospeda o painel local na porta 8964."

        def __init__(self, args):
            super().__init__(args)
            self.stop_event = win32event.CreateEvent(None, 0, 0, None)
            self.http = None

        def SvcStop(self):
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            win32event.SetEvent(self.stop_event)
            if self.http:
                threading.Thread(target=self.http.shutdown, daemon=True).start()

        def SvcDoRun(self):
            configure_logging()
            servicemanager.LogInfoMsg("Printers v5 iniciado")
            self.http = make_http_server()
            threading.Thread(target=self.http.serve_forever, daemon=True).start()
            stop = threading.Event()
            worker = threading.Thread(target=collector_loop, args=(stop,), daemon=True)
            worker.start()
            win32event.WaitForSingleObject(self.stop_event, win32event.INFINITE)
            stop.set()
            self.http.server_close()
            worker.join(timeout=10)

except ImportError:
    PrintersCollectorService = None


def main(argv=None):
    import argparse
    import sys
    parser = argparse.ArgumentParser(description="Serviço local Printers v5")
    parser.add_argument("--console", action="store_true", help="inicia painel e coleta no terminal")
    parser.add_argument("--web-only", action="store_true", help="inicia apenas o servidor web para validação local")
    parser.add_argument("--install-service", action="store_true", help="instala o serviço Windows (requer administrador)")
    parser.add_argument("--start-service", action="store_true", help="inicia o serviço Windows")
    parser.add_argument("--remove-service", action="store_true", help="remove o serviço Windows")
    parser.add_argument("--migrate-secrets", action="store_true", help="re-cifra o segredo LDAP no escopo de máquina (executar como SYSTEM)")
    parser.add_argument("--service", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--check-service-support", action="store_true", help="confere suporte de serviço sem alterar o Windows")
    parser.add_argument("--db-counts", metavar="ARQUIVO", help="imprime contagens de um banco SQLite em JSON (somente leitura)")
    parser.add_argument("--backup-db", metavar="DESTINO", help="backup consistente do banco para o arquivo destino")
    args = parser.parse_args(argv)
    if args.console:
        run_console()
        return 0
    if args.web_only:
        run_web_only()
        return 0
    if args.migrate_secrets:
        from .secret_storage import migrate_ldap_bind_credential
        result = migrate_ldap_bind_credential(app_root())
        print(result)
        return 0 if result in ("ok", "skip") else 1
    if args.db_counts:
        import json as _json
        import sqlite3 as _sqlite3
        counts = {}
        connection = _sqlite3.connect(f"file:{args.db_counts}?mode=ro", uri=True)
        try:
            for table in ("printer", "observation", "replacement_event",
                          "stock_unit", "counter_observation"):
                try:
                    counts[table] = connection.execute(
                        f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                except _sqlite3.Error:
                    counts[table] = 0
        finally:
            connection.close()
        print(_json.dumps(counts))
        return 0
    if args.backup_db:
        import sqlite3 as _sqlite3
        from pathlib import Path as _Path
        from .canonical_store import canonical_db_path
        source_path = canonical_db_path(app_root())
        destination = _Path(args.backup_db)
        destination.parent.mkdir(parents=True, exist_ok=True)
        source = _sqlite3.connect(f"file:{source_path}?mode=ro", uri=True)
        try:
            target = _sqlite3.connect(str(destination))
            try:
                source.backup(target)
            finally:
                target.close()
        finally:
            source.close()
        print(destination)
        return 0
    if args.check_service_support:
        if PrintersCollectorService is None:
            print("Suporte indisponível")
            return 1
        print("Serviço disponível:", PrintersCollectorService._svc_name_)
        return 0
    if PrintersCollectorService is None:
        raise SystemExit("Suporte a serviço Windows indisponível. Reinstale o pacote completo do Printers v5.")
    if args.service:
        import servicemanager
        servicemanager.Initialize()
        servicemanager.PrepareToHostSingle(PrintersCollectorService)
        servicemanager.StartServiceCtrlDispatcher()
        return 0
    if args.install_service:
        if not getattr(sys, "frozen", False):
            raise SystemExit("Gere o printers44.exe antes de instalar o serviço.")
        win32serviceutil.InstallService("printers44.printers_app.PrintersCollectorService", PrintersCollectorService._svc_name_, PrintersCollectorService._svc_display_name_, description=PrintersCollectorService._svc_description_, startType=win32service.SERVICE_AUTO_START, exeName=sys.executable, exeArgs="--service")
        return 0
    if args.start_service:
        win32serviceutil.StartService(PrintersCollectorService._svc_name_)
        return 0
    if args.remove_service:
        win32serviceutil.RemoveService(PrintersCollectorService._svc_name_)
        return 0
    win32serviceutil.HandleCommandLine(PrintersCollectorService)
    return 0
