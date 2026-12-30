"""Rotas HTTP do painel (Fase 5): handler, autorização e arquivos.

Só tradução HTTP: autenticação/sessão via app_auth, configuração via
app_config e regra/agregação via app_services/domínio.
"""

import json
import logging
import mimetypes
import os
from pathlib import Path
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, quote, unquote, urlparse

from . import app_auth
from .app_config import (
    load_effective_theme, load_settings, load_theme, load_user_theme,
    save_settings, save_theme, save_user_theme, theme_stylesheet,
    validate_settings, validate_theme,
)
from .app_services import (
    ApiError, available_stock, consumables_export_csv, error_payload,
    get_catalog, get_consumables_observations, get_consumables_report,
    get_eco_payload, get_home_payload, get_printer_detail,
    get_printer_status, get_stock_detail, internal_error_payload,
    move_stock, register_consumable_purchase, remove_printer,
    delete_printer_permanently, reorder_printers,
    update_stock_unit, validation_error_payload,
)
from .version import APP_VERSION, build_info



# v5: nenhum JSON de dados é servido por arquivo. Páginas leem APIs
# do backend sobre SQLite; /data/... responde 404.

PUBLIC_ASSETS = frozenset({"login.html", "app_theme.css", "icons.css", "escape.js", "favicon.svg", "logo.svg"})


def _safe_path_segments(requested):
    if not requested or "\\" in requested or "\x00" in requested:
        return None
    segments = requested.split("/")
    if any(segment in ("", ".", "..") for segment in segments):
        return None
    return segments


# CSP (Fase 5): enforce. 'unsafe-inline' permanece porque as páginas têm
# script/style inline e onclick; mesmo assim a política fecha rede externa
# (sem CDN), eval/new Function, objetos e frames. blob: é o mecanismo do
# shell para executar script de página com escopo próprio. Endurecer para
# nonce/hash exige tirar o inline das páginas (pendência registrada).
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "script-src 'self' 'unsafe-inline' blob:; "
    "style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; font-src 'self' data:; connect-src 'self'; "
    "object-src 'none'; base-uri 'self'; frame-ancestors 'none'; "
    "form-action 'self'"
)


