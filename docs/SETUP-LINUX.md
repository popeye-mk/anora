# Anora — Linux Rebuild & Recovery Guide

**Purpose:** everything needed to bring Anora back up from scratch on a Linux machine —
or to restore her if this folder/disk is ever lost. Written 2026-07-16.

This pairs with:
- `requirements.lock` — exact Python package versions (the real `.venv`, Python 3.12.3).
- `requirements.txt` — the human-readable top-level dependency list.
- The `.bundle` backups on your backup drive (`/media/<user>/<backup-drive>/anora-backups/`).

---

## 0. TL;DR restore from a backup bundle

If you still have a `.bundle` file (e.g. on your backup drive):

```bash
git clone "/media/<user>/<backup-drive>/anora-backups/anora_YYYYMMDD_HHMMSS.bundle" anora
cd anora
```

That restores all source + history. Then do sections 2–5 to rebuild the runtime
(the venv, models, and system packages are NOT in the bundle — they're regenerated below).

---

## 1. System prerequisites

Anora needs Python **3.12** (not 3.10/3.11 — the code uses `datetime.UTC` and a
3.12-built `faiss-cpu`). Install the interpreter and the native libraries that the
audio and TTS stack compile against:

```bash
sudo apt update
sudo apt install -y \
    python3.12 python3.12-venv python3.12-dev \
    portaudio19-dev \        # required to build PyAudio (mic input)
    espeak-ng \              # TTS fallback backend (also used for EN)
    ffmpeg                   # audio playback fallback (aplay/paplay/ffplay)
```

> If `sr.Microphone()` reports "no microphone" at startup, it almost always means
> `PyAudio`/`portaudio19-dev` didn't install — re-check this step. (This exact issue
> was diagnosed and fixed on 2026-07-16.)

---

## 2. Python environment

```bash
cd anora
python3.12 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip

# Exact reproduction (recommended — matches the machine this was captured on):
pip install -r requirements.lock

# …or a fresh resolve from the top-level list:
# pip install -r requirements.txt
```

Notes:
- `requirements.lock` includes the **full CUDA/torch stack** (this machine has an
  NVIDIA GPU — GTX 1650). On a CPU-only box, instead install the CPU torch build
  first (`pip install torch --index-url https://download.pytorch.org/whl/cpu`) then
  `pip install -r requirements.txt`.
- First run downloads the sentence-transformers embedding model (~90 MB) automatically.

---

## 3. Ollama (local LLM)

Anora talks to a local Ollama server. Install Ollama, then pull the two models she uses:

```bash
# install: https://ollama.com/download  (or: curl -fsSL https://ollama.com/install.sh | sh)
ollama pull llama3.1:8b     # primary generation model
ollama pull llama3.2:3b     # fast fallback / low-VRAM + eval model
```

Config (in `data/anora_config.json` / code defaults):
- `ollama_keep_alive = 5m`, `ollama_num_ctx = 8192`, `ollama_num_gpu = -1`,
  `ollama_temperature = 0.3`, `ollama_num_predict = 768`.

> **VRAM note (GTX 1650, ~2.5 GB free):** `llama3.1:8b` does not fit and causes
> constant model eviction + overheating (~86 °C). For eval batches and low-VRAM use,
> point Anora at `llama3.2:3b`. Run heavy eval on the Dell OptiPlex if available.

---

## 4. Piper TTS (Dutch/French voices)

Anora uses Piper for NL/FR speech (English falls back to espeak/SAPI). The binary and
voice models live in the repo:

- Binary: `third_party/piper/piper/piper`
- Models: `assets/tts/piper/nl_BE-nathalie-medium.onnx`, `assets/tts/piper/fr_FR-siwis-medium.onnx`

> These are **not** in the git bundle (large binaries, git-ignored). Keep them in your
> full folder copy on your backup drive. If lost, re-download the Piper release and
> the two voice models, and update the paths in `data/anora_config.json`
> (`piper_executable_path`, `piper_model_nl_be_path`, `piper_model_fr_be_path`).
> After moving machines, fix these absolute paths — they currently point at this
> install's location.

---

## 5. First run

