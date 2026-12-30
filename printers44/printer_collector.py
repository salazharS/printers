
import requests
from bs4 import BeautifulSoup
import json
import os
import re
from datetime import datetime
import time
import sys
import contextvars
import getpass
import threading
from urllib.parse import urljoin
from .ping_checker import monitor_status_is_alert, probe_reachability
from .printer_profiles import select_all as profile_select_all, select_one as profile_select_one
from .consumable_history import record_collection
from .printer_connection import (printer_base_url, resolve_auth_scheme,
                                 resolve_tls_verify, sanitized_base_url)
from .collection_pipeline import (
    CollectionSettings, PrinterDeadlineExceeded, ResponseTooLarge,
    collect_fleet, deterministic_run_id, fetch, run_pipeline,
)


# Sink de saída da coleta (Fase 5): quem hospeda (worker do serviço)
# injeta um callable de linha; sem sink, escreve no terminal. Nada de
# redirecionar stdout nem mutar globais pelo chamador.
_output_sink = contextvars.ContextVar("printers_collector_sink", default=None)


def _emit(*args):
    sink = _output_sink.get()
    line = " ".join(str(arg) for arg in args)
    if sink is None:
        print(line)
    else:
        sink(line)


def create_printer_session():
    """Cria uma sessão HTTP que preserva cookies de login da impressora."""
    return requests.Session()


def get_with_retry(session, url, timeout=10, attempts=2, retry_delay=2,
                   settings=None, deadline=None, verify=True, auth=None):
    """Consulta com retry só transitório, deadline e teto de bytes (Fase 4)."""
    if settings is None:
        settings = CollectionSettings(read_timeout=float(timeout), attempts=attempts,
                                      retry_backoff_seconds=float(retry_delay))
    return fetch(session, url, settings=settings, deadline=deadline,
                 verify=verify, auth=auth)

def get_app_path():
    if getattr(sys, 'frozen', False): 
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


_collection_log_lock = threading.Lock()


def _log_collection_error(printer, stage, error, root=None):
    """Registra detalhes técnicos em TXT local, sem expô-los no painel."""
    root = root or get_app_path()
    log_path = os.path.join(root, "data", "logs", "coleta-erros.txt")
    clean = lambda value: str(value).replace("\r", " ").replace("\n", " ")
    line = "[{when}] etapa={stage} impressora={name} ip={ip} serial={serial} erro={error}\n".format(
        when=datetime.now().astimezone().isoformat(timespec="seconds"),
        stage=clean(stage), name=clean(printer.get("name", "")),
        ip=clean(printer.get("ip", "")), serial=clean(printer.get("serial", "")),
        error=clean(error),
    )
    try:
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        with _collection_log_lock, open(log_path, "a", encoding="utf-8", newline="\n") as output:
            output.write(line)
    except OSError:
        # A falha no diagnóstico não pode interromper a coleta.
        pass

def load_config(root=None):
    """Carrega as credenciais locais usadas na coleta HTTP."""
    root = root or get_app_path()
    try:
        with open(os.path.join(root, "config", "config.json"), "r", encoding="utf-8") as f:
            config = json.load(f)
    except FileNotFoundError:
        config = {}
    auth = config.setdefault("auth", {})
    auth.setdefault("username_env", "PRINTER_USERNAME")
    auth.setdefault("password_env", "PRINTER_PASSWORD")
    from .secret_storage import read_printer_credentials
    credentials = read_printer_credentials(root)
    auth["username"] = credentials.get("username", "")
    auth["password"] = credentials.get("password", "")
    # Credenciais em claro não são aceitas a partir do config.json.
    return config

def load_printer_data(filename="printer_data.json"):
    """Carrega os dados das impressoras do arquivo JSON"""
    try:
        with open(os.path.join(get_app_path(), "config", filename), "r", encoding='utf-8') as f:
            return json.load(f)
    except FileNotFoundError:
        _emit(f"Arquivo {filename} não encontrado!")
        return []
    except json.JSONDecodeError:
        _emit(f"Erro ao ler o arquivo {filename}!")
        return []

def save_collected_data(data):
    """Salva um retrato por impressora na partição correspondente."""
    try:
        from .history_storage import write_latest_snapshots

        write_latest_snapshots(data, root=get_app_path())
        return True
    except Exception as e:
        _emit(f"Erro ao salvar os retratos individuais das impressoras: {e}")
        return False


