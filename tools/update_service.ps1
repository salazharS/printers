# Atualizacao com rollback que restaura (Fase 6 do roadmap 4.5).
#
# Fluxo: build reprodutivel em staging (servico intocado; testes do
# build abortam antes de qualquer parada) -> confere SHA256 do exe
# staged -> backup datado do exe + codigo em .build\recovery\update-*
# -> para o servico (se rodando) -> troca o exe -> install_service.ps1
# (ACL, segredo, binPath, health) com -NoBackup, porque o backup e
# deste script.
#
# Falha em qualquer ponto apos a troca: para o servico, restaura exe e
# codigo do backup datado, restaura binPath/conta lidos via CIM
# (Win32_Service.PathName, caminho com espacos entre aspas) e religa
# SOMENTE se estava rodando. Servico parado pelo operador continua
# parado apos update falho e apos update com sucesso.
# config/ e data/ nunca sao tocados aqui.
#
# Uso (elevado): tools\compilar_printers44.bat
#   ou .\tools\update_service.ps1 [-Root <pasta>] [-ServiceName <nome>]
param(
    [string]$Root = '',
    [string]$ServiceName = 'printers'
)
$ErrorActionPreference = 'Stop'
if (-not $Root) { $Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path) }
$Root = [System.IO.Path]::GetFullPath($Root).TrimEnd('\')
$exe = Join-Path $Root 'printers44.exe'
$staging = Join-Path $Root '.build\deployment'
$stagedExe = Join-Path $staging 'printers44.exe'
$buildScript = Join-Path $Root 'tools\build_printers44.ps1'
$installScript = Join-Path $Root 'tools\install_service.ps1'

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
function Get-ServiceInfo([string]$name) {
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
function Sync-CodeDirectory([string]$sourceDir, [string]$destinationDir) {
    $leaf = Split-Path -Leaf $destinationDir
    if ($leaf -notin @('web', 'printers44', 'tools', 'tests')) {
        throw "Espelho recusado fora de web/printers44/tools/tests: $destinationDir"
    }
    if (-not (Test-Path -LiteralPath $sourceDir -PathType Container)) { return $false }
    New-Item -ItemType Directory -Path $destinationDir -Force | Out-Null
    & robocopy $sourceDir $destinationDir /MIR /XD __pycache__ /NFL /NDL /NJH /NP /R:2 /W:2 | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "Falha ao restaurar $leaf (robocopy $LASTEXITCODE)." }
    return $true
}
function Stop-ServiceAndWait([string]$name, [int]$processId) {
    $service = Get-Service -Name $name -ErrorAction SilentlyContinue
    if (-not $service) { return }
    if ($service.Status -ne 'Stopped') {
        Stop-Service -Name $name -Force
        (Get-Service -Name $name).WaitForStatus('Stopped', [TimeSpan]::FromSeconds(90))
    }
    # O SCM pode dizer Stopped um instante antes de o processo liberar
    # a imagem do exe; aguardar o PID exato sair antes de copiar.
    if ($processId -gt 0) {
        $deadline = (Get-Date).AddSeconds(45)
        while ((Get-Process -Id $processId -ErrorAction SilentlyContinue) -and (Get-Date) -lt $deadline) {
            Start-Sleep -Milliseconds 500
        }
        if (Get-Process -Id $processId -ErrorAction SilentlyContinue) {
            throw "O servico parou, mas o processo $processId ainda nao encerrou. Troca cancelada para nao corromper o executavel."
        }
    }
}

$principal = [Security.Principal.WindowsPrincipal]::new([Security.Principal.WindowsIdentity]::GetCurrent())
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Execute tools/compilar_printers44.bat como administrador.'
}

$previousInfo = Get-ServiceInfo $ServiceName
$serviceExisted = $null -ne $previousInfo
$serviceWasRunning = $serviceExisted -and $previousInfo.State -eq 'Running'
$stamp = (Get-Date -Format 'yyyyMMdd-HHmmss') + "-$PID"
$backupDir = Join-Path $Root ".build\recovery\update-$stamp"
$backupMade = $false
$backedUpDirs = @()
$exeExisted = Test-Path -LiteralPath $exe
$replaced = $false
$weStopped = $false
$dbPath = Join-Path $Root 'data\printers.sqlite3'
$dbBackupDir = ''

