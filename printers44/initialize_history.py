"""Garante banco/migração v5 e cadastro ativo sincronizado."""

from .history_storage import ensure_history_structure
from .inventory_storage import migrate_legacy_purchases
from .printer_collector import get_app_path, load_printer_data
from .storage import ensure_storage, storage_status


def main():
    root = get_app_path()
    ensure_storage(root)
    printers = load_printer_data(root=root)
    index = ensure_history_structure(printers=printers, root=root)
    inventory_migration = migrate_legacy_purchases(root)
    status = storage_status(root)
    print(f"Banco SQLite pronto para {len(index.get('printers', []))} impressora(s).")
    print(f"Backend: {status.get('storageBackend')}; observações: "
          f"{(status.get('counts') or {}).get('observation', 0)}.")
    print("Estoque no banco: "
          f"{inventory_migration['pools']} pool(s), "
          f"{inventory_migration['stockUnitsConsumed']} baixa(s) reconciliada(s).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
