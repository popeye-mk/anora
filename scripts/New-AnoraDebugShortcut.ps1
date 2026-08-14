# New-AnoraDebugShortcut.ps1
# Run this once to create a desktop shortcut that launches Anora in
# debug mode (visible console + browser with DEV panel).
# Functionally identical to the normal launcher.
#
# The existing normal Anora shortcut is NOT touched.
#
# Usage:
#   .\New-AnoraDebugShortcut.ps1

$ErrorActionPreference = "Stop"

$scriptDir     = Split-Path -Parent $MyInvocation.MyCommand.Path
$rootDir       = Split-Path -Parent $scriptDir
$debugLauncher = Join-Path $scriptDir "Start-Anora-Debug.ps1"

if (-not (Test-Path $debugLauncher)) {
    Write-Host "Debug launcher not found at: $debugLauncher" -ForegroundColor Red
    Write-Host "Make sure scripts\Start-Anora-Debug.ps1 exists." -ForegroundColor Yellow
    Read-Host "Press Enter to exit"
    exit 1
}

# Find powershell.exe (prefer Windows PowerShell 5 for shortcut compatibility)
$psExe = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
if (-not (Test-Path $psExe)) {
    $psCmd = Get-Command powershell -ErrorAction SilentlyContinue
    if ($psCmd) {
        $psExe = $psCmd.Source
    }
}
if (-not $psExe) {
    Write-Host "Could not locate powershell.exe." -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}

$shortcutArgs = "-NoProfile -ExecutionPolicy Bypass -File `"$debugLauncher`""

$desktopPath   = [System.Environment]::GetFolderPath("Desktop")
$shortcutPath  = Join-Path $desktopPath "Anora Debug.lnk"

$wshell   = New-Object -ComObject WScript.Shell
$shortcut = $wshell.CreateShortcut($shortcutPath)

$shortcut.TargetPath       = $psExe
$shortcut.Arguments        = $shortcutArgs
$shortcut.WorkingDirectory = $rootDir
$shortcut.Description      = "Anora Belgium Console - Debug Mode"
$shortcut.IconLocation     = "$rootDir\assets\anora_new.ico,0"
$shortcut.WindowStyle      = 1   # Normal window

$shortcut.Save()

Write-Host ""
Write-Host "  Debug shortcut created:" -ForegroundColor Green
Write-Host "  $shortcutPath" -ForegroundColor Cyan
Write-Host ""
Write-Host "  - Launches with full console output visible" -ForegroundColor DarkGray
Write-Host "  - DEV panel available in the web UI (DEV button)" -ForegroundColor DarkGray
Write-Host "  - Same Anora features as the normal shortcut" -ForegroundColor DarkGray
Write-Host "  - Normal 'Anora' shortcut is unchanged" -ForegroundColor DarkGray
Write-Host ""
Read-Host "Press Enter to close"


