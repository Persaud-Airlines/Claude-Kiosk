<#
.SYNOPSIS
  Install or update EduSafe on Windows 10 or 11 Pro. The same command does both, and keeps your data and settings.

  Run from an ELEVATED PowerShell window (right-click Start > Terminal (Admin)):
    cd C:\DeTechtive
    git stash
    git pull
    powershell -ExecutionPolicy Bypass -File deploy\windows\install.ps1

.PARAMETER PublicUrl
  The public HTTPS address kiosks and staff use (your Cloudflare Tunnel hostname). Used on the first install.
.PARAMETER PostgresUrl
  Optional, first install only: postgresql+asyncpg://user:password@host:5432/detechtive. Omit to use SQLite.
.PARAMETER ReplaceTunnel
  Replace the Cloudflare Tunnel service with a new token. Without it, an existing service is left alone.
.PARAMETER SkipTunnel
  Do not touch or ask about the tunnel.
#>
param(
    [string]$PublicUrl = "https://edu.detechtive.ca",
    [string]$PostgresUrl = "",
    [switch]$ReplaceTunnel,
    [switch]$SkipTunnel
)

. (Join-Path $PSScriptRoot "common.ps1")

function Write-Step($text) { Write-Host "`n==> $text" -ForegroundColor Cyan }
function Write-Warn($text) { Write-Host "    WARNING: $text" -ForegroundColor Yellow }

if (-not (Test-IsAdministrator)) {
    throw "Run this script from an elevated (Administrator) PowerShell window."
}

$root = Get-RepoRoot
$backend = Join-Path $root "backend"
$frontend = Join-Path $root "frontend"
$isUpdate = Test-Path (Join-Path $backend ".env")
$newVersion = (Select-String -Path (Join-Path $backend "app\main.py") -Pattern '^VERSION = "(.+)"').Matches[0].Groups[1].Value
Write-Host $(if ($isUpdate) { "Updating EduSafe to version $newVersion" } else { "Installing EduSafe version $newVersion" }) -ForegroundColor Cyan

if ($isUpdate -and ($PSBoundParameters.ContainsKey("PostgresUrl") -or $PSBoundParameters.ContainsKey("PublicUrl"))) {
    Write-Warn "-PublicUrl and -PostgresUrl only count for the first installation. This PC keeps the settings in backend\.env."
}

Write-Step "Checking prerequisites"
$python = Get-PythonExe
Write-Host "    Python: $python"
if ($python -match "\\Users\\") {
    throw ("Python is installed only for your user account ($python). The server runs as SYSTEM and cannot use " +
           "that copy. Uninstall it and reinstall Python 3.12 with 'Install for all users'.")
}
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    throw "Node.js 20+ is required (for building the portal). Install the LTS version from https://nodejs.org/"
}
Write-Host "    Node.js: $(node --version)"
if (-not (Get-Command tesseract -ErrorAction SilentlyContinue) -and -not (Test-Path "C:\Program Files\Tesseract-OCR\tesseract.exe")) {
    Write-Warn "Tesseract OCR not found. Kiosks cannot read student cards until it is installed:"
    Write-Warn "  https://github.com/UB-Mannheim/tesseract/wiki (tick 'Additional language data' for French and Spanish)"
}
if ($root -notlike "C:\*") { Write-Warn "The program is not on C:. Consider moving it to C:\DeTechtive." }

Write-Step "Checking disk encryption (student data must be encrypted at rest)"
try {
    $bl = Get-BitLockerVolume -MountPoint $env:SystemDrive -ErrorAction Stop
    if ($bl.ProtectionStatus -eq "On") { Write-Host "    BitLocker is on for $($env:SystemDrive)" }
    else { Write-Warn "BitLocker is OFF. Turn it on: Control Panel > BitLocker Drive Encryption." }
} catch {
    Write-Warn "Could not read the BitLocker status. Confirm that $($env:SystemDrive) is encrypted."
}

