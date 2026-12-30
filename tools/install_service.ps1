# Instalador/atualizador generico do servico Windows "printers" (Fase 6).
# Nao contem usuario, empresa, IP ou caminho de uma instalacao especifica:
# tudo vem dos parametros ou do config/service_config.json da instalacao.
#
# Garantias:
# - Backup datado do exe + codigo (web/, printers44/, tools/) em
#   <Root>\.backup\update-<carimbo> antes de trocar qualquer arquivo;
#   falha restaura exe/codigo/binPath/conta com o servico parado.
# - Copia de codigo e espelho controlado (robocopy /MIR) SOMENTE de
#   web/, printers44/, tools/ e tests/ (tests/ e printers44_main.py
#   viajam junto para o build a partir da instalacao rodar a suite):
#   arquivo removido da origem nao fica
#   como residuo. config/ e data/ nunca entram no espelho.
# - -MigrateFrom copia config/ e data/ da instalacao antiga sem
#   sobrescrever em silencio: destino nao-vazio exige -ForceMigrate e
#   mesmo assim o destino anterior e copiado para .backup\pre-migrate-*.
# - binPath/conta anteriores lidos via CIM (Win32_Service.PathName),
#   com caminho contendo espacos tratado por aspas na leitura e na
#   restauracao. Nada de parsear a saida localizada do sc.exe qc.
# - Servico parado pelo operador continua parado apos atualizar
#   (inclusive apos falha); so inicia se estava rodando, se e novo ou
#   com -StartAfterInstall (usado pelo update_service.ps1).
# - Tarefa SYSTEM de migracao de segredo roda de pasta temporaria em
#   %ProgramData% com ACL so de SYSTEM/Administradores (fora de pasta
#   gravavel pelo servico) e cleanup em finally (tarefa + arquivos).
# - ACL: raiz ReadAndExecute para a conta do servico; Modify so em
#   config/, data/ e certs/; arquivos sensiveis e o banco canonico
#   (data\printers.sqlite3/-wal/-shm) restritos a SYSTEM,
#   Administradores e conta do servico; .backup sem acesso do servico.
#
# Uso (PowerShell elevado):
#   .\install_service.ps1                                  # instala/atualiza em C:\ProgramData\Printers
#   .\install_service.ps1 -Root 'D:\Printers'              # outra raiz
#   .\install_service.ps1 -MigrateFrom 'C:\pasta\antiga'   # copia config/ e data/ da instalacao antiga
#   .\install_service.ps1 -MigrateFrom 'C:\pasta\antiga' -ForceMigrate  # mescla sobre destino existente (com backup)
#   .\install_service.ps1 -SkipHealth                      # nao valida /api/health no final
param(
    [string]$Root = 'C:\ProgramData\Printers',
    [string]$Source = '',
    [string]$ServiceName = 'printers',
    [string]$ServiceAccount = '',
    [string]$MigrateFrom = '',
    [switch]$ForceMigrate,
    [switch]$StartAfterInstall,
    [switch]$NoBackup,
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
function Wait-ExeUnlocked([string]$path, [int]$timeoutSeconds = 60) {
    # SCM Stopped e PID do servico fora nao garantem imagem liberada:
    # processo filho (PyInstaller), antivirus ou indexador podem segurar
    # o exe por segundos. Retry com backoff na abertura exclusiva;
    # nunca matar quem segura -- se estourar, nomear os processos.
    if (-not (Test-Path -LiteralPath $path)) { return }
    $deadline = (Get-Date).AddSeconds($timeoutSeconds)
    $delayMs = 500
    $warned = $false
    while ($true) {
        try {
            $check = [System.IO.File]::Open($path, [System.IO.FileMode]::Open,
                [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
            $check.Dispose()
            return
        }
        catch [System.IO.IOException] {
            if ((Get-Date) -ge $deadline) {
                $holders = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
                    Where-Object { $_.ExecutablePath -and $_.ExecutablePath -ieq $path } |
                    ForEach-Object { "$($_.Name) (PID $($_.ProcessId))" })
                $who = if ($holders.Count -gt 0) { $holders -join ', ' }
                       else { 'nenhum processo com esse caminho (antivirus/indexador?)' }
                throw "Executavel continua travado apos ${timeoutSeconds}s: $path. Segurando: $who. Feche esse processo (ou aguarde o antivirus) e rode a atualizacao de novo; nada foi trocado."
            }
            if (-not $warned) {
                Write-Host "Aguardando o executavel ser liberado: $path"
                $warned = $true
            }
            Start-Sleep -Milliseconds $delayMs
            if ($delayMs -lt 5000) { $delayMs = [Math]::Min(5000, $delayMs * 2) }
        }
    }
}
function Test-DirectoryNonEmpty([string]$path) {
    if (-not (Test-Path -LiteralPath $path -PathType Container)) { return $false }
    return $null -ne (Get-ChildItem -LiteralPath $path -Force | Select-Object -First 1)
}
function Get-ServiceInfo([string]$name) {
    # CIM, nao sc.exe qc: PathName vem estruturado e o parse de aspas
    # trata caminho com espacos ("C:\Program Files\...\printers44.exe" --service).
    $escaped = $name.Replace("'", "''")
    $cim = Get-CimInstance Win32_Service -Filter "Name='$escaped'" -ErrorAction SilentlyContinue
    if (-not $cim) { return $null }
    $pathName = [string]$cim.PathName
    $exePath = ''; $arguments = ''
    if ($pathName -match '^\s*"([^"]+)"\s*(.*)$') {
        $exePath = $Matches[1]; $arguments = $Matches[2].Trim()
    }
    elseif ($pathName -match '^\s*(.+?\.exe)\s*(.*)$') {
        $exePath = $Matches[1].Trim(); $arguments = $Matches[2].Trim()
    }
    return @{
        PathName = $pathName; ExePath = $exePath; Arguments = $arguments
        Account = [string]$cim.StartName; ProcessId = [int]$cim.ProcessId
        State = [string]$cim.State
    }
}
function Set-ProtectedAcl([string]$path, $serviceRights) {
    # Heranca desativada; SYSTEM/Administradores total. $serviceRights
    # $null = conta do servico sem nenhum acesso (ex.: .backup, pasta
    # temporaria da tarefa SYSTEM).
    $isDirectory = Test-Path -LiteralPath $path -PathType Container
    if ($isDirectory) { $acl = New-Object System.Security.AccessControl.DirectorySecurity }
    else { $acl = New-Object System.Security.AccessControl.FileSecurity }
    $acl.SetAccessRuleProtection($true, $false)
    $entries = @(@('S-1-5-18', 'FullControl'), @('S-1-5-32-544', 'FullControl'))
    if ($serviceRights) { $entries += , @($script:svcSid, $serviceRights) }
    $inheritance = if ($isDirectory) { 'ContainerInherit,ObjectInherit' } else { 'None' }
    foreach ($item in $entries) {
        # Construtor explicito: cast de string para SecurityIdentifier
        # pode ser resolvido como nome de conta e falhar o mapeamento
        # (S-1-5-32-544, PC do Felipe 2026-12-22).
        $sid = New-Object Security.Principal.SecurityIdentifier($item[0])
        $rule = New-Object System.Security.AccessControl.FileSystemAccessRule(
            $sid, $item[1],
            $inheritance, 'None', 'Allow')
        $acl.AddAccessRule($rule)
    }
    Set-Acl -LiteralPath $path -AclObject $acl
}
function Sync-CodeDirectory([string]$sourceDir, [string]$destinationDir, [string]$excludeFile = '') {
    # Espelho controlado SO de codigo: a guarda de nome impede config/
    # ou data/ entrarem aqui por engano de chamador.
    $leaf = Split-Path -Leaf $destinationDir
    if ($leaf -notin @('web', 'printers44', 'tools', 'tests')) {
        Fail "Espelho recusado fora de web/printers44/tools/tests: $destinationDir"
    }
    if (-not (Test-Path -LiteralPath $sourceDir -PathType Container)) { return $false }
    New-Item -ItemType Directory -Path $destinationDir -Force | Out-Null
    $roboArgs = @($sourceDir, $destinationDir, '/MIR', '/XD', '__pycache__',
                  '/NFL', '/NDL', '/NJH', '/NP', '/R:2', '/W:2')
    if ($excludeFile) { $roboArgs += @('/XF', $excludeFile) }
    & robocopy @roboArgs | Out-Null
    if ($LASTEXITCODE -ge 8) { Fail "Falha ao espelhar $leaf (robocopy $LASTEXITCODE)." }
    return $true
}

$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { Fail 'Execute este script como administrador.' }
$Root = [System.IO.Path]::GetFullPath($Root).TrimEnd('\')
if (-not $ServiceAccount) { $ServiceAccount = "NT SERVICE\$ServiceName" }
if (-not $Source) { $Source = Split-Path -Parent $PSScriptRoot }
$Source = [System.IO.Path]::GetFullPath($Source).TrimEnd('\')
$sourceIsRoot = [string]::Equals($Source, $Root, [StringComparison]::OrdinalIgnoreCase)
$exe = Join-Path $Root 'printers44.exe'
$script:svcSid = ([Security.Principal.NTAccount]::new($ServiceAccount)).Translate([Security.Principal.SecurityIdentifier]).Value
$stamp = (Get-Date -Format 'yyyyMMdd-HHmmss') + "-$PID"
$backupRoot = Join-Path $Root '.backup'

# 1. Validacoes antes de parar o servico ou tocar em arquivo.
if (-not (Test-Path -LiteralPath (Join-Path $Source 'printers44.exe'))) { Fail "printers44.exe nao encontrado em $Source." }
$migrateSource = ''
$migrateDirs = @()
if ($MigrateFrom) {
    $migrateSource = [System.IO.Path]::GetFullPath($MigrateFrom).TrimEnd('\')
    if (-not (Test-Path -LiteralPath $migrateSource -PathType Container)) {
        Fail "Pasta de migracao nao encontrada: $migrateSource"
    }
    if ([string]::Equals($migrateSource, $Root, [StringComparison]::OrdinalIgnoreCase) -or
        $migrateSource.StartsWith($Root + '\', [StringComparison]::OrdinalIgnoreCase) -or
        $Root.StartsWith($migrateSource + '\', [StringComparison]::OrdinalIgnoreCase)) {
        Fail 'Migracao recusada: origem e destino se sobrepoem.'
    }
    foreach ($dir in 'config', 'data') {
        if (-not (Test-Path -LiteralPath (Join-Path $migrateSource $dir) -PathType Container)) { continue }
        $migrateDirs += $dir
        if ((Test-DirectoryNonEmpty (Join-Path $Root $dir)) -and -not $ForceMigrate) {
            Fail "Migracao recusada: $Root\$dir ja existe e nao esta vazio; nada foi sobrescrito. Confira o destino ou repita com -ForceMigrate (o destino atual sera copiado para .backup antes de mesclar)."
        }
    }
    if ($migrateDirs.Count -eq 0) { Step "Aviso: $migrateSource nao tem config/ nem data/ para migrar." }
}
New-Item -ItemType Directory -Path $Root -Force | Out-Null

# Estado anterior (para rollback e para preservar parado/rodando).
$previousInfo = Get-ServiceInfo $ServiceName
$serviceExisted = $null -ne $previousInfo
$serviceWasRunning = $serviceExisted -and $previousInfo.State -eq 'Running'
$codeExisted = @{
    exe = Test-Path -LiteralPath $exe
    web = Test-Path -LiteralPath (Join-Path $Root 'web')
    printers44 = Test-Path -LiteralPath (Join-Path $Root 'printers44')
    tools = Test-Path -LiteralPath (Join-Path $Root 'tools')
    tests = Test-Path -LiteralPath (Join-Path $Root 'tests')
}
# Se este script esta rodando de dentro de <Root>\tools, o espelho de
# tools/ nao pode trocar o arquivo em execucao: exclui so ele (rode o
# instalador a partir da origem para atualizar tambem este script).
$runningScriptExclude = ''
if ($PSCommandPath -and $PSCommandPath.StartsWith($Root + '\', [StringComparison]::OrdinalIgnoreCase)) {
    $runningScriptExclude = Split-Path -Leaf $PSCommandPath
}
$backupDir = ''
$backupInfo = $null
$dbPath = Join-Path $Root 'data\printers.sqlite3'
$dbBackupDir = ''
$dbCountsBefore = $null
$migrateApplied = $false
$preMigrateBackup = ''

try {
    # 2. Parar o servico existente e aguardar o processo sair.
    if ($serviceExisted) {
        $service = Get-Service -Name $ServiceName
        if ($service.Status -ne 'Stopped') {
            Stop-Service -Name $ServiceName -Force
            (Get-Service -Name $ServiceName).WaitForStatus('Stopped', [TimeSpan]::FromSeconds(90))
        }
        if ($previousInfo.ProcessId -gt 0) {
            $deadline = (Get-Date).AddSeconds(45)
            while ((Get-Process -Id $previousInfo.ProcessId -ErrorAction SilentlyContinue) -and (Get-Date) -lt $deadline) {
                Start-Sleep -Milliseconds 500
            }
            if (Get-Process -Id $previousInfo.ProcessId -ErrorAction SilentlyContinue) {
                Fail "O servico parou, mas o processo $($previousInfo.ProcessId) ainda nao encerrou; instalacao cancelada sem trocar arquivos."
            }
        }
    }

    # 2b. TRAVA ANTI-PERDA: backup do banco existente, sempre (mesmo com
    #     -NoBackup), com o servico parado. Depois do health, as
    #     contagens nao podem ser menores que as de antes; se forem, o
    #     rollback restaura este banco. Banco zerado sobre instalacao
    #     com dados nunca e sucesso (incidente 2026-12-30).
    if (Test-Path -LiteralPath $dbPath) {
        New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
        Set-ProtectedAcl $backupRoot $null
        $dbBackupDir = Join-Path $backupRoot "db-$stamp"
        New-Item -ItemType Directory -Path $dbBackupDir -Force | Out-Null
        Set-ProtectedAcl $dbBackupDir $null
        foreach ($suffix in '', '-wal', '-shm') {
            $dbFile = "$dbPath$suffix"
            if (Test-Path -LiteralPath $dbFile) {
                Copy-WithRetry $dbFile (Join-Path $dbBackupDir "printers.sqlite3$suffix")
            }
        }
        $countsExe = Join-Path $Source 'printers44.exe'
        try {
            $countsJson = & $countsExe --db-counts (Join-Path $dbBackupDir 'printers.sqlite3') 2>$null
            if ($LASTEXITCODE -eq 0 -and $countsJson) {
                $dbCountsBefore = ($countsJson | Select-Object -Last 1) | ConvertFrom-Json
            }
        } catch { $dbCountsBefore = $null }
        Step "Backup do banco em $dbBackupDir"
    }

    # 3. Backup datado do exe + codigo (nunca config/data aqui: o backup
    #    de dados e o pre-migrate abaixo, tambem em .backup protegido).
    if (-not $NoBackup) {
        New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
        Set-ProtectedAcl $backupRoot $null
        $backupDir = Join-Path $backupRoot "update-$stamp"
        New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
        Set-ProtectedAcl $backupDir $null
        $backedUpDirs = @()
        if ($codeExisted.exe) { Copy-WithRetry $exe (Join-Path $backupDir 'printers44.exe') }
        foreach ($dir in 'web', 'printers44', 'tools', 'tests') {
            if ($codeExisted[$dir]) {
                Copy-Item -LiteralPath (Join-Path $Root $dir) -Destination $backupDir -Recurse -Force
                $backedUpDirs += $dir
            }
        }
        if (Test-Path -LiteralPath (Join-Path $Root 'printers44_main.py')) {
            Copy-WithRetry (Join-Path $Root 'printers44_main.py') (Join-Path $backupDir 'printers44_main.py')
        }
        $manifest = @(
            "carimbo=$stamp", "raiz=$Root", "origem=$Source",
            "servico=$ServiceName", "existia=$serviceExisted",
            "rodando=$serviceWasRunning",
            "binPathAnterior=$(if ($previousInfo) { $previousInfo.PathName })",
            "contaAnterior=$(if ($previousInfo) { $previousInfo.Account })",
            "exeExistia=$($codeExisted.exe)", "pastas=$($backedUpDirs -join ',')"
        )
        [System.IO.File]::WriteAllText((Join-Path $backupDir 'manifest.txt'),
            (($manifest -join "`r`n") + "`r`n"),
            (New-Object System.Text.UTF8Encoding($false)))
        $backupInfo = @{ Dirs = $backedUpDirs }
        Step "Backup do estado anterior em $backupDir"
    }

    # 4. Migracao de config/data: backup do destino antes de mesclar.
    if ($migrateDirs.Count -gt 0) {
        New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
        Set-ProtectedAcl $backupRoot $null
        $preMigrateBackup = Join-Path $backupRoot "pre-migrate-$stamp"
        New-Item -ItemType Directory -Path $preMigrateBackup -Force | Out-Null
        Set-ProtectedAcl $preMigrateBackup $null
        foreach ($dir in $migrateDirs) {
            $destination = Join-Path $Root $dir
            if (Test-Path -LiteralPath $destination -PathType Container) {
                Copy-Item -LiteralPath $destination -Destination $preMigrateBackup -Recurse -Force
            }
        }
        foreach ($dir in $migrateDirs) {
            # /E mescla sem apagar extras do destino; sobrescrita de
            # mesmo nome so apos o backup acima (e -ForceMigrate quando
            # o destino ja tinha conteudo, validado no passo 1).
            & robocopy (Join-Path $migrateSource $dir) (Join-Path $Root $dir) /E /NFL /NDL /NJH /NP /R:2 /W:2 | Out-Null
            if ($LASTEXITCODE -ge 8) { Fail "Falha ao copiar $dir da instalacao antiga." }
        }
        $migrateApplied = $true
        Step "config/data migrados de $migrateSource (destino anterior em $preMigrateBackup)."
    }

    # 5. Codigo: exe + espelho de web/printers44/tools (sem residuo).
    if ($sourceIsRoot) {
        Step 'Origem e destino sao a mesma instalacao; copia dos arquivos ignorada.'
    }
    else {
        Wait-ExeUnlocked $exe
        Copy-WithRetry (Join-Path $Source 'printers44.exe') $exe
        foreach ($dir in 'web', 'printers44', 'tools', 'tests') {
            $exclude = if ($dir -eq 'tools') { $runningScriptExclude } else { '' }
            [void](Sync-CodeDirectory (Join-Path $Source $dir) (Join-Path $Root $dir) $exclude)
        }
        Get-ChildItem -LiteralPath (Join-Path $Root 'printers44') -Directory -Recurse -Filter '__pycache__' -ErrorAction SilentlyContinue |
            Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
        foreach ($doc in 'README.md', 'AGENTS.md', 'DIARIO.md', 'CHANGELOG.md', 'printers44_main.py') {
            if (Test-Path -LiteralPath (Join-Path $Source $doc)) {
                Copy-Item -LiteralPath (Join-Path $Source $doc) -Destination $Root -Force
            }
        }
    }
    New-Item -ItemType Directory -Path (Join-Path $Root 'config'), (Join-Path $Root 'data'), (Join-Path $Root 'certs') -Force | Out-Null
    Step 'Arquivos copiados.'

    # 6. ACL coerente (Fase 0 + banco canonico da Fase 2).
    Set-ProtectedAcl $Root 'ReadAndExecute'
    # .git nao e do servico: a heranca da raiz trancava o repositorio e
    # impedia commit/push sem elevacao (2026-12-22). Devolve o .git a
    # Administradores + usuario que instalou, sem abrir config/data.
    $gitDir = Join-Path $Root '.git'
    if (Test-Path -LiteralPath $gitDir -PathType Container) {
        # icacls so aceita SID com prefixo '*'; sem ele trata como nome de
        # conta e falha o mapeamento (2026-12-22). Usuario tambem por SID.
        $installerSid = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
        # Via cmd: stderr de comando nativo com ErrorActionPreference
        # Stop viraria falha fatal da atualizacao inteira.
        cmd /c "icacls.exe `"$gitDir`" /inheritance:r /grant:r *S-1-5-32-544:(OI)(CI)F /grant:r *S-1-5-18:(OI)(CI)F /grant:r *$installerSid`:(OI)(CI)M /T /Q >nul 2>&1"
        if ($LASTEXITCODE -ne 0) { Step 'Aviso: nao foi possivel liberar a ACL do .git.' }
    }
    foreach ($dir in 'config', 'data', 'certs') {
        Set-ProtectedAcl (Join-Path $Root $dir) 'Modify'
    }
    if (Test-Path -LiteralPath $backupRoot) { Set-ProtectedAcl $backupRoot $null }
    foreach ($relative in 'config\local_users.json', 'config\ldap-bind.dpapi',
             'config\printer_credentials.txt', 'data\printers.sqlite3',
             'data\printers.sqlite3-wal', 'data\printers.sqlite3-shm') {
        $file = Join-Path $Root $relative
        if (Test-Path -LiteralPath $file) { Set-ProtectedAcl $file 'Modify' }
    }
    Step 'ACL aplicada.'

    # 7. Segredo LDAP: re-cifrar no escopo de maquina como SYSTEM.
    #    Script temporario fora de pasta gravavel pelo servico, com
    #    cleanup garantido em finally (tarefa e arquivos).
    $taskName = "PrintersMigrateSecrets-$PID-" + [guid]::NewGuid().ToString('N').Substring(0, 8)
    $migrateTempDir = Join-Path $env:ProgramData ("PrintersMigrate-" + [guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $migrateTempDir -Force | Out-Null
    Set-ProtectedAcl $migrateTempDir $null
    $migrateCmd = Join-Path $migrateTempDir 'migrate-secrets.cmd'
    $migrateOut = Join-Path $migrateTempDir 'migrate-secrets.out'
    $migrateResult = Join-Path $migrateTempDir 'migrate-secrets.result'
    try {
        $cmdText = "@echo off`r`n`"$exe`" --migrate-secrets > `"$migrateOut`" 2>&1`r`n" +
                   "echo exit=%ERRORLEVEL% > `"$migrateResult`"`r`n"
        [System.IO.File]::WriteAllText($migrateCmd, $cmdText,
            [System.Text.Encoding]::ASCII)
        & schtasks.exe /Create /TN $taskName /TR "`"$migrateCmd`"" /SC ONCE /ST 23:59 /RU SYSTEM /RL HIGHEST /F | Out-Null
        if ($LASTEXITCODE -ne 0) { Fail 'Falha ao criar tarefa SYSTEM para o segredo LDAP.' }
        & schtasks.exe /Run /TN $taskName | Out-Null
        if ($LASTEXITCODE -ne 0) { Fail 'Falha ao executar tarefa SYSTEM para o segredo LDAP.' }
        for ($i = 0; $i -lt 120; $i++) {
            if (Test-Path -LiteralPath $migrateResult) { break }
            Start-Sleep -Seconds 1
        }
        Start-Sleep -Seconds 1
        $exitLine = if (Test-Path -LiteralPath $migrateResult) {
            [string](Get-Content -LiteralPath $migrateResult -TotalCount 1)
        } else { 'timeout' }
        $migrateOutText = if (Test-Path -LiteralPath $migrateOut) {
            [string](Get-Content -LiteralPath $migrateOut -Raw -Encoding UTF8)
        } else { '' }
        $migrateOk = ($exitLine -match 'exit=0') -and ($migrateOutText.Trim() -match '^(ok|skip)$')
        if (-not $migrateOk) {
            Fail "A re-cifragem do segredo LDAP falhou ($exitLine; saida: $($migrateOutText.Trim()))."
        }
    }
    finally {
        & schtasks.exe /Delete /TN $taskName /F 2>$null | Out-Null
        Remove-Item -LiteralPath $migrateTempDir -Recurse -Force -ErrorAction SilentlyContinue
    }
    Step 'Segredo LDAP verificado (re-cifrado se necessario).'

    # 8. Configurar o servico (binPath sempre entre aspas: espacos ok).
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

    # 9. Iniciar somente se devia estar rodando; validar health.
    $shouldStart = $StartAfterInstall -or (-not $serviceExisted) -or $serviceWasRunning
    if (-not $shouldStart) {
        Step 'Servico estava parado antes da atualizacao e permanece parado (health nao validado).'
        Write-Host "Servico $ServiceName atualizado em $Root (conta $ServiceAccount), parado como estava."
        return
    }
    Start-Service -Name $ServiceName
    (Get-Service -Name $ServiceName).WaitForStatus('Running', [TimeSpan]::FromSeconds(90))
    if (-not $SkipHealth) {
        # webHost vive no banco (v5), nao em service_config.json: procura
        # o painel em loopback e nos IPs locais, http e https.
        $healthHosts = @('127.0.0.1') + @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
            Where-Object { $_.IPAddress -notlike '169.254.*' } | Select-Object -ExpandProperty IPAddress)
        $health = $null
        for ($i = 0; $i -lt 24 -and -not $health; $i++) {
            foreach ($healthHost in $healthHosts) {
                foreach ($scheme in 'http', 'https') {
                    try {
                        $h = Invoke-RestMethod -Uri "${scheme}://${healthHost}:8964/api/health" -TimeoutSec 3
                        if ($h.status -eq 'ok') { $health = $h; break }
                    } catch { }
                }
                if ($health) { break }
            }
            if (-not $health) { Start-Sleep -Seconds 5 }
        }
        if (-not $health) { Fail 'O servico iniciou, mas /api/health nao respondeu.' }
        if ($dbCountsBefore -and $health.storageCounts) {
            foreach ($table in 'printer', 'observation', 'replacement_event', 'stock_unit', 'counter_observation') {
                $before = [int]$dbCountsBefore.$table
                $after = [int]$health.storageCounts.$table
                if ($after -lt $before) {
                    Fail "Contagens do banco cairam na atualizacao ($table`: $before -> $after). Rollback restaura o banco de $dbBackupDir."
                }
            }
            Step 'Contagens do banco conferidas apos a atualizacao.'
        }
        if ($health.version) {
            Step "Health ok: versao $($health.version), commit $($health.commit)."
        } else {
            Step 'Health ok (executavel sem carimbo de versao).'
        }
    }
    Write-Host "Servico $ServiceName ativo em $Root (conta $ServiceAccount)."
}
catch {
    $message = $_.Exception.Message
    Write-Host "FALHA NA INSTALACAO: $message" -ForegroundColor Red
    try {
        # Rollback com o servico parado: exe/codigo do backup, binPath e
        # conta anteriores; religa so se estava rodando (ou o chamador
        # pediu start porque estava rodando). Parado continua parado.
        $current = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
        if ($current -and $current.Status -ne 'Stopped') {
            Stop-Service -Name $ServiceName -Force
            (Get-Service -Name $ServiceName).WaitForStatus('Stopped', [TimeSpan]::FromSeconds(90))
        }
        if ($dbBackupDir -and (Test-Path -LiteralPath (Join-Path $dbBackupDir 'printers.sqlite3'))) {
            New-Item -ItemType Directory -Path (Split-Path $dbPath) -Force | Out-Null
            foreach ($suffix in '', '-wal', '-shm') {
                $currentDb = "$dbPath$suffix"
                if (Test-Path -LiteralPath $currentDb) { Remove-Item -LiteralPath $currentDb -Force }
                $savedDb = Join-Path $dbBackupDir "printers.sqlite3$suffix"
                if (Test-Path -LiteralPath $savedDb) { Copy-WithRetry $savedDb $currentDb }
            }
            Write-Warning "Banco restaurado de $dbBackupDir"
        }
        if ($backupInfo) {
            $backupExe = Join-Path $backupDir 'printers44.exe'
            if (Test-Path -LiteralPath $backupExe) { Wait-ExeUnlocked $exe; Copy-WithRetry $backupExe $exe }
            elseif (-not $codeExisted.exe -and (Test-Path -LiteralPath $exe)) {
                Remove-Item -LiteralPath $exe -Force
            }
            $backupMain = Join-Path $backupDir 'printers44_main.py'
            if (Test-Path -LiteralPath $backupMain) {
                Copy-WithRetry $backupMain (Join-Path $Root 'printers44_main.py')
            }
            foreach ($dir in 'web', 'printers44', 'tools', 'tests') {
                if ($dir -in $backupInfo.Dirs) {
                    $exclude = if ($dir -eq 'tools') { $runningScriptExclude } else { '' }
                    [void](Sync-CodeDirectory (Join-Path $backupDir $dir) (Join-Path $Root $dir) $exclude)
                }
                elseif (-not $codeExisted[$dir] -and (Test-Path -LiteralPath (Join-Path $Root $dir))) {
                    Remove-Item -LiteralPath (Join-Path $Root $dir) -Recurse -Force
                }
            }
            Write-Warning "Exe/codigo restaurados do backup $backupDir"
        }
        elseif ($NoBackup) {
            Write-Warning 'Sem backup proprio (-NoBackup): restauracao de arquivos e do chamador.'
        }
        if ($previousInfo -and $previousInfo.ExePath) {
            if ($previousInfo.Account) {
                & sc.exe config $ServiceName obj= $previousInfo.Account | Out-Null
                if ($LASTEXITCODE -ne 0) { Write-Warning 'Nao foi possivel restaurar a conta anterior.' }
            }
            $binValue = "`"$($previousInfo.ExePath)`""
            if ($previousInfo.Arguments) { $binValue += " $($previousInfo.Arguments)" }
            & sc.exe config $ServiceName binPath= $binValue | Out-Null
            if ($LASTEXITCODE -ne 0) { Write-Warning 'Nao foi possivel restaurar o binPath anterior.' }
        }
        elseif (-not $serviceExisted -and (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue)) {
            & sc.exe delete $ServiceName | Out-Null
            Write-Warning 'Servico criado nesta tentativa foi removido no rollback.'
        }
        if ($migrateApplied -and $preMigrateBackup) {
            Write-Warning "config/data migrados NAO foram revertidos automaticamente; destino anterior em $preMigrateBackup para restauracao manual."
        }
        $shouldRestart = $serviceWasRunning -or ($StartAfterInstall -and $serviceExisted)
        if ($shouldRestart -and (Get-Service -Name $ServiceName -ErrorAction SilentlyContinue)) {
            Start-Sleep -Seconds 2
            if ((Get-Service -Name $ServiceName).Status -ne 'Running') {
                Start-Service -Name $ServiceName -ErrorAction Stop
            }
            (Get-Service -Name $ServiceName).WaitForStatus('Running', [TimeSpan]::FromSeconds(60))
            Write-Warning 'Servico anterior restaurado e iniciado.'
        }
        elseif ($serviceExisted) {
            Write-Warning 'Servico permanece parado, como estava antes da tentativa.'
        }
    }
    catch {
        Write-Warning "Rollback incompleto; verifique o servico manualmente. Detalhe: $($_.Exception.Message)"
    }
    exit 1
}