```bash
export JARVIS_PIN=<your 6+ char alphanumeric PIN>   # required for remote/high-risk actions
source .venv/bin/activate
bash start-anora.sh --gui        # or: python3 anora.py
```

Checklist for a healthy start:
- No `"No microphone detected"` warning (section 1).
- Ollama reachable (no 404s on LLM calls) — `ollama serve` running.
- TLS certs auto-generate on first run into `data/security/` (git-ignored).

---

## 6. What is and isn't backed up

| Item | In git bundle? | In full folder copy? | How to recover otherwise |
|---|---|---|---|
| Source code + history | ✅ yes | ✅ yes | clone the bundle |
| `requirements.lock` / configs | ✅ yes | ✅ yes | in repo |
| Python `.venv` (5.3 GB) | ❌ no | ❌ (excluded) | `pip install -r requirements.lock` |
| Ollama models (6.5 GB) | ❌ no | ❌ (excluded) | `ollama pull` (section 3) |
| Piper binary + voices (~180 MB) | ❌ no | ✅ keep in folder copy | re-download Piper release |
| Your data (memory, vault, notes) | ❌ no | ✅ yes | **only** in the folder copy — keep it! |

> **Important:** your personal data (`data/memory/`, `data/vault/`, `data/users/`,
> `data/runtime/`) is git-ignored, so it is **not** in the bundles. It only survives in
> the full folder copy on your backup drive. Keep doing the manual folder copy for
> that data; use the bundles for code/history.

---

## 6a. Optional: higher-accuracy contradiction safety check (spaCy)

The self-audit contradiction checks (which guard allergy / medication /
emergency facts) default to a clause-bounded **heuristic** negation scope. An
opt-in **spaCy dependency-parse** backend is more accurate on paraphrased
negations. It is not required — the system falls back to the heuristic if spaCy
isn't installed.

To enable:

```bash
source .venv/bin/activate
pip install "spacy==3.8.*"
python -m spacy download en_core_web_sm
```

Then in `data/anora_config.json`:

```json
"self_audit_negation_use_dependency_parse": true,
"self_audit_spacy_model": "en_core_web_sm"
```

The regression tests in `tests/test_self_audit_negation.py` automatically run
the spaCy-backed assertions once the model is installed (they skip otherwise).

---

## 5a. CLI mode vs GUI mode (avoiding the voice "fight")

Anora launches the same app two ways:

- **CLI mode** — `bash start-anora.sh` (or `python3 anora.py`). Full host experience:
  typed commands **and** the wake-word microphone listener, with replies spoken
  through the host's speakers.
- **GUI mode** — `bash start-anora.sh --gui`. Opens the browser console and runs the
  **browser as the interface and voice**. In this mode the launcher sets
  `ANORA_GUI_MODE=1`, which tells Anora to **not** start the host wake-word mic
  listener and to stay silent for its own prompts — so the host can't hear or talk
  over the browser's audio (no mic feedback, no double voice). Dutch/French replies
  play via server Piper; English via the browser's Web Speech API.

