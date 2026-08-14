# Anora — Windows Setup & Usage Guide

> This guide covers how to install and run Anora on **Windows 10/11**.
> For Linux, see [README-LINUX.md](README-LINUX.md).

---

## Prerequisites

| Requirement | Minimum Version | Notes |
|---|---|---|
| **Python** | 3.10+ | Download from [python.org](https://www.python.org/downloads/). **Check "Add Python to PATH"** during install |
| **PowerShell** | 5.1+ | Pre-installed on Windows 10/11 |
| **git** | any | Optional — only needed to clone the repo |

---

## Quick Start

### Option 1: Double-Click (Easiest)

1. Open the `anora` folder in File Explorer
2. Right-click `Start-Anora.ps1` → **Run with PowerShell**

That's it! On first run, the setup script will automatically:
1. Find Python on your system
2. Create a virtual environment (`.venv\`)
3. Install all Python packages from `requirements.txt`
4. Generate a self-signed TLS certificate
5. Create all required data directories
6. Verify the installation

### Option 2: From PowerShell

```powershell
# 1. Open PowerShell and navigate to the Anora folder
cd V:\jarvis    # or wherever your Anora folder is

# 2. Run Anora (first run auto-installs everything)
.\Start-Anora.ps1
```

> **Note:** If you get a script execution policy error, run this first (as Administrator):
> ```powershell
> Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
> ```

---

## Running Anora

### GUI Mode (default when using Start-Anora.ps1)
The main launcher starts in GUI mode — it launches Anora, waits for the server,
and opens a browser window automatically.

```powershell
.\Start-Anora.ps1
```

### CLI Mode
```powershell
# From PowerShell (uses the scripts/ launcher without -Gui)
powershell -File scripts\Start-Anora.ps1

# Or directly with Python
.\.venv\Scripts\python.exe anora.py
```

### Debug Mode
Shows the Python console output for troubleshooting:
```powershell
.\scripts\Start-Anora-Debug.ps1
```

### Create a Desktop Shortcut
```powershell
.\scripts\New-AnoraDebugShortcut.ps1
```
This creates an "Anora Debug" shortcut on your Desktop.

---

## Manual Setup (Step by Step)

If the auto-setup doesn't work, or you prefer manual control:

### Step 1: Install Python

1. Download Python 3.10+ from [python.org](https://www.python.org/downloads/)
2. During installation, **check "Add Python to PATH"**
3. Verify: `python --version` or `py -3 --version`

### Step 2: Create Virtual Environment

```powershell
cd V:\jarvis
py -3 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --upgrade pip setuptools wheel
pip install -r requirements.txt
```

**Optional (microphone input):**
```powershell
pip install pyaudio speechrecognition
```

### Step 3: Generate TLS Certificate

```powershell
.\.venv\Scripts\Activate.ps1
python scripts\gen_cert.py
```

### Step 4: Create Data Directories

The setup script handles this, but manually:
```powershell
$dirs = @('backups','knowledge','logs','memory','reports','runtime','security','session_memories','users','vault','self_evolving')
foreach ($d in $dirs) { New-Item -ItemType Directory -Path "data\$d" -Force | Out-Null }
```

### Step 5: Install Ollama

1. Download from [ollama.com](https://ollama.com)
2. Install and run Ollama
3. Pull a model: `ollama pull llama3.2`

Or, if you have the bundled `OllamaApp\` folder, the launcher will use it automatically.

---

## Environment Variables (Optional)

Set these in System Environment Variables or PowerShell profile:

| Variable | Purpose |
|---|---|
| `JARVIS_PIN` | PIN for remote authentication token endpoint |
| `ANORA_SECURITY_ALERT_TO` | Email address for security alerts |
| `ANORA_SMTP_HOST` | SMTP server hostname |
| `ANORA_SMTP_PORT` | SMTP port (default: 587) |
| `ANORA_SMTP_USER` | SMTP username |
| `ANORA_SMTP_PASS` | SMTP password |

Set via PowerShell:
```powershell
[Environment]::SetEnvironmentVariable("JARVIS_PIN", "your-secure-pin", "User")
```

Or via System Settings:
1. Start → search "Environment Variables"
2. Click "Edit the system environment variables"
3. Click "Environment Variables..."
4. Add new User variables

---

## Firewall (Optional)

To allow LAN access to Anora's web interface on port 8787:

```powershell
# Run as Administrator
.\scripts\Add-AnoraFirewallRule.ps1
```

Or manually:
```powershell
New-NetFirewallRule -DisplayName "Anora LAN 8787 TCP In" -Direction Inbound -Action Allow -Protocol TCP -LocalPort 8787 -Profile Any
```

---

## Windows-Specific Notes

### Piper TTS (Better Dutch/French Voices)

For higher quality Belgian Dutch and French voices:

```powershell
# Download and install Piper (automated)
New-Item -ItemType Directory -Force -Path assets\tts\piper | Out-Null
Invoke-WebRequest -Uri "https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip" -OutFile "assets\tts\piper\piper_windows_amd64.zip"
Expand-Archive -Path "assets\tts\piper\piper_windows_amd64.zip" -DestinationPath "assets\tts\piper" -Force
Invoke-WebRequest -Uri "https://huggingface.co/rhasspy/piper-voices/resolve/main/nl/nl_BE/nathalie/medium/nl_BE-nathalie-medium.onnx" -OutFile "assets\tts\piper\nl_BE-nathalie-medium.onnx"
Invoke-WebRequest -Uri "https://huggingface.co/rhasspy/piper-voices/resolve/main/nl/nl_BE/nathalie/medium/nl_BE-nathalie-medium.onnx.json" -OutFile "assets\tts\piper\nl_BE-nathalie-medium.onnx.json"
```

### USB Portable Installation

Clone Anora to a USB drive:
```powershell
.\scripts\Clone-Anora-ToUsb.ps1 -Destination "E:\anora"
```

This creates a self-contained USB installation with an auto-launcher.

### System Tray & Hotkeys

The `keyboard` and `pystray` packages enable:
- System tray icon with quick actions
- Global hotkeys for hands-free activation

These work automatically on Windows when the desktop app is running.

### Pre-Start Check

Run a health check before starting:
```powershell
.\scripts\PreStart-Anora.ps1
```

This verifies:
- ✅ `README.md` exists
- ✅ `anora.py` exists
- ✅ TLS certificates are present
- ✅ `JARVIS_PIN` is set

---

## Script Reference

| Script | Purpose |
|---|---|
| `Start-Anora.ps1` | Root launcher (delegates to `scripts\Start-Anora.ps1`) |
| `scripts\Start-Anora.ps1` | Main launcher with GUI/CLI/Debug modes |
| `scripts\Setup-Anora.ps1` | Full automated setup (first run) |
| `scripts\Start-Anora-Debug.ps1` | Debug mode launcher (visible console) |
| `scripts\PreStart-Anora.ps1` | Pre-start health check |
| `scripts\New-AnoraDebugShortcut.ps1` | Create desktop shortcut |
| `scripts\Add-AnoraFirewallRule.ps1` | Create firewall rule for port 8787 |
| `scripts\Clone-Anora-ToUsb.ps1` | Clone project to USB drive |
| `scripts\Refresh-WorkspaceDocs.ps1` | Update doc timestamps |
| `scripts\gen_cert.py` | Generate TLS certificate |

---

## Troubleshooting

### "Running scripts is disabled on this system"
```powershell
Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope CurrentUser
```

### Python not found
Make sure Python is in your PATH:
```powershell
py -3 --version
# or
python --version
```
If not found, reinstall Python with "Add Python to PATH" checked.

### Anora starts but browser doesn't open
Open manually: `https://127.0.0.1:8787/`

Your browser will show a certificate warning (self-signed cert) — click
"Advanced" → "Proceed" to continue.

### Port 8787 already in use
The launcher automatically stops any existing Anora process on port 8787.
If it persists:
```powershell
# Find what's using port 8787
Get-NetTCPConnection -LocalPort 8787 -State Listen
# Kill the process
Stop-Process -Id <PID> -Force
```

### Ollama not found
If you don't have Ollama in `OllamaApp\` or installed globally:
1. Download from [ollama.com](https://ollama.com)
2. Install and restart PowerShell
3. Run: `ollama pull llama3.2`

### Re-run setup
Delete the marker file and restart:
```powershell
Remove-Item .setup_done -Force
.\Start-Anora.ps1
```

---

## File Structure

```
anora\
├── Start-Anora.ps1             ← Start here (Windows)
├── start-anora.sh              ← Start here (Linux/macOS)
├── scripts\
│   ├── Start-Anora.ps1         ← Main Windows launcher
│   ├── Setup-Anora.ps1         ← Windows auto-setup
│   ├── Start-Anora-Debug.ps1   ← Debug mode
│   ├── PreStart-Anora.ps1      ← Health check
│   └── ...
├── anora.py                    ← Main application
├── server.py                   ← HTTPS server
├── requirements.txt            ← Python dependencies
├── data\                       ← Runtime data, config, logs
│   ├── anora_config.json       ← Main configuration
│   └── security\               ← TLS certificates
├── .venv\                      ← Python virtual environment
├── OllamaApp\                  ← Bundled Ollama (optional)
├── OllamaData\                 ← Ollama data storage
└── docs\                       ← User guides, vocabulary references
```

---

## Running Tests

```powershell
cd V:\jarvis
.\.venv\Scripts\Activate.ps1
python -m pytest tests/ -q
```

---

## Further Documentation

- [README.md](README.md) — Main project README
- [README-LINUX.md](README-LINUX.md) — Linux setup guide
- [docs/HOW-TO-USE-EN.txt](docs/HOW-TO-USE-EN.txt) — Full English user guide
- [docs/HOW-TO-USE-NL.txt](docs/HOW-TO-USE-NL.txt) — Dutch user guide
- [docs/HOW-TO-USE-FR.txt](docs/HOW-TO-USE-FR.txt) — French user guide
