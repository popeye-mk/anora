# Start-Anora-Debug.ps1
# Debug launcher - runs Anora with a visible console window so output and
# errors are visible in real time. Functionally identical to the normal
# launcher, except it shows the Python console and opens the DEV panel.
#
# Usage:
#   .\Start-Anora-Debug.ps1          # visible console + opens browser with DEV panel
#   .\Start-Anora-Debug.ps1 -NoGui   # visible console only, no browser

param(
    [switch]$NoGui
)

$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$primaryLauncher = Join-Path $scriptDir "Start-Anora.ps1"

if (-not (Test-Path $primaryLauncher)) {
    Write-Host "Primary launcher not found at $primaryLauncher" -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}

try {
    if ($NoGui) {
        & $primaryLauncher
    } else {
        & $primaryLauncher -Gui -Debug
    }
} catch {
    Write-Host ""
    Write-Host "Anora failed to start:" -ForegroundColor Red
    Write-Host $_.Exception.Message -ForegroundColor Yellow
    Write-Host ""
    Read-Host "Press Enter to close"
    exit 1
}


