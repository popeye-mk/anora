$ErrorActionPreference = "Stop"

$rootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$primaryLauncher = Join-Path $rootDir "scripts\Start-Anora.ps1"

if (-not (Test-Path $primaryLauncher)) {
    Write-Host "Primary launcher not found at $primaryLauncher" -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}

try {
    & $primaryLauncher -Gui
} catch {
    Write-Host ""
    Write-Host "Anora failed to start:" -ForegroundColor Red
    Write-Host $_.Exception.Message -ForegroundColor Yellow
    Write-Host ""
    Read-Host "Press Enter to close"
    exit 1
}
