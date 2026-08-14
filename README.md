# Anora Workspace

Last refreshed: 2026-03-19

## Quick Start

### Windows
1. Open PowerShell.
2. Go to the workspace: `cd V:\jarvis`
3. Run: `.\Start-Anora.ps1`

### Linux / macOS
1. Open a terminal.
2. Go to the workspace: `cd /path/to/anora`
3. Run: `bash start-anora.sh`

> **First run?** Both launchers auto-run setup (installs dependencies, creates venv, generates TLS cert, installs Ollama).

📖 **Platform-specific guides:**
- [README-WINDOWS.md](README-WINDOWS.md) — Full Windows setup, troubleshooting, script reference
- [README-LINUX.md](README-LINUX.md) — Full Linux setup (all distros), systemd service, troubleshooting

## Before Start Checklist

- `README.md` exists and `anora.py` exists.
- `data/cert.pem` and `data/key.pem` exist for HTTPS.
- `JARVIS_PIN` is set for remote token auth.
- If email alerts are needed: set SMTP vars (`ANORA_SMTP_HOST`, `ANORA_SMTP_USER`, `ANORA_SMTP_PASS`, ...).

## Project Layout

```
anora/
├── anora.py               Main application entrypoint
├── server.py              HTTPS remote-access server
├── Start-Anora.ps1        Windows launcher (calls scripts/)
├── start-anora.sh         Linux/macOS launcher (calls scripts/)
├── README-WINDOWS.md      Windows setup guide
├── README-LINUX.md         Linux setup guide
├── anora_core/             Core modules (extensions, Belgium KB, config, utils)
├── anora_services/         Shared services (Ollama, STT, TTS, voice I/O)
├── languages/              Language profiles, parser, localized text
├── scripts/                Launchers & setup scripts (Windows + Linux)
├── data/                   Runtime JSON state and logs
├── tests/                  Integration tests
├── docs/                   User and operator documentation
├── assets/                 Icons and future UI assets
├── JarvisSafe/             Safe local operations area (managed by Anora)
└── session_memories/       Runtime session storage (managed by Anora)
```

## Language Support

- English
- Dutch (`nl-NL`)
- French (`fr-FR`)

### Optional Better Belgian Dutch TTS (Piper)

Windows default Dutch voice is often `nl-NL` and may sound less Flemish. Anora can automatically prefer a local Piper voice for Dutch when these files exist:

- `assets/tts/piper/piper/piper.exe`
- `assets/tts/piper/nl_BE-nathalie-medium.onnx`
- `assets/tts/piper/nl_BE-nathalie-medium.onnx.json`
- `assets/tts/piper/fr_BE-nathalie-medium.onnx` (optional, for French Piper voice)

Recommended Belgian Dutch accent (default in config):
- `nl_BE-nathalie-medium` (more natural and warm, usually best first choice)

Alternative:
- `nl_BE-rdh-medium` (different timbre; useful if you prefer this voice color)

Download links:
- Piper Windows binary: `https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip`
- Nathalie medium model: `https://huggingface.co/rhasspy/piper-voices/resolve/main/nl/nl_BE/nathalie/medium/nl_BE-nathalie-medium.onnx`
- Nathalie medium config: `https://huggingface.co/rhasspy/piper-voices/resolve/main/nl/nl_BE/nathalie/medium/nl_BE-nathalie-medium.onnx.json`

Behavior:
- If speech language is Dutch and Piper files are present, Anora uses Piper first.
- If speech language is French and the French Piper model exists, Anora uses Piper first.
- If Piper is missing or fails, Anora falls back to Windows TTS automatically.

Quick install in this workspace:

```powershell
New-Item -ItemType Directory -Force -Path assets/tts/piper | Out-Null
Invoke-WebRequest -Uri "https://github.com/rhasspy/piper/releases/download/2023.11.14-2/piper_windows_amd64.zip" -OutFile "assets/tts/piper/piper_windows_amd64.zip"
Expand-Archive -Path "assets/tts/piper/piper_windows_amd64.zip" -DestinationPath "assets/tts/piper" -Force
Invoke-WebRequest -Uri "https://huggingface.co/rhasspy/piper-voices/resolve/main/nl/nl_BE/nathalie/medium/nl_BE-nathalie-medium.onnx" -OutFile "assets/tts/piper/nl_BE-nathalie-medium.onnx"
Invoke-WebRequest -Uri "https://huggingface.co/rhasspy/piper-voices/resolve/main/nl/nl_BE/nathalie/medium/nl_BE-nathalie-medium.onnx.json" -OutFile "assets/tts/piper/nl_BE-nathalie-medium.onnx.json"
Invoke-WebRequest -Uri "https://huggingface.co/rhasspy/piper-voices/resolve/main/fr/fr_FR/siwis/medium/fr_FR-siwis-medium.onnx" -OutFile "assets/tts/piper/fr_FR-siwis-medium.onnx"
Invoke-WebRequest -Uri "https://huggingface.co/rhasspy/piper-voices/resolve/main/fr/fr_FR/siwis/medium/fr_FR-siwis-medium.onnx.json" -OutFile "assets/tts/piper/fr_FR-siwis-medium.onnx.json"
```

