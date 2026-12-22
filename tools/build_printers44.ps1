# Build reprodutivel do printers44.exe (Fase 6 do roadmap 4.5).
#
# - Assert Python 3.12.x 64-bit (o lock e win_amd64/cp312).
# - Venv de build isolada em .build\venv; dependencias somente do
#   tools\requirements-lock.txt com --require-hashes --only-binary.
# - Suite de testes roda ANTES de compilar; falha aborta o build.
# - Versao/commit/data/python carimbados em printers44\version.py so
#   durante o PyInstaller e restaurados no finally (mesmo em falha).
# - Bundle a partir de tools\printers44.spec (assets via
#   printers44.asset_manifest: web/ + printers44/seeds/).
# - Saida: printers44.exe + printers44.exe.sha256 + build-info.json.
#   Assinatura de codigo: pendente [D] (sem certificado); o hash
#   publicado ao lado do exe e a conferencia disponivel hoje.
# - Log completo de cada etapa em .build\logs\build-<carimbo>.log.
#
# Uso: .\tools\build_printers44.ps1 [-OutputDirectory <pasta>] [-Python <exe>]
param(
    [string]$OutputDirectory,
    [string]$Python = 'python'
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
Set-Location $root
if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    $OutputDirectory = Join-Path $root '.build\deployment'
}
$OutputDirectory = [System.IO.Path]::GetFullPath($OutputDirectory)
$buildDir = Join-Path $root '.build'
$venvDir = Join-Path $buildDir 'venv'
$venvPython = Join-Path $venvDir 'Scripts\python.exe'
$logDir = Join-Path $buildDir 'logs'
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$logFile = Join-Path $logDir "build-$stamp.log"
New-Item -ItemType Directory -Path $OutputDirectory, $logDir -Force | Out-Null

function Write-Log([string]$message) {
    Write-Host $message
    Add-Content -LiteralPath $logFile -Value $message -Encoding UTF8
}

function Invoke-Native([string]$label, [string]$filePath, [string[]]$arguments) {
    Write-Log "== $label =="
    Write-Log ("> $filePath " + ($arguments -join ' '))
    # EAP Continue so na chamada nativa: stderr de pip/unittest/PyInstaller
    # nao pode virar erro terminante antes de lermos o codigo de saida.
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $filePath @arguments 2>&1 | ForEach-Object {
            $line = [string]$_
            Write-Host $line
            Add-Content -LiteralPath $logFile -Value $line -Encoding UTF8
        }
        $code = $LASTEXITCODE
    }
    finally { $ErrorActionPreference = $previous }
    if ($code -ne 0) { throw "$label falhou (codigo $code). Log: $logFile" }
}

function Get-PythonInfo([string]$pythonExe) {
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $out = & $pythonExe -c "import struct,sys;print('.'.join(map(str,sys.version_info[:3])));print(struct.calcsize('P')*8)" 2>$null
        $code = $LASTEXITCODE
    }
    finally { $ErrorActionPreference = $previous }
    if ($code -ne 0 -or @($out).Count -lt 2) { return $null }
    return @{ Version = [string]$out[0]; Bits = [int]$out[1] }
}

function Assert-Python312([string]$pythonExe, [string]$label) {
    $info = Get-PythonInfo $pythonExe
    if ($null -eq $info) { throw "Nao foi possivel executar $label ($pythonExe)." }
    if ($info.Version -notmatch '^3\.12\.' -or $info.Bits -ne 64) {
        throw "Build exige Python 3.12.x 64-bit; $label e $($info.Version) $($info.Bits)-bit. Instale o 3.12 amd64, passe -Python <caminho> ou apague .build\venv para recriar."
    }
    return $info.Version
}

