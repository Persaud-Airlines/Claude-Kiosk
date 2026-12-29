<#
.SYNOPSIS
  Put a backup back. Run from an ELEVATED PowerShell window.

    powershell -ExecutionPolicy Bypass -File deploy\windows\restore.ps1                 # lists the backups
    powershell -ExecutionPolicy Bypass -File deploy\windows\restore.ps1 -File E:\EduSafe\detechtive-20270115-021500.db.gz

  The backup is checked first, and the current data is saved before it is replaced.
#>
param([string]$File = "")

. (Join-Path $PSScriptRoot "common.ps1")
if (-not (Test-IsAdministrator)) { throw "Run this script from an elevated (Administrator) PowerShell window." }

$backend = Join-Path (Get-RepoRoot) "backend"
$python = Join-Path $backend ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Run deploy\windows\install.ps1 first, then this script." }
if ($File -and (Test-Path $File)) { $File = (Resolve-Path $File).Path }

Push-Location $backend
try {
    if (-not $File) { & $python scripts\restore.py; return }
    Stop-DtServer
    & $python scripts\restore.py $File
    $restored = $LASTEXITCODE -eq 0
} finally { Pop-Location }

$version = Start-DtServer  # also after a refused backup: the kiosks need their server
if (-not $version) { Show-DtServerLog; throw "The server did not start." }
if (-not $restored) { throw "Nothing was restored. EduSafe $version is running with the same data as before." }
Write-Host "EduSafe $version is running with the restored data. Kiosks reconnect by themselves." -ForegroundColor Green
