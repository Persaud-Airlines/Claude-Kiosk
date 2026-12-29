# Started by the "DE-TECH-TIVE Server" scheduled task at boot (and restarted by Task Scheduler if it exits).
# Each start writes backend\logs\server-<time>-error.log (messages and errors). Requests are not logged one by one:
# kiosks send thousands a day, and the addresses of staff do not belong in a log file.
. (Join-Path $PSScriptRoot "common.ps1")

$backend = Join-Path (Get-RepoRoot) "backend"
$logs = Join-Path $backend "logs"
New-Item -ItemType Directory -Force -Path $logs, (Join-Path $backend "data") | Out-Null
Get-ChildItem $logs -File | Where-Object { $_.LastWriteTime -lt (Get-Date).AddDays(-30) } | Remove-Item -Force -ErrorAction SilentlyContinue

$python = Join-Path $backend ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { throw "Virtual environment missing. Run deploy\windows\install.ps1 first." }

$stamp = Get-Date -Format "yyyyMMdd-HHmmss"
$uvicorn = @("-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", "$ServerPort", "--workers", "1",
             "--proxy-headers", "--forwarded-allow-ips", "127.0.0.1", "--no-access-log")
$proc = Start-Process -FilePath $python -ArgumentList $uvicorn -WorkingDirectory $backend -NoNewWindow -Wait -PassThru `
    -RedirectStandardOutput (Join-Path $logs "server-$stamp.log") -RedirectStandardError (Join-Path $logs "server-$stamp-error.log")
exit $proc.ExitCode