try {
    # 1. Build em staging, longe do caminho vivo. Inclui testes: falha
    #    aqui nao para o servico nem toca no exe atual.
    & $buildScript -OutputDirectory $staging
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $stagedExe)) {
        throw 'A compilacao do executavel em staging falhou; servico nao foi tocado.'
    }
    # 2. Conferir o hash publicado pelo build antes de parar qualquer coisa.
    $hashFile = "$stagedExe.sha256"
    if (Test-Path -LiteralPath $hashFile) {
        $expected = ((Get-Content -LiteralPath $hashFile -TotalCount 1) -split '\s+')[0].ToLowerInvariant()
        $actual = (Get-FileHash -LiteralPath $stagedExe -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($expected -ne $actual) {
            throw "SHA256 do exe em staging diverge do publicado ($expected != $actual); atualizacao abortada sem parar o servico."
        }
        Write-Host "SHA256 do novo executavel conferido: $actual"
    }

    # 3. Backup datado do exe + codigo atuais (config/data fora).
    New-Item -ItemType Directory -Path $backupDir -Force | Out-Null
    if ($exeExisted) { Copy-WithRetry $exe (Join-Path $backupDir 'printers44.exe') }
    foreach ($dir in 'web', 'printers44', 'tools', 'tests') {
        if (Test-Path -LiteralPath (Join-Path $Root $dir) -PathType Container) {
            Copy-Item -LiteralPath (Join-Path $Root $dir) -Destination $backupDir -Recurse -Force
            $backedUpDirs += $dir
        }
    }
    if (Test-Path -LiteralPath (Join-Path $Root 'printers44_main.py')) {
        Copy-WithRetry (Join-Path $Root 'printers44_main.py') (Join-Path $backupDir 'printers44_main.py')
    }
    $manifest = @(
        "carimbo=$stamp", "raiz=$Root", "servico=$ServiceName",
        "existia=$serviceExisted", "rodando=$serviceWasRunning",
        "binPathAnterior=$(if ($previousInfo) { $previousInfo.PathName })",
        "contaAnterior=$(if ($previousInfo) { $previousInfo.Account })",
        "exeExistia=$exeExisted", "pastas=$($backedUpDirs -join ',')"
    )
    [System.IO.File]::WriteAllText((Join-Path $backupDir 'manifest.txt'),
        (($manifest -join "`r`n") + "`r`n"),
        (New-Object System.Text.UTF8Encoding($false)))
    $backupMade = $true
    Write-Host "Backup do estado anterior em $backupDir"

    # 4. Parar (se rodando), trocar o exe, instalar/configurar.
    if ($serviceWasRunning) {
        Stop-ServiceAndWait $ServiceName $previousInfo.ProcessId
        $weStopped = $true
    }
    # TRAVA ANTI-PERDA: com o servico parado, backup do banco antes de
    # trocar qualquer arquivo; rollback restaura se algo falhar.
    if (Test-Path -LiteralPath $dbPath) {
        $dbBackupDir = Join-Path $backupDir 'db'
        New-Item -ItemType Directory -Path $dbBackupDir -Force | Out-Null
        foreach ($suffix in '', '-wal', '-shm') {
            $dbFile = "$dbPath$suffix"
            if (Test-Path -LiteralPath $dbFile) {
                Copy-WithRetry $dbFile (Join-Path $dbBackupDir "printers.sqlite3$suffix")
            }
        }
        Write-Host "Backup do banco em $dbBackupDir"
    }
    Wait-ExeUnlocked $exe
    Copy-WithRetry $stagedExe $exe
    $replaced = $true

    $installArgs = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $installScript,
                     '-Root', $Root, '-Source', $staging,
                     '-ServiceName', $ServiceName, '-NoBackup')
    if ($serviceWasRunning -or -not $serviceExisted) { $installArgs += '-StartAfterInstall' }
    & powershell.exe @installArgs
    if ($LASTEXITCODE -ne 0) {
        throw "O instalador retornou codigo de saida $LASTEXITCODE."
    }

    # TRAVA ANTI-PERDA: contagens depois nao podem ser menores que as
    # do backup do banco; banco zerado sobre instalacao com dados e
    # falha e cai no rollback (que restaura o banco).
    if ($dbBackupDir -and ($serviceWasRunning -or -not $serviceExisted)) {
        $before = $null
        try {
            $countsJson = & $stagedExe --db-counts (Join-Path $dbBackupDir 'printers.sqlite3') 2>$null
            if ($LASTEXITCODE -eq 0 -and $countsJson) {
                $before = ($countsJson | Select-Object -Last 1) | ConvertFrom-Json
            }
        } catch { $before = $null }
        if ($before) {
            $healthHosts = @('127.0.0.1') + @(Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
                Where-Object { $_.IPAddress -notlike '169.254.*' } | Select-Object -ExpandProperty IPAddress)
            $health = $null
            foreach ($tentativa in 1..24) {
                foreach ($healthHost in $healthHosts) {
                    foreach ($scheme in 'http', 'https') {
                        try {
                            $h = Invoke-RestMethod -Uri "${scheme}://${healthHost}:8964/api/health" -TimeoutSec 3
                            if ($h.status -eq 'ok') { $health = $h; break }
                        } catch { }
                    }
                    if ($health) { break }
                }
                if ($health) { break }
                Start-Sleep -Seconds 5
            }
            if (-not $health) { throw 'Health nao respondeu apos a atualizacao; rollback restaura exe, codigo e banco.' }
            foreach ($table in 'printer', 'observation', 'replacement_event', 'stock_unit', 'counter_observation') {
                if ([int]$health.storageCounts.$table -lt [int]$before.$table) {
                    throw "Contagens do banco cairam na atualizacao ($table`: $($before.$table) -> $($health.storageCounts.$table)); rollback restaura o banco."
                }
            }
            Write-Host 'Contagens do banco conferidas apos a atualizacao.'
        }
    }

    $buildInfoPath = Join-Path $staging 'build-info.json'
    if (Test-Path -LiteralPath $buildInfoPath) {
        $info = Get-Content -LiteralPath $buildInfoPath -Raw -Encoding UTF8 | ConvertFrom-Json
        Write-Host "Versao instalada: $($info.version) (commit $($info.commit), SHA256 $($info.exeSha256))"
    }
    if ($serviceWasRunning -or -not $serviceExisted) {
        Write-Host "Atualizacao concluida; servico $ServiceName ativo. Backup anterior em $backupDir"
    }
    else {
        Write-Host "Atualizacao concluida; servico $ServiceName permanece parado, como estava. Backup anterior em $backupDir"
    }
}
catch {
    $failure = $_
    Write-Host "FALHA NA ATUALIZACAO: $($failure.Exception.Message)" -ForegroundColor Red
    try {
        if (($replaced -or $dbBackupDir) -and $backupMade) {
            # Rollback que restaura: servico parado, exe/codigo do
            # backup datado, binPath/conta anteriores via CIM.
            $currentInfo = Get-ServiceInfo $ServiceName
            $currentPid = if ($currentInfo) { $currentInfo.ProcessId } else { 0 }
            Stop-ServiceAndWait $ServiceName $currentPid
            $backupExe = Join-Path $backupDir 'printers44.exe'
            if (Test-Path -LiteralPath $backupExe) { Wait-ExeUnlocked $exe; Copy-WithRetry $backupExe $exe }
            elseif (-not $exeExisted -and (Test-Path -LiteralPath $exe)) {
                Remove-Item -LiteralPath $exe -Force
            }
            $backupMain = Join-Path $backupDir 'printers44_main.py'
            if (Test-Path -LiteralPath $backupMain) {
                Copy-WithRetry $backupMain (Join-Path $Root 'printers44_main.py')
            }
            foreach ($dir in $backedUpDirs) {
                [void](Sync-CodeDirectory (Join-Path $backupDir $dir) (Join-Path $Root $dir))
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
            Write-Warning "Executavel/codigo anteriores restaurados de $backupDir"
        }
        elseif ($weStopped) {
            Write-Warning 'Falha antes da troca: executavel anterior intacto.'
        }
        # Religa somente se estava rodando; parado continua parado.
        if ($serviceWasRunning) {
            $service = Get-Service -Name $ServiceName -ErrorAction SilentlyContinue
            if ($service -and $service.Status -ne 'Running') {
                Start-Service -Name $ServiceName
                (Get-Service -Name $ServiceName).WaitForStatus('Running', [TimeSpan]::FromSeconds(90))
            }
            Write-Warning "Servico $ServiceName restaurado e iniciado apos a falha."
        }
        elseif ($serviceExisted) {
            Write-Warning "Servico $ServiceName permanece parado, como estava antes da tentativa."
        }
    }
    catch {
        Write-Warning "Rollback incompleto; verifique o servico manualmente (backup em $backupDir). Detalhe: $($_.Exception.Message)"
        if (Test-Path -LiteralPath $exe) {
            $holders = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
                Where-Object { $_.ExecutablePath -and $_.ExecutablePath -ieq $exe } |
                Select-Object ProcessId, CommandLine)
            if ($holders.Count -gt 0) {
                Write-Host 'Processos que ainda usam o executavel:' -ForegroundColor Yellow
                $holders | Format-Table -AutoSize | Out-Host
            }
        }
    }
    exit 1
}
