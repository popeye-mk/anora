#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────
#  setup-anora.sh  –  Full automated setup for Anora on Linux / macOS
#  Installs ALL dependencies, creates venv, generates TLS cert,
#  installs Ollama + pulls default model, installs espeak for TTS.
#  Safe to re-run — skips steps already completed.
#
#  Supported distros: Debian/Ubuntu, Fedora/RHEL, Arch, openSUSE,
#                     Alpine, Void, Gentoo, macOS (Homebrew)
# ──────────────────────────────────────────────────────────────
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
VENV_DIR="$ROOT_DIR/.venv"
REQ_FILE="$ROOT_DIR/requirements.txt"
MARKER_FILE="$ROOT_DIR/.setup_done"

echo "═══════════════════════════════════════════════════════"
echo "  Anora – Full Automated Setup (Linux / macOS)"
echo "═══════════════════════════════════════════════════════"

# ── 1. System packages ──────────────────────────────────────
echo ""
echo "[1/7] Installing system packages..."

install_system_deps() {
    if command -v apt-get &>/dev/null; then
        echo "  Detected apt (Debian/Ubuntu/Mint/Pop!_OS)..."
        sudo apt-get update -qq
        sudo apt-get install -y -qq \
            python3-dev python3-venv python3-pip \
            alsa-utils pulseaudio-utils ffmpeg \
            portaudio19-dev libffi-dev libssl-dev \
            espeak-ng xclip curl wget 2>/dev/null || true
    elif command -v dnf &>/dev/null; then
        echo "  Detected dnf (Fedora/RHEL/CentOS/Rocky)..."
        sudo dnf install -y -q \
            python3-devel python3-pip \
            alsa-utils pulseaudio-utils ffmpeg \
            portaudio-devel libffi-devel openssl-devel \
            espeak-ng xclip curl wget 2>/dev/null || true
    elif command -v pacman &>/dev/null; then
        echo "  Detected pacman (Arch/Manjaro/EndeavourOS)..."
        sudo pacman -Sy --noconfirm \
            python python-pip \
            alsa-utils pulseaudio ffmpeg \
            portaudio libffi openssl \
            espeak-ng xclip curl wget 2>/dev/null || true
    elif command -v zypper &>/dev/null; then
        echo "  Detected zypper (openSUSE)..."
        sudo zypper install -y \
            python3-devel python3-pip python3-venv \
            alsa-utils ffmpeg \
            portaudio-devel libffi-devel libopenssl-devel \
            espeak-ng xclip curl wget 2>/dev/null || true
    elif command -v apk &>/dev/null; then
        echo "  Detected apk (Alpine)..."
        sudo apk add --no-cache \
            python3 python3-dev py3-pip py3-virtualenv \
            alsa-utils ffmpeg \
            portaudio-dev libffi-dev openssl-dev gcc musl-dev \
            espeak-ng xclip curl wget 2>/dev/null || true
    elif command -v xbps-install &>/dev/null; then
        echo "  Detected xbps (Void Linux)..."
        sudo xbps-install -Sy \
            python3 python3-devel python3-pip \
            alsa-utils ffmpeg \
            portaudio-devel libffi-devel openssl-devel \
            espeak-ng xclip curl wget 2>/dev/null || true
    elif command -v emerge &>/dev/null; then
        echo "  Detected emerge (Gentoo)..."
        echo "  Please install manually: python, portaudio, espeak-ng, ffmpeg, xclip"
        echo "  Example: sudo emerge dev-lang/python media-libs/portaudio app-accessibility/espeak-ng"
    elif command -v brew &>/dev/null; then
        echo "  Detected Homebrew (macOS)..."
        brew install python portaudio ffmpeg espeak curl 2>/dev/null || true
    else
        echo "  [WARN] Unknown package manager. Install manually:"
        echo "         python3 python3-venv espeak-ng ffmpeg alsa-utils xclip portaudio19-dev curl"
        echo ""
        echo "  Common package names by distro:"
        echo "    Debian/Ubuntu: sudo apt install python3-dev python3-venv espeak-ng ffmpeg portaudio19-dev xclip"
        echo "    Fedora/RHEL:   sudo dnf install python3-devel espeak-ng ffmpeg portaudio-devel xclip"
        echo "    Arch:          sudo pacman -S python espeak-ng ffmpeg portaudio xclip"
        echo "    openSUSE:      sudo zypper install python3-devel espeak-ng ffmpeg portaudio-devel xclip"
        echo "    Alpine:        sudo apk add python3 python3-dev espeak-ng ffmpeg portaudio-dev xclip"
    fi
}

install_system_deps

# ── 2. Python venv ───────────────────────────────────────────
echo ""
echo "[2/7] Python virtual environment..."

