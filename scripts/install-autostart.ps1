# Registers a per-user scheduled task that starts the webhook receiver + ngrok at login.
# No administrator rights needed. Undo with uninstall-autostart.ps1.
param([switch]$StartNow)

$taskName = 'PocketAI Webhook'
$script = Join-Path $PSScriptRoot 'start-webhook.ps1'
$action = New-ScheduledTaskAction -Execute 'powershell.exe' `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`"" `
    -WorkingDirectory (Split-Path -Parent $PSScriptRoot)
$trigger = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable

Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings `
    -Description 'Starts the Pocket webhook receiver and ngrok tunnel (E:\CodeRepo\PocketAI).' `
    -Force | Out-Null
Write-Host "Registered scheduled task '$taskName' (runs at login)."

if ($StartNow) {
    Start-ScheduledTask -TaskName $taskName
    Write-Host 'Started it now.'
}
