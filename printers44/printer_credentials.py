"""Configuração interativa das credenciais HTTP de impressoras."""

import getpass
from pathlib import Path

from .printer_collector import get_app_path
from .secret_storage import write_printer_credentials


def configure(root=None):
    root = Path(root or get_app_path())
    username = input("Usuário das impressoras (vazio se não for necessário): ").strip()
    password = getpass.getpass("Senha das impressoras (vazio remove a credencial): ")
    write_printer_credentials(root, username, password)
    from .storage import get_document, set_document
    config = get_document(root, "legacyConfig", {})
    if isinstance(config, dict) and isinstance(config.get("auth"), dict):
        auth = dict(config["auth"])
        auth.pop("username", None)
        auth.pop("password", None)
        set_document(root, "legacyConfig", {**config, "auth": auth})
    print("Credencial atualizada em config/printer_credentials.txt (DPAPI da máquina).")


if __name__ == "__main__":
    configure()
