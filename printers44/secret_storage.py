"""Credenciais locais protegidas pelo DPAPI do Windows."""

import ctypes
import base64
import json
import logging
import os
import subprocess
from ctypes import wintypes
from pathlib import Path
import tempfile


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _dpapi():
    if os.name != "nt":
        raise RuntimeError("A proteção local de credenciais LDAP requer o Windows DPAPI.")
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    return crypt32, kernel32


def _blob(data):
    buffer = ctypes.create_string_buffer(data, len(data))
    value = _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)))
    return value, buffer


def protect_secret(secret, machine_scope=False):
    raw = str(secret or "").encode("utf-8")
    if not raw:
        return b""
    crypt32, kernel32 = _dpapi()
    source, source_buffer = _blob(raw)
    target = _DataBlob()
    protect = crypt32.CryptProtectData
    protect.argtypes = [ctypes.POINTER(_DataBlob), wintypes.LPCWSTR, ctypes.POINTER(_DataBlob),
                        wintypes.LPVOID, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(_DataBlob)]
    protect.restype = wintypes.BOOL
    flags = 1 | (4 if machine_scope else 0)  # UI_FORBIDDEN | LOCAL_MACHINE
    if not protect(ctypes.byref(source), "Printers credential", None, None, None, flags, ctypes.byref(target)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(target.pbData, target.cbData)
    finally:
        kernel32.LocalFree.argtypes = [wintypes.HLOCAL]
        kernel32.LocalFree.restype = wintypes.HLOCAL
        kernel32.LocalFree(target.pbData)
        del source_buffer


def unprotect_secret(protected):
    protected = bytes(protected or b"")
    if not protected:
        return ""
    crypt32, kernel32 = _dpapi()
    source, source_buffer = _blob(protected)
    target = _DataBlob()
    unprotect = crypt32.CryptUnprotectData
    unprotect.argtypes = [ctypes.POINTER(_DataBlob), ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(_DataBlob),
                          wintypes.LPVOID, wintypes.LPVOID, wintypes.DWORD, ctypes.POINTER(_DataBlob)]
    unprotect.restype = wintypes.BOOL
    description = wintypes.LPWSTR()
    if not unprotect(ctypes.byref(source), ctypes.byref(description), None, None, None, 1, ctypes.byref(target)):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        return ctypes.string_at(target.pbData, target.cbData).decode("utf-8")
    finally:
        if description:
            kernel32.LocalFree(description)
        kernel32.LocalFree(target.pbData)
        del source_buffer


def credential_path(root):
    return Path(root) / "config" / "ldap-bind.dpapi"


def has_ldap_bind_credential(root):
    return credential_path(root).is_file()


def read_ldap_bind_credential(root):
    path = credential_path(root)
    try:
        return unprotect_secret(path.read_bytes())
    except FileNotFoundError:
        return ""
    except Exception as exc:
        raise RuntimeError("A credencial LDAP protegida não pôde ser lida por esta conta do serviço.") from exc


def migrate_ldap_bind_credential(root):
    """Re-cifra o segredo LDAP existente no escopo de máquina (uso: como SYSTEM/administrador).

    Retorna "ok", "skip" (sem segredo) ou "error". Executado pelo instalador para
    que o serviço possa ler o segredo após mudar de conta ou de máquina.
    """
    path = credential_path(root)
    if not path.is_file():
        return "skip"
    try:
        secret = unprotect_secret(path.read_bytes())
        if not secret:
            return "skip"
        protected = protect_secret(secret, machine_scope=True)
        descriptor, temporary = tempfile.mkstemp(prefix=".ldap-secret-", suffix=".tmp", dir=path.parent)
        try:
            with os.fdopen(descriptor, "wb") as output:
                output.write(protected)
                output.flush()
                os.fsync(output.fileno())
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.remove(temporary)
        restrict_sensitive_file(path)
        return "ok"
    except Exception:
        return "error"


def _write_protected_secret(path, secret):
    path.parent.mkdir(parents=True, exist_ok=True)
    if not secret:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        return
    # Escopo de máquina: o serviço roda como conta virtual (NT SERVICE\printers),
    # que não tem perfil de usuário para o DPAPI de escopo de usuário.
    protected = protect_secret(secret, machine_scope=True)
    descriptor, temporary = tempfile.mkstemp(prefix=".secret-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(protected)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
        try:
            restrict_sensitive_file(path)
        except (OSError, RuntimeError):
            logging.exception("Falha ao restringir a ACL de %s", path.name)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def write_ldap_bind_credential(root, secret):
    _write_protected_secret(credential_path(root), secret)


def chatseguro_credential_path(root):
    return Path(root) / "config" / "chatseguro.dpapi"


def has_chatseguro_credential(root):
    return chatseguro_credential_path(root).is_file()


def read_chatseguro_credential(root):
    path = chatseguro_credential_path(root)
    try:
        return unprotect_secret(path.read_bytes())
    except FileNotFoundError:
        return ""
    except Exception as exc:
        raise RuntimeError("A credencial do ChatSeguro protegida não pôde ser lida por esta conta do serviço.") from exc


def write_chatseguro_credential(root, secret):
    _write_protected_secret(chatseguro_credential_path(root), secret)


def printer_credential_path(root):
    return Path(root) / "config" / "printer_credentials.txt"


SYSTEM_SID = "S-1-5-18"
ADMINISTRATORS_SID = "S-1-5-32-544"
# Nome padrão do serviço (printers_app.PrintersCollectorService._svc_name_).
SERVICE_ACCOUNT_NAME = "NT SERVICE\\printers"


def _sid_to_string(sid_pointer):
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    text = wintypes.LPWSTR()
    if not advapi32.ConvertSidToStringSidW(sid_pointer, ctypes.byref(text)):
        return None
    try:
        return text.value
    finally:
        kernel32.LocalFree(text)


def _current_user_sid():
    """SID do usuário do processo atual (a conta do serviço, quando é ele)."""
    if os.name != "nt":
        return None
    try:
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        token = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
            return None
        try:
            needed = wintypes.DWORD()
            advapi32.GetTokenInformation(token, 1, None, 0, ctypes.byref(needed))  # TokenUser
            buffer = ctypes.create_string_buffer(needed.value)
            if not advapi32.GetTokenInformation(token, 1, buffer, needed.value, ctypes.byref(needed)):
                return None
            sid_pointer = ctypes.cast(buffer, ctypes.POINTER(ctypes.c_void_p)).contents
            return _sid_to_string(sid_pointer)
        finally:
            kernel32.CloseHandle(token)
    except Exception:
        return None


def _service_account_sid():
    """SID da conta virtual do serviço, ou None se não resolver."""
    if os.name != "nt":
        return None
    try:
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        sid_size = wintypes.DWORD()
        domain_size = wintypes.DWORD()
        use = wintypes.DWORD()
        advapi32.LookupAccountNameW(None, SERVICE_ACCOUNT_NAME, None, ctypes.byref(sid_size),
                                    None, ctypes.byref(domain_size), ctypes.byref(use))
        if not sid_size.value:
            return None
        sid_buffer = ctypes.create_string_buffer(sid_size.value)
        domain_buffer = ctypes.create_unicode_buffer(domain_size.value or 1)
        if not advapi32.LookupAccountNameW(None, SERVICE_ACCOUNT_NAME, sid_buffer, ctypes.byref(sid_size),
                                           domain_buffer, ctypes.byref(domain_size), ctypes.byref(use)):
            return None
        return _sid_to_string(sid_buffer)
    except Exception:
        return None


def sensitive_file_acl_command(path, extra_sids=()):
    """Comando icacls da ACL de arquivo sensível.

    SYSTEM e Administradores com controle total; quem escreve (conta do
    serviço em operação, usuário em desenvolvimento) e a conta do serviço
    com Modify. Sem herança. A versão anterior concedia só SYSTEM e
    Administradores, excluindo a conta do serviço do próprio segredo.
    """
    grants = [f"*{SYSTEM_SID}:(F)", f"*{ADMINISTRATORS_SID}:(F)"]
    seen = {SYSTEM_SID, ADMINISTRATORS_SID}
    for sid in extra_sids:
        if sid and sid not in seen:
            grants.append(f"*{sid}:(M)")
            seen.add(sid)
    return ["icacls.exe", str(path), "/inheritance:r", "/grant:r", *grants]


def restrict_sensitive_file(path):
    """Aplica a ACL de arquivo sensível após uma escrita atômica.

    Levanta RuntimeError se não conseguir; quem chama registra no log em
    vez de engolir a falha em silêncio.
    """
    if os.name != "nt":
        os.chmod(path, 0o600)
        return
    current_sid = _current_user_sid()
    service_sid = _service_account_sid()
    if current_sid == SYSTEM_SID and not service_sid:
        # Rodando como SYSTEM (migração do instalador): sem o SID do
        # serviço, restringir trancaria o serviço fora do próprio segredo.
        raise RuntimeError("Não foi possível resolver a conta do serviço para a ACL do arquivo sensível.")
    try:
        subprocess.run(
            sensitive_file_acl_command(path, (current_sid, service_sid)),
            check=True, capture_output=True, text=True, timeout=15,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("Não foi possível restringir a ACL do arquivo sensível.") from exc


def read_credentials_file(path):
    """Lê um arquivo de credencial DPAPI (qualquer escopo)."""
    path = Path(path)
    try:
        encoded = path.read_text(encoding="ascii").strip()
    except FileNotFoundError:
        return {}
    prefix = "PRINTERS-DPAPI-V1:"
    if not encoded.startswith(prefix):
        raise RuntimeError("O arquivo de credenciais das impressoras tem formato inválido.")
    try:
        protected = base64.b64decode(encoded[len(prefix):], validate=True)
        value = json.loads(unprotect_secret(protected))
    except Exception as exc:
        raise RuntimeError("As credenciais das impressoras não puderam ser descriptografadas nesta máquina.") from exc
    if not isinstance(value, dict) or not all(isinstance(value.get(key, ""), str) for key in ("username", "password")):
        raise RuntimeError("O arquivo de credenciais das impressoras tem conteúdo inválido.")
    return {"username": value.get("username", ""), "password": value.get("password", "")}


def write_credentials_file(path, username, password):
    """Persiste credencial como texto cifrado DPAPI, nunca em claro."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if not password:
        try:
            path.unlink()
        except FileNotFoundError:
            pass
        return
    payload = json.dumps({"username": str(username or ""), "password": str(password)}, ensure_ascii=False)
    protected = protect_secret(payload, machine_scope=True)
    encoded = "PRINTERS-DPAPI-V1:" + base64.b64encode(protected).decode("ascii") + "\n"
    descriptor, temporary = tempfile.mkstemp(prefix=".printer-credentials-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="ascii", newline="\n") as output:
            output.write(encoded)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
        try:
            restrict_sensitive_file(path)
        except (OSError, RuntimeError):
            logging.exception("Falha ao restringir a ACL de %s", path.name)
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def read_printer_credentials(root):
    """Credencial global legada: config/printer_credentials.txt."""
    return read_credentials_file(printer_credential_path(root))


def write_printer_credentials(root, username, password):
    write_credentials_file(printer_credential_path(root), username, password)


def credential_scope_path(root, scope, key=""):
    """Arquivo cofre por escopo: printer/profile em config/credentials/.

    Global continua no caminho legado printer_credentials.txt.
    A chave (serial/id do perfil) é saneada para nome de arquivo.
    """
    if scope == "global":
        return printer_credential_path(root)
    if scope not in ("printer", "profile"):
        raise ValueError(f"Escopo de credencial inválido: {scope!r}.")
    import re
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", str(key or "")).strip("_")[:100]
    if not safe:
        raise ValueError(f"Credencial de escopo {scope} exige chave (serial/perfil).")
    return Path(root) / "config" / "credentials" / f"{scope}-{safe}.txt"


def read_scoped_printer_credentials(root, scope, key=""):
    return read_credentials_file(credential_scope_path(root, scope, key))


def write_scoped_printer_credentials(root, scope, key, username, password):
    write_credentials_file(credential_scope_path(root, scope, key), username, password)
