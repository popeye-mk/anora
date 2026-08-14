<#
.SYNOPSIS
    Full automated setup for Anora on Windows.
    Installs Python (if missing, via winget), venv, Python packages,
    generates TLS cert, installs Ollama + pulls default model.
    Safe to re-run - skips steps already completed.
#>
$ErrorActionPreference = "Stop"

$scriptDir  = Split-Path -Parent $MyInvocation.MyCommand.Path
$rootDir    = Split-Path -Parent $scriptDir
$venvDir    = Join-Path $rootDir ".venv"
$reqFile    = Join-Path $rootDir "requirements.txt"
$markerFile = Join-Path $rootDir ".setup_done"

Write-Host "==================================================="
Write-Host "  Anora - Full Automated Setup (Windows)"
Write-Host "==================================================="

# -- 1. Find (or install) Python ------------------------------
Write-Host "`n[1/8] Locating Python..."

function Get-PythonLauncher {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        return @{ Exe = "py"; Args = @("-3") }
    }
    if (Get-Command python -ErrorAction SilentlyContinue) {
        $ver = & python --version 2>&1
        if ($ver -match "3\.\d+") {
            return @{ Exe = "python"; Args = @() }
        }
    }
    return $null
}

$pythonInfo = Get-PythonLauncher

if (-not $pythonInfo) {
    Write-Host "  Python not found — attempting automatic install via winget..." -ForegroundColor Yellow
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        try {
            winget install -e --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements
        } catch {
            Write-Host "  [WARN] winget install failed: $_" -ForegroundColor Yellow
        }
        # Refresh PATH for this session so the new install is picked up without a restart
        $env:Path = [System.Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + `
                    [System.Environment]::GetEnvironmentVariable("Path", "User")
        $pythonInfo = Get-PythonLauncher
    } else {
        Write-Host "  [WARN] winget not available on this system." -ForegroundColor Yellow
    }
}

if (-not $pythonInfo) {
    Write-Host "[ERROR] Python 3 still not found. Install Python 3.10+ from https://python.org" -ForegroundColor Red
    Write-Host "        Make sure to check 'Add Python to PATH' during installation, then re-run this script." -ForegroundColor Yellow
    Read-Host "Press Enter to exit"
    exit 1
}

$pythonExe  = $pythonInfo.Exe
$pythonArgs = $pythonInfo.Args
$verOutput  = if ($pythonArgs) { & $pythonExe @pythonArgs --version 2>&1 } else { & $pythonExe --version 2>&1 }
Write-Host "  Found: $verOutput"

# -- 2. Create venv ------------------------------------------
Write-Host "`n[2/8] Python virtual environment..."

if (-not (Test-Path $venvDir)) {
    Write-Host "  Creating venv at $venvDir ..."
    & $pythonExe @pythonArgs -m venv $venvDir
    if (-not (Test-Path $venvDir)) {
        Write-Host "[ERROR] Failed to create virtual environment." -ForegroundColor Red
        exit 1
    }
    Write-Host "  Done."
} else {
    Write-Host "  Existing venv found."
}

$venvPython = Join-Path $venvDir "Scripts\python.exe"
$venvPip    = Join-Path $venvDir "Scripts\pip.exe"

# -- 3. Install Python packages ------------------------------
Write-Host "`n[3/8] Installing Python dependencies..."

& $venvPip install --upgrade pip setuptools wheel -q
& $venvPip install -r $reqFile -q

# Optional: microphone support
try {
    & $venvPip install pyaudio speechrecognition -q 2>$null
} catch {
    Write-Host "  [WARN] PyAudio install failed - microphone input may need manual setup." -ForegroundColor Yellow
}

Write-Host "  Done."

# -- 4. TLS certificate --------------------------------------
Write-Host "`n[4/8] TLS certificate..."

$certDir  = Join-Path $rootDir "data\security"
$certFile = Join-Path $certDir "cert.pem"
$keyFile  = Join-Path $certDir "key.pem"

if ((Test-Path $certFile) -and (Test-Path $keyFile)) {
    Write-Host "  Certificate already exists."
} else {
    Write-Host "  Generating self-signed certificate..."
    if (-not (Test-Path $certDir)) { New-Item -ItemType Directory -Path $certDir -Force | Out-Null }

    $genCert = Join-Path $rootDir "scripts\gen_cert.py"
    if (Test-Path $genCert) {
        & $venvPython $genCert
        Write-Host "  Done."
    } else {
        Write-Host "  [WARN] gen_cert.py not found. Run manually: $venvPython scripts\gen_cert.py" -ForegroundColor Yellow
    }
}

# -- 5. Data directories -------------------------------------
Write-Host "`n[5/8] Creating data directories..."

$dataDirs = @('backups','knowledge','logs','memory','reports','runtime','security','session_memories','users','vault','self_evolving')
foreach ($d in $dataDirs) {
    $p = Join-Path $rootDir "data\$d"
    if (-not (Test-Path $p)) { New-Item -ItemType Directory -Path $p -Force | Out-Null }
}
Write-Host "  Done."

# -- 6. Ollama (local LLM) — auto-download + install if missing --
Write-Host "`n[6/8] Ollama (local LLM engine)..."

function Find-OllamaExe {
    $candidates = @(
        (Join-Path $rootDir "OllamaApp\ollama.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe")
    )
    foreach ($c in $candidates) {
        if (Test-Path $c) { return $c }
    }
    if (Get-Command ollama -ErrorAction SilentlyContinue) {
        return (Get-Command ollama).Source
    }
    return $null
}

$ollamaExe = Find-OllamaExe

if ($ollamaExe) {
    Write-Host "  Ollama already installed: $ollamaExe"
} else {
    Write-Host "  Ollama not found — downloading installer..."
    $installerPath = Join-Path $env:TEMP "OllamaSetup.exe"
    try {
        Invoke-WebRequest -Uri "https://ollama.com/download/OllamaSetup.exe" -OutFile $installerPath -UseBasicParsing
        Write-Host "  Installing Ollama silently (this may take a minute)..."
        Start-Process -FilePath $installerPath -ArgumentList "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART" -Wait
        Start-Sleep -Seconds 2
        $ollamaExe = Find-OllamaExe
        if ($ollamaExe) {
            Write-Host "  Ollama installed: $ollamaExe" -ForegroundColor Green
        } else {
            Write-Host "  [WARN] Installer ran but ollama.exe was not found afterward." -ForegroundColor Yellow
            Write-Host "         Install manually from https://ollama.com" -ForegroundColor Yellow
        }
    } catch {
        Write-Host "  [WARN] Automatic Ollama download/install failed: $_" -ForegroundColor Yellow
        Write-Host "         Install manually from https://ollama.com" -ForegroundColor Yellow
    } finally {
        Remove-Item -Path $installerPath -ErrorAction SilentlyContinue
    }
}

# Pull a default model if Ollama is available
if ($ollamaExe) {
    try {
        $null = & $ollamaExe ps 2>$null
    } catch {
        Write-Host "  Starting Ollama daemon..."
        Start-Process -FilePath $ollamaExe -ArgumentList "serve" -WindowStyle Hidden | Out-Null
        Start-Sleep -Seconds 3
    }

    $modelList = & $ollamaExe list 2>$null
    $modelCount = 0
    if ($modelList) {
        $modelCount = ($modelList | Select-Object -Skip 1 | Where-Object { $_.Trim() -ne "" }).Count
    }
    if ($modelCount -eq 0) {
        Write-Host "  Pulling default model (llama3.2 - ~2GB download)..."
        try {
            & $ollamaExe pull llama3.2
        } catch {
            Write-Host "  [WARN] Model pull failed. Run later: ollama pull llama3.2" -ForegroundColor Yellow
        }
    } else {
        Write-Host "  Models already available."
    }
}

# -- 7. Piper neural voices (Dutch/French TTS) ------------------
Write-Host "`n[7/8] Piper neural voices (Dutch/French)..."

$piperDir    = Join-Path $rootDir "assets\tts\piper-windows"
$piperExe    = Join-Path $piperDir "piper.exe"
$piperFound  = $false

if (-not (Test-Path $piperDir)) { New-Item -ItemType Directory -Path $piperDir -Force | Out-Null }

if (Test-Path $piperExe) {
    Write-Host "  Found bundled piper.exe at $piperExe"
    $piperFound = $true
} else {
    Write-Host "  piper.exe not found — attempting automatic download..."
    $piperZip = Join-Path $env:TEMP "piper_windows_amd64.zip"
    try {
        $piperUrl = "https://github.com/rhasspy/piper/releases/latest/download/piper_windows_amd64.zip"
        Invoke-WebRequest -Uri $piperUrl -OutFile $piperZip -UseBasicParsing
        Expand-Archive -Path $piperZip -DestinationPath $piperDir -Force
        # The zip may contain a top-level "piper" folder — flatten it if so.
        $nested = Join-Path $piperDir "piper"
        if ((Test-Path $nested) -and -not (Test-Path $piperExe)) {
            Get-ChildItem -Path $nested -Force | Move-Item -Destination $piperDir -Force
            Remove-Item -Path $nested -Recurse -Force -ErrorAction SilentlyContinue
        }
        if (Test-Path $piperExe) {
            Write-Host "  Piper installed to $piperDir" -ForegroundColor Green
            $piperFound = $true
        } else {
            Write-Host "  [WARN] Download extracted but piper.exe was not found." -ForegroundColor Yellow
        }
    } catch {
        Write-Host "  [WARN] Automatic Piper download failed: $_" -ForegroundColor Yellow
        Write-Host "         See assets\tts\piper-windows\README.txt for a one-time manual" -ForegroundColor Yellow
        Write-Host "         download step (works offline once done). Anora will use the" -ForegroundColor Yellow
        Write-Host "         built-in SAPI voice until then." -ForegroundColor Yellow
    } finally {
        Remove-Item -Path $piperZip -ErrorAction SilentlyContinue
    }
}

if ($piperFound) {
    # Wire the config so Anora actually uses it (voice models are already
    # shared/cross-platform under assets/tts/piper/ — only the exe path
    # needs to point at the Windows build).
    $configPath = Join-Path $rootDir "data\anora_config.json"
    if (Test-Path $configPath) {
        try {
            $cfg = Get-Content $configPath -Raw | ConvertFrom-Json
            $relPiperExe = "assets/tts/piper-windows/piper.exe"
            $cfg | Add-Member -NotePropertyName piper_executable_path -NotePropertyValue $relPiperExe -Force
            $cfg | ConvertTo-Json -Depth 20 | Set-Content -Path $configPath -Encoding UTF8
            Write-Host "  Config updated: piper_executable_path -> $relPiperExe"
        } catch {
            Write-Host "  [WARN] Could not auto-update data\anora_config.json: $_" -ForegroundColor Yellow
            Write-Host "         Set piper_executable_path to assets/tts/piper-windows/piper.exe manually." -ForegroundColor Yellow
        }
    }
}

# -- 8. Verify installation ------------------------------------
Write-Host "`n[8/8] Verifying installation..."

$pass = $true

$importCheck = & $venvPython -c "import requests, numpy; print('OK')" 2>&1
if ($importCheck -match "OK") {
    Write-Host "  Python packages: OK" -ForegroundColor Green
} else {
    Write-Host "  [FAIL] Python packages missing" -ForegroundColor Red
    $pass = $false
}

if ($ollamaExe) {
    Write-Host "  Ollama: OK" -ForegroundColor Green
} else {
    Write-Host "  [WARN] Ollama not installed - local LLM unavailable" -ForegroundColor Yellow
}

if ($piperFound) {
    Write-Host "  Piper (Dutch/French voices): OK" -ForegroundColor Green
} else {
    Write-Host "  [WARN] Piper not installed - falling back to SAPI voice" -ForegroundColor Yellow
}

# Mark setup as done
New-Item -ItemType File -Path $markerFile -Force | Out-Null

Write-Host ""
Write-Host "==================================================="
if ($pass) {
    Write-Host "  Setup complete! All core dependencies installed." -ForegroundColor Green
} else {
    Write-Host "  Setup finished with warnings (see above)." -ForegroundColor Yellow
}
Write-Host ""
Write-Host "  To start Anora:"
Write-Host "    .\Start-Anora.ps1"
Write-Host "==================================================="