$versionFile = Join-Path $root 'printers44\version.py'
$versionBackup = $null
try {
    Write-Log "Build Printers iniciado em $stamp (log: $logFile)"
    $pythonVersion = Assert-Python312 $Python 'o Python do sistema'
    Write-Log "Python do sistema: $pythonVersion 64-bit"

    if (-not (Test-Path -LiteralPath $venvPython)) {
        Invoke-Native 'Criar venv de build' $Python @('-m', 'venv', $venvDir)
    }
    $venvVersion = Assert-Python312 $venvPython 'a venv de build (.build\venv)'
    Write-Log "Venv de build: $venvVersion ($venvPython)"

    $lockFile = Join-Path $root 'tools\requirements-lock.txt'
    Invoke-Native 'Instalar dependencias do lock (hashes)' $venvPython @(
        '-m', 'pip', 'install', '--disable-pip-version-check',
        '--require-hashes', '--only-binary=:all:', '-r', $lockFile)

    Invoke-Native 'Conferir manifesto de assets' $venvPython @(
        '-m', 'printers44.asset_manifest')

    # Testes antes de compilar: exe so sai de suite verde.
    Invoke-Native 'Rodar suite de testes' $venvPython @(
        '-m', 'unittest', 'discover', '-s', 'tests', '-v')

    # Carimbo de build: commit (com -dirty se a arvore tiver alteracoes),
    # data UTC e versao do Python. Sem git, commit=unknown com aviso:
    # copia sem repositorio ainda compila, mas o /api/health denuncia.
    $commit = 'unknown'
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $gitOut = & git -C $root rev-parse --short=12 HEAD 2>$null
        if ($LASTEXITCODE -eq 0 -and $gitOut) {
            $commit = [string]$gitOut
            $dirty = & git -C $root status --porcelain 2>$null
            if ($dirty) { $commit = "$commit-dirty" }
        }
    }
    finally { $ErrorActionPreference = $previous }
    if ($commit -eq 'unknown') {
        Write-Log 'AVISO: commit nao identificado (sem git/repositorio); build carimbado como unknown.'
    }
    $buildDate = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
    $versionText = [System.IO.File]::ReadAllText($versionFile)
    $appVersion = [regex]::Match($versionText, 'APP_VERSION\s*=\s*"([^"]+)"').Groups[1].Value
    if (-not $appVersion) { throw "APP_VERSION nao encontrado em $versionFile." }
    $versionBackup = [System.IO.File]::ReadAllBytes($versionFile)
    $stamped = $versionText `
        -replace 'BUILD_COMMIT\s*=\s*"[^"]*"', "BUILD_COMMIT = `"$commit`"" `
        -replace 'BUILD_DATE\s*=\s*"[^"]*"', "BUILD_DATE = `"$buildDate`"" `
        -replace 'BUILD_PYTHON\s*=\s*"[^"]*"', "BUILD_PYTHON = `"$venvVersion`""
    [System.IO.File]::WriteAllText($versionFile, $stamped,
        (New-Object System.Text.UTF8Encoding($false)))
    Write-Log "Carimbo: versao $appVersion, commit $commit, data $buildDate, Python $venvVersion"

    $specFile = Join-Path $root 'tools\printers44.spec'
    Invoke-Native 'Compilar com PyInstaller (spec)' $venvPython @(
        '-m', 'PyInstaller', '--noconfirm', '--clean',
        '--distpath', $OutputDirectory,
        '--workpath', (Join-Path $buildDir 'pyinstaller'),
        $specFile)

    $exe = Join-Path $OutputDirectory 'printers44.exe'
    if (-not (Test-Path -LiteralPath $exe)) {
        throw "PyInstaller terminou sem gerar $exe. Log: $logFile"
    }
    $exeHash = (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
    $lockHash = (Get-FileHash -LiteralPath $lockFile -Algorithm SHA256).Hash.ToLowerInvariant()
    # Formato sha256sum: "<hash>  <arquivo>", conferivel com Get-FileHash
    # ou sha256sum -c. Assinatura de codigo continua pendente [D].
    [System.IO.File]::WriteAllText("$exe.sha256", "$exeHash  printers44.exe`n",
        (New-Object System.Text.UTF8Encoding($false)))
    $buildInfo = [ordered]@{
        version = $appVersion
        commit = $commit
        buildDate = $buildDate
        buildPython = $venvVersion
        exeSha256 = $exeHash
        requirementsLockSha256 = $lockHash
        codeSigning = 'pendente [D]: sem certificado; conferir pelo SHA256'
    }
    [System.IO.File]::WriteAllText((Join-Path $OutputDirectory 'build-info.json'),
        (($buildInfo | ConvertTo-Json) + "`n"),
        (New-Object System.Text.UTF8Encoding($false)))
    Write-Log "Executavel criado em $exe"
    Write-Log "SHA256: $exeHash (arquivo $exe.sha256)"
    Write-Log "Build concluido. Log completo: $logFile"
}
finally {
    if ($null -ne $versionBackup) {
        [System.IO.File]::WriteAllBytes($versionFile, $versionBackup)
    }
}