if [ ! -d "$VENV_DIR" ]; then
    PYTHON_CMD=""
    if command -v python3 &>/dev/null; then
        PYTHON_CMD="python3"
    elif command -v python &>/dev/null; then
        PYTHON_CMD="python"
    else
        echo "[ERROR] Python 3 not found. Install Python 3.10+ first." >&2
        exit 1
    fi

    # Verify minimum version
    PY_VER=$($PYTHON_CMD -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')" 2>/dev/null || echo "0.0")
    PY_MAJOR=$(echo "$PY_VER" | cut -d. -f1)
    PY_MINOR=$(echo "$PY_VER" | cut -d. -f2)
    if [ "$PY_MAJOR" -lt 3 ] || { [ "$PY_MAJOR" -eq 3 ] && [ "$PY_MINOR" -lt 10 ]; }; then
        echo "[ERROR] Python $PY_VER found but 3.10+ is required." >&2
        exit 1
    fi
    echo "  Found Python $PY_VER"

    echo "  Creating venv at $VENV_DIR ..."
    $PYTHON_CMD -m venv "$VENV_DIR"
else
    echo "  Existing venv found."
fi

PYTHON="$VENV_DIR/bin/python"
PIP="$VENV_DIR/bin/pip"

# ── 3. Python packages ──────────────────────────────────────
echo ""
echo "[3/7] Installing Python dependencies..."

$PIP install --upgrade pip setuptools wheel -q
$PIP install -r "$REQ_FILE" -q

# pyaudio for microphone input
$PIP install pyaudio speechrecognition -q 2>/dev/null || echo "  [WARN] PyAudio install failed — microphone input may be unavailable."

echo "  Done."

# ── 4. TLS certificate ──────────────────────────────────────
echo ""
echo "[4/7] TLS certificate..."

CERT_DIR="$ROOT_DIR/data/security"
CERT_FILE="$CERT_DIR/cert.pem"
KEY_FILE="$CERT_DIR/key.pem"

if [ -f "$CERT_FILE" ] && [ -f "$KEY_FILE" ]; then
    echo "  Certificate already exists."
else
    echo "  Generating self-signed certificate..."
    mkdir -p "$CERT_DIR"
    $PYTHON "$ROOT_DIR/scripts/gen_cert.py" 2>/dev/null || {
        openssl req -x509 -newkey rsa:2048 -nodes \
            -keyout "$KEY_FILE" -out "$CERT_FILE" \
            -days 365 -subj "/CN=anora-local" 2>/dev/null || \
        echo "  [WARN] Could not generate certificate. Run: $PYTHON scripts/gen_cert.py"
    }
fi

# ── 5. Data directories ─────────────────────────────────────
echo ""
echo "[5/7] Creating data directories..."

for d in backups knowledge logs memory reports runtime security session_memories users vault self_evolving; do
    mkdir -p "$ROOT_DIR/data/$d"
done
echo "  Done."

# ── 6. Ollama (local LLM) ───────────────────────────────────
echo ""
echo "[6/7] Ollama (local LLM engine)..."

if command -v ollama &>/dev/null; then
    echo "  Ollama already installed."
else
    echo "  Installing Ollama..."
    curl -fsSL https://ollama.com/install.sh | sh 2>/dev/null || {
        echo "  [WARN] Ollama auto-install failed."
        echo "         Install manually: curl -fsSL https://ollama.com/install.sh | sh"
    }
fi

# Pull a default model if Ollama is available
if command -v ollama &>/dev/null; then
    # Start Ollama if not running
    if ! ollama ps &>/dev/null 2>&1; then
        echo "  Starting Ollama daemon..."
        nohup ollama serve &>/dev/null &
        sleep 3
    fi

    # Check if any model is already pulled
    MODEL_COUNT=$(ollama list 2>/dev/null | tail -n +2 | wc -l || echo "0")
    if [ "$MODEL_COUNT" -eq 0 ]; then
        echo "  Pulling default model (llama3.2 — ~2GB download)..."
        ollama pull llama3.2 || echo "  [WARN] Model pull failed. Run later: ollama pull llama3.2"
    else
        echo "  Models already available."
    fi
fi

# ── 7. Verify installation ──────────────────────────────────
echo ""
echo "[7/7] Verifying installation..."

PASS=true

# Check Python imports
if $PYTHON -c "import requests, numpy; print('  Python packages: OK')" 2>/dev/null; then
    :
else
    echo "  [FAIL] Python packages missing"
    PASS=false
fi

# Check espeak
if command -v espeak-ng &>/dev/null || command -v espeak &>/dev/null; then
    echo "  TTS (espeak): OK"
else
    echo "  [WARN] espeak-ng not found — TTS will be unavailable"
fi

# Check audio player
if command -v aplay &>/dev/null || command -v paplay &>/dev/null || command -v ffplay &>/dev/null; then
    echo "  Audio playback: OK"
else
    echo "  [WARN] No audio player found (install alsa-utils or ffmpeg)"
fi

# Check clipboard
if command -v xclip &>/dev/null || command -v xsel &>/dev/null || command -v wl-copy &>/dev/null; then
    echo "  Clipboard: OK"
else
    echo "  [WARN] No clipboard tool found — clipboard skills unavailable"
    echo "         Install xclip (X11) or wl-clipboard (Wayland)"
fi

# Check Ollama
if command -v ollama &>/dev/null; then
    echo "  Ollama: OK"
else
    echo "  [WARN] Ollama not installed — local LLM unavailable"
fi

# Check curl
if command -v curl &>/dev/null; then
    echo "  curl: OK"
else
    echo "  [WARN] curl not found — some features may not work"
fi

# Mark setup as done
touch "$MARKER_FILE"

echo ""
echo "═══════════════════════════════════════════════════════"
if [ "$PASS" = true ]; then
    echo "  Setup complete! All core dependencies installed."
else
    echo "  Setup finished with warnings (see above)."
fi
echo ""
echo "  To start Anora:"
echo "    CLI mode:  bash start-anora.sh"
echo "    GUI mode:  bash start-anora.sh --gui"
echo "═══════════════════════════════════════════════════════"
