$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$exe = Join-Path $root 'printers44.exe'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [Security.Principal.WindowsPrincipal]::new($identity)
if (-not $principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Execute este script como administrador para remover o serviço.' }
$service = Get-Service printers -ErrorAction SilentlyContinue
if ($service) {
    if ($service.Status -ne 'Stopped') { Stop-Service printers -Force; (Get-Service printers).WaitForStatus('Stopped', [TimeSpan]::FromSeconds(45)) }
    & $exe --remove-service
    if ($LASTEXITCODE -ne 0) { throw 'Falha ao remover o serviço printers.' }
}
Write-Host 'Serviço printers removido.'
