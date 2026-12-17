
import requests
from bs4 import BeautifulSoup
import json
import os
import re
from datetime import datetime
import time
import sys
import getpass
import threading
from urllib.parse import urljoin
from .ping_checker import monitor_status_is_alert
from .consumable_history import record_collection
from .printer_connection import printer_base_url


def create_printer_session():
    """Cria uma sessão HTTP que preserva cookies de login da impressora."""
    return requests.Session()


def get_with_retry(session, url, timeout=10, attempts=2, retry_delay=2):
    """Repete uma consulta HTTP apenas após falha de conexão/timeout."""
    for attempt in range(attempts):
        try:
            return session.get(url, timeout=timeout)
        except requests.exceptions.RequestException:
            if attempt + 1 >= attempts:
                raise
            time.sleep(retry_delay)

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
        print(f"Arquivo {filename} não encontrado!")
        return []
    except json.JSONDecodeError:
        print(f"Erro ao ler o arquivo {filename}!")
        return []

def save_collected_data(data):
    """Salva um retrato por impressora na partição correspondente."""
    try:
        from .history_storage import write_latest_snapshots

        write_latest_snapshots(data, root=get_app_path())
        return True
    except Exception as e:
        print(f"Erro ao salvar os retratos individuais das impressoras: {e}")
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
    def __init__(self, total, width=50):
        self.total = total
        self.width = width
        self.current = 0
        self.success_count = 0
        self.error_count = 0

    def clear_screen(self):
        os.system('clear' if os.name == 'posix' else 'cls')

    def update(self, current, status_text="", printer_name=""):
        self.current = current
        percentage = (current / self.total) * 100 if self.total > 0 else 0
        filled = int(self.width * current / self.total) if self.total > 0 else 0
        # ASCII para funcionar em terminais Windows com páginas de código
        # que não conseguem representar os caracteres de desenho Unicode.
        bar = '#' * filled + '-' * (self.width - filled)
        
        self.clear_screen()
        
        print("+" + "-" * 70 + "+")
        print(f"|{'COLETANDO DADOS DAS IMPRESSORAS':^70}|")
        print("+" + "-" * 70 + "+")
        print(f"| Progresso: [{bar}] {percentage:6.1f}%{' ' * (70 - len(f'Progresso: [{bar}] {percentage:6.1f}%') - 1)}|")
        print(f"| Processando: {current:3d} de {self.total:3d} impressoras{' ' * (70 - len(f' Processando: {current:3d} de {self.total:3d} impressoras') - 1)}|")
        print("+" + "-" * 70 + "+")
        print(f"| Total: {self.total:3d} | Processadas: {current:3d} | Sucesso: {self.success_count:3d} | Erros: {self.error_count:3d}{' ' * (70 - len(f' Total: {self.total:3d} | Processadas: {current:3d} | Sucesso: {self.success_count:3d} | Erros: {self.error_count:3d}') - 1)}|")
        print("+" + "-" * 70 + "+")
        
        if status_text:
            status_text = status_text[:66] + "..." if len(status_text) > 66 else status_text
            print(f"| Status: {status_text:<62} |")
        
        if printer_name:
            printer_name = printer_name[:60] + "..." if len(printer_name) > 60 else printer_name
            print(f"| Atual: {printer_name:<63} |")
            
        print("+" + "-" * 70 + "+")
        sys.stdout.flush()

    def increment_success(self):
        self.success_count += 1
        
    def increment_error(self):
        self.error_count += 1
        
    def finish(self):
        self.clear_screen()
        print("+" + "-" * 70 + "+")
        print(f"|{'PROCESSAMENTO CONCLUÍDO!':^70}|")
        print("+" + "-" * 70 + "+")
        print(f"| Total de impressoras processadas: {self.total:3d}{' ' * (70 - len(f' Total de impressoras processadas: {self.total:3d}') - 1)}|")
        print(f"| Sucessos: {self.success_count:3d}{' ' * (70 - len(f' Sucessos: {self.success_count:3d}') - 1)}|")
        print(f"| Erros: {self.error_count:3d}{' ' * (70 - len(f' Erros: {self.error_count:3d}') - 1)}|")
        print("+" + "-" * 70 + "+")
        print(f"|{'Salvando dados coletados...':^70}|")
        print("+" + "-" * 70 + "+")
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
    selectors = profile["selectors"]["login"]
    password_input = soup.select_one(selectors["passwordInput"])
    if password_input is None:
        return False
    return any(password_input in form.descendants for form in soup.select(selectors["form"]))


