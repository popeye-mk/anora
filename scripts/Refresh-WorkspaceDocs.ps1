$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$rootDir = Split-Path -Parent $scriptDir
$readmePath = Join-Path $rootDir "README.md"
$structurePath = Join-Path $rootDir "docs\PROJECT-STRUCTURE.txt"

if (-not (Test-Path $readmePath)) {
    Write-Host "README.md not found: $readmePath" -ForegroundColor Red
    exit 1
}

$today = Get-Date -Format "yyyy-MM-dd"
$readme = Get-Content $readmePath -Raw
$updated = [Regex]::Replace($readme, "Last refreshed:\s*\d{4}-\d{2}-\d{2}", "Last refreshed: $today")
Set-Content -Path $readmePath -Value $updated -Encoding UTF8

if (Test-Path $structurePath) {
    $stamp = "Refreshed on: $today"
    $structure = Get-Content $structurePath -Raw
    if ($structure -match "Refreshed on:") {
        $structure = [Regex]::Replace($structure, "Refreshed on:\s*\d{4}-\d{2}-\d{2}", $stamp)
    } else {
        $structure += "`r`n$stamp`r`n"
    }
    Set-Content -Path $structurePath -Value $structure -Encoding UTF8
}

Write-Host "Workspace docs refreshed:" -ForegroundColor Green
Write-Host "- $readmePath"
if (Test-Path $structurePath) {
    Write-Host "- $structurePath"
}
