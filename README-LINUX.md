# Anora — Linux Setup & Usage Guide

> This guide covers how to install and run Anora on **any Linux distribution**.
> For Windows, see [README-WINDOWS.md](README-WINDOWS.md).

---

## Prerequisites

| Requirement | Minimum Version | Notes |
|---|---|---|
| **Python** | 3.10+ | Most distros ship with Python 3. Check with `python3 --version` |
| **git** | any | To clone the repository |
| **curl** | any | For Ollama install & web features |
| **bash** | 4.0+ | Pre-installed on all modern Linux |
| **sudo** | — | Needed for system package installation |

---

## Quick Start (All Distros)

```bash
# 1. Clone or copy the Anora project
git clone <your-repo-url> anora
cd anora

# 2. Make the start script executable
chmod +x start-anora.sh scripts/start-anora.sh scripts/setup-anora.sh

# 3. Run Anora (first run auto-installs everything)
bash start-anora.sh
```

**That's it!** On the first run, the setup script will:
1. Detect your package manager and install system dependencies
2. Create a Python virtual environment (`.venv/`)
3. Install all Python packages from `requirements.txt`
4. Generate a self-signed TLS certificate
5. Create all required data directories
6. Install Ollama and pull the default LLM model (~2GB download)
7. Verify the installation

---

## Supported Linux Distributions

The setup script auto-detects your package manager and installs the right packages:

| Distro Family | Package Manager | Status |
|---|---|---|
| **Debian / Ubuntu / Mint / Pop!_OS** | `apt` | ✅ Fully automated |
| **Fedora / RHEL / CentOS / Rocky** | `dnf` | ✅ Fully automated |
| **Arch / Manjaro / EndeavourOS** | `pacman` | ✅ Fully automated |
| **openSUSE** | `zypper` | ✅ Fully automated |
| **Alpine** | `apk` | ✅ Fully automated |
| **Void Linux** | `xbps` | ✅ Fully automated |
| **Gentoo** | `emerge` | ⚠️ Manual package install (guided) |
| **macOS** | `brew` | ✅ Fully automated |
| **Other** | — | ⚠️ Manual package install (instructions shown) |

---

## Manual Setup (Step by Step)

If you prefer to install manually, or the auto-setup doesn't work on your distro:

### Step 1: Install System Packages

Install these using your distro's package manager:

**Debian/Ubuntu:**
```bash
sudo apt update
sudo apt install -y python3-dev python3-venv python3-pip \
    alsa-utils pulseaudio-utils ffmpeg \
    portaudio19-dev libffi-dev libssl-dev \
    espeak-ng xclip curl wget
```

**Fedora/RHEL:**
```bash
sudo dnf install -y python3-devel python3-pip \
    alsa-utils pulseaudio-utils ffmpeg \
    portaudio-devel libffi-devel openssl-devel \
    espeak-ng xclip curl wget
```

**Arch/Manjaro:**
```bash
sudo pacman -Sy python python-pip \
    alsa-utils pulseaudio ffmpeg \
    portaudio libffi openssl \
    espeak-ng xclip curl wget
```

**openSUSE:**
```bash
sudo zypper install -y python3-devel python3-pip python3-venv \
    alsa-utils ffmpeg \
    portaudio-devel libffi-devel libopenssl-devel \
    espeak-ng xclip curl wget
```

**Alpine:**
```bash
sudo apk add python3 python3-dev py3-pip py3-virtualenv \
    alsa-utils ffmpeg \
    portaudio-dev libffi-dev openssl-dev gcc musl-dev \
    espeak-ng xclip curl wget
```

### Step 2: Create Python Virtual Environment

```bash
cd /path/to/anora
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip setuptools wheel
pip install -r requirements.txt
```

**Optional (microphone input):**
```bash
pip install pyaudio speechrecognition
```

### Step 3: Generate TLS Certificate

```bash
source .venv/bin/activate
python scripts/gen_cert.py
```

Or manually with OpenSSL:
```bash
mkdir -p data/security
openssl req -x509 -newkey rsa:2048 -nodes \
    -keyout data/security/key.pem -out data/security/cert.pem \
    -days 365 -subj "/CN=anora-local"
```

### Step 4: Create Data Directories

```bash
mkdir -p data/{backups,knowledge,logs,memory,reports,runtime,security,session_memories,users,vault,self_evolving}
```

### Step 5: Install Ollama

```bash
curl -fsSL https://ollama.com/install.sh | sh
ollama serve &
ollama pull llama3.2
```

---

## Running Anora

### CLI Mode (default)
```bash
bash start-anora.sh
```

### GUI Mode (opens web browser)
```bash
bash start-anora.sh --gui
```

### Direct Python launch
```bash
source .venv/bin/activate
python anora.py
```

---

## Environment Variables (Optional)

| Variable | Purpose |
|---|---|
| `JARVIS_PIN` | PIN for remote authentication token endpoint |
| `ANORA_SECURITY_ALERT_TO` | Email address for security alerts |
| `ANORA_SMTP_HOST` | SMTP server hostname |
| `ANORA_SMTP_PORT` | SMTP port (default: 587) |
| `ANORA_SMTP_USER` | SMTP username |
| `ANORA_SMTP_PASS` | SMTP password |

