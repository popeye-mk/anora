# Anora — Configuration Reference

Settings live in `data/anora_config.json`. This documents the **tunable** keys
by area: what each does, its current default, and a safe range. Keys not listed
here are internal defaults the code reads via `.get(key, default)` and rarely
need changing.

At startup `validate_config()` (in `anora_core/utils.py`) checks that a set of
**required** keys exist and have the right types (`server_port` int,
`rate_limit_per_minute` int, `allow_remote_ip_prefixes`/`remote_allowed_origins`
lists). It does **not** yet range-check numeric tuning keys — so the safe ranges
below are guidance, not enforced.

> Editing tips: keep it valid JSON (no trailing commas), and restart Anora for
> changes to take effect. Back up the file (it's small) before big changes.

---

## Ollama / LLM generation

| Key | Default | Range / notes |
|---|---|---|
| `ollama_keep_alive` | `"5m"` | `"0"` unload now (low RAM), `"5m"` recommended, `"-1"` never unload |
| `ollama_num_ctx` | `8192` | context window; larger = more RAM |
| `ollama_num_gpu` | `-1` | `-1` = all layers on GPU; lower to fit small VRAM |
| `ollama_num_predict` | `768` | max tokens generated per reply |
| `ollama_temperature` | `0.3` | 0.0–1.0; lower = more deterministic |
| `ollama_top_p` | `0.9` | 0.0–1.0 nucleus sampling |
| `ollama_repeat_penalty` | `1.1` | ~1.0–1.3 |
| `ollama_memory_snippets_max` | `12` | memory snippets injected into the prompt |
| `llm_temperature_factual` | `0.1` | temperature for factual answers |
| `llm_temperature_conversational` | `0.4` | temperature for chit-chat |
| `llm_temperature_creative` | `0.7` | temperature for creative tasks |

> **VRAM note:** on the GTX 1650 (~2.5 GB free), `llama3.1:8b` won't fit and
> thrashes. Use `llama3.2:3b` for eval / low-VRAM. See `SETUP-LINUX.md` §3.

## Semantic memory (FAISS)

| Key | Default | Range / notes |
|---|---|---|
| `semantic_memory_min_score` | `0.35` | **temporary** — set low for the RAGAS eval (Finding #2). Production candidates: `0.50` (recommended), `0.60` (strict). Revisit after the eval run. |
| `semantic_memory_inject_score` | `0.75` | min score for a memory to be injected into the prompt |
| `memory_relevance_threshold` | `0.7` | relevance cutoff for recall |
| `memory_overwrite_similarity_threshold` | `0.85` | how similar before an update overwrites vs. adds |
| `memory_write_protection_enabled` | `true` | guard against clobbering stored facts |
| `knowledge_index_auto_rebuild` | `false` | rebuild the index automatically on change |

## Voice — TTS / Piper / STT

| Key | Default | Range / notes |
|---|---|---|
| `tts_enabled` | `true` | master TTS switch |
| `tts_segment_max_chars` | `220` | max chars per non-Piper TTS segment |
| `tts_segment_max_chars_piper` | `90` | max chars per Piper segment |
| `piper_enabled` | `true` | use Piper for NL/FR voices |
| `piper_prefer_for_dutch` / `piper_prefer_for_french` | `true` | prefer Piper for these languages |
| `piper_executable_path` | absolute path | **machine-specific** — fix after moving machines |
| `piper_model_nl_be_path` / `piper_model_fr_be_path` | absolute paths | Piper voice models (not in git) |
| `piper_speed`, `piper_speed_en/fr/nl` | `0.9` / `1.0` | speaking rate multiplier |
| `gui_audio_rate` | `1` | GUI audio playback rate |
| `gui_voice_output` | `"browser"` (implicit) | Where GUI replies are spoken. `"browser"` (default, Option B): the browser client plays audio on whatever device has the GUI open — server Piper WAV for NL/FR, Web Speech for English; host stays silent. `"host"` (Option A): speak through the host's own speakers (only sensible when the GUI is on the same machine). `"off"`: no host-side GUI speech. |

> STT repeated-error log spam is now throttled (log once + suppressed count).

## Self-audit & safety

| Key | Default | Range / notes |
|---|---|---|
| `self_audit_enabled` | `true` | run the contradiction/hallucination checks |
| `self_correction_loop_enabled` | `true` | regenerate once on a failed check |
| `self_audit_max_retries` | `1` | keep at 1 (loop runs once max) |
| `self_audit_log_enabled` | `true` | write audit events to the audit log |
| `self_audit_negation_use_dependency_parse` | `false` (implicit) | **opt-in**: use spaCy dependency parse for negation scope; falls back to heuristic if spaCy absent (see `SETUP-LINUX.md` §6a) |
| `self_audit_spacy_model` | `"en_core_web_sm"` (implicit) | spaCy model used when the above is on |
| `strict_factual_mode` | `true` | stricter grounding on factual answers |

## Answer quality & confidence

| Key | Default | Range / notes |
|---|---|---|
| `answer_confidence_scoring_enabled` | `true` | score reply confidence |
| `answer_confidence_low_threshold` | `0.6` | below this = "low confidence" |
| `answer_confidence_auto_web_search` | `true` | auto web-search when unsure |
| `answer_confidence_append_uncertainty` | `true` | prepend an uncertainty note when low |
| `confidence_gate_enabled` | `true` | gate answers on confidence |
| `knowledge_confidence_threshold` | `0.6` | KB answer confidence cutoff |
| `knowledge_ask_clarification_threshold` | `0.4` | below this, ask the user to clarify |
| `disambiguation_enabled` | `true` | ask to disambiguate ambiguous queries |
| `show_answer_source` | `true` | show where an answer came from |
| `no_answer_phrase` | see file | fallback when nothing reliable is found |

## Server / security

| Key | Default | Range / notes |
|---|---|---|
| `server_enabled` | `true` | run the remote/GUI server |
| `server_port` | int | must be int (validated) |
| `rate_limit_per_minute` | int | request rate cap (validated) |
| `remote_gui_test_no_auth` | `false` | **keep false** — bypasses auth for local GUI testing only |
| `pin` | env `JARVIS_PIN` | PIN comes from the env var, not this file |

## Proactive & modes

| Key | Default | Range / notes |
|---|---|---|
| `proactive_user_mode` | `"full"` | proactivity level |
| `proactive_default_cooldown` | `3600` | seconds between proactive nudges |
| `proactive_quiet_hours_start` / `_end` | `22` / `7` | hour (0–23) to suppress proactivity |

## Troubleshooting

| Key | Default | Range / notes |
|---|---|---|
| `debug_reraise_errors` | `false` (implicit) | when true, `report_error()` re-raises instead of swallowing — surfaces hidden failures. Also `ANORA_DEBUG_RERAISE=1`. See `SETUP-LINUX.md` §6b. Leave off for normal use. |

## Feature flags (mostly leave on)

`emergency_manager_enabled`, `panic_detection_enabled`, `learn_auto_approve_enabled`,
`answer_enrichment_enabled`, `faiss_score_logging_enabled`, `tps_logging_enabled`,
`answer_quality_logging_enabled` — subsystem toggles; defaults are sensible.

`scam_alert_threshold` (`0.7`), `threat_feed_urls`, `news_rss_feeds`,
`filesearch_folders` (`['~/Documents']`) — data-source / threshold settings.

---

*Keys marked "(implicit)" aren't in `anora_config.json` by default — add them to
enable the feature. Everything else reflects the current committed config.*