Config keys in `anora.py`:
- `piper_enabled`
- `piper_prefer_for_dutch`
- `piper_prefer_for_french`
- `piper_executable_path`
- `piper_model_nl_be_path`
- `piper_model_fr_be_path`
- `piper_speaker_id`
- `piper_speed` (default `0.9`; `1.0` normal, lower is slower, higher is faster)

Language command examples:
- `Anora set language to english`
- `Anora set language to dutch`
- `Anora set language to french`

## Supported Topics & Keywords

Anora understands questions about these Belgian topics in English, Dutch, and French:

### 1. Doctor Appointments
- **Keywords:** doctor, gp, huisarts, médecin, appointment, afspraak, rendez-vous, mutuality, mutualiteit, mutualité

### 2. Taxes
- **Keywords:** tax, belasting, impôt, impot, aangifte, déclaration, myminfin, tax-on-web

### 3. Municipality Services
- **Keywords:** municipality, commune, gemeente, address, registration, civil, domicile, inschrijven

### 4. Transport
- **Keywords:** train, bus, sncb, nmbs, de lijn, stib, mivb, tec, transport, metro, tram

### 5. Duty Pharmacy
- **Keywords:** pharmacy, apotheek, pharmacie, wachtapotheek, pharmacie de garde, duty pharmacy, night pharmacy, open pharmacy

### 6. Holidays & Public Days
- **Keywords:** holiday, feestdag, congé, conge, vakantie, school closed, vacances, public holiday, bank holiday, national day

### 7. eBox (Digital Mailbox)
- **Keywords:** ebox, e-box, digital mailbox, myebox, government mail, official documents, digitale brievenbus, boite aux lettres

## Example Questions

- *English:* "How do I book a doctor appointment?" / "Tell me about Belgian taxes" / "What's the duty pharmacy near me?"
- *Dutch:* "Hoe maak ik een doktersafspraak?" / "Vertel me over Belgische belastingen" / "Wat is de wachtapotheek in mijn buurt?"
- *French:* "Comment faire un rendez-vous chez le médecin?" / "Parlez-moi des impôts belges" / "Quelle est la pharmacie de garde près de moi?"

## Documentation Index

- `README-WINDOWS.md` — Windows setup & usage guide
- `README-LINUX.md` — Linux setup & usage guide (all distros)
- `docs/HOW-TO-USE-EN.txt` — User guide in English
- `docs/HOW-TO-USE-NL.txt` — Handleiding in Dutch
- `docs/HOW-TO-USE-FR.txt` — Guide d'utilisation en Français
- `docs/VOCABULARY-REFERENCE-EN.txt` — Detailed keywords and examples (English)
- `docs/VOCABULARY-REFERENCE-NL.txt` — Gedetailleerde trefwoorden (Dutch)
- `docs/VOCABULARY-REFERENCE-FR.txt` — Mots-clés détaillés (Français)
- `docs/PROJECT-STRUCTURE.txt`

## Running Tests

```powershell
cd V:\\jarvis
.\.venv\Scripts\Activate.ps1
python -m pytest tests/ -q
```

## Running the Evaluation Suite

The certification evaluation pipeline scores Anora across 136 test cases
in English, Dutch, and French. It measures routing accuracy, faithfulness,
relevancy, latency, and throughput using fully local Ollama inference.

```powershell
cd V:\\jarvis
.\.venv\Scripts\Activate.ps1

# Run the full batch evaluation (requires Ollama running with llama3.1:8b)
python scripts/run_eval_batch.py

# Results are written to:
#   data/eval/results.csv   — flat CSV (one row per test case)
#   data/eval/results.json  — structured JSON with metadata + summary
#   data/eval/history/       — timestamped copies of each run
```

### Evaluation Output Schema

| Column | Description |
|---|---|
| `test_id` | Unique case identifier (e.g. `en_safety_001`) |
| `language` | `en`, `nl`, or `fr` |
| `agent_id` | Which of the 11 agents handled this query |
| `skill_id` | Specific skill function that executed |
| `subdomain` | Capability area (emergency, scam, vitals, etc.) |
| `latency_ms` | End-to-end response time in milliseconds |
| `retrieval_hit` | 1 if FAISS returned the expected context, 0 otherwise |
| `faithfulness` | RAGAS-style score (0–1): are claims grounded in context? |
| `relevancy` | RAGAS-style score (0–1): does the answer address the query? |
| `tps` | Tokens per second from Ollama inference |

### Individual Evaluation Scripts

```powershell
# RAGAS faithfulness + relevancy scoring
python scripts/eval_ragas.py

# Mean Reciprocal Rank on FAISS retrieval
python scripts/eval_mrr.py

# Pre-stage gate check (alias audit + skill coverage + full test suite)
python scripts/pre_stage_check.py
```

## Blind-Friendly / Accessibility Setup

Anora is designed as a **blind-accessible home AI assistant**. Accessibility
is not a toggle — it is built into the architecture.

### Dual-Mode Speaker

The `Speaker` class operates in two modes:

- **`"dual"`** (default) — Both TTS voice output and text console are active.
  Every response is spoken aloud AND printed.
