# Stops the Pocket webhook receiver and its ngrok tunnel.
$procs = @(Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
        Where-Object { $_.CommandLine -like '*pocket_export.webhook*' }) +
    @(Get-CimInstance Win32_Process -Filter "Name='ngrok.exe'" |
        Where-Object { $_.CommandLine -like '* http *--url=*' })
if (-not $procs) { Write-Host 'Nothing running.'; exit 0 }
foreach ($p in $procs) {
    Stop-Process -Id $p.ProcessId -Force -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Stopped $($p.Name) (PID $($p.ProcessId))"
}
