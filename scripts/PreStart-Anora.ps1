param(
    [string]$RootDir,
    [switch]$Quiet
)

$ErrorActionPreference = "Stop"

if (-not $RootDir) {
    $scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
    $RootDir = Split-Path -Parent $scriptDir
}

$readmePath = Join-Path $RootDir "README.md"
$anoraPy = Join-Path $RootDir "anora.py"
$certPath = Join-Path $RootDir "data\security\cert.pem"
$keyPath = Join-Path $RootDir "data\security\key.pem"

$hasError = $false

if (-not $Quiet) {
    Write-Host "Running pre-start checks..." -ForegroundColor Cyan
}

if (Test-Path $readmePath) {
    if (-not $Quiet) { Write-Host "[OK] README found: $readmePath" -ForegroundColor DarkGray }
} else {
    Write-Host "[ERROR] Missing README.md at $readmePath" -ForegroundColor Red
    $hasError = $true
}

if (Test-Path $anoraPy) {
    if (-not $Quiet) { Write-Host "[OK] anora.py found" -ForegroundColor DarkGray }
} else {
    Write-Host "[ERROR] Missing anora.py at $anoraPy" -ForegroundColor Red
    $hasError = $true
}

if ((Test-Path $certPath) -and (Test-Path $keyPath)) {
    if (-not $Quiet) { Write-Host "[OK] HTTPS certificate files found" -ForegroundColor DarkGray }
} else {
    Write-Host "[WARN] HTTPS cert/key missing in data/security/. Run scripts/gen_cert.py if needed." -ForegroundColor Yellow
}

$pin = [Environment]::GetEnvironmentVariable("JARVIS_PIN", "Process")
if ([string]::IsNullOrWhiteSpace($pin)) { $pin = [Environment]::GetEnvironmentVariable("JARVIS_PIN", "User") }
if ([string]::IsNullOrWhiteSpace($pin)) { $pin = [Environment]::GetEnvironmentVariable("JARVIS_PIN", "Machine") }
if ([string]::IsNullOrWhiteSpace($pin)) {
    Write-Host "[WARN] JARVIS_PIN is not set. Remote auth token endpoint will be unavailable." -ForegroundColor Yellow
} elseif (-not $Quiet) {
    Write-Host "[OK] JARVIS_PIN is set" -ForegroundColor DarkGray
}

if ($hasError) {
    Write-Host "Pre-start check failed." -ForegroundColor Red
    exit 1
}

if (-not $Quiet) {
    Write-Host "Pre-start check passed." -ForegroundColor Green
}
exit 0