So run CLI mode when you want to talk to the host directly, and GUI mode when you
work in the browser. They no longer fight because only one side owns the microphone
and speakers at a time. (Under the hood: GUI mode skips the mic listener;
`gui_voice_output` defaults to `browser` so the host doesn't also speak.)

**Launchers all use GUI mode:**
- The **Electron desktop app** (`desktop/`) spawns Anora with `ANORA_GUI_MODE=1`.
- A ready-made **desktop shortcut** is provided at `anora.desktop` (runs
  `start-anora.sh --gui`). Install it with:

  ```bash
  cp anora.desktop ~/.local/share/applications/anora.desktop
  cp anora.desktop ~/Desktop/anora.desktop      # optional: on the desktop too
  chmod +x ~/Desktop/anora.desktop
  gio set ~/Desktop/anora.desktop metadata::trusted true   # GNOME: allow launching
  ```

  If your project isn't at `/path/to/anora`, edit the `Exec`,
  `Path`, and `Icon` lines in the file to your actual path.

---

## 6c. Test gate — one command for green/red

Before backing up or after any change, run the suite through the gate:

```bash
./scripts/run-tests.sh                 # full suite
./scripts/run-tests.sh tests/test_self_audit.py   # a subset
./scripts/run-tests.sh -k negation     # any pytest args pass through
```

It uses the project `.venv` (Python 3.12), prints a clear **GREEN / RED**, exits
non-zero on failure (so "green before you bundle" is easy to enforce), and writes
a log to `data/reports/` (git-ignored).

Skips are expected and fine — tests that need an absent optional dependency are
**skipped, not failed**, so green stays trustworthy:
- `requires_spacy` tests skip unless spaCy + `en_core_web_sm` are installed.
- The Windows SAPI/PowerShell TTS tests skip on non-Windows.
- Anything importing an absent native lib skips rather than erroring.

**Known caveat:** `tests/test_self_evolving_skill.py` can fail when the *full*
suite runs in one process due to a test-ordering/`sys.modules` isolation quirk
(it passes when run alone). If you see those fail in a full run, re-run just that
file to confirm: `./scripts/run-tests.sh tests/test_self_evolving_skill.py`.
(Tracked as a P2 cleanup, unrelated to product code.)

---

## 6b. Troubleshooting: surface hidden failures

Anora swallows many errors on purpose (so one failing backend doesn't crash her).
That resilience can also *hide* a real problem — a failing component keeps working
via a fallback and you never see why. When chasing such a ghost, turn on
**re-raise mode**: `report_error()` then re-raises the exception instead of letting
the hot-path handler swallow it, so the real traceback surfaces.

Enable per-session without editing anything:

```bash
ANORA_DEBUG_RERAISE=1 python3 anora.py
```

…or persist it in `data/anora_config.json`:

```json
"debug_reraise_errors": true
```

Leave it **off** for normal use — it's a debugging aid, not a production setting.
All swallowed errors are always written to `data/reports/anora_errors.log` regardless.

---

## 6d. Running the RAGAS eval (go-live procedure)

One command handles preflight, model selection, GPU logging, a thermal guard, and
result saving:

```bash
./scripts/run-eval.sh                      # llama3.2:3b, all 136 cases (recommended)
./scripts/run-eval.sh --sample 20          # quick smoke run first
./scripts/run-eval.sh --min-score 0.35     # Finding #2 A/B — run this ...
./scripts/run-eval.sh --min-score 0.60     # ... then this, and compare
./scripts/run-eval.sh --model llama3.1:8b  # eval the big model (see VRAM note)
```

It sets `ollama_model` (and optionally `semantic_memory_min_score`) **only for the
run** and restores your config afterwards — even on Ctrl+C or a thermal stop.
Results land in `data/eval/results.json` + `results.csv`; a full log goes to
`data/reports/eval-run-<timestamp>.log`.

**Model choice — the key hardware fact.** The GTX 1650 has ~2.5 GB free VRAM:
- `llama3.2:3b` (~2 GB) **fits** → fast, no eviction, cool. **Use this** for a clean run.
- `llama3.1:8b` (~4.4 GB) does **not** fit → Ollama evicts/reloads it constantly.
  The new cooling makes that *thermally* safe but it's still **slow**. Only pick 8b
  if you specifically want to measure it and can accept the run time.

  > If 8b never fits this GPU, then in normal use Anora is also stuck evicting it —
  > so consider setting `ollama_model` to `llama3.2:3b` permanently on this machine
  > (production and eval then match). That's a quality-vs-speed call for you to make.

The eval report prints: Faithfulness, Relevancy, RAGAS Combined, Routing Accuracy
(agent), Retrieval Hit Rate, MRR. (There is no subdomain metric — see analysis §7.4.)

**Preflight the runner does for you:** checks `ground_truth.json` (136 cases), starts
`ollama serve` if it isn't running, warns if the chosen model isn't pulled, and
snapshots GPU VRAM/temperature before and after.

---

## 7. Known good versions (at capture time)

- Python **3.12.3**
- torch **2.13.0** (CUDA cu13), faiss-cpu **1.13.2**, sentence-transformers **5.3.0**,
  transformers **5.13.1**, numpy **2.4.3**, scikit-learn **1.9.0**, scipy **1.18.0**
- Ollama models: `llama3.1:8b`, `llama3.2:3b`
- Full pin list: `requirements.lock` (94 packages)