_cached_printer_password = None


def _login(session, page_url, soup, auth_config, profile):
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
    password_input = soup.select_one(selectors["passwordInput"])
    forms = soup.select(selectors["form"])
    form = next((candidate for candidate in forms if password_input and password_input in candidate.descendants), None)
    form = form or (forms[0] if forms else None)
    if form is None:
        raise ValueError("A impressora pediu login, mas o formulário não foi reconhecido.")

    payload = {}
    password_input = form.select_one(selectors["passwordInput"])
    for field in form.select(selectors["inputFields"]):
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
    for field in form.select(selectors["selectFields"]):
        name = field.get("name")
        option = field.select_one(selectors["selectedOption"]) if selectors.get("selectedOption") else None
        option = option or field.select_one(selectors["selectOptions"])
        if name and option:
            payload[name] = option.get("value", option.get_text(strip=True))

    target = urljoin(page_url, form.get(selectors.get("formActionAttribute", "action")) or page_url)
    method = (form.get(selectors.get("formMethodAttribute", "method")) or "get").lower()
    if method == "post":
        response = session.post(target, data=payload, timeout=15)
    else:
        response = session.get(target, params=payload, timeout=15)
    response.raise_for_status()
    if _is_login_page(BeautifulSoup(response.text, "html.parser"), profile):
        # Algumas interfaces respondem ao POST com a própria página de login,
        # mesmo quando o cookie de sessão foi aceito. Confirme a sessão
        # consultando novamente a página protegida antes de rejeitar a senha.
        verification = session.get(page_url, timeout=15)
        verification.raise_for_status()
        if _is_login_page(BeautifulSoup(verification.text, "html.parser"), profile):
            raise ValueError("Login recusado ou sessão não autenticada pela impressora.")
        response = verification
    return response

def _maintenance_url(base_url, soup, printer, profile):
    """Usa caminho configurado ou localiza um link de manutenção na navegação."""
    path = printer.get("maintenancePath") or profile["selectors"]["maintenance"].get("path", "")
    if not path:
        path = ""
    if path:
        return urljoin(base_url.rstrip("/") + "/", path)
    maintenance_selectors = profile["selectors"]["maintenance"]
    for link in soup.select(maintenance_selectors["navigationLinks"]):
        if not link.get("href"):
            continue
        label = " ".join((link.get_text(" ", strip=True), link.get("href", ""))).lower()
        if any(word.casefold() in label for word in maintenance_selectors.get("navigationKeywords", [])):
            return urljoin(base_url, link["href"])
    return base_url