def load_collected_data():
    """Carrega os retratos individuais, com suporte temporário ao formato antigo."""
    from .history_storage import read_latest_snapshots

    return read_latest_snapshots(root=get_app_path())

def clear_screen():
    """Limpa a tela do terminal"""
    os.system('clear' if os.name == 'posix' else 'cls')

class TerminalProgressBar:
    """Barra de progresso para o terminal"""
    def __init__(self, total, width=50, sink=None):
        self.sink = sink
        self.total = total
        self.width = width
        self.current = 0
        self.success_count = 0
        self.error_count = 0

    def clear_screen(self):
        if self.sink is None:
            os.system('clear' if os.name == 'posix' else 'cls')

    def _write(self, line=""):
        if self.sink is None:
            print(line)
        else:
            self.sink(line)

    def update(self, current, status_text="", printer_name=""):
        self.current = current
        percentage = (current / self.total) * 100 if self.total > 0 else 0
        filled = int(self.width * current / self.total) if self.total > 0 else 0
        # ASCII para funcionar em terminais Windows com páginas de código
        # que não conseguem representar os caracteres de desenho Unicode.
        bar = '#' * filled + '-' * (self.width - filled)
        
        self.clear_screen()
        
        self._write("+" + "-" * 70 + "+")
        self._write(f"|{'COLETANDO DADOS DAS IMPRESSORAS':^70}|")
        self._write("+" + "-" * 70 + "+")
        self._write(f"| Progresso: [{bar}] {percentage:6.1f}%{' ' * (70 - len(f'Progresso: [{bar}] {percentage:6.1f}%') - 1)}|")
        self._write(f"| Processando: {current:3d} de {self.total:3d} impressoras{' ' * (70 - len(f' Processando: {current:3d} de {self.total:3d} impressoras') - 1)}|")
        self._write("+" + "-" * 70 + "+")
        self._write(f"| Total: {self.total:3d} | Processadas: {current:3d} | Sucesso: {self.success_count:3d} | Erros: {self.error_count:3d}{' ' * (70 - len(f' Total: {self.total:3d} | Processadas: {current:3d} | Sucesso: {self.success_count:3d} | Erros: {self.error_count:3d}') - 1)}|")
        self._write("+" + "-" * 70 + "+")
        
        if status_text:
            status_text = status_text[:66] + "..." if len(status_text) > 66 else status_text
            self._write(f"| Status: {status_text:<62} |")
        
        if printer_name:
            printer_name = printer_name[:60] + "..." if len(printer_name) > 60 else printer_name
            self._write(f"| Atual: {printer_name:<63} |")
            
        self._write("+" + "-" * 70 + "+")
        if self.sink is None:
            sys.stdout.flush()

    def increment_success(self):
        self.success_count += 1
        
    def increment_error(self):
        self.error_count += 1
        
    def finish(self):
        self.clear_screen()
        self._write("+" + "-" * 70 + "+")
        self._write(f"|{'PROCESSAMENTO CONCLUÍDO!':^70}|")
        self._write("+" + "-" * 70 + "+")
        self._write(f"| Total de impressoras processadas: {self.total:3d}{' ' * (70 - len(f' Total de impressoras processadas: {self.total:3d}') - 1)}|")
        self._write(f"| Sucessos: {self.success_count:3d}{' ' * (70 - len(f' Sucessos: {self.success_count:3d}') - 1)}|")
        self._write(f"| Erros: {self.error_count:3d}{' ' * (70 - len(f' Erros: {self.error_count:3d}') - 1)}|")
        self._write("+" + "-" * 70 + "+")
        self._write(f"|{'Salvando dados coletados...':^70}|")
        self._write("+" + "-" * 70 + "+")
        time.sleep(2)

def get_toner_color(toner_name):
    """Retorna a cor correspondente ao tipo de toner"""
    name_lower = toner_name.lower()
    if "amarelo" in name_lower or "yellow" in name_lower:
        return "#FFD700"  # Amarelo
    elif "magenta" in name_lower:
        return "#FF1493"  # Magenta
    elif "ciano" in name_lower or "cyan" in name_lower:
        return "#00BFFF"  # Ciano
    elif "preto" in name_lower or "black" in name_lower:
        return "#000000"  # Preto
    elif "fusor" in name_lower or "fuser" in name_lower:
        return "#808080"  # Cinza para fusor
    elif "alimentador" in name_lower or "feeder" in name_lower:
        return "#A0A0A0"  # Cinza para alimentador
    return "#808080" # Cor padrão

