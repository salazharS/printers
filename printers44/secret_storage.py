"""Credenciais locais protegidas pelo DPAPI do Windows."""

import ctypes
import base64
import json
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
        path.write_bytes(protect_secret(secret, machine_scope=True))
        return "ok"
    except Exception:
        return "error"


def write_ldap_bind_credential(root, secret):
    path = credential_path(root)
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
    descriptor, temporary = tempfile.mkstemp(prefix=".ldap-secret-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(descriptor, "wb") as output:
            output.write(protected)
            output.flush()
            os.fsync(output.fileno())
        os.replace(temporary, path)
        try:
            # Em modo de desenvolvimento sem elevação a restrição pode falhar;
            # o arquivo continua herdando a ACL da pasta config/.
            _restrict_machine_credential_file(path)
        except RuntimeError:
            pass
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)


def printer_credential_path(root):
    return Path(root) / "config" / "printer_credentials.txt"


def _restrict_machine_credential_file(path):
    if os.name != "nt":
        return
    if not _current_token_is_privileged():
        # Sem elevação (SYSTEM/Administrador), trocar a ACL removeria o próprio acesso
        # do processo; o arquivo continua herdando a ACL restrita da pasta config/.
        return
    try:
        subprocess.run(
            ["icacls.exe", str(path), "/inheritance:r", "/grant:r",
             "*S-1-5-18:(F)", "*S-1-5-32-544:(F)"],
            check=True, capture_output=True, text=True,
        )
    except (OSError, subprocess.CalledProcessError) as exc:
        raise RuntimeError("Execute a configuração das credenciais como administrador para restringir a ACL do arquivo.") from exc


def _current_token_is_privileged():
    """True quando o processo é SYSTEM ou Administrador elevado (não só membro do grupo)."""
    try:
        import ctypes
        from ctypes import wintypes
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
        advapi32.OpenProcessToken.restype = wintypes.BOOL
        token = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), 0x0008, ctypes.byref(token)):
            return False
        try:
            elevation = wintypes.DWORD()
            returned = wintypes.DWORD()
            ok = advapi32.GetTokenInformation(token, 20, ctypes.byref(elevation), ctypes.sizeof(elevation), ctypes.byref(returned))
            return bool(ok and elevation.value)
        finally:
            kernel32.CloseHandle(token)
    except Exception:
        return False


def read_printer_credentials(root):
    """Lê credenciais HTTP cifradas para a máquina via DPAPI."""
    path = printer_credential_path(root)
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


def write_printer_credentials(root, username, password):
    """Persiste o conjunto de credenciais como texto cifrado, nunca em claro."""
    path = printer_credential_path(root)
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
            # Sem elevação (desenvolvimento) a ACL não pode ser trocada; o arquivo
            # continua herdando a ACL da pasta config/.
            _restrict_machine_credential_file(path)
        except RuntimeError:
            pass
    finally:
        if os.path.exists(temporary):
            os.remove(temporary)
