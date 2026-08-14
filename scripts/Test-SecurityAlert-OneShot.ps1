param(
    [int]$HoldSeconds = 20
)

$ErrorActionPreference = "Stop"

$repoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $repoRoot

$auditLog = Join-Path $repoRoot "data\logs\anora_audit.log"
if (-not (Test-Path $auditLog)) {
    throw "Audit log not found: $auditLog"
}

$venvPython = Join-Path $repoRoot ".venv\Scripts\python.exe"
if (Test-Path $venvPython) {
    $pythonExe = $venvPython
} else {
    $pythonCmd = Get-Command python -ErrorAction SilentlyContinue
    if (-not $pythonCmd) {
        throw "No Python executable found. Activate .venv or install Python on PATH."
    }
    $pythonExe = $pythonCmd.Source
}

$beforeCount = (Get-Content $auditLog).Count

# Keep stdin open briefly so the async sender has time to write sent/failed audit events.
& { "test security alert"; Start-Sleep -Seconds $HoldSeconds } | & $pythonExe ".\anora.py"

$afterLines = Get-Content $auditLog
if ($afterLines.Count -gt $beforeCount) {
    $newLines = $afterLines[$beforeCount..($afterLines.Count - 1)]
} else {
    $newLines = @()
}

$eventRegex = "security_test_alert_dispatched|security_email_sent|security_email_failed|security_email_not_configured|security_test_alert_cooldown_blocked|security_test_alert_dispatch_error"
$compiledRegex = [System.Text.RegularExpressions.Regex]::new($eventRegex)
[array]$foundEvents = @($newLines | Where-Object { $compiledRegex.IsMatch($_) })

Write-Host "--- Security Test Events (this run) ---"
if ($foundEvents.Count -gt 0) {
    $foundEvents
} else {
    Write-Host "No matching security test events were written in this run."
}
