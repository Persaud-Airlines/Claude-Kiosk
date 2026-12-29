# Restarts the server, for example after changing backend\.env. Run from an elevated PowerShell window.
. (Join-Path $PSScriptRoot "common.ps1")
if (-not (Test-IsAdministrator)) { throw "Run this script from an elevated (Administrator) PowerShell window." }
Stop-DtServer
$version = Start-DtServer
if (-not $version) { Show-DtServerLog; throw "The server did not start." }
Write-Host "EduSafe $version is running." -ForegroundColor Green