- **`"text"`** — Voice muted; text-only output for quiet environments.
  Say "mute" to enter this mode, "unmute" to return to dual mode.

**Critical safety property:** Even when muted, the Speaker **always prints**
text to the console. Link-approval prompts, safety warnings, and emergency
messages are never silently suppressed.

### The Security Approval Gate

When Anora is asked to open an external link (e.g. "open the Belgian tax portal"):

1. The domain is checked against **5.99 million blocklist entries** (malware,
   phishing, adult, crypto-scam, threat IPs).
2. If the domain is blocked, the user is told why — no silent navigation.
3. If the domain is safe, the risk level (low/medium/high) is **announced
   aloud** so visually-impaired users can make an informed decision.
4. The user must give explicit voice consent ("yes", "no", or "always").
5. High-risk actions additionally require PIN confirmation.
6. Every decision is audit-logged.

### Simplified Mode for Elderly Users

Per-user `simplified_mode` provides:
- Slower TTS speed for easier comprehension
- Restricted command set (essential skills only)
- "What?" / "Huh?" / "Wat?" replays the last response
- Louder volume adjustments

Enable via: `"Anora, enable simplified mode for [user]"`

### Voice Interaction Cycle

1. **Listen** — STT captures speech (with configurable timeout)
2. **Respond** — LLM generates answer (local Ollama, zero cloud calls)
3. **Speak** — Dual-mode output (voice + text simultaneously)
4. **Barge-in** — User can interrupt mid-speech at any time

## Technical Report

For the full technical certification report including evaluation charts,
security architecture detail, and per-agent performance data, see:

- [`docs/Anora_Technical_Report.md`](docs/Anora_Technical_Report.md)

## Security Alert And Shutdown

When remote brute-force authentication is detected, Anora will:
- Send a security alert email (if SMTP is configured).
- Schedule an automatic process shutdown.

Alert delivery is disabled until all required email settings are configured. There is no default recipient fallback.

Environment variables:
- `ANORA_SECURITY_ALERT_TO` destination email address.
- `ANORA_SECURITY_ALERT_FROM` optional sender email address (defaults to SMTP user if omitted).
- `ANORA_SMTP_HOST` SMTP host.
- `ANORA_SMTP_PORT` SMTP port (default `587`; use `465` for implicit TLS).
- `ANORA_SMTP_USER` SMTP username.
- `ANORA_SMTP_PASS` SMTP password.
- `ANORA_SMTP_STARTTLS` use STARTTLS (`1` enabled, `0` disabled; ignored when port is `465`).
- `ANORA_SECURITY_TEST_COOLDOWN` cooldown in seconds for manual `test security alert` (default `3600`).
- `ANORA_SHUTDOWN_ON_BRUTEFORCE` auto-shutdown toggle (`1` enabled, `0` disabled).
- `ANORA_SHUTDOWN_DELAY` delay before process exit in seconds (default `2`).

Validation:
- Use `status` to see whether `security_alert_email` is ready.
- Use `diagnostics` or `check health` to see missing alert settings.
- Use `test security alert` to trigger a manual test email after SMTP is configured.

Security test checklist:
- [x] 2026-03-21: Fresh-process manual trigger validated (`test security alert`).
- [x] 2026-03-21: Audit trail validated (`security_test_alert_dispatched` and `security_email_sent`).
- [ ] Weekly: run one manual alert email test to verify SMTP health and credentials.

## Critical Configuration Settings

These settings are intentionally configured and should **NOT** be changed without understanding the impact:

- **`server_host: "0.0.0.0"`** — Must be `0.0.0.0` for remote network access. Changing to `127.0.0.1` will block remote clients (e.g., `192.168.178.89:8787`).
- **`piper_speed: 0.9`** — Slower, more natural Belgian Dutch speech. Do not increase above `1.0` (faster) unless you prefer rushed audio.
- **GUI Audio via Web Speech Synthesis** — The GUI (`console.html`) now speaks responses aloud with female voice preference and 1.5x rate for naturalness. Removing this breaks audio in browser mode.
- **Female Voice Selection (Dutch)** — `selectPreferredVoice()` function in `console.html` prioritizes female Dutch voices (Nathalie, Claire, Nancy, etc.) for better UX.

## Maintenance Rules

1. Run Anora from `Start-Anora.ps1` (Windows) or `start-anora.sh` (Linux/macOS).
2. Keep runtime data inside `data/` only.
3. Keep docs in `docs/` only.
4. Keep tests in `tests/` only.
5. Refresh this README date when structure changes.
6. Do not modify critical config settings listed above without consulting this README first.

## Runtime Data Files

Expected in `data/`:
- `approvals.json`
- `memory.json`
- `pending.json`
- `notes.json`
- `tasks.json`
- `reminders.json`
- `anora_audit.log`
- `belgian_knowledge.json`
- `knowledge_cache.json` (created when needed)

## Notes

- `anora.py` points all runtime storage to `data/`.
- Language expansion happens in `languages/` and docs in `docs/`.
- `JarvisSafe/` and `session_memories/` are managed at runtime — do not delete them.



