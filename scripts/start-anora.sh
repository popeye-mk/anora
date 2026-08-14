#!/usr/bin/env bash
# ──────────────────────────────────────────────────────────────
#  start-anora.sh  –  Cross-platform launcher for Anora (Linux / macOS)
#  Automatically runs setup on first launch.
#  Works on any Linux distro and macOS.
# ──────────────────────────────────────────────────────────────
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
ROOT_DIR="$(dirname "$SCRIPT_DIR")"
ANORA_PY="$ROOT_DIR/anora.py"
SETUP_SCRIPT="$SCRIPT_DIR/setup-anora.sh"
MARKER_FILE="$ROOT_DIR/.setup_done"

# ── Verify anora.py exists ──────────────────────────────────
if [ ! -f "$ANORA_PY" ]; then
    echo "[ERROR] anora.py not found at $ANORA_PY" >&2
    exit 1
fi

# ── Auto-setup on first run ─────────────────────────────────
if [ ! -f "$MARKER_FILE" ]; then
    echo "First run detected — running setup..."
    echo ""
    if [ -f "$SETUP_SCRIPT" ]; then
        bash "$SETUP_SCRIPT"
    else
        echo "[ERROR] Setup script not found at $SETUP_SCRIPT" >&2
        exit 1
    fi
    echo ""
fi

# ── Resolve Python (prefer venv) ────────────────────────────
if [ -f "$ROOT_DIR/.venv/bin/python" ]; then
    PYTHON="$ROOT_DIR/.venv/bin/python"
elif command -v python3 &>/dev/null; then
    PYTHON="python3"
elif command -v python &>/dev/null; then
    PYTHON="python"
else
    echo "[ERROR] Python not found. Install Python 3.10+ first." >&2
    exit 1
fi

echo "[info] Using Python: $PYTHON"

# ── Pre-start checks ────────────────────────────────────────
CERT="$ROOT_DIR/data/security/cert.pem"
KEY="$ROOT_DIR/data/security/key.pem"
if [ ! -f "$CERT" ] || [ ! -f "$KEY" ]; then
    echo "[WARN] HTTPS cert/key missing in data/security/. Run: $PYTHON scripts/gen_cert.py"
fi

if [ -z "${JARVIS_PIN:-}" ]; then
    echo "[WARN] JARVIS_PIN is not set. Remote auth token endpoint will be unavailable."
fi

# ── Ensure Ollama is running AND can see our models ──────────
ensure_ollama() {
    if [ -d "$ROOT_DIR/ollama/models" ]; then
        export OLLAMA_MODELS="$ROOT_DIR/ollama/models"
    fi

    if ! command -v ollama &>/dev/null; then
        echo "[WARN] Ollama not found. Install from https://ollama.com or skip local LLM."
        return
    fi

    # Which model does Anora expect?
    WANT_MODEL="$(python3 -c 'import json;print(json.load(open("'"$ROOT_DIR"'/data/anora_config.json")).get("ollama_model","llama3.2:3b"))' 2>/dev/null || echo "llama3.2:3b")"
    WANT_BASE="${WANT_MODEL%%:*}"

    daemon_sees_model() {
        curl -sf http://127.0.0.1:11434/api/tags 2>/dev/null | grep -q "$WANT_BASE"
    }

    if curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
        # Daemon already running — but does it see our models?
        # (A system-service Ollama started at boot uses ~/.ollama/models,
        #  NOT the repo's ollama/models — every LLM call then 404s.)
        if daemon_sees_model; then
            return
        fi
        echo "[WARN] Ollama is running but can't see model '$WANT_MODEL'."
        echo "[info] Restarting Ollama with the project model folder..."
        pkill -f "ollama serve" 2>/dev/null || true
        # systemd service? stop it for this session so our env applies.
        systemctl is-active --quiet ollama 2>/dev/null && sudo systemctl stop ollama 2>/dev/null || true
        sleep 2
    else
        echo "[info] Starting Ollama in background..."
    fi

    nohup ollama serve &>/dev/null &
    for _ in $(seq 1 10); do
        curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1 && break
        sleep 1
    done

    if daemon_sees_model; then
        echo "[OK] Ollama up — model '$WANT_MODEL' available."
    else
        echo "[WARN] Ollama still can't see '$WANT_MODEL'."
        echo "       Model folder: ${OLLAMA_MODELS:-'(default ~/.ollama/models)'}"
        echo "       Fix: ollama pull $WANT_MODEL   (or check the folder above)"
    fi
}

ensure_ollama

# ── Launch Anora ─────────────────────────────────────────────
MODE="${1:-cli}"
cd "$ROOT_DIR"

if [ "$MODE" = "--gui" ] || [ "$MODE" = "-g" ]; then
    echo "Starting Anora (GUI mode)..."
    # GUI mode: browser is the interface + voice. Tell Anora to skip the host
    # wake-word mic listener and its own spoken prompts so the host doesn't
    # fight the browser's audio (no mic feedback, no double voice).
    # Serve plain HTTP on localhost: http://127.0.0.1 is still a browser
    # "secure context" (mic + location work) but avoids the self-signed-cert
    # "Not secure" warning that HTTPS shows for a local server.
    export ANORA_SERVER_HTTPS=0
    ANORA_GUI_MODE=1 $PYTHON "$ANORA_PY" &
    ANORA_PID=$!

    # Wait for server to come up (max 30s)
    SERVER_URL="http://127.0.0.1:8787/"
    for i in $(seq 1 30); do
        if ! kill -0 "$ANORA_PID" 2>/dev/null; then
            echo "[ERROR] Anora process exited unexpectedly." >&2
            exit 1
        fi
        if curl -sSk "$SERVER_URL" -o /dev/null 2>/dev/null; then
            echo "[OK] Anora server ready at $SERVER_URL"
            # Try to open in browser (works on any Linux desktop)
            if command -v xdg-open &>/dev/null; then
                xdg-open "$SERVER_URL" 2>/dev/null &
            elif command -v open &>/dev/null; then
                open "$SERVER_URL" 2>/dev/null &
            elif command -v sensible-browser &>/dev/null; then
                sensible-browser "$SERVER_URL" 2>/dev/null &
            elif [ -n "${BROWSER:-}" ]; then
                $BROWSER "$SERVER_URL" 2>/dev/null &
            fi
            echo "Anora is running (PID $ANORA_PID). Press Ctrl+C to stop."
            wait "$ANORA_PID"
            exit 0
        fi
        sleep 1
    done

    echo "[WARN] Server not reachable at $SERVER_URL after 30s. Check logs."
    wait "$ANORA_PID"
else
    echo "Starting Anora (CLI mode)..."
    $PYTHON "$ANORA_PY"
fi