# ---- 1. Everything slow or able to fail happens first, while a running server keeps serving the kiosks.
Write-Step "Downloading the Python packages"
$venvPython = Initialize-Venv -BackendDir $backend
$wheels = Join-Path $backend ".wheels"
if (Test-Path $wheels) { Remove-Item -Recurse -Force $wheels }
& $venvPython -m pip download --quiet --disable-pip-version-check -d $wheels -r (Join-Path $backend "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "The Python packages could not be downloaded. Nothing was changed. Check the internet connection and try again." }

Write-Step "Building the portal"
Push-Location $frontend
try {
    npm ci --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw "npm ci failed. The installed version was not changed." }
    npm run build -- --outDir dist-next --emptyOutDir
    if ($LASTEXITCODE -ne 0) { throw "The portal could not be built. The installed version was not changed." }
} finally { Pop-Location }

# Without these packages no server has ever run from this folder: a new PC that got its saved .env, or a first attempt that
# was interrupted. There is nothing to back up then, and nothing to do it with.
& $venvPython -c "import importlib.util as u, sys; sys.exit(0 if u.find_spec('sqlalchemy') and u.find_spec('pydantic_settings') else 1)"
$hasRun = $LASTEXITCODE -eq 0
if ($isUpdate -and $hasRun) {
    Write-Step "Backing up the database"
    Push-Location $backend
    & $venvPython scripts\backup.py
    $backupOk = $LASTEXITCODE -in 0, 2  # 2: saved, but the second copy (BACKUP_COPY_DIR) failed
    Pop-Location
    if (-not $backupOk) { throw "The backup failed, so nothing was changed. Free some disk space and run this again." }
}

# ---- 2. Short stop: switch over, start.
Write-Step "Switching to version $newVersion"
Stop-DtServer
New-Item -ItemType Directory -Force -Path (Join-Path $backend "data"), (Join-Path $backend "logs"), (Join-Path $backend "backups") | Out-Null
& $venvPython -m pip install --quiet --disable-pip-version-check --no-index --find-links $wheels -r (Join-Path $backend "requirements.txt")
if ($LASTEXITCODE -ne 0) { throw "The Python packages could not be installed. The server is stopped; run this script again." }
Remove-Item -Recurse -Force $wheels

if (-not $isUpdate) {
    $initArgs = @("--production", "--public-url", $PublicUrl)
    if ($PostgresUrl) { $initArgs += @("--postgres-url", $PostgresUrl) }
    Push-Location $backend
    & $venvPython scripts\init_env.py @initArgs
    $envOk = $LASTEXITCODE -eq 0
    Pop-Location
    if (-not $envOk) { throw "backend\.env could not be created." }
}

$dist = Join-Path $frontend "dist"
if (Test-Path $dist) { Remove-Item -Recurse -Force $dist }
Move-Item (Join-Path $frontend "dist-next") $dist

# Folders on C: can normally be changed by every user of the PC, and the server runs with system rights.
$me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value
icacls $root /inheritance:r /grant:r "*S-1-5-18:(OI)(CI)F" "*S-1-5-32-544:(OI)(CI)F" "*${me}:(OI)(CI)F" /Q | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Warn "Could not restrict access to $root. Other users of this PC may be able to read it." }

