param(
    [switch]$Gui,
    [switch]$Debug
)

$ErrorActionPreference = "Stop"

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$rootDir = Split-Path -Parent $scriptDir
$anoraPy = Join-Path $rootDir "anora.py"
$docsPath = Join-Path $rootDir "docs\HOW-TO-USE-EN.txt"
$precheckScript = Join-Path $scriptDir "PreStart-Anora.ps1"

$setupScript = Join-Path $scriptDir "Setup-Anora.ps1"
$markerFile  = Join-Path $rootDir ".setup_done"

if (-not (Test-Path $anoraPy)) {
    Write-Host "anora.py not found at $anoraPy" -ForegroundColor Red
    if (Test-Path $docsPath) {
        Write-Host "Usage guide: $docsPath" -ForegroundColor Yellow
    }
    Read-Host "Press Enter to exit"
    exit 1
}

# Auto-setup on first run
if (-not (Test-Path $markerFile)) {
    Write-Host "First run detected - running setup..." -ForegroundColor Cyan
    if (Test-Path $setupScript) {
        & $setupScript
        if ($LASTEXITCODE -ne 0) {
            Read-Host "Press Enter to exit"
            exit 1
        }
    } else {
        Write-Host "[WARN] Setup script not found at $setupScript" -ForegroundColor Yellow
    }
}

if (Test-Path $precheckScript) {
    & $precheckScript -RootDir $rootDir
    if ($LASTEXITCODE -ne 0) {
        Read-Host "Press Enter to exit"
        exit 1
    }
}

function Get-PythonCommand {
    $venvPython = Join-Path $rootDir ".venv\Scripts\python.exe"
    if (Test-Path $venvPython) {
        return @($venvPython)
    }
    if (Get-Command py -ErrorAction SilentlyContinue) {
        return @("py", "-3")
    }
    if (Get-Command python -ErrorAction SilentlyContinue) {
        return @("python")
    }
    return $null
}

function Ensure-OllamaRunning {
    # Keep all Ollama data on V: - no writes to C:\Users\...\AppData\Local\Ollama
    $ollamaHome = Join-Path $rootDir "OllamaData"
    if (Test-Path $ollamaHome) {
        $env:OLLAMA_HOME = $ollamaHome
    }
    $preferredModels = Join-Path $rootDir "ollama\models"
    if (Test-Path $preferredModels) {
        $env:OLLAMA_MODELS = $preferredModels
    }

    $ollamaExe = Join-Path $rootDir "OllamaApp\ollama.exe"
    $ollamaApp = Join-Path $rootDir "OllamaApp\ollama app.exe"
    if (-not (Test-Path $ollamaExe)) {
        $ollamaExe = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama.exe"
        $ollamaApp = Join-Path $env:LOCALAPPDATA "Programs\Ollama\ollama app.exe"
    }

    if (-not (Test-Path $ollamaExe)) {
        Write-Host "Ollama not found, skipping local LLM startup." -ForegroundColor Yellow
        return
    }

    try {
        $null = & $ollamaExe ps 2>$null
        return
    } catch {}

    if (Test-Path $ollamaApp) {
        Start-Process -FilePath $ollamaApp -WindowStyle Hidden | Out-Null
        Start-Sleep -Seconds 3
        try {
            $null = & $ollamaExe ps 2>$null
            Write-Host "Ollama started (app mode)." -ForegroundColor DarkGray
            return
        } catch {}
    }

    Start-Process -FilePath $ollamaExe -ArgumentList "serve" -WindowStyle Hidden | Out-Null
    Write-Host "Ollama start requested (server mode)." -ForegroundColor DarkGray
}

$pythonCmd = @(Get-PythonCommand)
if (-not $pythonCmd) {
    Write-Host "Python launcher not found (py/python). Install Python first." -ForegroundColor Red
    Read-Host "Press Enter to exit"
    exit 1
}

Set-Location $rootDir
Ensure-OllamaRunning

$pythonExe = $pythonCmd[0]
$pythonArgs = @()
if ($pythonCmd.Length -gt 1) {
    $pythonArgs += @($pythonCmd[1..($pythonCmd.Length - 1)] | Where-Object { $_ })
}
$pythonArgs += $anoraPy

function Stop-JarvisServerListener {
    param([int]$Port)

    $listeners = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique

    if (-not $listeners) {
        return $false
    }

    $stopped = $false
    foreach ($procId in $listeners) {
        if ($procId -and $procId -ne $PID) {
            try {
                Stop-Process -Id $procId -Force -ErrorAction Stop
                $stopped = $true
            } catch {
                Write-Host "Could not stop process on port ${Port} (PID ${procId})." -ForegroundColor DarkYellow
            }
        }
    }

    if ($stopped) {
        Start-Sleep -Seconds 2
    }

    return $stopped
}

