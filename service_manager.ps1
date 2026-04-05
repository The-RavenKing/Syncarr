$action = $args[0]
$serviceName = "Syncarr"
$nssmPath = "$PSScriptRoot\tools\nssm.exe"

if ($action -eq "install") {
    # Check if nssm exists
    if (-not (Test-Path $nssmPath)) {
        Write-Host "Error: nssm.exe not found in tools folder." -ForegroundColor Red
        return
    }

    # Detect Python
    $pythonPath = where.exe python.exe | Select-Object -First 1
    if (-not $pythonPath) {
        Write-Host "Error: Python not found in PATH." -ForegroundColor Red
        return
    }

    # Install Service
    & $nssmPath install $serviceName $pythonPath "$PSScriptRoot\web_app.py"
    & $nssmPath set $serviceName AppDirectory "$PSScriptRoot"
    & $nssmPath set $serviceName DisplayName "Syncarr Media Orchestrator"
    & $nssmPath set $serviceName Description "Synchronizes media instances (Radarr, Sonarr, Lidarr)"
    & $nssmPath start $serviceName
    Write-Host "Syncarr service installed and started." -ForegroundColor Green
}
elseif ($action -eq "uninstall") {
    & $nssmPath stop $serviceName
    & $nssmPath remove $serviceName confirm
    Write-Host "Syncarr service removed." -ForegroundColor Yellow
}
else {
    Write-Host "Usage: .\service_manager.ps1 [install|uninstall]"
}
