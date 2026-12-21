param([string]$OutputDirectory)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $root
if ([string]::IsNullOrWhiteSpace($OutputDirectory)) { $OutputDirectory = Join-Path $root '.build\deployment' }
$OutputDirectory = [System.IO.Path]::GetFullPath($OutputDirectory)
New-Item -ItemType Directory -Path $OutputDirectory -Force | Out-Null
python -m pip install -r (Join-Path $root 'tools\requirements-build.txt')
if ($LASTEXITCODE -ne 0) { throw 'Falha ao instalar dependências de build.' }
$assetArgs = @()
  foreach ($asset in @('home.html','login.html','setup.html','printer_dashboard.html','maintenance_display.js','printer_add.html','printer_add.js','consumables_dashboard.html','consumables_report.html','consumables_report.js','toner_dashboard.html','consumable_add.html','consumable_add.js','trocas_dashboard.html','exchange_add.html','exchange_add.js','eco_dashboard.html','settings.html','settings_tema.html','settings_theme.js','settings_servico.html','settings_https.html','settings_ldap.html','settings_grupos.html','settings_selectors.html','sidebar.html','settings_page.js','settings_selectors.js','auth_ui.js','exchanges_dashboard.js','panel_management.js','table_columns.js','table_conditions.js','app_theme.css')) {
    $assetArgs += @('--add-data', "$root\web\$asset;web")
}
python -m PyInstaller --noconfirm --clean --onefile --console --name printers44 --distpath $OutputDirectory --workpath "$root\.build\pyinstaller" --specpath "$root\.build\spec" --collect-all ldap3 --collect-all cryptography --hidden-import servicemanager --hidden-import win32event --hidden-import win32service --hidden-import win32serviceutil --hidden-import win32timezone --hidden-import pythoncom --hidden-import pywintypes @assetArgs "$root\printers44_main.py"
if ($LASTEXITCODE -ne 0) { throw 'Falha ao compilar printers44.exe.' }
Write-Host "Executável criado em $OutputDirectory\printers44.exe"

