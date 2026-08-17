# Anora

**A local-first, privacy-first AI home assistant for Belgian households.**
Trilingual (English / Nederlands / Français), fully offline, and built to be
genuinely useful at home — from smart-home control to elderly care to knowing
when the pharmacy is open.

No cloud. No accounts. No data leaves your machine.

---

## What she can do

**185 skills across 31 modules**, including:

- **Conversation & knowledge** — local LLM (Ollama), semantic memory (FAISS),
  Belgium knowledge base (42 trilingual topics), document Q&A, web search
  (optional, with a real on/off switch)
- **Voice** — neural Piper voices for all three languages, wake word,
  barge-in interruption, browser or host audio
- **Smart home** — Home Assistant + MQTT, device registry, routines,
  IF-THEN automation rules, Wake-on-LAN
- **Care & safety** — emergency protocols (gas / fire / intruder / medical /
  flood), fall detection, panic words, medication tracking with family
  escalation, guardian mode, daily check-ins
- **Belgian daily life** — garbage collection schedules, on-call pharmacy,
  tax deadlines, school holidays, energy contracts, official service links
- **Health** — vitals logging with trends, appointments, break reminders
- **Security & privacy** — encrypted document vault, privacy audit, scam
  detection with Safeonweb.be alerts, DNS filtering (5.9M+ blocked domains),
  network monitoring, DDoS detection
- **Productivity** — tasks, reminders, notes, macros, clipboard, file search
- **Self-awareness** — she indexes her own codebase, diagnoses her own test
  failures, and can build new skills from a description

**Accessibility is architecture, not an afterthought:** every response is
spoken *and* printed, link-opening announces risk levels aloud for blind
users, and a simplified mode (slower speech, restricted commands, "What?"
repeats) is built in for elderly users.

## Quick start

### Linux / macOS

```bash
git clone https://github.com/popeye-mk/anora.git
cd anora
./scripts/start-anora.sh --gui    # browser GUI at http://127.0.0.1:8787
./scripts/start-anora.sh          # or CLI mode (terminal + voice)
```

First run auto-installs everything: system packages, Python venv,
dependencies, TLS certificate, Ollama + the default model (llama3.2:3b,
~2GB). See [docs/SETUP-LINUX.md](docs/SETUP-LINUX.md) for details,
desktop shortcuts, and troubleshooting.

### Windows

```powershell
git clone https://github.com/popeye-mk/anora.git
cd anora
.\Start-Anora.ps1
```

First run auto-installs Python (via winget), the venv, dependencies, and
Ollama. See [README-WINDOWS.md](README-WINDOWS.md).

### Requirements

- Python 3.10+
- ~8GB RAM (the 3B model runs fine on CPU; a GPU makes it faster)
- ~5GB disk for the LLM model and voices
- Microphone + speakers for voice mode (optional — text works fully)

### Neural voices (optional, recommended)

Anora speaks with [Piper](https://github.com/rhasspy/piper) neural voices.
The models (~60MB each) download from HuggingFace — see
`assets/tts/piper-windows/README.txt` (Windows) or
[docs/SETUP-LINUX.md](docs/SETUP-LINUX.md) (Linux). Without them she falls
back to the system voice (espeak / SAPI).

## Using her

Open the GUI, click **Tools**, set your PIN (`JARVIS_PIN` environment
variable), get a session token, pick your language and region — and talk:

> "turn on the kitchen light" · "remember that my doctor is Dr. Peeters" ·
> "wat is de wachtapotheek in 2000?" · "rappelle-moi d'appeler Jan à 15h" ·
> "is this message a scam?" · "there's a fire" · "my blood pressure is 130/85"

Full command reference in three languages:
[docs/HOW-TO-USE-EN.txt](docs/HOW-TO-USE-EN.txt) ·
[docs/HOW-TO-USE-NL.txt](docs/HOW-TO-USE-NL.txt) ·
[docs/HOW-TO-USE-FR.txt](docs/HOW-TO-USE-FR.txt)

## Privacy model

- **Everything runs locally**: LLM inference (Ollama), speech synthesis
  (Piper), speech recognition, memory, knowledge base.
- **Internet is opt-in**, with a real switch in the GUI — off means fully
  local, no web lookups, no exceptions.
- **Sensitive data is protected**: encrypted vault (Fernet), PIN + token
  auth, rate limiting, brute-force lockout, audit logging, prompt-injection
  guard, shell sanitizer.
- **Approval gates**: opening links and other risky actions require explicit
  consent; high-risk actions require the PIN.

## Development

```bash
./scripts/run-tests.sh        # full test gate — 6,400+ tests, green/red verdict
./scripts/run-eval.sh         # RAGAS quality evaluation (thermal-safe, 136 cases)
```

Architecture overview: [docs/PROJECT-STRUCTURE.txt](docs/PROJECT-STRUCTURE.txt).
Skills are auto-discovered plugin modules — drop a `.py` file with a `SKILLS`
list into `skills/` and restart.

## License

[AGPL-3.0](LICENSE) — free forever. Use her, improve her, share her; any
version you distribute or host as a service must remain open source under
the same terms. Provided as-is, no warranty.

---

*Anora is a personal project built for one real family's daily life —
released so other families can have her too.*
