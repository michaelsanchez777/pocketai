# Removes the login task created by install-autostart.ps1 (does not stop running processes;
# use stop-webhook.ps1 for that).
$taskName = 'PocketAI Webhook'
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
    Write-Host "Removed scheduled task '$taskName'."
} else {
    Write-Host "Scheduled task '$taskName' is not installed."
}
