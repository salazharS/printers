"""Serviço local Printers: ponto de entrada e compatibilidade (Fase 5).

O god module foi quebrado em módulos coesos:

- ``app_config``: constantes, tema, settings, JSON e logging;
- ``app_auth``: helpers puros de sessão/host/origem;
- ``app_services``: catálogo, estoque e agregações de tela;
- ``app_routes``: handler HTTP e autorização;
- ``worker``: coleta periódica com sink injetado;
- ``service_host``: servidor, console e serviço Windows.

Este módulo só re-exporta a API pública histórica (imports existentes e
o InstallService do Windows apontam para cá) e o ``main``.
"""

from .app_config import (  # noqa: F401
    DEFAULT_INTERVAL_MINUTES, HOST, PORT, THEME_COLOR_KEYS,
    THEME_DEFAULT, THEME_EDITABLE_COLOR_KEYS, THEME_FIXED_STATUS_COLORS,
    THEME_PRESETS, app_root, configure_logging, load_settings, load_theme,
    read_json, settings_defaults, static_root, theme_stylesheet,
    validate_settings, validate_theme, write_json_atomic,
)
from .app_routes import (  # noqa: F401
    CONTENT_SECURITY_POLICY, DATA_DIRECTORY_ALLOWLIST, DATA_FILE_ALLOWLIST,
    PUBLIC_ASSETS, PrintersRequestHandler,
)
from .app_services import (  # noqa: F401
    ApiError, available_stock, display_status, enrich_snapshot, error_payload,
    get_catalog, get_home_payload, get_printer_detail, get_printer_status,
    move_stock,
    monthly_production_series, register_consumable_purchase, remove_printer,
    update_stock_unit,
)
from .service_host import (  # noqa: F401
    PrintersCollectorService, main, make_http_server, run_console,
    run_web_only,
)
from .worker import collector_loop, run_collection_once  # noqa: F401


if __name__ == "__main__":
    raise SystemExit(main())