def _is_login_page(soup, profile):
    from .printer_profiles import section_enabled
    if not section_enabled(profile.get("selectors") or {}, "login"):
        return False
    selectors = profile["selectors"]["login"]
    password_input = profile_select_one(soup, selectors["passwordInput"])
    if password_input is None:
        return False
    return any(password_input in form.descendants for form in profile_select_all(soup, selectors["form"]))


_cached_printer_password = None


def _login(session, page_url, soup, auth_config, profile, settings=None, deadline=None, verify=True):
    """Envia o formulário da impressora e mantém a sessão autenticada."""
    global _cached_printer_password
    password_env = auth_config.get("password_env", "PRINTER_PASSWORD")
    password = os.environ.get(password_env, "") if password_env else ""
    if not password:
        password = auth_config.get("password", "")
    if not password:
        password = _cached_printer_password
    if not password and sys.stdin.isatty():
        password = getpass.getpass("Senha das impressoras: ")
        _cached_printer_password = password

    username_env = auth_config.get("username_env", "")
    username = os.environ.get(username_env, "") if username_env else ""
    if not username:
        username = auth_config.get("username", "")
    if not password:
        raise ValueError("Senha da impressora ausente. Configure config/printer_credentials.txt ou a variável de ambiente.")

    selectors = profile["selectors"]["login"]
    password_input = profile_select_one(soup, selectors["passwordInput"])
    forms = profile_select_all(soup, selectors["form"])
    form = next((candidate for candidate in forms if password_input and password_input in candidate.descendants), None)
    form = form or (forms[0] if forms else None)
    if form is None:
        raise ValueError("A impressora pediu login, mas o formulário não foi reconhecido.")

    payload = {}
    password_input = profile_select_one(form, selectors["passwordInput"])
    for field in profile_select_all(form, selectors["inputFields"]):
        name = field.get("name")
        if not name:
            continue
        kind = (field.get("type") or "text").lower()
        if kind == "hidden":
            payload[name] = field.get("value", "")
        elif field is password_input:
            payload[name] = password
        elif kind in ("text", "email"):
            payload[name] = username
        elif kind in ("submit", "button") and field.has_attr("value"):
            payload[name] = field["value"]
    for field in profile_select_all(form, selectors["selectFields"]):
        name = field.get("name")
        option = profile_select_one(field, selectors["selectedOption"]) if selectors.get("selectedOption") else None
        option = option or profile_select_one(field, selectors["selectOptions"])
        if name and option:
            payload[name] = option.get("value", option.get_text(strip=True))

    target = urljoin(page_url, form.get(selectors.get("formActionAttribute", "action")) or page_url)
    declared = (form.get(selectors.get("formMethodAttribute", "method")) or "get").lower()
    # POST primeiro sempre: credencial em query string vaza para logs do
    # equipamento/proxies. Mas há modelo cujo firmware só aceita o login
    # pelo GET declarado no formulário (era o comportamento do baseline);
    # se o POST não autenticar, tenta o metodo declarado como último
    # recurso, em vez de marcar a impressora como erro para sempre.
    attempts = ["post"] if declared == "post" else ["post", "get"]
    for verb in attempts:
        if verb == "post":
            response = fetch(session, target, settings=settings, deadline=deadline,
                             verify=verify, method="post", data=payload)
        else:
            response = fetch(session, target, settings=settings, deadline=deadline,
                             verify=verify, method="get", params=payload)
        response.raise_for_status()
        if not _is_login_page(BeautifulSoup(response.text, "html.parser"), profile):
            return response
        # Algumas interfaces respondem com a própria página de login mesmo
        # com o cookie aceito: confirme consultando a página protegida.
        verification = fetch(session, page_url, settings=settings,
                             deadline=deadline, verify=verify)
        verification.raise_for_status()
        if not _is_login_page(BeautifulSoup(verification.text, "html.parser"), profile):
            return verification
    raise ValueError("Login recusado ou sessão não autenticada pela impressora.")

