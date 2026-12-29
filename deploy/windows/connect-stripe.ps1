<#
.SYNOPSIS
  Connect EduSafe to your Stripe account. Run from an ELEVATED PowerShell window:

    powershell -ExecutionPolicy Bypass -File deploy\windows\connect-stripe.ps1

  Asks for your Stripe secret key (it stays on this PC), sets up the prices and notifications in Stripe, restarts the server
  and checks the connection. Safe to run again.

.PARAMETER Check
  Only check the connection. Changes nothing.
#>
param([switch]$Check)

. (Join-Path $PSScriptRoot "common.ps1")
if (-not (Test-IsAdministrator)) { throw "Run this script from an elevated (Administrator) PowerShell window." }

$backend = Join-Path (Get-RepoRoot) "backend"
$python = Join-Path $backend ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Run deploy\windows\install.ps1 first, then this script." }

Push-Location $backend
try {
    if (-not $Check) {
        & $python scripts\stripe_setup.py
        if ($LASTEXITCODE -ne 0) { throw "Stripe is not connected. The server keeps running as before." }
        Stop-DtServer
        if (-not (Start-DtServer)) { Show-DtServerLog; throw "The server did not start." }
    }
    Write-Host "`nChecking the connection:"
    & $python scripts\stripe_setup.py --check
    if ($LASTEXITCODE -ne 0) { throw "The connection is not complete yet. See the lines above." }
} finally { Pop-Location }