if ($Gui) {
    $serverPort = 8787
    $serverUrlHttp = "http://127.0.0.1:$serverPort/"
    $serverUrlHttps = "https://127.0.0.1:$serverPort/"
    $serverUrl = $serverUrlHttps

    function Test-JarvisServerReady {
        param(
            [string]$Url,
            [switch]$SkipCertificateCheck
        )
        try {
            if ($SkipCertificateCheck -and $Url.StartsWith("https", [System.StringComparison]::OrdinalIgnoreCase)) {
                $prevCallback = [System.Net.ServicePointManager]::ServerCertificateValidationCallback
                $prevProtocol = [System.Net.ServicePointManager]::SecurityProtocol
                [System.Net.ServicePointManager]::SecurityProtocol = [System.Net.SecurityProtocolType]::Tls12
                [System.Net.ServicePointManager]::ServerCertificateValidationCallback = { $true }
                try {
                    $req = [System.Net.HttpWebRequest]::Create($Url)
                    $req.Method = "GET"
                    $req.Timeout = 2000
                    $resp = $req.GetResponse()
                    $resp.Close()
                } finally {
                    [System.Net.ServicePointManager]::ServerCertificateValidationCallback = $prevCallback
                    [System.Net.ServicePointManager]::SecurityProtocol = $prevProtocol
                }
            } else {
                $null = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 2
            }
            return $true
        } catch {
            return $false
        }
    }

    function Test-JarvisPortListening {
        param([int]$Port)
        $listener = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
            Select-Object -First 1
        return [bool]$listener
    }

    function Open-JarvisAppWindow {
        param([string]$Url)

        $edgeCandidates = @(
            (Join-Path ${env:ProgramFiles(x86)} "Microsoft\Edge\Application\msedge.exe"),
            (Join-Path $env:ProgramFiles "Microsoft\Edge\Application\msedge.exe")
        )

        foreach ($edgePath in $edgeCandidates) {
            if ($edgePath -and (Test-Path $edgePath)) {
                Start-Process -FilePath $edgePath -ArgumentList @("--app=$Url", "--new-window", "--no-first-run") | Out-Null
                return $true
            }
        }

        $chromeCandidates = @(
            (Join-Path ${env:ProgramFiles(x86)} "Google\Chrome\Application\chrome.exe"),
            (Join-Path $env:ProgramFiles "Google\Chrome\Application\chrome.exe")
        )

        foreach ($chromePath in $chromeCandidates) {
            if ($chromePath -and (Test-Path $chromePath)) {
                Start-Process -FilePath $chromePath -ArgumentList @("--app=$Url", "--new-window", "--no-first-run") | Out-Null
                return $true
            }
        }

        Start-Process $Url | Out-Null
        return $false
    }

    if ($Debug) {
        Write-Host "" -ForegroundColor Cyan
        Write-Host "  ==========================================" -ForegroundColor Cyan
        Write-Host "  Anora - DEBUG MODE" -ForegroundColor Cyan
        Write-Host "  ==========================================" -ForegroundColor Cyan
        Write-Host ""
        Write-Host "  Console output visible for troubleshooting" -ForegroundColor Yellow
        Write-Host "  Root: $rootDir" -ForegroundColor DarkGray
        Write-Host "  DEV panel: click the [DEV] button in the web UI" -ForegroundColor DarkGray
        Write-Host ""
    } else {
        Write-Host "Starting Anora GUI..." -ForegroundColor Cyan
    }

    if ((Test-JarvisServerReady -Url $serverUrlHttps -SkipCertificateCheck) -or (Test-JarvisServerReady -Url $serverUrlHttp)) {
        Write-Host "Existing server detected on port $serverPort - stopping it to load current code..." -ForegroundColor Yellow
        $null = Stop-JarvisServerListener -Port $serverPort
    }

    $windowStyle = if ($Debug) { "Normal" } else { "Hidden" }
    $jarvisProc = Start-Process -FilePath $pythonExe -ArgumentList $pythonArgs -WorkingDirectory $rootDir -WindowStyle $windowStyle -PassThru
    $isReady = $false

    for ($i = 0; $i -lt 30; $i++) {
        Start-Sleep -Seconds 1
        if ($jarvisProc.HasExited) {
            break
        }
        if (Test-JarvisServerReady -Url $serverUrlHttps -SkipCertificateCheck) {
            $serverUrl = $serverUrlHttps
            $isReady = $true
            break
        }
        if (Test-JarvisServerReady -Url $serverUrlHttp) {
            $serverUrl = $serverUrlHttp
            $isReady = $true
            break
        }
        if (Test-JarvisPortListening -Port $serverPort) {
            # Fallback when web probes fail due local TLS/certificate stack differences.
            $serverUrl = $serverUrlHttps
            $isReady = $true
            break
        }
    }

    if ($isReady) {
        $openUrl = if ($Debug) { "$serverUrl`?dev=1" } else { $serverUrl }
        $null = Open-JarvisAppWindow -Url $openUrl
        if ($Debug) {
            Write-Host "Server ready - browser opened with DEV panel." -ForegroundColor Green
            Read-Host "Press Enter to close this debug window"
        }
        exit 0
    }

    Write-Host "Anora started, but web UI was not reachable at $serverUrl" -ForegroundColor Yellow
    Write-Host "Check logs or run in CLI mode for troubleshooting." -ForegroundColor Yellow
    Read-Host "Press Enter to close"
    exit 1
}

Write-Host "Starting Anora..." -ForegroundColor Cyan
if (Test-Path $docsPath) {
    Write-Host "Guide: $docsPath" -ForegroundColor DarkGray
}

& $pythonExe @pythonArgs

if ($LASTEXITCODE -ne 0) {
    Write-Host "Anora exited with code $LASTEXITCODE" -ForegroundColor Yellow
}

Read-Host "Press Enter to close"