def _maintenance_url(base_url, soup, printer, profile):
    """Usa caminho configurado ou localiza um link de manutenção na navegação."""
    path = printer.get("maintenancePath") or profile["selectors"]["maintenance"].get("path", "")
    if not path:
        path = ""
    if path:
        return urljoin(base_url.rstrip("/") + "/", path)
    maintenance_selectors = profile["selectors"]["maintenance"]
    for link in profile_select_all(soup, maintenance_selectors["navigationLinks"]):
        if not link.get("href"):
            continue
        label = " ".join((link.get_text(" ", strip=True), link.get("href", ""))).lower()
        if any(word.casefold() in label for word in maintenance_selectors.get("navigationKeywords", [])):
            return urljoin(base_url, link["href"])
    return base_url

def _error_kind(exc):
    if isinstance(exc, PrinterDeadlineExceeded):
        return "timeout"
    if isinstance(exc, ResponseTooLarge):
        return "profile"
    if isinstance(exc, requests.exceptions.SSLError):
        return "tls"
    if isinstance(exc, requests.exceptions.HTTPError):
        return "http"
    if isinstance(exc, requests.exceptions.RequestException):
        return "connection"
    return "collection"


def _classify_reachability(printer_info, printer):
    """OFFLINE x ERRO (regra do Felipe, 2026-12-22): se a interface web
    não conecta (timeout/recusa/sem conectar), a impressora está
    OFFLINE para o painel — mesmo respondendo ping (desligada,
    dormindo ou web morta). ERRO é só quando o HTTP responde mas a
    coleta falha (status HTTP, TLS, login, perfil, seletor, parse).
    A sonda TCP/ping continua registrada como diagnóstico — no log
    de coleta, não na tela (modal mostra só o stale)."""
    if printer_info.get("errorKind") not in ("connection", "timeout"):
        return printer_info
    printer_info["reachability"] = probe_reachability(
        printer_info.get("baseUrl"), printer.get("ip"))
    probe = printer_info["reachability"] or {}
    _log_collection_error(
        printer, "alcançabilidade",
        "interface web não respondeu; sonda method={method} "
        "reachable={reachable} latencyMs={latency}".format(
            method=probe.get("method"), reachable=probe.get("reachable"),
            latency=probe.get("latencyMs")))
    printer_info["status"] = "offline"
    printer_info["errorKind"] = "offline"
    printer_info["errorMessage"] = (
        "Impressora offline: interface web não respondeu na última coleta.")
    return printer_info