class PrintersRequestHandler(BaseHTTPRequestHandler):
    server_version = f"Printers/{APP_VERSION}"

    def log_message(self, fmt, *args):
        logging.info("%s - %s", self.address_string(), fmt % args)

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        self.send_header("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        if getattr(self.server, "scheme", "http") == "https":
            self.send_header("Strict-Transport-Security", "max-age=31536000")
        super().end_headers()

    def send_json(self, status, payload):
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_internal_error(self, context):
        # Detalhe (caminhos, exceções) só no log; o cliente recebe genérico.
        logging.exception(context)
        self.send_json(500, internal_error_payload())

    def _client_is_loopback(self):
        return app_auth.client_is_loopback(self.client_address[0])

    def _request_host_is_loopback(self):
        return app_auth.request_host_is_loopback(self.headers.get("Host", ""))

    def _allowed_host_names(self):
        configured = load_settings(self.server.project_root)["service"]
        return app_auth.allowed_host_names(
            configured,
            bind_host=getattr(self.server, "bind_host", ""),
            server_address_host=getattr(self.server, "server_address", ("",))[0])

    def _host_name_is_allowed(self, host_name):
        return app_auth.host_name_is_allowed(host_name, self._allowed_host_names())

    def _request_host_is_allowed(self):
        return app_auth.request_host_is_allowed(
            self.headers.get("Host", ""), self._allowed_host_names())

    def _client_uses_local_origin(self):
        return self._client_is_loopback() and self._request_host_is_loopback()

    def _request_origin_matches(self):
        return app_auth.request_origin_matches(
            self.headers.get("Origin", ""), self.headers.get("Host", ""),
            getattr(self.server, "scheme", "http"),
            self.server.server_address[1], self._allowed_host_names())

    def _session_token(self):
        return app_auth.session_token_from_cookie(
            self.headers.get("Cookie", ""), self.server.scheme)

    def _session(self):
        token = self._session_token()
        session = self.server.auth_manager.get_session(token)
        if session and session.get("provider") == "ldap":
            try:
                access = load_settings(self.server.project_root).get("access", {})
                return self.server.auth_manager.refresh_ldap_session(token, access)
            except Exception:
                self.server.auth_manager.revoke_session(token)
                logging.exception("Falha ao revalidar o perfil LDAP da sessão")
                return None
        return session

    def _set_session_cookie(self, token):
        self.send_header("Set-Cookie",
                         app_auth.set_session_cookie_header(self.server.scheme, token))

    def _clear_session_cookie(self):
        self.send_header("Set-Cookie",
                         app_auth.clear_session_cookie_header(self.server.scheme))

    def _redirect(self, location):
        self.send_response(302)
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _authorize_request(self, mutation=False):
        session = self._session()
        request_path = self.path.split("?", 1)[0]
        # Identidade visual é de todos os perfis (tema pessoal); o restante
        # das Configurações continua só do Administrador.
        theme_path = request_path in {"/settings.html", "/settings_tema.html", "/api/settings/theme"}
        settings_path = (request_path.startswith("/api/settings") or request_path == "/settings.html"
                         or (request_path.startswith("/settings_") and request_path.endswith(".html"))) and not theme_path
        if not session:
            if self.path.startswith("/api/"):
                self.send_json(401, error_payload("Sua sessão terminou. Entre novamente.", kind="auth", code="session_expired"))
            else:
                try:
                    destination = self.path if self.path.startswith("/") and not self.path.startswith("//") else "/home.html"
                    encoded = quote(destination, safe="/?=&%")
                except Exception:
                    encoded = "/home.html"
                manager = self.server.auth_manager
                if not manager.local_admin_exists() and self._client_is_loopback():
                    self._redirect("/setup.html")
                else:
                    self._redirect(f"/login.html?next={encoded}")
            return None
        if settings_path and session["role"] != "admin":
            message = "Configurações disponíveis somente para Administradores."
            if request_path.startswith("/api/"):
                self.send_json(403, error_payload(message, kind="forbidden", code="forbidden"))
            else:
                self.send_error(403, message)
            return None
        if mutation:
            if not self._request_origin_matches():
                self.send_json(403, error_payload("A origem da solicitação não foi validada.", kind="forbidden", code="forbidden"))
                return None
            if session["role"] not in {"technician", "admin"} and request_path != "/api/settings/theme":
                self.send_json(403, error_payload("Seu perfil permite somente visualização.", kind="forbidden", code="forbidden"))
                return None
        return session

    def _read_json_payload(self, maximum=1_000_000):
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > maximum:
            raise ValueError("Corpo da solicitação inválido.")
        payload = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(payload, dict):
            raise ValueError("Os dados enviados precisam ser um objeto.")
        return payload

    def _handle_auth_post(self, path):
        manager = self.server.auth_manager
        if path == "/api/auth/logout":
            if not self._request_origin_matches():
                self.send_json(403, error_payload("A origem da solicitação não foi validada.", kind="forbidden", code="forbidden"))
                return True
            manager.revoke_session(self._session_token())
            self.send_response(200)
            self.send_header("Cache-Control", "no-store")
            self._clear_session_cookie()
            self.end_headers()
            self.wfile.write(b"{\"loggedOut\":true}")
            return True
        if path not in ("/api/auth/login", "/api/auth/setup"):
            return False
        if not self._request_origin_matches():
            self.send_json(403, error_payload("A origem da solicitação não foi validada.", kind="forbidden", code="forbidden"))
            return True
        if self.server.scheme != "https" and not self._request_host_is_allowed():
            self.send_json(403, error_payload("O nome do servidor não está autorizado para autenticação.", kind="forbidden", code="forbidden"))
            return True
        try:
            payload = self._read_json_payload(16_384)
            if path == "/api/auth/setup":
                if not self._client_uses_local_origin():
                    self.send_json(403, error_payload("A criação inicial só pode ser feita no próprio servidor.", kind="forbidden", code="forbidden"))
                    return True
                identity = manager.create_initial_admin(payload.get("username"), payload.get("password"))
                token = manager.create_session(identity)
            else:
                identity = None
                access = dict(load_settings(self.server.project_root)["access"])
                if access.get("ldapBindUsername"):
                    from .secret_storage import read_ldap_bind_credential
                    access["_ldapBindPassword"] = read_ldap_bind_credential(self.server.project_root)
                token = manager.authenticate(payload.get("provider"), payload.get("username"), payload.get("password"),
                                             str(self.client_address[0]), access)
            next_path = app_auth.safe_next_path(payload.get("next"))
            self.send_response(200)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self._set_session_cookie(token)
            self.end_headers()
            self.wfile.write(json.dumps({"authenticated": True, "user": identity or manager.get_session(token),
                                         "next": next_path}, ensure_ascii=False).encode("utf-8"))
        except (ValueError, json.JSONDecodeError) as exc:
            self.send_json(400, validation_error_payload(exc))
        except Exception:
            logging.exception("Falha interna na autenticação")
            self.send_json(500, error_payload("Não foi possível concluir a autenticação.", kind="internal", code="internal_error"))
        return True

    def do_GET(self):
        if not self._request_host_is_allowed():
            self.send_json(403, error_payload("O nome do servidor não está autorizado.", kind="forbidden", code="forbidden"))
            return
        parsed = urlparse(self.path)
        if parsed.path == "/api/health":
            # status/port: contrato antigo do instalador. version/commit/
            # buildDate/buildPython: identidade do build (Fase 6), sem
            # nenhum dado operacional.
            from .storage import storage_status
            try:
                storage = storage_status(self.server.project_root)
                backend = storage.get("storageBackend", "sqlite")
                schema = storage.get("schemaVersion")
                counts = storage.get("counts") or {}
            except Exception:
                backend, schema, counts = "sqlite", None, {}
            try:
                from .collection_schedule import schedule_status
                agenda = schedule_status(load_settings(
                    self.server.project_root)["service"].get("collectionSchedule"))
                collection_agenda = {
                    "enabled": agenda["enabled"],
                    "activeNow": agenda["activeNow"],
                    "nextWindowStart": agenda["nextWindowStart"],
                }
            except Exception:
                collection_agenda = {"enabled": False, "activeNow": True,
                                     "nextWindowStart": None}
            self.send_json(200, {"status": "ok",
                                 "collectionSchedule": collection_agenda,
                                 "port": self.server.server_address[1],
                                 "storageBackend": backend,
                                 "storageSchemaVersion": schema,
                                 "storageCounts": {
                                     key: counts.get(key, 0) for key in (
                                         "printer", "observation",
                                         "replacement_event", "stock_unit",
                                         "counter_observation")},
                                 **build_info()})
            return
        if parsed.path == "/api/auth/status":
            access = load_settings(self.server.project_root)["access"]
            ldap_ready = bool(access.get("ldapEnabled") and access.get("ldapsUrl") and access.get("baseDn"))
            if access.get("ldapBindUsername"):
                from .secret_storage import has_ldap_bind_credential
                ldap_ready = ldap_ready and has_ldap_bind_credential(self.server.project_root)
            self.send_json(200, {"setupRequired": not self.server.auth_manager.local_admin_exists(),
                                 "ldapEnabled": ldap_ready,
                                 "isLocal": self._client_uses_local_origin(),
                                 "secureRemoteRequired": False})
            return
        if parsed.path == "/api/theme.css":
            # O CSS público contém somente cores validadas, necessárias antes do login.
            session = self._session()
            username = session.get("username") if session else None
            content = theme_stylesheet(load_effective_theme(self.server.project_root, username)).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/css; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(content)
            return
        if parsed.path == "/api/settings/theme":
            session = self._authorize_request()
            if not session:
                return
            root = self.server.project_root
            global_theme = load_theme(root)
            personal_theme = load_user_theme(root, session.get("username"))
            effective = personal_theme or global_theme
            self.send_json(200, {**effective, "global": global_theme,
                                 "personal": personal_theme, "role": session["role"],
                                 "scope": "personal" if personal_theme else "global"})
            return
        if unquote(parsed.path).lstrip("/") in PUBLIC_ASSETS:
            pass
        elif parsed.path == "/setup.html":
            if not self._client_uses_local_origin():
                self.send_error(403, "A configuração inicial só pode ser feita no próprio servidor.")
                return
            if self.server.auth_manager.local_admin_exists():
                self._redirect("/login.html")
                return
        else:
            session = self._authorize_request()
            if not session:
                return
        if parsed.path == "/settings_dashboard.html":
            self._redirect("/settings.html")
            return
        if parsed.path == "/api/auth/me":
            session = self._session()
            if not session:
                self.send_json(401, error_payload("Sua sessão terminou.", kind="auth", code="session_expired"))
            else:
                self.send_json(200, {"user": session})
            return
        if parsed.path == "/api/settings":
            settings = load_settings(self.server.project_root)
            from .secret_storage import has_ldap_bind_credential
            settings["access"]["ldapBindPasswordConfigured"] = has_ldap_bind_credential(self.server.project_root)
            settings["access"]["adminMembersEditable"] = session["role"] == "admin"
            if session["role"] != "admin":
                settings["access"].pop("adminMembers", None)
            from .chatseguro_notifications import load_config as load_notifications
            from .secret_storage import has_chatseguro_credential
            notifications = load_notifications(self.server.project_root)
            notifications["passwordConfigured"] = has_chatseguro_credential(
                self.server.project_root)
            settings["notifications"] = {"chatseguro": notifications}
            from .database_backup import backup_status
            settings["backup"] = backup_status(self.server.project_root)
            from .collection_schedule import schedule_status
            settings["service"]["collectionScheduleStatus"] = schedule_status(
                settings["service"].get("collectionSchedule"))
            self.send_json(200, settings)
            return
        if parsed.path in ("/api/settings/printer-profiles/template.csv",
                           "/api/settings/printer-profiles/export.csv"):
            try:
                from .printer_profiles import get_profile, profile_csv_template, profile_to_csv
                if parsed.path.endswith("template.csv"):
                    text, filename = profile_csv_template(), "printers-perfil-template.csv"
                else:
                    profile = get_profile(parse_qs(parsed.query).get("id", [""])[0],
                                          self.server.project_root)
                    if not profile:
                        self.send_json(404, error_payload("Perfil não encontrado.", kind="not_found", code="not_found"))
                        return
                    text, filename = profile_to_csv(profile), f"printers-perfil-{profile['id']}.csv"
                raw = text.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)
            except (OSError, ValueError, json.JSONDecodeError):
                self._send_internal_error("Falha ao exportar CSV de perfil")
            return
        if parsed.path == "/api/printer-profiles":
            try:
                from .printer_profiles import SELECTOR_FIELDS, load_profiles
                from .seeds import blank_profile_seed
                self.send_json(200, {"manufacturers": load_profiles(self.server.project_root),
                                     "blankProfile": blank_profile_seed(),
                                     "selectorFields": SELECTOR_FIELDS})
            except (OSError, ValueError, json.JSONDecodeError):
                self._send_internal_error("Falha ao carregar perfis de impressora")
            return
        if parsed.path == "/api/policy":
            from .policy import load_policy, policy_payload
            self.send_json(200, policy_payload(load_policy(self.server.project_root)))
            return
        if parsed.path == "/api/home":
            try:
                self.send_json(200, get_home_payload(self.server.project_root))
            except Exception:
                self._send_internal_error("Falha ao carregar resumo da home")
            return
        if parsed.path == "/api/printer-status":
            try:
                self.send_json(200, get_printer_status(self.server.project_root))
            except Exception:
                self._send_internal_error("Falha ao carregar estado das impressoras")
            return
        if parsed.path == "/api/printer":
            try:
                serial = parse_qs(parsed.query).get("serial", [""])[0]
                self.send_json(200, get_printer_detail(
                    serial, self.server.project_root))
            except ApiError as exc:
                self.send_json(exc.status, validation_error_payload(exc))
            except Exception:
                self._send_internal_error("Falha ao carregar a impressora")
            return
        if parsed.path == "/api/catalog":
            try:
                catalog = get_catalog(self.server.project_root)
                catalog["stock"] = available_stock(self.server.project_root)
                self.send_json(200, catalog)
            except Exception:
                self._send_internal_error("Falha ao carregar cadastro")
            return
        if parsed.path == "/api/stock":
            include = parse_qs(parsed.query).get("include", [""])[0]
            payload = {"stock": available_stock(self.server.project_root)}
            if include:
                detail = get_stock_detail(self.server.project_root)
                wanted = {item.strip() for item in include.split(",")}
                if "purchases" in wanted:
                    payload["purchases"] = detail["purchases"]
                    payload["pools"] = detail["pools"]
                if "analysis" in wanted:
                    payload["analysis"] = detail["analysis"]
                    payload["analysisUnavailable"] = detail["analysisUnavailable"]
            self.send_json(200, payload)
            return
        if parsed.path == "/api/consumables-report":
            try:
                self.send_json(200, get_consumables_report(self.server.project_root))
            except Exception:
                self._send_internal_error("Falha ao carregar relatório de consumíveis")
            return
        if parsed.path == "/api/consumables-observations":
            try:
                query = {key: values[0] for key, values in parse_qs(parsed.query).items()}
                self.send_json(200, get_consumables_observations(query, self.server.project_root))
            except Exception:
                self._send_internal_error("Falha ao carregar leituras de consumíveis")
            return
        if parsed.path == "/api/consumables-export.csv":
            try:
                query = {key: values[0] for key, values in parse_qs(parsed.query).items()}
                raw = consumables_export_csv(query, self.server.project_root).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/csv; charset=utf-8")
                self.send_header("Content-Disposition", 'attachment; filename="consumiveis.csv"')
                self.send_header("Content-Length", str(len(raw)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(raw)
            except Exception:
                self._send_internal_error("Falha ao exportar consumíveis")
            return
        if parsed.path == "/api/eco":
            try:
                self.send_json(200, get_eco_payload(self.server.project_root))
            except Exception:
                self._send_internal_error("Falha ao carregar ECO")
            return
        if parsed.path == "/api/replacements":
            try:
                from .history_storage import read_all_history
                self.send_json(200, {"events": read_all_history(self.server.project_root).get("events", [])})
            except Exception:
                self._send_internal_error("Falha ao carregar histórico de trocas")
            return
        requested = "home.html" if parsed.path == "/" else unquote(parsed.path).lstrip("/")
        assets = Path(self.server.static_root).resolve()
        if requested == "data" or requested.startswith("data/") or requested == "collected_data.json":
            self.send_error(404)
            return
        segments = _safe_path_segments(requested)
        if segments is None:
            self.send_error(404)
            return
        selected_root = assets
        target = selected_root.joinpath(*segments).resolve()
        if selected_root not in target.parents:
            self.send_error(403)
            return
        if not target.is_file():
            self.send_error(404)
            return
        content = target.read_bytes()
        if requested.lower().endswith(".html") and b"</head>" in content:
            theme_link = b'<link rel="stylesheet" href="/api/theme.css" data-printers-theme="true">'
            if b"data-printers-theme" not in content:
                content = content.replace(b"</head>", theme_link + b"</head>", 1)
            if requested.lower() not in {"login.html", "setup.html"} and b"auth_ui.js" not in content:
                loader = b'<script src="auth_ui.js"></script>'
                content = content.replace(b"</head>", loader + b"</head>", 1)
        content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if content_type.startswith("text/") or content_type in ("application/javascript", "application/json"):
            content_type += "; charset=utf-8"
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(content)

    def do_POST(self):
        if not self._request_host_is_allowed():
            self.send_json(403, error_payload("O nome do servidor não está autorizado.", kind="forbidden", code="forbidden"))
            return
        path = urlparse(self.path).path
        if path.startswith("/api/auth/") and self._handle_auth_post(path):
            return
        session = self._authorize_request(mutation=True)
        if not session:
            return
        try:
            maximum = 1_000_000 if path in ("/api/settings/printer-profiles", "/api/settings/printer-profiles/import-csv") else (16_384 if path.startswith("/api/settings/") else 1_000_000)
            payload = self._read_json_payload(maximum)
            if isinstance(payload, dict) and not payload.get("idempotencyKey"):
                header_key = self.headers.get("Idempotency-Key")
                if header_key:
                    payload["idempotencyKey"] = header_key.strip()
            if path == "/api/settings/theme":
                scope = payload.get("scope") or ("global" if session["role"] == "admin" else "personal")
                if scope not in {"global", "personal"}:
                    raise ValueError("Escopo de tema inválido: use 'global' (para todos) ou 'personal' (só para mim).")
                if scope == "global" and session["role"] != "admin":
                    self.send_json(403, error_payload(
                        "Somente Administradores podem alterar a identidade visual para todos. "
                        "Você pode salvar o tema só para você.", kind="forbidden", code="forbidden"))
                    return
                root = self.server.project_root
                if payload.get("clear"):
                    if scope != "personal":
                        raise ValueError("Só o tema pessoal pode ser limpo para voltar ao padrão global.")
                    save_user_theme(root, session.get("username"), None)
                    theme = load_theme(root)
                else:
                    theme = validate_theme(payload)
                    if scope == "global":
                        save_theme(root, theme)
                    else:
                        save_user_theme(root, session.get("username"), theme)
                personal_theme = load_user_theme(root, session.get("username"))
                self.send_json(200, {"saved": True, "scope": scope, "theme": theme,
                                     "global": load_theme(root), "personal": personal_theme,
                                     "role": session["role"]})
            elif path == "/api/settings":
                settings = validate_settings(payload, self.server.project_root)
                if session["role"] != "admin":
                    settings["access"]["adminMembers"] = load_settings(self.server.project_root)["access"].get("adminMembers", [])
                from .secret_storage import has_ldap_bind_credential, read_ldap_bind_credential, write_ldap_bind_credential
                access_input = payload.get("access", {})
                if (access_input.get("clearLdapBindPassword") and settings["access"].get("ldapEnabled")
                        and settings["access"].get("ldapBindUsername")):
                    raise ValueError("Desative LDAP ou remova a conta de serviço antes de apagar a senha de bind salva.")
                candidate_secret = ("" if access_input.get("clearLdapBindPassword") else
                                    access_input.get("ldapBindPassword") or read_ldap_bind_credential(self.server.project_root))
                if bool(settings["access"].get("ldapBindUsername")) != bool(candidate_secret):
                    raise ValueError("Preencha usuário e senha da conta de serviço juntos, ou deixe ambos vazios para busca anônima.")
                if access_input.get("clearLdapBindPassword"):
                    write_ldap_bind_credential(self.server.project_root, "")
                elif access_input.get("ldapBindPassword"):
                    write_ldap_bind_credential(self.server.project_root, access_input["ldapBindPassword"])
                if settings["access"].get("ldapEnabled") and settings["access"].get("ldapBindUsername") and not has_ldap_bind_credential(self.server.project_root):
                    raise ValueError("Informe e salve a senha da conta de serviço LDAP antes de ativar a autenticação.")
                notifications_input = payload.get("notifications", {})
                if notifications_input:
                    from .chatseguro_notifications import (
                        load_config as load_notifications, save_config,
                        validate_config)
                    from .secret_storage import (
                        has_chatseguro_credential, write_chatseguro_credential)
                    chatseguro_input = notifications_input.get("chatseguro", {})
                    if not isinstance(chatseguro_input, dict):
                        raise ValueError("A configuração de notificações é inválida.")
                    notifications = validate_config(
                        chatseguro_input,
                        load_notifications(self.server.project_root))
                    password = str(chatseguro_input.get("password") or "")
                    clear_password = bool(chatseguro_input.get("clearPassword"))
                    if clear_password and notifications["enabled"]:
                        raise ValueError("Desative as notificações antes de apagar a senha salva do ChatSeguro.")
                    if notifications["enabled"] and not password \
                            and not has_chatseguro_credential(self.server.project_root):
                        raise ValueError("Informe a senha do remetente do ChatSeguro para ativar as notificações.")
                    if clear_password:
                        write_chatseguro_credential(self.server.project_root, "")
                    elif password:
                        write_chatseguro_credential(self.server.project_root, password)
                    save_config(self.server.project_root, notifications)
                backup_input = payload.get("backup", {})
                if backup_input:
                    from .database_backup import (
                        load_config as load_backup, save_config as save_backup,
                        validate_config as validate_backup)
                    if not isinstance(backup_input, dict):
                        raise ValueError("A configuração de backup é inválida.")
                    save_backup(self.server.project_root, validate_backup(
                        backup_input, load_backup(self.server.project_root)))
                save_settings(self.server.project_root, settings)
                self.send_json(200, {"saved": True, "restartRequired": True})
            elif path == "/api/settings/printer-profiles":
                from .printer_profiles import save_profiles
                from .storage import open_store
                with open_store(self.server.project_root) as _store:
                    inventory = [item for item in _store.list_printer_records() if item.get("active", True)]
                requested = payload.get("manufacturers", [])
                requested_ids = {str(profile.get("id", "")).strip().casefold() for profile in requested if isinstance(profile, dict)}
                active_ids = {str(printer.get("manufacturer", "")).strip().casefold() for printer in inventory if printer.get("manufacturer")}
                if active_ids - requested_ids:
                    raise ValueError("Não remova um perfil associado a impressoras cadastradas.")
                profiles = save_profiles(payload, self.server.project_root)
                self.send_json(200, {"saved": True, "manufacturers": profiles})
            elif path == "/api/settings/printer-profiles/import-csv":
                from .printer_profiles import import_profiles_csv
                result = import_profiles_csv(
                    payload.get("csv", ""), self.server.project_root,
                    overwrite=bool(payload.get("overwrite")))
                self.send_json(200, {"saved": True, **result})
            elif path == "/api/settings/ldap/connection-test":
                from .authentication import test_ldap_connection
                from .secret_storage import read_ldap_bind_credential
                access = validate_settings({"service": {}, "access": payload.get("access", {})}, self.server.project_root)["access"]
                bind_password = payload.get("ldapBindPassword") or read_ldap_bind_credential(self.server.project_root)
                result = test_ldap_connection(access, bind_password, payload.get("sampleUsername", ""))
                self.send_json(200, result)
            elif path == "/api/settings/ldap/test":
                from .authentication import authenticate_ldap
                from .secret_storage import read_ldap_bind_credential
                access = validate_settings({"service": {}, "access": payload.get("access", {})}, self.server.project_root)["access"]
                access["_ldapBindPassword"] = payload.get("ldapBindPassword") or read_ldap_bind_credential(self.server.project_root)
                identity = authenticate_ldap(payload.get("username"), payload.get("password"), access)
                identity.pop("_authorizationIds", None)
                self.send_json(200, {"tested": True, "user": identity})
            elif path == "/api/settings/chatseguro/test":
                from .chatseguro_notifications import (
                    ChatSeguroError, load_config as load_notifications,
                    send_test, validate_config)
                chatseguro_input = payload.get("chatseguro", {})
                if not isinstance(chatseguro_input, dict):
                    raise ValueError("A configuração de notificações é inválida.")
                notifications = validate_config(
                    {**chatseguro_input, "enabled": True},
                    load_notifications(self.server.project_root))
                try:
                    result = send_test(
                        self.server.project_root, notifications,
                        password=str(chatseguro_input.get("password") or "") or None)
                except ChatSeguroError as exc:
                    raise ValueError(str(exc)) from exc
                self.send_json(200, result)
            elif path == "/api/settings/collection/run":
                from .worker import request_collection
                result = request_collection()
                self.send_json(202 if result["started"] else 200, result)
            elif path == "/api/settings/backup/run":
                from .database_backup import BackupError, run_backup
                try:
                    state = run_backup(self.server.project_root, trigger="manual")
                except BackupError as exc:
                    raise ValueError(str(exc)) from exc
                self.send_json(200, {"backedUp": True, "state": state})
            elif path == "/api/settings/tls/csr":
                from .tls_management import generate_csr
                result = generate_csr(self.server.project_root, payload.get("serverName"), payload.get("organization", ""))
                self.send_json(201, result)
            elif path == "/api/settings/tls/install":
                from .tls_management import install_certificate
                result = install_certificate(self.server.project_root, payload.get("requestId"), payload.get("certificate"))
                settings = load_settings(self.server.project_root)
                settings["service"]["tlsCertificatePath"] = result["certificatePath"]
                settings["service"]["tlsPrivateKeyPath"] = result["privateKeyPath"]
                settings["service"]["tlsServerName"] = result["serverName"]
                save_settings(self.server.project_root, settings)
                self.send_json(200, {"installed": True, "restartRequired": True,
                                     "serverName": result["serverName"], "expiresAt": result["expiresAt"],
                                     "certificateCount": result["certificateCount"]})
            elif path == "/api/printers":
                from .register_printer import register_printer
                record = register_printer(payload, self.server.project_root)
                self.send_json(201, {"printer": record})
            elif path == "/api/printers/update":
                from .register_printer import update_printer
                record = update_printer(payload, self.server.project_root)
                self.send_json(200, {"printer": record})
            elif path == "/api/printers/reorder":
                self.send_json(200, reorder_printers(payload.get("serials"),
                                                     self.server.project_root))
            elif path == "/api/printers/delete-permanent":
                if session["role"] != "admin":
                    self.send_json(403, error_payload(
                        "Exclusão definitiva disponível somente para Administradores.",
                        kind="forbidden", code="forbidden"))
                    return
                self.send_json(200, delete_printer_permanently(
                    payload.get("serial"), payload.get("confirmSerial"),
                    self.server.project_root))
            elif path == "/api/printers/remove":
                self.send_json(200, remove_printer(payload.get("serial"), self.server.project_root))
            elif path == "/api/consumables":
                self.send_json(201, register_consumable_purchase(payload, self.server.project_root))
            elif path == "/api/stock/movement":
                self.send_json(200, move_stock(payload, self.server.project_root))
            elif path == "/api/stock/update":
                self.send_json(200, update_stock_unit(payload, self.server.project_root))
            elif path == "/api/replacements/manual":
                from .history_storage import register_manual_replacement
                self.send_json(201, register_manual_replacement(payload, self.server.project_root))
            elif path == "/api/replacements/manual/update":
                from .history_storage import update_manual_replacement
                self.send_json(200, update_manual_replacement(payload, self.server.project_root))
            elif path == "/api/replacements/manual/delete":
                from .history_storage import delete_manual_replacement
                self.send_json(200, delete_manual_replacement(payload, self.server.project_root))
            else:
                self.send_error(404)
        except (ValueError, json.JSONDecodeError) as exc:
            self.send_json(400, validation_error_payload(exc))
        except Exception:
            self._send_internal_error("Falha ao processar cadastro")
