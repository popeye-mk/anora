param(
	[string]$Destination = "E:\anora",
	[switch]$Mirror,
	[switch]$IncludePyCache
)

$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$sourceRoot = Split-Path -Parent $scriptDir

if (-not (Test-Path $sourceRoot)) {
	Write-Host "Source root not found: $sourceRoot" -ForegroundColor Red
	exit 1
}

$destinationRoot = [System.IO.Path]::GetFullPath($Destination)
$destinationDrive = [System.IO.Path]::GetPathRoot($destinationRoot)

if (-not (Test-Path $destinationDrive)) {
	Write-Host "Destination drive not found: $destinationDrive" -ForegroundColor Red
	exit 1
}

New-Item -ItemType Directory -Path $destinationRoot -Force | Out-Null

$robocopyArgs = @(
	"`"$sourceRoot`"",
	"`"$destinationRoot`"",
	"/E",
	"/COPY:DAT",
	"/DCOPY:DAT",
	"/R:1",
	"/W:1",
	"/NFL",
	"/NDL",
	"/NP"
)

if ($Mirror) {
	$robocopyArgs += "/MIR"
}

$excludeDirs = @()
if (-not $IncludePyCache) {
	$excludeDirs += "__pycache__"
	$excludeDirs += ".pytest_cache"
}

if ($excludeDirs.Count -gt 0) {
	$robocopyArgs += "/XD"
	$robocopyArgs += $excludeDirs
}

Write-Host "Cloning Anora from: $sourceRoot" -ForegroundColor Cyan
Write-Host "Destination: $destinationRoot" -ForegroundColor Cyan

& robocopy @robocopyArgs
$rc = $LASTEXITCODE
$copyHadErrors = $rc -ge 8

if ($copyHadErrors) {
	Write-Host "Robocopy reported copy errors (exit code $rc)." -ForegroundColor Yellow
	Write-Host "Creating USB launcher files anyway." -ForegroundColor Yellow
}

$driveRootPath = $destinationDrive
$launcherCmdPath = Join-Path $driveRootPath "Start-Anora.cmd"
$autorunPath = Join-Path $driveRootPath "autorun.inf"

$launcherCmd = @"
@echo off
setlocal
set ROOT=%~dp0anora
if not exist "%ROOT%\Start-Anora.ps1" (
  echo Anora launcher not found at "%ROOT%\Start-Anora.ps1"
  pause
  exit /b 1
)
powershell -NoProfile -ExecutionPolicy Bypass -File "%ROOT%\Start-Anora.ps1"
"@

$autorunInf = @"
[AutoRun]
open=Start-Anora.cmd
action=Start Anora
label=Anora USB
"@

Set-Content -Path $launcherCmdPath -Value $launcherCmd -Encoding ASCII
Set-Content -Path $autorunPath -Value $autorunInf -Encoding ASCII

Write-Host "" 
Write-Host "Clone completed successfully." -ForegroundColor Green
Write-Host "Project copied to: $destinationRoot" -ForegroundColor Green
Write-Host "USB launcher created: $launcherCmdPath" -ForegroundColor Green
Write-Host "AutoRun hint created: $autorunPath" -ForegroundColor Green
Write-Host "" 
Write-Host "Note: modern Windows blocks true USB auto-run for security." -ForegroundColor Yellow
Write-Host "Use AutoPlay prompt if shown, or double-click Start-Anora.cmd on the USB root." -ForegroundColor Yellow

if ($copyHadErrors) {
	Write-Host "" 
	Write-Host "Copy completed with warnings. Re-run after closing apps that lock files (for example Ollama)." -ForegroundColor Yellow
	exit $rc
}
