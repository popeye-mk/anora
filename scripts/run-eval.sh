#!/usr/bin/env bash
#
# run-eval.sh — one-command, thermal-safe RAGAS eval run for Anora.
#
# Handles the whole thing: preflight checks, picks the eval model, snapshots GPU
# VRAM/temperature, runs a background thermal guard that stops the eval if the
# GPU gets too hot, runs scripts/run_eval_batch.py, and logs everything to
# data/reports/eval-run-<timestamp>.log. The chosen model is set in
# data/anora_config.json only for the run and restored afterwards (even on Ctrl+C).
#
# Usage:
#   ./scripts/run-eval.sh                      # model=llama3.2:3b, ALL 136 cases
#   ./scripts/run-eval.sh --sample 20          # quick 20-case smoke run
#   ./scripts/run-eval.sh --model llama3.1:8b  # eval the big model (slow: see note)
#   ./scripts/run-eval.sh --temp-limit 85      # stop if GPU hits 85C (default 88)
#   ./scripts/run-eval.sh --min-score 0.35     # Finding #2 A/B: run at 0.35 ...
#   ./scripts/run-eval.sh --min-score 0.60     # ... then at 0.60 and compare
#   ./scripts/run-eval.sh --coordinator on     # §7.1 A/B: agent-coordinator ON
#   ./scripts/run-eval.sh --coordinator off    # ... vs OFF, compare the two
# (all overrides are set only for the run, then restored.)
#
# NOTE ON MODELS (GTX 1650, ~2.5 GB free VRAM):
#   - llama3.2:3b (~2 GB) FITS -> fast, no eviction, cool. Recommended default.
#   - llama3.1:8b (~4.4 GB) does NOT fit -> Ollama evicts/reloads it constantly.
#     Cooling makes that thermally safe but still SLOW. Use only if you
#     specifically want to measure the 8b model and can accept the run time.

set -uo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

MODEL="llama3.2:3b"
SAMPLE=0
TEMP_LIMIT=88
MIN_SCORE=""     # optional: override semantic_memory_min_score for the run
COORDINATOR=""   # optional: on/off — A/B the agent-coordinator layer (§7.1)

while [ $# -gt 0 ]; do
    case "$1" in
        --model)       MODEL="$2"; shift 2 ;;
        --sample)      SAMPLE="$2"; shift 2 ;;
        --temp-limit)  TEMP_LIMIT="$2"; shift 2 ;;
        --min-score)   MIN_SCORE="$2"; shift 2 ;;
        --coordinator) COORDINATOR="$2"; shift 2 ;;
        --full)        SAMPLE=0; shift ;;
        -h|--help)     grep '^#' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "Unknown argument: $1"; exit 2 ;;
    esac
done

# --- Python with the eval stack -------------------------------------------
PY=""
for cand in ".venv/bin/python" ".venv/bin/python3" "python3"; do
    if "$cand" -c "import faiss, sentence_transformers" >/dev/null 2>&1; then
        PY="$cand"; break
    fi
done
if [ -z "$PY" ]; then
    echo "ERROR: eval deps (faiss / sentence-transformers) not importable."
    echo "       Activate the venv or: python3 -m pip install -r requirements.lock"
    exit 3
fi

mkdir -p data/reports
TS="$(date +%Y%m%d_%H%M%S)"
LOG="data/reports/eval-run-${TS}.log"
log(){ echo "$@" | tee -a "$LOG"; }

log "=================== Anora eval run ${TS} ==================="
log "python : $("$PY" --version 2>&1)  ($PY)"
log "model  : $MODEL     sample: ${SAMPLE:-all}     temp-limit: ${TEMP_LIMIT}C"

# --- Preflight -------------------------------------------------------------
log "--- preflight ---"
[ -f data/eval/ground_truth.json ] || { log "ERROR: data/eval/ground_truth.json missing"; exit 4; }
log "ground_truth cases: $("$PY" -c 'import json;print(len(json.load(open("data/eval/ground_truth.json"))))' 2>/dev/null)"

