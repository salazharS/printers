"""Create printer history folders and migrate the legacy history, if present."""

from .history_storage import ensure_history_structure
from .inventory_storage import migrate_legacy_purchases
from .printer_collector import get_app_path, load_printer_data


def main():
    root = get_app_path()
    printers = load_printer_data("printer_data.json")
    index = ensure_history_structure(printers=printers, root=root)
    migration = index.get("legacyMigration", {})
    inventory_migration = migrate_legacy_purchases(root)
    print(f"Estrutura pronta para {len(index.get('printers', []))} impressora(s).")
    if migration.get("archived"):
        print(f"Histórico anterior migrado: {migration.get('observations', 0)} leitura(s), {migration.get('events', 0)} troca(s).")
    print("Índice criado em data/history/index.json.")
    print(
        "Pool de consumíveis pronto: "
        f"{inventory_migration['purchasesImported']} unidade(s) migrada(s) para "
        "data/inventory/consumables/."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
