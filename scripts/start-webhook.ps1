# Starts the ngrok tunnel and the Pocket webhook receiver in the background.
# Settings come from .env: NGROK_DOMAIN (required), POCKET_WEBHOOK_PORT (default 8787),
# POCKET_NOTES_DIR (the receiver waits for its drive, e.g. Google Drive G:, to be mounted).

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$logs = Join-Path $root 'logs'
New-Item -ItemType Directory -Force $logs | Out-Null
$launchLog = Join-Path $logs 'start-webhook.log'
function Write-Log($msg) { "$(Get-Date -Format s) $msg" | Add-Content -Path $launchLog -Encoding utf8; Write-Host $msg }

# --- read .env -----------------------------------------------------------
$envFile = Join-Path $root '.env'
$settings = @{}
if (Test-Path $envFile) {
    foreach ($line in Get-Content $envFile) {
        if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$') {
            $settings[$Matches[1]] = $Matches[2].Trim().Trim('"')
        }
    }
}
$domain = $settings['NGROK_DOMAIN']
$port = if ($settings['POCKET_WEBHOOK_PORT']) { $settings['POCKET_WEBHOOK_PORT'] } else { '8787' }
if (-not $domain) { Write-Log 'NGROK_DOMAIN is not set in .env'; exit 1 }

$ngrok = (Get-Command ngrok -ErrorAction SilentlyContinue).Source
if (-not $ngrok) { Write-Log 'ngrok is not installed (winget install ngrok.ngrok)'; exit 1 }
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { Write-Log "Python venv not found at $python"; exit 1 }

# --- wait for the notes drive (Google Drive mounts a little after login) ---
$notesDir = $settings['POCKET_NOTES_DIR']
if ($notesDir) {
    $drive = [System.IO.Path]::GetPathRoot($notesDir)
    for ($i = 0; $i -lt 60 -and $drive -and -not (Test-Path $drive); $i++) { Start-Sleep -Seconds 5 }
    if ($drive -and -not (Test-Path $drive)) { Write-Log "Drive $drive not mounted yet; the receiver will retry." }
}

# --- start the receiver (once) --------------------------------------------
$receiver = Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
    Where-Object { $_.CommandLine -like '*pocket_export.webhook*' }
if ($receiver) {
    Write-Log "Receiver already running (PID $($receiver.ProcessId -join ','))"
} else {
    $p = Start-Process -FilePath $python -ArgumentList '-m', 'pocket_export.webhook', '--port', $port `
        -WorkingDirectory $root -WindowStyle Hidden -PassThru `
        -RedirectStandardError (Join-Path $logs 'webhook-console.log') `
        -RedirectStandardOutput (Join-Path $logs 'webhook-stdout.log')
    Write-Log "Started receiver on port $port (PID $($p.Id))"
}

# --- start the tunnel (once) ----------------------------------------------
$tunnel = Get-CimInstance Win32_Process -Filter "Name='ngrok.exe'" |
    Where-Object { $_.CommandLine -like "*$domain*" }
if ($tunnel) {
    Write-Log "ngrok already running (PID $($tunnel.ProcessId -join ','))"
} else {
    $t = Start-Process -FilePath $ngrok -ArgumentList 'http', "--url=$domain", $port, '--log=stdout' `
        -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $logs 'ngrok.log') `
        -RedirectStandardError (Join-Path $logs 'ngrok-err.log')
    Write-Log "Started ngrok https://$domain -> localhost:$port (PID $($t.Id))"
}
Write-Log "Webhook URL: https://$domain/pocket-webhook"
