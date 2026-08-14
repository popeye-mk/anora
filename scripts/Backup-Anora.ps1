<#
    Backup-Anora.ps1  —  Local, offline backup for the Anora repo.

    What it does:
      1. Commits any pending changes (timestamped message).
      2. Creates a single-file snapshot of the ENTIRE repo history
         (all commits + tags) as a .bundle in .\backups\.
      3. Verifies the bundle is complete.
      4. Keeps the 10 most recent bundles; deletes older ones.
      5. Tells you exactly which file to copy to your USB drive.

    A .bundle is a full clone-in-a-file. To restore on any machine:
        git clone anora_YYYYMMDD_HHMMSS.bundle anora-restored

    Usage (from the anora folder, in PowerShell):
        .\scripts\Backup-Anora.ps1
    Optional — copy straight to a USB drive as well:
        .\scripts\Backup-Anora.ps1 -UsbPath E:\AnoraBackups
#>

param(
    [string]$UsbPath = "",
    [int]$KeepLast = 10
)

$ErrorActionPreference = "Stop"

# Repo root = parent of this script's folder.
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

# Sanity: are we in a git repo?
if (-not (Test-Path (Join-Path $RepoRoot ".git"))) {
    Write-Host "ERROR: no .git found in $RepoRoot — is this the Anora folder?" -ForegroundColor Red
    exit 1
}

$stamp = Get-Date -Format "yyyyMMdd_HHmmss"

# 1. Commit any pending changes.
git add -A
$pending = git status --porcelain
if ($pending) {
    git commit -q -m "backup: working snapshot $stamp"
    Write-Host "Committed pending changes." -ForegroundColor Green
} else {
    Write-Host "No pending changes to commit." -ForegroundColor DarkGray
}

# 2. Create the bundle.
$backupDir = Join-Path $RepoRoot "backups"
New-Item -ItemType Directory -Force -Path $backupDir | Out-Null
$bundle = Join-Path $backupDir "anora_$stamp.bundle"
git bundle create $bundle --all | Out-Null

# 3. Verify.
git bundle verify $bundle | Out-Null
if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR: bundle verification FAILED. Do not rely on this file." -ForegroundColor Red
    exit 1
}
$sizeMB = [math]::Round((Get-Item $bundle).Length / 1MB, 2)
Write-Host "Backup OK  ->  $bundle  ($sizeMB MB)" -ForegroundColor Green

# 4. Prune old bundles (keep newest $KeepLast).
Get-ChildItem $backupDir -Filter "anora_*.bundle" |
    Sort-Object LastWriteTime -Descending |
    Select-Object -Skip $KeepLast |
    ForEach-Object { Remove-Item $_.FullName -Force }

# 5. Optional copy to USB / external drive.
if ($UsbPath) {
    try {
        New-Item -ItemType Directory -Force -Path $UsbPath | Out-Null
        Copy-Item $bundle -Destination $UsbPath -Force
        Write-Host "Copied to USB: $UsbPath" -ForegroundColor Green
    } catch {
        Write-Host "Could not copy to '$UsbPath': $($_.Exception.Message)" -ForegroundColor Yellow
        Write-Host "Copy it manually (see below)." -ForegroundColor Yellow
    }
} else {
    Write-Host ""
    Write-Host ">> COPY THIS FILE TO YOUR USB DRIVE:" -ForegroundColor Cyan
    Write-Host "   $bundle" -ForegroundColor Cyan
    Write-Host "   (Tip: re-run with  -UsbPath E:\AnoraBackups  to auto-copy.)" -ForegroundColor DarkGray
}