def collect_printer_data(printers_list, config, progress_bar=None, collect_maintenance=True):
    """Coleta dados das impressoras e retorna uma lista de dicionários."""
    collected_data = []
    from .printer_profiles import extract_profile, load_profiles
    profiles = {item["id"]: item for item in load_profiles(get_app_path())}
    
    for index, printer in enumerate(printers_list):
        current_printer_num = index + 1
        ip = printer["ip"]
        printer_name = printer["name"]
        url = printer_base_url(printer)
        
        if progress_bar:
            progress_bar.update(current_printer_num, f"Conectando a {ip}...", printer_name)
        
        printer_info = {
            **printer, # Inclui todos os dados originais de printer_data.json
            "baseUrl": url,
            "id": printer.get("id", index + 1),
            "status": "error",
            "toners": [],
            "monitorStatus": None,
            "monitorAlert": False,
            "maintenance": {"sections": [], "errorHistory": []},
            "maintenanceError": None,
            "lastUpdate": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "errorMessage": "Não foi possível conectar à impressora."
        }
        try:
            profile = profiles.get(str(printer.get("manufacturer", "")).casefold())
            if not profile:
                raise ValueError("Fabricante sem perfil de seletores. Configure um perfil e associe-o à impressora.")
            session = create_printer_session()
            response = get_with_retry(session, url, timeout=10)
            response.raise_for_status()
            soup = BeautifulSoup(response.text, "html.parser")

            auth_config = config.get("auth", {})
            maintenance_auth_required = bool(printer.get("maintenanceAuthRequired", False))
            home_auth_failed = False
            home_login_ignored = False
            if _is_login_page(soup, profile):
                if not maintenance_auth_required:
                    home_login_ignored = True
                else:
                    try:
                        response = _login(session, response.url, soup, auth_config, profile)
                        soup = BeautifulSoup(response.text, "html.parser")
                    except ValueError as login_exception:
                        home_auth_failed = True
                        _log_collection_error(printer, "login da página inicial", login_exception)
            if home_auth_failed:
                # Não classifique a tela de login como uma impressora online
                # nem persista níveis vazios como se fossem uma coleta válida.
                printer_info["errorMessage"] = "Não foi possível coletar dados da impressora."
                if progress_bar:
                    progress_bar.increment_error()
                collected_data.append(printer_info)
                time.sleep(0.1)
                continue

            extracted = extract_profile(profile, soup)
            toners = extracted["toners"]
            monitor_status = extracted["monitorStatus"]
            if monitor_status is None and profile["selectors"]["home"].get("monitorFallbackPath"):
                try:
                    monitor_url = urljoin(response.url, profile["selectors"]["home"]["monitorFallbackPath"])
                    monitor_response = get_with_retry(session, monitor_url, timeout=10)
                    monitor_response.raise_for_status()
                    monitor_status = extract_profile(profile, BeautifulSoup(monitor_response.text, "html.parser"))["monitorStatus"]
                except requests.exceptions.RequestException as monitor_exception:
                    printer_info["monitorStatusError"] = str(monitor_exception)
            printer_info["monitorStatus"] = monitor_status
            printer_info["monitorAlert"] = monitor_status_is_alert(
                monitor_status, profile["selectors"]["home"]["normalMonitorStatusPattern"]
            )

            if collect_maintenance:
                maintenance_url = _maintenance_url(url, soup, printer, profile)
                try:
                    if home_auth_failed:
                        raise ValueError(printer_info["maintenanceError"])
                    maintenance_response = get_with_retry(session, maintenance_url, timeout=15)
                    maintenance_response.raise_for_status()
                    maintenance_soup = BeautifulSoup(maintenance_response.text, "html.parser")
                    maintenance = extract_profile(profile, maintenance_soup)["maintenance"]
                    has_maintenance_data = bool(maintenance and (maintenance["sections"] or maintenance["errorHistory"]))
                    if (not has_maintenance_data and maintenance_auth_required
                            and _is_login_page(maintenance_soup, profile)):
                        maintenance_response = _login(session, maintenance_response.url, maintenance_soup, auth_config, profile)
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

            maintenance_data = printer_info.get("maintenance") or {}
            has_maintenance_data = bool(maintenance_data.get("sections") or maintenance_data.get("errorHistory"))
            if home_login_ignored and not toners and monitor_status is None and not has_maintenance_data:
                _log_collection_error(
                    printer, "página inicial",
                    "Formulário de login detectado, autenticação desativada no cadastro e nenhum dado "
                    "utilizável lido. Login não tentado.",
                )
                printer_info["errorMessage"] = "Não foi possível coletar dados da impressora."
                if progress_bar:
                    progress_bar.increment_error()
                collected_data.append(printer_info)
                time.sleep(0.1)
                continue

            for toner in toners:
                toner["color"] = get_toner_color(toner["name"])
            
            # Define o status geral da impressora usando todos os níveis
            # percentuais da seção de vida útil, além dos toners da home.
            # Itens sem percentual (por exemplo, apenas contadores em páginas)
            # não participam da classificação.
            maintenance_levels = []
            for section in (printer_info.get("maintenance") or {}).get("sections", []):
                if section.get("kind") != "consumables":
                    continue
                for item in section.get("items", []):
                    level = item.get("percentage")
                    try:
                        level = float(level)
                    except (TypeError, ValueError):
                        continue
                    if 0 <= level <= 100:
                        maintenance_levels.append(level)

            # Define o status geral da impressora
            printer_info["status"] = "online"
            low_toner = any(t["level"] <= 10 for t in toners if "kit" not in t["name"].lower())
            low_other_consumable = any(level <= 10 for level in maintenance_levels)
            if printer_info["monitorAlert"] or low_toner or low_other_consumable:
                 printer_info["status"] = "alerta"

            printer_info["toners"] = toners
            printer_info["errorMessage"] = None
            
            if progress_bar:
                progress_bar.increment_success()

        except requests.exceptions.RequestException as e:
            _log_collection_error(printer, "conexão", e)
            printer_info["errorMessage"] = "Não foi possível conectar à impressora."
            if progress_bar:
                progress_bar.increment_error()
        except Exception as e:
            # Falhas na manutenção não descartam o toner/status coletados na página inicial.
            if printer_info["status"] == "online":
                _log_collection_error(printer, "manutenção", e)
                printer_info["maintenanceError"] = "Não foi possível coletar os dados de manutenção."
            else:
                _log_collection_error(printer, "coleta", e)
                printer_info["errorMessage"] = "Não foi possível coletar dados da impressora."
            if progress_bar:
                progress_bar.increment_error()

        collected_data.append(printer_info)
        time.sleep(0.1) # Pequeno delay para evitar sobrecarga

    return collected_data