def _collect_one(printer, index, config, profiles, profile_errors, policy,
                 settings, collect_maintenance, deadline):
    """Coleta uma impressora; falha dela nunca derruba a frota."""
    from .printer_profiles import (consumables_source, extract_profile,
                                   maintenance_toners, section_enabled)
    ip = printer.get("ip", "")
    try:
        url = printer_base_url(printer)
    except ValueError as exc:
        # Nunca a URL crua: pode trazer credenciais rejeitadas acima.
        url = sanitized_base_url(printer.get("baseUrl"))
        printer_info = {
            **printer, "baseUrl": url, "id": printer.get("id", index + 1),
            "status": "error", "errorKind": "profile", "toners": [],
            "monitorStatus": None, "monitorAlert": False,
            "maintenance": {"sections": [], "errorHistory": []},
            "maintenanceError": None,
            "lastUpdate": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "errorMessage": str(exc),
        }
        _log_collection_error(printer, "endereço", exc)
        return printer_info
    printer_info = {
        **printer,
        "baseUrl": url,
        "id": printer.get("id", index + 1),
        "status": "error",
        "errorKind": None,
        "toners": [],
        "monitorStatus": None,
        "monitorAlert": False,
        "maintenance": {"sections": [], "errorHistory": []},
        "maintenanceError": None,
        "lastUpdate": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "errorMessage": "Não foi possível conectar à impressora.",
    }
    session = None
    try:
        manufacturer = str(printer.get("manufacturer", "")).casefold()
        profile = profiles.get(manufacturer)
        if not profile:
            if manufacturer in profile_errors:
                raise ValueError(
                    "Perfil do fabricante inválido; corrija o perfil para coletar.")
            raise ValueError("Fabricante sem perfil de seletores. Configure um perfil e associe-o à impressora.")
        verify = resolve_tls_verify(printer, profile, settings)
        auth_config = dict(config.get("auth", {}))
        maintenance_auth_required = bool(printer.get("maintenanceAuthRequired", False))
        if maintenance_auth_required:
            try:
                from .credential_resolution import resolve_printer_credential
                resolved = resolve_printer_credential(get_app_path(), printer, profile["id"])
            except Exception:
                resolved = {}
            if resolved.get("password"):
                auth_config["username"] = resolved.get("username", "")
                auth_config["password"] = resolved["password"]
                auth_config["credentialScope"] = resolved.get("scope", "")
        # Basic/Digest como dado do perfil/impressora; form é o padrão.
        http_auth = None
        scheme = resolve_auth_scheme(printer, profile)
        if maintenance_auth_required and scheme in ("basic", "digest"):
            username = os.environ.get(auth_config.get("username_env", ""), "") \
                if auth_config.get("username_env") else ""
            username = username or auth_config.get("username", "")
            password = os.environ.get(auth_config.get("password_env", ""), "") \
                if auth_config.get("password_env") else ""
            password = password or auth_config.get("password", "")
            if not password:
                raise ValueError("Senha da impressora ausente. Configure config/printer_credentials.txt ou a variável de ambiente.")
            if scheme == "digest":
                from requests.auth import HTTPDigestAuth
                http_auth = HTTPDigestAuth(username, password)
            else:
                http_auth = (username, password)

        tls_state = {"verify": verify}

        def _fetch(target, **kwargs):
            try:
                return fetch(session, target, settings=settings, deadline=deadline,
                             verify=tls_state["verify"], auth=http_auth, **kwargs)
            except requests.exceptions.SSLError:
                # Painel embarcado com certificado autoassinado: o baseline
                # rebaixava https para http (senha em claro); aqui mantém
                # https sem verificar a cadeia, registra e marca o retrato.
                # tlsVerify explícito (false/CA) nunca cai neste ramo.
                if tls_state["verify"] is not True or not str(target).lower().startswith("https://"):
                    raise
                tls_state["verify"] = False
                printer_info["tlsUnverified"] = True
                _log_collection_error(
                    printer, "tls",
                    "Certificado não verificável (autoassinado?); coleta seguiu "
                    "em HTTPS sem verificar a cadeia. Configure tlsCaPath para verificar.")
                return fetch(session, target, settings=settings, deadline=deadline,
                             verify=False, auth=http_auth, **kwargs)

        session = create_printer_session()
        response = _fetch(url)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")

        home_auth_failed = False
        home_login_ignored = False
        if _is_login_page(soup, profile) and scheme == "form":
            if not maintenance_auth_required:
                home_login_ignored = True
            else:
                try:
                    response = _login(session, response.url, soup, auth_config, profile,
                                      settings=settings, deadline=deadline, verify=tls_state["verify"])
                    soup = BeautifulSoup(response.text, "html.parser")
                except ValueError as login_exception:
                    home_auth_failed = True
                    _log_collection_error(printer, "login da página inicial", login_exception)
        if home_auth_failed:
            printer_info["errorKind"] = "auth"
            printer_info["errorMessage"] = "Não foi possível coletar dados da impressora."
            return printer_info

        extracted = extract_profile(profile, soup)
        toners = extracted["toners"]
        monitor_status = extracted["monitorStatus"]
        if monitor_status is None and profile["selectors"]["home"].get("monitorFallbackPath"):
            try:
                monitor_url = urljoin(response.url, profile["selectors"]["home"]["monitorFallbackPath"])
                monitor_response = _fetch(monitor_url)
                monitor_response.raise_for_status()
                monitor_status = extract_profile(profile, BeautifulSoup(monitor_response.text, "html.parser"))["monitorStatus"]
            except requests.exceptions.RequestException as monitor_exception:
                printer_info["monitorStatusError"] = str(monitor_exception)
        printer_info["monitorStatus"] = monitor_status
        printer_info["monitorAlert"] = monitor_status_is_alert(
            monitor_status, profile["selectors"]["home"]["normalMonitorStatusPattern"]
        )

        if collect_maintenance and section_enabled(profile["selectors"], "maintenance"):
            maintenance_url = _maintenance_url(url, soup, printer, profile)
            try:
                maintenance_response = _fetch(maintenance_url)
                maintenance_response.raise_for_status()
                maintenance_soup = BeautifulSoup(maintenance_response.text, "html.parser")
                maintenance = extract_profile(profile, maintenance_soup)["maintenance"]
                has_maintenance_data = bool(maintenance and (maintenance["sections"] or maintenance["errorHistory"]))
                if (not has_maintenance_data and maintenance_auth_required
                        and scheme == "form"
                        and _is_login_page(maintenance_soup, profile)):
                    maintenance_response = _login(session, maintenance_response.url, maintenance_soup, auth_config, profile,
                                                  settings=settings, deadline=deadline, verify=tls_state["verify"])
                    maintenance_soup = BeautifulSoup(maintenance_response.text, "html.parser")
                    maintenance = extract_profile(profile, maintenance_soup)["maintenance"]
                elif not has_maintenance_data and _is_login_page(maintenance_soup, profile):
                    _log_collection_error(
                        printer, "página de manutenção",
                        "A página exigiu login, mas maintenanceAuthRequired está desativado.",
                    )
                    printer_info["maintenanceError"] = "Não foi possível coletar os dados de manutenção."
                if maintenance:
                    printer_info["maintenance"] = maintenance
                elif not printer_info["maintenanceError"]:
                    printer_info["maintenanceError"] = profile["selectors"]["maintenance"].get("emptyMaintenanceMessage", "A página não corresponde ao perfil de seletores.")
            except Exception as maintenance_exception:
                _log_collection_error(printer, "manutenção", maintenance_exception)
                printer_info["maintenanceError"] = "Não foi possível coletar os dados de manutenção."

        if consumables_source(profile) == "maintenance":
            # Níveis da página de manutenção já buscada acima: sem
            # requisição extra e sem depender dos seletores home.
            # Manutenção sem nenhum percentual (ex.: tanque que não
            # expõe vida útil ali) não apaga nível lido na home: a
            # fonte declarada manda quando entrega, senão vale a home.
            maintenance_levels = maintenance_toners(
                printer_info.get("maintenance"))
            if maintenance_levels:
                toners = maintenance_levels
        maintenance_data = printer_info.get("maintenance") or {}
        has_maintenance_data = bool(maintenance_data.get("sections") or maintenance_data.get("errorHistory"))
        if home_login_ignored and not toners and monitor_status is None and not has_maintenance_data:
            _log_collection_error(
                printer, "página inicial",
                "Formulário de login detectado, autenticação desativada no cadastro e nenhum dado "
                "utilizável lido. Login não tentado.",
            )
            printer_info["errorKind"] = "auth"
            printer_info["errorMessage"] = "Não foi possível coletar dados da impressora."
            return printer_info
        # "Online" exige dado: 200 sem extração utilizável é erro de perfil,
        # distinto de erro de conexão — nunca online vazio.
        if not toners and monitor_status is None and not has_maintenance_data:
            _log_collection_error(
                printer, "perfil",
                "Página respondeu, mas o perfil não extraiu toner, monitor nem manutenção.")
            printer_info["errorKind"] = "profile"
            printer_info["errorMessage"] = (
                "A impressora respondeu, mas o perfil não extraiu dados utilizáveis.")
            return printer_info

        for toner in toners:
            toner["color"] = get_toner_color(toner["name"])
        supplies = [{"name": toner["name"], "percentage": toner["level"],
                     **({"type": toner["type"]} if toner.get("type") else {})}
                    for toner in toners]
        # Um nível por consumível: a fonte declarada (toners) manda e a
        # manutenção só completa o que falta — "Black" (home) e "Toner"
        # (manutenção) são o mesmo suprimento, não dois.
        from .consumable_catalog import consumable_identity
        seen_supplies = {consumable_identity(item): index
                         for index, item in enumerate(supplies)}
        for section in (printer_info.get("maintenance") or {}).get("sections", []):
            if section.get("kind") != "consumables":
                continue
            for item in section.get("items", []):
                label = str(item.get("label") or "Consumível").strip().rstrip("* ")
                identity = consumable_identity({"key": label, "name": label})
                if item.get("percentage") is None:
                    continue
                if identity not in seen_supplies:
                    seen_supplies[identity] = len(supplies)
                    supplies.append({"name": label,
                                     "percentage": item.get("percentage")})
                elif identity[0] == "drum":
                    # Cilindro exibido é o da manutenção, não o da home.
                    supplies[seen_supplies[identity]] = {
                        "name": label, "percentage": item.get("percentage")}
        from .operational_state import operational_state
        state = operational_state(
            {"status": "online", "monitorStatus": monitor_status},
            supplies, policy,
            profile["selectors"]["home"].get("normalMonitorStatusPattern"),
            apply_alert_exclusions=True)
        printer_info["operationalState"] = state
        printer_info["monitorAlert"] = state["monitorAlert"]
        printer_info["status"] = "alerta" if state["kind"] in ("alert", "critical") else "online"
        printer_info["toners"] = toners
        printer_info["errorMessage"] = None
        printer_info["errorKind"] = None
        printer_info["lastSuccessAt"] = printer_info["lastUpdate"]
        printer_info["consumablesStale"] = False
        printer_info["consumablesStaleSince"] = None
    except requests.exceptions.RequestException as exc:
        _log_collection_error(printer, "conexão", exc)
        printer_info["errorKind"] = _error_kind(exc)
        printer_info["errorMessage"] = (
            "A impressora respondeu, mas o perfil não extraiu dados utilizáveis."
            if printer_info["errorKind"] == "profile"
            else "Não foi possível conectar à impressora.")
        _classify_reachability(printer_info, printer)
    except Exception as exc:
        if printer_info["status"] in ("online", "alerta"):
            _log_collection_error(printer, "manutenção", exc)
            printer_info["maintenanceError"] = "Não foi possível coletar os dados de manutenção."
        else:
            _log_collection_error(printer, "coleta", exc)
            printer_info["errorKind"] = "profile" if isinstance(exc, ValueError) else "collection"
            printer_info["errorMessage"] = str(exc) if isinstance(exc, ValueError) \
                else "Não foi possível coletar dados da impressora."
    finally:
        close = getattr(session, "close", None)
        if callable(close):
            try:
                close()
            except Exception:
                pass
    return printer_info