# Ollama reachable? (start it pointed at the bundled models if not)
if ! curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
    log "Ollama not responding — starting 'ollama serve' (models: $REPO_ROOT/ollama/models)..."
    OLLAMA_MODELS="$REPO_ROOT/ollama/models" nohup ollama serve >/dev/null 2>&1 &
    for _ in $(seq 1 15); do
        curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1 && break
        sleep 1
    done
fi
if curl -sf http://127.0.0.1:11434/api/tags >/dev/null 2>&1; then
    log "Ollama: up"
    if ! curl -sf http://127.0.0.1:11434/api/tags 2>/dev/null | grep -q "${MODEL%%:*}"; then
        log "WARNING: model '$MODEL' not listed by Ollama. Pull it: ollama pull $MODEL"
    fi
else
    log "WARNING: Ollama still not reachable — the eval will fail on LLM calls."
fi

# GPU snapshot
if command -v nvidia-smi >/dev/null 2>&1; then
    log "GPU (before): $(nvidia-smi --query-gpu=name,memory.total,memory.used,temperature.gpu --format=csv,noheader 2>/dev/null | head -1)"
fi

# --- Set the eval model in config (backup + guaranteed restore) ------------
CFG="data/anora_config.json"
CFG_BAK="${CFG}.evalbak.${TS}"
cp "$CFG" "$CFG_BAK"
"$PY" - "$MODEL" "$MIN_SCORE" "$COORDINATOR" <<'PYEOF'
import json, sys
p = "data/anora_config.json"
c = json.load(open(p))
c["ollama_model"] = sys.argv[1]
if len(sys.argv) > 2 and sys.argv[2].strip():
    c["semantic_memory_min_score"] = float(sys.argv[2])
if len(sys.argv) > 3 and sys.argv[3].strip():
    c["coordinator_routing_enabled"] = sys.argv[3].strip().lower() in ("on", "true", "1", "yes")
json.dump(c, open(p, "w"), indent=2, ensure_ascii=False)
PYEOF
log "config: ollama_model=$MODEL${MIN_SCORE:+  min_score=$MIN_SCORE}${COORDINATOR:+  coordinator=$COORDINATOR} for this run (original backed up)"

GUARD_PID=""
cleanup(){
    [ -n "$GUARD_PID" ] && kill "$GUARD_PID" 2>/dev/null || true
    if [ -f "$CFG_BAK" ]; then mv -f "$CFG_BAK" "$CFG" && log "config: restored original ollama_model"; fi
}
trap cleanup EXIT INT TERM

# --- Background thermal guard ---------------------------------------------
if command -v nvidia-smi >/dev/null 2>&1; then
    (
        while true; do
            t="$(nvidia-smi --query-gpu=temperature.gpu --format=csv,noheader,nounits 2>/dev/null | head -1)"
            if [ -n "$t" ] && [ "$t" -ge "$TEMP_LIMIT" ] 2>/dev/null; then
                echo "[THERMAL GUARD] GPU ${t}C >= ${TEMP_LIMIT}C — stopping the eval." | tee -a "$LOG"
                pkill -9 -f run_eval_batch.py 2>/dev/null
                break
            fi
            sleep 5
        done
    ) &
    GUARD_PID=$!
    log "thermal guard: active (limit ${TEMP_LIMIT}C)"
fi

# --- Run -------------------------------------------------------------------
log "--- running eval (this can take a while) ---"
"$PY" scripts/run_eval_batch.py --sample "$SAMPLE" 2>&1 | tee -a "$LOG"
rc=${PIPESTATUS[0]}

if command -v nvidia-smi >/dev/null 2>&1; then
    log "GPU (after): $(nvidia-smi --query-gpu=memory.used,temperature.gpu --format=csv,noheader 2>/dev/null | head -1)"
fi

log "--------------------------------------------------------------"
if [ "$rc" -eq 0 ]; then
    log "✅ Eval finished. Results: data/eval/results.json + data/eval/results.csv"
else
    log "⚠️  Eval exited $rc (interrupted, thermal stop, or failures). See log."
fi
log "Full log: $LOG"
exit "$rc"