Set them in your shell profile (`~/.bashrc`, `~/.zshrc`, etc.):
```bash
export JARVIS_PIN="your-secure-pin"
```

---

## Firewall (Optional)

If you want to access Anora from other devices on your LAN, open port 8787:

```bash
# Using ufw (Ubuntu/Debian)
sudo ufw allow 8787/tcp

# Using firewall-cmd (Fedora/RHEL)
sudo firewall-cmd --permanent --add-port=8787/tcp
sudo firewall-cmd --reload

# Using iptables (any distro)
sudo iptables -A INPUT -p tcp --dport 8787 -j ACCEPT
```

---

## Linux-Specific Notes

### Audio / TTS
- Anora uses **espeak-ng** for text-to-speech on Linux
- For better quality Dutch/French voices, install [Piper TTS](https://github.com/rhasspy/piper):
  ```bash
  mkdir -p assets/tts/piper
  # Download Piper for Linux from:
  # https://github.com/rhasspy/piper/releases
  # Download voice models from:
  # https://huggingface.co/rhasspy/piper-voices
  ```

### Clipboard
- **X11 desktops**: Install `xclip` or `xsel`
- **Wayland desktops** (GNOME 43+, KDE 6+): Install `wl-clipboard`

### Desktop Packages Note
- The `keyboard` and `pystray` Python packages (used for hotkeys and system tray on Windows) may require additional Linux dependencies or may not be needed in CLI/GUI-browser mode. They are optional on Linux.

### Running as a Service (systemd)

To run Anora as a background service that starts on boot:

```bash
# Create service file
sudo tee /etc/systemd/system/anora.service > /dev/null << 'EOF'
[Unit]
Description=Anora AI Assistant
After=network.target

[Service]
Type=simple
User=YOUR_USERNAME
WorkingDirectory=/path/to/anora
ExecStart=/path/to/anora/.venv/bin/python anora.py
Restart=on-failure
RestartSec=10
Environment="JARVIS_PIN=your-pin-here"

[Install]
WantedBy=multi-user.target
EOF

# Enable and start
sudo systemctl daemon-reload
sudo systemctl enable anora
sudo systemctl start anora

# Check status
sudo systemctl status anora
```

### Running on a Headless Server (no desktop)

Anora works perfectly in CLI mode on headless servers:
```bash
bash start-anora.sh
```

For the web GUI on a headless server, start in GUI mode and access from another device:
```bash
bash start-anora.sh --gui
# Access from another device: https://<server-ip>:8787
```

---

## Troubleshooting

### Python version too old
```
[ERROR] Python 3.x found but 3.10+ is required.
```
Install a newer Python:
- **Ubuntu/Debian**: `sudo apt install python3.12` (or use `deadsnakes` PPA)
- **Fedora**: `sudo dnf install python3.12`
- **Arch**: `sudo pacman -S python` (usually latest)

### PyAudio won't install
```
[WARN] PyAudio install failed — microphone input may be unavailable.
```
Install the PortAudio development library first:
- **Debian/Ubuntu**: `sudo apt install portaudio19-dev`
- **Fedora**: `sudo dnf install portaudio-devel`
- **Arch**: `sudo pacman -S portaudio`

Then retry: `pip install pyaudio`

### No sound output
Make sure ALSA or PulseAudio is working:
```bash
# Test with ALSA
aplay -l
# Test with PulseAudio
pactl info
# Test espeak
espeak-ng "Hello, I am Anora"
```

### Permission denied on start script
```bash
chmod +x start-anora.sh scripts/start-anora.sh scripts/setup-anora.sh
```

### Ollama won't start
```bash
# Check if Ollama is running
ollama ps
# Start manually
ollama serve &
# Check logs
journalctl -u ollama -f
```

### Re-run setup
If something went wrong during setup, delete the marker and re-run:
```bash
rm .setup_done
bash start-anora.sh
```

---

## File Structure

```
anora/
├── start-anora.sh              ← Start here (CLI or --gui)
├── scripts/
│   ├── start-anora.sh          ← Main launcher logic
│   └── setup-anora.sh          ← Auto-setup (first run)
├── anora.py                    ← Main application
├── server.py                   ← HTTPS server
├── requirements.txt            ← Python dependencies
├── data/                       ← Runtime data, config, logs
│   ├── anora_config.json       ← Main configuration
│   └── security/               ← TLS certificates
├── .venv/                      ← Python virtual environment (created by setup)
└── docs/                       ← User guides, vocabulary references
```

---

## Further Documentation

- [README.md](README.md) — Main project README
- [README-WINDOWS.md](README-WINDOWS.md) — Windows setup guide
- [docs/HOW-TO-USE-EN.txt](docs/HOW-TO-USE-EN.txt) — Full English user guide
- [docs/HOW-TO-USE-NL.txt](docs/HOW-TO-USE-NL.txt) — Dutch user guide
- [docs/HOW-TO-USE-FR.txt](docs/HOW-TO-USE-FR.txt) — French user guide