Write-Step "Registering the server and the nightly backup"
powercfg /change standby-timeout-ac 0 | Out-Null
powercfg /change hibernate-timeout-ac 0 | Out-Null
$principal = New-ScheduledTaskPrincipal -UserId "NT AUTHORITY\SYSTEM" -LogonType ServiceAccount -RunLevel Highest
$run = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File"
Register-ScheduledTask -TaskName $ServerTask -Force -Principal $principal `
    -Action (New-ScheduledTaskAction -Execute "powershell.exe" -Argument "$run `"$(Join-Path $PSScriptRoot 'start-server.ps1')`"") `
    -Trigger (New-ScheduledTaskTrigger -AtStartup) `
    -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit (New-TimeSpan -Seconds 0)) | Out-Null
Register-ScheduledTask -TaskName $BackupTask -Force -Principal $principal `
    -Action (New-ScheduledTaskAction -Execute "powershell.exe" -Argument "$run `"$(Join-Path $PSScriptRoot 'backup.ps1')`"") `
    -Trigger (New-ScheduledTaskTrigger -Daily -At "02:15") `
    -Settings (New-ScheduledTaskSettingsSet -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Hours 2)) | Out-Null

Write-Step "Starting the server"
$answer = Start-DtServer
if ($answer -eq $newVersion) {
    Write-Host "    Version $answer is running on 127.0.0.1:$ServerPort" -ForegroundColor Green
} else {
    Show-DtServerLog
    if ($answer) { throw "Version $answer answered instead of $newVersion. Restart the PC and run this script again." }
    throw "The server did not start. Send the lines above to support. Your data is safe: a backup is in $backend\backups"
}

# ---- 3. The tunnel. An existing service keeps its token.
$service = Get-Service cloudflared -ErrorAction SilentlyContinue
if (-not $SkipTunnel) {
    Write-Step "Cloudflare Tunnel"
    if ($service -and -not $ReplaceTunnel) {
        if ($service.Status -ne "Running") { Start-Service cloudflared }
        Write-Host "    Already installed and left as it is. (To use a different token: add -ReplaceTunnel)"
    } else {
        $cf = Get-Command cloudflared -ErrorAction SilentlyContinue
        $exe = if ($cf) { $cf.Source } else { "C:\Program Files (x86)\cloudflared\cloudflared.exe" }
        if (-not (Test-Path $exe)) {
            Write-Warn "cloudflared is not installed. Get cloudflared-windows-amd64.msi from"
            Write-Warn "  https://github.com/cloudflare/cloudflared/releases and run this script again."
        } else {
            $secure = Read-Host "Paste the tunnel token from the Cloudflare dashboard (leave blank to skip)" -AsSecureString
            $token = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure))
            if ($token) {
                if ($service) { & $exe service uninstall }
                & $exe service install $token
                if ($LASTEXITCODE -ne 0) { Write-Warn "The tunnel service could not be installed. Check the token and run this again with -ReplaceTunnel." }
            } else { Write-Host "    Skipped." }
            $token = $null
        }
    }
    $url = (Select-String -Path (Join-Path $backend ".env") -Pattern '^PUBLIC_BASE_URL=(\S+)').Matches[0].Groups[1].Value
    $reached = $false
    for ($i = 0; $i -lt 10 -and -not $reached; $i++) {
        try { $reached = (Invoke-RestMethod -Uri "$url/api/health" -TimeoutSec 10).status -eq "ok" } catch { Start-Sleep -Seconds 3 }
    }
    if ($reached) { Write-Host "    $url reaches this server" -ForegroundColor Green }
    else { Write-Warn "$url does not reach this server yet. Check the tunnel in the Cloudflare dashboard." }
}

Write-Step "Done"
Write-Host "  Portal:    http://127.0.0.1:$ServerPort/app on this PC, and /app on your public address"
$first = Join-Path $backend "data\INITIAL_ADMIN_PASSWORD.txt"
if (Test-Path $first) {
    Write-Host "  First sign-in: open $first"
    Write-Host "             Change the password, turn on two-factor sign-in, then DELETE that file."
}
Write-Host "  Locked out:    cd $backend; .\.venv\Scripts\python scripts\operator_access.py"
Write-Host "  Card payments: cd $backend; .\.venv\Scripts\python scripts\stripe_setup.py"
Write-Host "  Logs, backups: $backend\logs, $backend\backups (every night at 02:15)"
Write-Host "  Update later:  cd $root; git stash; git pull; then run this script again"