def main():
    """Função principal do programa que inicia a coleta automaticamente"""
    print("Iniciando coleta de dados das impressoras...")
    
    printers = load_printer_data()
    
    if not printers:
        print("Nenhuma impressora cadastrada. Execute register_printer.py para cadastrar a primeira.")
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
                print(f"Referência inicial registrada: {result['observationsAdded']} leituras.")
            except Exception as history_exception:
                print(f"Não foi possível criar a referência inicial do histórico: {history_exception}")
    collected_data = collect_printer_data(printers, config)

    try:
        history_result = record_collection(
            collected_data,
            app_path,
            min_observation_interval_seconds=3600,
        )
        if history_result["observationsAdded"] or history_result["eventsAdded"] or history_result["stockUnitsConsumed"]:
            print(
                f"Histórico: {history_result['observationsAdded']} leitura(s) adicionada(s); "
                f"{history_result['eventsAdded']} troca(s) detectada(s); "
                f"{history_result['stockUnitsConsumed']} unidade(s) baixada(s) automaticamente do estoque."
            )
    except Exception as history_exception:
        print(f"Falha ao atualizar o histórico de consumíveis: {history_exception}")

    try:
        from .toner_analyzer import main as analyze_consumables

        analyze_consumables()
    except Exception as analysis_exception:
        print(f"Não foi possível atualizar a análise de consumíveis: {analysis_exception}")
    
    if save_collected_data(collected_data):
        try:
            from .home_summary import write_summary

            summary_path = write_summary(app_path)
            print(f"Resumo da página inicial atualizado em {summary_path}.")
        except (OSError, ValueError, json.JSONDecodeError) as summary_exception:
            print(f"Não foi possível atualizar o resumo da página inicial: {summary_exception}")
        clear_screen()
        print("+" + "-" * 70 + "+")
        print(f"|{'PROCESSO FINALIZADO!':^70}|")
        print("+" + "-" * 70 + "+")
        print(f"| [OK] Dados coletados com sucesso!{' ' * (70 - len(' [OK] Dados coletados com sucesso!') - 1)}|")
        print(f"| Retratos salvos nas pastas individuais das impressoras{' ' * (70 - len(' Retratos salvos nas pastas individuais das impressoras') - 1)}|")
        print("+" + "-" * 70 + "+")
    else:
        print("Erro ao salvar os dados coletados.")
    
    print("Coleta completa concluída.")

if __name__ == "__main__":
    main()
