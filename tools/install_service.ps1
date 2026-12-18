# Instalador/atualizador generico do servico Windows "printers".
# Nao contem usuario, empresa, IP ou caminho de uma instalacao especifica:
# tudo vem dos parametros ou do config/service_config.json da propria instalacao.
#
# Uso (PowerShell elevado):
#   .\install_service.ps1                                  # instala/atualiza em C:\ProgramData\Printers
#   .\install_service.ps1 -Root 'D:\Printers'              # outra raiz
#   .\install_service.ps1 -MigrateFrom 'C:\pasta\antiga'   # move config/ e data/ da instalacao antiga
#   .\install_service.ps1 -SkipHealth                      # nao valida /api/health no final
param(
    [string]$Root = 'C:\ProgramData\Printers',
    [string]$Source = '',
    [string]$ServiceName = 'printers',
    [string]$ServiceAccount = '',
    [string]$MigrateFrom = '',
    [switch]$SkipHealth
)
$ErrorActionPreference = 'Stop'

function Fail($m) { throw $m }
function Step($m) { Write-Host $m }
function Copy-WithRetry($from, $to, [int]$tries = 30) {
    for ($i = 1; $i -le $tries; $i++) {
        try { Copy-Item -LiteralPath $from -Destination $to -Force -ErrorAction Stop; return }
        catch {
            if ($i -eq $tries) { throw }
            Start-Sleep -Seconds 1
        }
    }
}