def collect_printer_data(printers_list, config, progress_bar=None,
                         collect_maintenance=True, policy=None, settings=None):
    """Coleta a frota com concorrência limitada e deadline por impressora."""
    from .printer_profiles import load_profiles
    profile_errors = {}
    try:
        profiles = {item["id"]: item for item in load_profiles(get_app_path())}
    except Exception:
        # Perfil inválido isola o fabricante, não derruba a frota.
        from .printer_profiles import load_profiles_isolated
        valid, profile_errors = load_profiles_isolated(get_app_path())
        profiles = {item["id"]: item for item in valid}
    if policy is None:
        from .policy import load_policy
        policy = load_policy(get_app_path())
    if settings is None:
        settings = CollectionSettings.from_sources(policy, config)
    printers_list = list(printers_list)
    indexes = {id(printer): index for index, printer in enumerate(printers_list)}
    done = {"count": 0}

    def collect_one(printer, deadline):
        return _collect_one(printer, indexes[id(printer)], config, profiles,
                            profile_errors, policy, settings,
                            collect_maintenance, deadline)

    def on_done(index, result):
        if not progress_bar:
            return
        done["count"] += 1
        printer = printers_list[index]
        progress_bar.update(done["count"], f"Coletada {printer.get('ip', '')}",
                            printer.get("name", ""))
        if isinstance(result, dict) and result.get("status") in ("online", "alerta"):
            progress_bar.increment_success()
        else:
            progress_bar.increment_error()

    raw = collect_fleet(printers_list, collect_one, settings=settings, on_done=on_done)
    collected = []
    for index, result in enumerate(raw):
        if isinstance(result, dict):
            collected.append(result)
            continue
        printer = printers_list[index]
        kind = result[0] if isinstance(result, tuple) else "error"
        _log_collection_error(printer, "deadline" if kind == "timeout" else "coleta",
                              "Orçamento por impressora esgotado." if kind == "timeout"
                              else str(result[2]) if len(result) > 2 else kind)
        fallback = {
            **printer, "id": printer.get("id", index + 1), "status": "error",
            "errorKind": "timeout" if kind == "timeout" else "collection",
            "toners": [], "monitorStatus": None, "monitorAlert": False,
            "maintenance": {"sections": [], "errorHistory": []},
            "maintenanceError": None,
            "lastUpdate": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "errorMessage": "Não foi possível conectar à impressora.",
        }
        try:
            fallback["baseUrl"] = printer_base_url(printer)
        except ValueError:
            # Nunca a URL crua: pode trazer credenciais.
            fallback["baseUrl"] = sanitized_base_url(printer.get("baseUrl"))
        collected.append(_classify_reachability(fallback, printer))
    return collected

