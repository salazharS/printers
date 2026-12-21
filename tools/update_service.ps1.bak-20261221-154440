$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$exe = Join-Path $root 'printers44.exe'
$staging = Join-Path $root '.build\deployment'
$stagedExe = Join-Path $staging 'printers44.exe'
$buildScript = Join-Path $root 'tools\build_printers44.ps1'
$installScript = Join-Path $root 'tools\install_service.ps1'
$serviceName = 'printers'
$serviceExisted = $false
$serviceProcessId = 0

$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    throw 'Execute tools/compilar_printers44.bat como administrador.'
}

try {
    $service = Get-Service -Name $serviceName -ErrorAction SilentlyContinue
    $serviceExisted = $null -ne $service

    # Compile away from the live path. This avoids PyInstaller deleting an EXE
    # that Windows or the service still has open.
    & $buildScript -OutputDirectory $staging
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $stagedExe)) {
        throw 'A compilação do executável em staging falhou.'
    }

    if ($serviceExisted) {
        $service = Get-Service -Name $serviceName
        if ($service.Status -ne 'Stopped') {
            $serviceProcessId = [int](Get-CimInstance Win32_Service -Filter "Name='$serviceName'").ProcessId
            Stop-Service -Name $serviceName -Force
            (Get-Service -Name $serviceName).WaitForStatus('Stopped', [TimeSpan]::FromSeconds(90))
        }

        # SCM can report Stopped just before the service process releases its
        # executable image. Wait for that exact process to exit before copying.
        if ($serviceProcessId -gt 0) {
            $deadline = (Get-Date).AddSeconds(45)
            while ((Get-Process -Id $serviceProcessId -ErrorAction SilentlyContinue) -and (Get-Date) -lt $deadline) {
                Start-Sleep -Milliseconds 500
            }
            if (Get-Process -Id $serviceProcessId -ErrorAction SilentlyContinue) {
                throw "O serviço parou, mas o processo $serviceProcessId ainda não encerrou. A troca foi cancelada para evitar corromper o executável."
            }
        }
    }

    $backupDirectory = Join-Path $root '.build\recovery'
    New-Item -ItemType Directory -Path $backupDirectory -Force | Out-Null
    if (Test-Path -LiteralPath $exe) {
        Copy-Item -LiteralPath $exe -Destination (Join-Path $backupDirectory 'printers44.previous.exe') -Force
    }
    # Verify the destination is no longer held open before the replacement.
    if (Test-Path -LiteralPath $exe) {
        $fileCheck = [System.IO.File]::Open($exe, [System.IO.FileMode]::Open, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
        $fileCheck.Dispose()
    }
    Copy-Item -LiteralPath $stagedExe -Destination $exe -Force

    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installScript -Root $root -Source $staging -ServiceName $serviceName
    if ($LASTEXITCODE -ne 0) {
        throw "O instalador retornou código de saída $LASTEXITCODE."
    }
    Write-Host 'Atualização concluída; serviço printers ativo.'
}
catch {
    $failure = $_
    Write-Host "FALHA NA ATUALIZAÇÃO: $($failure.Exception.Message)" -ForegroundColor Red
    if (Test-Path -LiteralPath $exe) {
        $holders = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | Where-Object { $_.ExecutablePath -and $_.ExecutablePath -ieq $exe } | Select-Object ProcessId, CommandLine)
        if ($holders.Count -gt 0) {
            Write-Host 'Processos que ainda usam o executável:' -ForegroundColor Yellow
            $holders | Format-Table -AutoSize | Out-Host
        }
    }
    if ($serviceExisted) {
        try {
            $service = Get-Service -Name $serviceName
            if ($service.Status -ne 'Running') {
                Start-Service -Name $serviceName
                (Get-Service -Name $serviceName).WaitForStatus('Running', [TimeSpan]::FromSeconds(90))
                Write-Warning 'O serviço printers foi restaurado após a falha.'
            }
        }
        catch {
            Write-Warning "Não foi possível restaurar printers automaticamente. No PowerShell elevado, execute: Start-Service printers. Detalhe: $($_.Exception.Message)"
        }
    }
    exit 1
}
