"""Configuração interativa das credenciais HTTP de impressoras."""

import getpass
import json
import os
from pathlib import Path

from .printer_collector import get_app_path
from .secret_storage import write_printer_credentials


def configure(root=None):
    root = Path(root or get_app_path())
    username = input("Usuário das impressoras (vazio se não for necessário): ").strip()
    password = getpass.getpass("Senha das impressoras (vazio remove a credencial): ")
    write_printer_credentials(root, username, password)
    # Remova também credenciais antigas do JSON sem expor seus valores.
    config_path = root / "config" / "config.json"
    if config_path.is_file():
        config = json.loads(config_path.read_text(encoding="utf-8"))
        auth = config.get("auth")
        if isinstance(auth, dict):
            auth.pop("username", None)
            auth.pop("password", None)
            temporary = config_path.with_name(".config-credentials.tmp")
            temporary.write_text(json.dumps(config, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            os.replace(temporary, config_path)
            from .secret_storage import restrict_sensitive_file
            try:
                restrict_sensitive_file(config_path)
            except (OSError, RuntimeError) as exc:
                print("Aviso: não foi possível restringir a ACL de config/config.json:", exc)
    print("Credencial atualizada em config/printer_credentials.txt (DPAPI da máquina).")


if __name__ == "__main__":
    configure()