def main(sink=None):
    """Coleta completa. Com sink (serviço), linhas vão ao sink e a
    ausência de impressoras é retorno, não SystemExit no worker."""
    token = _output_sink.set(sink)
    try:
        return _main()
    finally:
        _output_sink.reset(token)


def _main():
    _emit("Iniciando coleta de dados das impressoras...")
    
    printers = load_printer_data()
    
    if not printers:
        _emit("Nenhuma impressora cadastrada. Execute register_printer.py para cadastrar a primeira.")
        if _output_sink.get() is not None:
            return None
        sys.exit(1)
    
    config = load_config()
    app_path = get_app_path()
    from .history_storage import ensure_history_structure, history_has_data

    ensure_history_structure(printers=printers, root=app_path)
    # Na primeira execução, usa os retratos existentes como referência inicial
    # de contadores antes de salvar os resultados novos por impressora.
    if not history_has_data(root=app_path):
        previous_snapshot = load_collected_data()
        if previous_snapshot:
            baseline_time = next((p.get("lastUpdate") for p in previous_snapshot if p.get("lastUpdate")), None)
            baseline_id = f"baseline:{baseline_time or 'existing-snapshot'}"
            try:
                result = record_collection(previous_snapshot, app_path, run_id=baseline_id, collected_at=baseline_time or datetime.now().astimezone().isoformat(timespec="seconds"))
                _emit(f"Referência inicial registrada: {result['observationsAdded']} leituras.")
            except Exception as history_exception:
                _emit(f"Não foi possível criar a referência inicial do histórico: {history_exception}")
    # Pipeline com etapas e estado (Fase 4): pendência registrada, sem
    # sucesso silencioso; run_id determinístico por janela do ciclo.
    from .policy import load_policy
    policy = load_policy(app_path)
    settings = CollectionSettings.from_sources(policy, config)
    interval = 60
    try:
        with open(os.path.join(app_path, "config", "service_config.json"),
                  encoding="utf-8") as handle:
            interval = int(json.load(handle).get("collectionIntervalMinutes", 60))
    except (OSError, ValueError, json.JSONDecodeError):
        pass
    run_id = deterministic_run_id(interval_minutes=max(5, interval))

    def stage_collect(context):
        return collect_printer_data(printers, config, policy=policy, settings=settings)

    def stage_record(context):
        history = record_collection(context["collect"], app_path, run_id=run_id,
                                    min_observation_interval_seconds=3600)
        if not save_collected_data(context["collect"]):
            raise OSError("Erro ao salvar os dados coletados.")
        return history

    def stage_reconcile(context):
        from .inventory_storage import reconcile_existing_replacements
        return {"stockUnitsConsumed": reconcile_existing_replacements(app_path)}

    def stage_analyze(context):
        from .toner_analyzer import analyze_root
        analyze_root(app_path, print_summary=False)
        return {"analysisUpdated": True}

    def stage_summarize(context):
        from .home_summary import write_summary
        return {"summaryPath": str(write_summary(app_path))}

    def stage_notify(context):
        # Notificações ChatSeguro (opcional por instalação): falha de
        # envio vira pendência do ciclo, nunca derruba a coleta.
        from .chatseguro_notifications import notify_transitions
        return notify_transitions(app_path, context["collect"])

    stages = {"collect": stage_collect, "record": stage_record,
              "reconcile": stage_reconcile, "analyze": stage_analyze,
              "summarize": stage_summarize, "notify": stage_notify}
    if settings.retention_days > 0:
        from .collection_pipeline import apply_retention
        stages["retention"] = lambda context: apply_retention(
            app_path, settings.retention_days)
    result = run_pipeline(app_path, run_id, stages)
    for stage in result.stages:
        _emit(f"Etapa {stage.name}: {stage.status}"
              + (f" ({stage.error})" if stage.error else ""))
    if result.pendencies:
        _emit(f"Pendências registradas para o próximo ciclo: {', '.join(result.pendencies)}")
    _emit("Coleta completa concluída." if result.status == "ok"
          else f"Coleta concluída com pendências ({result.status}).")
    return result

if __name__ == "__main__":
    main()