$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Fail 'Execute este script como administrador.' }
$Root = [System.IO.Path]::GetFullPath($Root).TrimEnd('\')
if (-not $ServiceAccount) { $ServiceAccount = "NT SERVICE\$ServiceName" }
if (-not $Source) { $Source = Split-Path -Parent $PSScriptRoot }
$Source = [System.IO.Path]::GetFullPath($Source).TrimEnd('\')
$sourceIsRoot = [string]::Equals($Source, $Root, [StringComparison]::OrdinalIgnoreCase)
$exe = Join-Path $Root 'printers44.exe'
$svcSid = ([Security.Principal.NTAccount]::new($ServiceAccount)).Translate([Security.Principal.SecurityIdentifier]).Value

# 1. Arquivos de codigo: vem de -Source (exe + web/ + printers44/ + tools/ + documentos)
if (-not (Test-Path -LiteralPath (Join-Path $Source 'printers44.exe'))) { Fail "printers44.exe nao encontrado em $Source." }
New-Item -ItemType Directory -Path $Root -Force | Out-Null

# 2. Parar o servico existente (se apontar para esta raiz) e aguardar o processo sair
$previousBinPath = $null; $previousAccount = $null; $serviceWasRunning = $false
$service = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
if ($service) {
    $serviceWasRunning = $service.Status -eq 'Running'
    $config = (& sc.exe qc $ServiceName) -join "`n"
    if ($config -match 'NOME_DO_CAMINHO_BIN|BINARY_PATH_NAME') {
        $previousBinPath = ([regex]::Match($config, '(?:NOME_DO_CAMINHO_BIN[A-Z_]*|BINARY_PATH_NAME)\s*:\s*(.+)')).Groups[1].Value.Trim()
    }
    $accountMatch = [regex]::Match($config, '(?:NOME_DO_IN[IÍ]CIO_DO_SERVI[CÇ]O|SERVICE_START_NAME)\s*:\s*(.+)')
    if ($accountMatch.Success) { $previousAccount = $accountMatch.Groups[1].Value.Trim() }
    if ($service.Status -ne 'Stopped') {
        Stop-Service -Name $ServiceName -Force
        (Get-Service -Name $ServiceName).WaitForStatus('Stopped', [TimeSpan]::FromSeconds(90))
    }
    for ($i = 0; $i -lt 60; $i++) {
        if (-not (Get-Process printers44 -ErrorAction SilentlyContinue)) { break }
        Start-Sleep -Seconds 1
    }
    if (Get-Process printers44 -ErrorAction SilentlyContinue) { Fail 'printers44.exe ainda em execucao.' }
}

try {
    # 3. Copiar arquivos (config/ e data/ existentes nunca sao sobrescritos)
    if ($MigrateFrom) {
        $old = [System.IO.Path]::GetFullPath($MigrateFrom).TrimEnd('\')
        foreach ($dir in 'config', 'data') {
            if (Test-Path -LiteralPath (Join-Path $old $dir)) {
                & robocopy (Join-Path $old $dir) (Join-Path $Root $dir) /E /NFL /NDL /NJH /NP /R:2 /W:2 | Out-Null
                if ($LASTEXITCODE -ge 8) { Fail "Falha ao copiar $dir da instalacao antiga." }
            }
        }
    }
    if ($sourceIsRoot) {
        Step 'Origem e destino são a mesma instalação; cópia dos arquivos ignorada.'
    }
    else {
        Copy-WithRetry (Join-Path $Source 'printers44.exe') $Root
        foreach ($dir in 'web', 'printers44', 'tools') {
            if (Test-Path -LiteralPath (Join-Path $Source $dir)) { Copy-Item -LiteralPath (Join-Path $Source $dir) -Destination $Root -Recurse -Force }
        }
        Remove-Item -LiteralPath (Join-Path $Root 'printers44\__pycache__') -Recurse -Force -ErrorAction SilentlyContinue
        foreach ($doc in 'README.md', 'AGENTS.md', 'DIARIO.md') {
            if (Test-Path -LiteralPath (Join-Path $Source $doc)) { Copy-Item -LiteralPath (Join-Path $Source $doc) -Destination $Root -Force }
        }
    }
    New-Item -ItemType Directory -Path (Join-Path $Root 'config'), (Join-Path $Root 'data') -Force | Out-Null
    Step 'Arquivos copiados.'

    # 4. ACL da raiz: heranca desativada; SYSTEM/Administradores total; conta do servico modifica
    $acl = New-Object System.Security.AccessControl.DirectorySecurity
    $acl.SetAccessRuleProtection($true, $false)
    foreach ($item in @(@('S-1-5-18', 'FullControl'), @('S-1-5-32-544', 'FullControl'), @($svcSid, 'Modify'))) {
        $rule = New-Object System.Security.AccessControl.FileSystemAccessRule([Security.Principal.SecurityIdentifier]$item[0], $item[1], 'ContainerInherit,ObjectInherit', 'None', 'Allow')
        $acl.AddAccessRule($rule)
    }
    Set-Acl -LiteralPath $Root -AclObject $acl
    # Arquivos sensiveis: somente SYSTEM, Administradores e a conta do servico
    foreach ($name in 'local_users.json', 'ldap-bind.dpapi', 'printer_credentials.txt') {
        $file = Join-Path $Root "config\$name"
        if (-not (Test-Path -LiteralPath $file)) { continue }
        $facl = New-Object System.Security.AccessControl.FileSecurity
        $facl.SetAccessRuleProtection($true, $false)
        foreach ($item in @(@('S-1-5-18', 'FullControl'), @('S-1-5-32-544', 'FullControl'), @($svcSid, 'Modify'))) {
            $rule = New-Object System.Security.AccessControl.FileSystemAccessRule([Security.Principal.SecurityIdentifier]$item[0], $item[1], 'None', 'None', 'Allow')
            $facl.AddAccessRule($rule)
        }
        Set-Acl -LiteralPath $file -AclObject $facl
    }
    Step 'ACL aplicada.'

    # 5. Segredo LDAP: re-cifrar no escopo de maquina executando o proprio exe como SYSTEM
    $task = "PrintersMigrateSecrets-$PID"
    $migrateCmd = Join-Path $Root 'tools\_migrate-secrets.cmd'
    $migrateOut = Join-Path $Root 'tools\_migrate-secrets.out'
    $migrateResult = Join-Path $Root 'tools\_migrate-secrets.result'
    Remove-Item -LiteralPath $migrateResult, $migrateOut -ErrorAction SilentlyContinue
    @"
@echo off
"$exe" --migrate-secrets > "$migrateOut" 2>&1
echo exit=%ERRORLEVEL% > "$migrateResult"
"@ | Set-Content -LiteralPath $migrateCmd -Encoding ascii
    & schtasks.exe /Create /TN $task /TR "`"$migrateCmd`"" /SC ONCE /ST 23:59 /RU SYSTEM /RL HIGHEST /F | Out-Null
    if ($LASTEXITCODE -ne 0) { Fail 'Falha ao criar tarefa SYSTEM para o segredo LDAP.' }
    & schtasks.exe /Run /TN $task | Out-Null
    for ($i = 0; $i -lt 120; $i++) {
        if (Test-Path -LiteralPath $migrateResult) { break }
        Start-Sleep -Seconds 1
    }
    Start-Sleep -Seconds 1
    & schtasks.exe /Delete /TN $task /F | Out-Null
    $exitLine = if (Test-Path -LiteralPath $migrateResult) { [string](Get-Content -LiteralPath $migrateResult -TotalCount 1) } else { 'timeout' }
    $migrateOutText = if (Test-Path -LiteralPath $migrateOut) { [string](Get-Content -LiteralPath $migrateOut -Raw -Encoding UTF8) } else { '' }
    Remove-Item -LiteralPath $migrateCmd, $migrateOut, $migrateResult -ErrorAction SilentlyContinue
    $migrateOk = ($exitLine -match 'exit=0') -and ($migrateOutText.Trim() -match '^(ok|skip)$')
    if (-not $migrateOk) { Fail "A re-cifragem do segredo LDAP falhou ($exitLine; saida: $($migrateOutText.Trim()))." }
    Step 'Segredo LDAP verificado (re-cifrado se necessario).'

    # 6. Configurar o servico
    if (-not (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue)) {
        & $exe --install-service
        if ($LASTEXITCODE -ne 0) { Fail 'Falha ao instalar o servico.' }
    }
    & sc.exe config $ServiceName binPath= "`"$exe`" --service" | Out-Null
    if ($LASTEXITCODE -ne 0) { Fail 'Falha ao configurar o caminho do executavel.' }
    & sc.exe sidtype $ServiceName unrestricted | Out-Null
    if ($LASTEXITCODE -ne 0) { Fail 'Falha ao definir sidtype unrestricted.' }
    & sc.exe config $ServiceName obj= $ServiceAccount | Out-Null
    if ($LASTEXITCODE -ne 0) { Fail 'Falha ao configurar a conta do servico.' }
    & sc.exe config $ServiceName start= auto | Out-Null
    if ($LASTEXITCODE -ne 0) { Fail 'Falha ao configurar inicializacao automatica.' }
    Step 'Servico configurado.'

    # 7. Iniciar e validar
    Start-Service -Name $ServiceName
    (Get-Service -Name $ServiceName).WaitForStatus('Running', [TimeSpan]::FromSeconds(90))
    if (-not $SkipHealth) {
        $webHost = '127.0.0.1'; $webPort = 8964; $scheme = 'http'
        $cfgPath = Join-Path $Root 'config\service_config.json'
        if (Test-Path -LiteralPath $cfgPath) {
            $cfg = Get-Content -LiteralPath $cfgPath -Raw -Encoding UTF8 | ConvertFrom-Json
            if ($cfg.webHost -and $cfg.webHost -notin @('0.0.0.0', '::')) { $webHost = [string]$cfg.webHost }
            if ($cfg.webPort) { $webPort = [int]$cfg.webPort }
            if ($cfg.tlsEnabled) { $scheme = 'https' }
        }
        $ok = $false
        for ($i = 0; $i -lt 12; $i++) {
            try { $h = Invoke-RestMethod -Uri "${scheme}://${webHost}:${webPort}/api/health" -TimeoutSec 8; $ok = $h.status -eq 'ok'; if ($ok) { break } } catch { Start-Sleep -Seconds 5 }
        }
        if (-not $ok) { Fail 'O servico iniciou, mas /api/health nao respondeu.' }
    }
    Write-Host "Servico $ServiceName ativo em $Root (conta $ServiceAccount)."
}
catch {
    $message = $_.Exception.Message
    Write-Host "FALHA NA INSTALACAO: $message" -ForegroundColor Red
    if ($previousBinPath -and $previousAccount) { & sc.exe config $ServiceName obj= $previousAccount | Out-Null }
    if ($previousBinPath) {
        $parts = $previousBinPath.Split(' ', 2)
        $binArgs = if ($parts.Count -gt 1) { "`"$($parts[0])`" $($parts[1])" } else { "`"$($parts[0])`"" }
        & sc.exe config $ServiceName binPath= $binArgs | Out-Null
    }
    if ($serviceWasRunning -or $previousBinPath) {
        try {
            Start-Sleep -Seconds 2
            if ((Get-Service -Name $ServiceName).Status -ne 'Running') { Start-Service -Name $ServiceName -ErrorAction Stop }
            (Get-Service -Name $ServiceName).WaitForStatus('Running', [TimeSpan]::FromSeconds(60))
            Write-Warning 'Servico anterior restaurado e iniciado.'
        } catch { Write-Warning 'Rollback incompleto; verifique o servico manualmente.' }
    }
    exit 1
}
