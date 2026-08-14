"""
Single source of truth for every Anora configuration key.

Each entry in CONFIG_SCHEMA defines the key's default value, expected type,
human-readable description, category, and whether the key is protected from
runtime / GUI overrides.

Other modules should never invent their own fallback defaults.  Instead:
    from anora_core.config.schema import DEFAULTS, PROTECTED_KEYS, validate_updates
"""

from __future__ import annotations

import json
import os
from typing import Any, Dict, List, Optional, Set, Tuple

# ---------------------------------------------------------------------------
# Schema entry structure
# ---------------------------------------------------------------------------
# Each value is a dict with:
#   default      – static default (use None for values resolved at runtime)
#   type         – "str" | "int" | "float" | "bool" | "list" | "dict"
#   description  – one-line human-readable explanation
#   category     – grouping for documentation / GUI sections
#   protected    – True if the key must never be written via config file / GUI
#   runtime      – True if the default is computed at startup (env var, discovery)
#   env_var      – (optional) environment variable that overrides the static default
#   min / max    – (optional) numeric bounds for validation

CONFIG_SCHEMA: Dict[str, dict] = {
    # ── Core ──────────────────────────────────────────────────────────────
    "assistant_name":                     {"default": "Anora",   "type": "str",  "description": "Display name of the assistant",                    "category": "core"},
    "wake_word_required":                 {"default": True,      "type": "bool", "description": "Require wake word before processing commands",     "category": "core"},
    "tts_enabled":                        {"default": True,      "type": "bool", "description": "Enable text-to-speech output",                     "category": "core"},
    "voice_input_enabled":                {"default": True,      "type": "bool", "description": "Enable microphone voice input",                    "category": "core"},
    "installed":                          {"default": True,      "type": "bool", "description": "Whether initial setup has been completed",         "category": "core", "protected": True},
    "pin":                                {"default": "",        "type": "str",  "description": "PIN for high-risk actions (loaded from JARVIS_PIN env var)", "category": "core", "protected": True, "runtime": True, "env_var": "JARVIS_PIN"},
    "remember_approvals":                 {"default": True,      "type": "bool", "description": "Persist user approvals across sessions",           "category": "core"},

    # ── Data file paths ───────────────────────────────────────────────────
    "approvals_file":                     {"default": "data/runtime/approvals.json",           "type": "str", "description": "Path to remembered approvals",         "category": "paths"},
    "audit_log":                          {"default": "data/logs/anora_audit.log",             "type": "str", "description": "Path to audit log file",               "category": "paths"},
    "memory_file":                        {"default": "data/memory/memory.json",              "type": "str", "description": "Path to semantic memory store (facts & knowledge)", "category": "paths"},
    "memory_episodic_file":               {"default": "data/memory/memory_episodic.json",     "type": "str", "description": "Path to episodic memory (events & conversations)", "category": "paths"},
    "memory_procedural_file":             {"default": "data/memory/memory_procedural.json",   "type": "str", "description": "Path to procedural memory (learned workflows)", "category": "paths"},
    "pending_file":                       {"default": "data/runtime/pending.json",             "type": "str", "description": "Path to pending actions file",         "category": "paths"},
    "notes_file":                         {"default": "data/runtime/notes.json",               "type": "str", "description": "Path to notes file",                  "category": "paths"},
    "tasks_file":                         {"default": "data/runtime/tasks.json",               "type": "str", "description": "Path to tasks file",                  "category": "paths"},
    "reminders_file":                     {"default": "data/runtime/reminders.json",           "type": "str", "description": "Path to reminders file",              "category": "paths"},
    "knowledge_cache_file":               {"default": "data/knowledge/knowledge_cache.json",   "type": "str", "description": "Path to web knowledge cache",         "category": "paths"},
    "security_test_state_file":           {"default": "data/security/security_test_state.json","type": "str", "description": "Path to security test state",         "category": "paths"},
    "download_tracker_file":              {"default": "data/runtime/download_ingested.json",   "type": "str", "description": "Path to download ingestion tracker",  "category": "paths"},

    # ── Reminders & polling ───────────────────────────────────────────────
    "reminder_poll_seconds":              {"default": 2,   "type": "int",  "description": "Seconds between reminder checks",   "category": "reminders", "min": 1},

    # ── Network scanning ──────────────────────────────────────────────────
    "network_scan_interval_minutes":      {"default": 5,    "type": "int",  "description": "Minutes between automatic network scans for new devices", "category": "network", "min": 1},
    "network_scan_enabled":               {"default": True, "type": "bool", "description": "Enable background network device scanning",               "category": "network"},
    "network_new_device_voice_alert":     {"default": True, "type": "bool", "description": "Speak a voice alert when a new device is detected",       "category": "network"},

    # ── Remote server ─────────────────────────────────────────────────────
    "server_enabled":                     {"default": True,       "type": "bool",  "description": "Enable the remote HTTP/HTTPS server",                "category": "server"},
    "server_host":                        {"default": "0.0.0.0",  "type": "str",   "description": "Server bind address",                               "category": "server", "protected": True, "runtime": True, "env_var": "ANORA_SERVER_HOST"},
    "server_port":                        {"default": 8787,       "type": "int",   "description": "Server listen port",                                "category": "server", "protected": True, "min": 1, "max": 65535},
    "server_https_enabled":               {"default": True,       "type": "bool",  "description": "Enable HTTPS for the server",                       "category": "server", "runtime": True, "env_var": "ANORA_SERVER_HTTPS"},
    "remote_require_approval":            {"default": True,       "type": "bool",  "description": "Require explicit approval for remote commands",     "category": "server"},
    "rate_limit_per_minute":              {"default": 30,         "type": "int",   "description": "Max API requests per minute",                       "category": "server", "min": 1},
    "allow_remote_ip_prefixes":           {"default": ["192.168.", "10.", "127.", "172.16.", "172.17.", "172.18.", "172.19.", "172.20.", "172.21.", "172.22.", "172.23.", "172.24.", "172.25.", "172.26.", "172.27.", "172.28.", "172.29.", "172.30.", "172.31."], "type": "list", "description": "Allowed source IP prefixes for remote access",  "category": "server"},
    "blocked_app_keywords":               {"default": ["cmd", "command prompt", "powershell", "windows terminal", "regedit", "registry editor", "task scheduler", "services.msc", "services", "gpedit", "group policy"], "type": "list", "description": "Application keywords blocked from being opened", "category": "server"},
    "remote_allowed_origins":             {"default": [],         "type": "list",  "description": "CORS allowed origins (computed from LAN adapters at startup)", "category": "server", "protected": True, "runtime": True, "env_var": "ANORA_ALLOWED_ORIGINS"},

    # ── Filesystem safety ─────────────────────────────────────────────────
    "safe_folder":                        {"default": "JarvisSafe", "type": "str",  "description": "Folder for safe file operations (resolved to absolute at startup)", "category": "safety", "runtime": True},

    # ── Wake listener ─────────────────────────────────────────────────────
    "wake_listener_cooldown_seconds":     {"default": 1.0,  "type": "float", "description": "Cooldown between wake word detections",  "category": "audio", "min": 0.0},

    # ── Speech-to-text (listening) ────────────────────────────────────────
    "listen_timeout_seconds":             {"default": 6,     "type": "int",   "description": "Max seconds to wait for speech before timeout", "category": "audio", "min": 1},
    "listen_phrase_time_limit_seconds":   {"default": 10,    "type": "int",   "description": "Max seconds per spoken phrase",               "category": "audio", "min": 1},
    "listen_retries":                     {"default": 2,     "type": "int",   "description": "Retry mic reads this many times",             "category": "audio", "min": 0},
    "ambient_noise_duration":             {"default": 0.3,   "type": "float", "description": "Seconds to calibrate ambient noise",          "category": "audio", "min": 0.1},
    "active_listen_mode":                 {"default": False,  "type": "bool",  "description": "Treat every utterance as a command (no wake word)",  "category": "audio"},
    "active_listen_timeout_seconds":      {"default": 20,    "type": "int",   "description": "Seconds to wait for follow-up in active mode",       "category": "audio", "min": 1},
    "stt_provider_order":                 {"default": ["google", "sphinx"], "type": "list", "description": "STT providers tried in order",          "category": "audio"},
    "speech_language":                    {"default": "english", "type": "str",  "description": "Language for audio/voice responses and STT",       "category": "audio"},
    "typed_language":                     {"default": "english", "type": "str",  "description": "Language for typed/keyboard responses",            "category": "audio"},
    "sync_typed_language_with_speech":    {"default": True,      "type": "bool", "description": "Keep typed language aligned when speech language changes", "category": "audio"},
    "stt_multilingual_fallback_candidates": {"default": ["en-GB", "en-US", "nl-NL", "nl-BE", "fr-FR", "fr-BE", "fr-CA"], "type": "list", "description": "STT language codes to try in multilingual mode", "category": "audio"},

    # ── Piper TTS (local Dutch/French) ────────────────────────────────────
    "piper_enabled":                      {"default": True,  "type": "bool",  "description": "Enable Piper TTS for Dutch/French",            "category": "piper"},
    "piper_prefer_for_dutch":             {"default": True,  "type": "bool",  "description": "Prefer Piper over Windows TTS for Dutch",      "category": "piper"},
    "piper_prefer_for_french":            {"default": True,  "type": "bool",  "description": "Prefer Piper over Windows TTS for French",     "category": "piper"},
    "piper_timeout_seconds":              {"default": 18,    "type": "int",   "description": "Max seconds to wait for Piper process",        "category": "piper", "min": 1},
    "piper_executable_path":              {"default": "assets/tts/piper/piper/piper.exe", "type": "str", "description": "Path to Piper executable",                    "category": "piper"},
    "piper_model_nl_be_path":             {"default": "assets/tts/piper/nl_BE-nathalie-medium.onnx", "type": "str", "description": "Path to Dutch (BE) Piper voice model", "category": "piper"},
    "piper_model_fr_be_path":             {"default": "assets/tts/piper/fr_FR-siwis-medium.onnx",    "type": "str", "description": "Path to French Piper voice model",     "category": "piper"},
    "piper_model_en_path":                {"default": "assets/tts/piper/en_GB-alba-medium.onnx",     "type": "str", "description": "Path to English Piper voice model (falls back to espeak if missing)", "category": "piper"},
    "piper_speaker_id":                   {"default": "",    "type": "str",   "description": "Piper speaker ID (empty = default)",           "category": "piper"},
    "piper_speed":                        {"default": 0.9,   "type": "float", "description": "Global Piper speech rate",                     "category": "piper", "min": 0.1, "max": 5.0},
    "piper_speed_en":                     {"default": None,  "type": "float", "description": "Piper speech rate for English (None = use piper_speed)", "category": "piper", "min": 0.1, "max": 5.0},
    "piper_speed_nl":                     {"default": None,  "type": "float", "description": "Piper speech rate for Dutch (None = use piper_speed)",   "category": "piper", "min": 0.1, "max": 5.0},
    "piper_speed_fr":                     {"default": None,  "type": "float", "description": "Piper speech rate for French (None = use piper_speed)",  "category": "piper", "min": 0.1, "max": 5.0},
    "piper_length_scale":                 {"default": None,  "type": "float", "description": "Piper length scale override (None = not set)",           "category": "piper", "min": 0.1, "max": 5.0},

    # ── Windows TTS ───────────────────────────────────────────────────────
    "windows_tts_timeout_seconds":        {"default": None,  "type": "int",   "description": "Fixed Windows TTS timeout (None = auto-compute)", "category": "tts"},
    "windows_tts_timeout_min_seconds":    {"default": 12,    "type": "int",   "description": "Minimum auto-computed Windows TTS timeout",       "category": "tts", "min": 1},
    "windows_tts_timeout_max_seconds":    {"default": 120,   "type": "int",   "description": "Maximum auto-computed Windows TTS timeout",       "category": "tts", "min": 1},
    "windows_tts_chars_per_second":       {"default": 13.0,  "type": "float", "description": "Estimated chars/sec for TTS timeout calculation", "category": "tts", "min": 1.0},

    # ── GUI ───────────────────────────────────────────────────────────────
    "gui_audio_rate":                     {"default": 1.0,   "type": "float", "description": "Web Speech API playback rate for GUI",           "category": "gui", "min": 0.1, "max": 5.0},
    "gui_fast_mode":                      {"default": True,  "type": "bool",  "description": "Enable fast GUI reply mode (shorter Ollama timeout)", "category": "gui"},
    "gui_fast_ollama_timeout_seconds":    {"default": 30,    "type": "int",   "description": "Ollama timeout in fast GUI mode",                "category": "gui", "min": 1},
    "gui_fast_reply_max_chars":           {"default": 280,   "type": "int",   "description": "Max chars in fast GUI reply",                    "category": "gui", "min": 1},
    "gui_fast_ollama_model":              {"default": "",    "type": "str",   "description": "Ollama model for fast GUI replies (empty = default)", "category": "gui"},

    # ── Semantic memory (FAISS) ───────────────────────────────────────────
    "semantic_memory_enabled":            {"default": True,  "type": "bool",  "description": "Enable FAISS semantic memory search",           "category": "memory"},
    "semantic_memory_top_k":              {"default": 3,     "type": "int",   "description": "Number of top memory snippets returned",        "category": "memory", "min": 1},
    "semantic_memory_min_score":          {"default": 0.60,  "type": "float", "description": "Min FAISS cosine similarity to include a snippet (0.0-1.0)", "category": "memory", "min": 0.0, "max": 1.0},
    "semantic_memory_inject_score":       {"default": 0.75,  "type": "float", "description": "FAISS score >= this injects as firm context; below uses weak hint (0.0-1.0)", "category": "memory", "min": 0.0, "max": 1.0},
    "faiss_score_logging_enabled":        {"default": True,  "type": "bool",  "description": "Log FAISS score decisions to data/logs/faiss_scores.log", "category": "memory"},
    "semantic_memory_index_path":         {"default": "data/memory/memory_index.faiss", "type": "str", "description": "Path to FAISS index file",    "category": "memory"},
    "semantic_memory_auto_save":          {"default": False, "type": "bool",  "description": "Auto-save FAISS index after every write",       "category": "memory"},
    "embedding_model":                    {"default": "paraphrase-multilingual-MiniLM-L12-v2", "type": "str", "description": "Sentence-transformers embedding model", "category": "memory"},
    "knowledge_index_auto_rebuild":       {"default": False, "type": "bool",  "description": "Auto-rebuild KB/seed FAISS entries on startup", "category": "memory"},
    "memory_relevance_threshold":         {"default": 0.7,   "type": "float", "description": "Min FAISS cosine similarity for a memory fact to be used in answer enrichment (0.0-1.0). Facts below this are silently ignored.", "category": "memory", "min": 0.0, "max": 1.0},

    # ── Learning ──────────────────────────────────────────────────────────
    "auto_learn_enabled":                 {"default": True,  "type": "bool",  "description": "Enable automatic fact learning",               "category": "learning"},
    "learn_auto_approve_enabled":         {"default": False, "type": "bool",  "description": "Auto-approve learned facts without confirmation", "category": "learning"},
    "learn_max_value_length":             {"default": 200,   "type": "int",   "description": "Max chars stored per learned value",            "category": "learning", "min": 1},
    "learn_deduplicate":                  {"default": True,  "type": "bool",  "description": "Skip adding pending fact if key+value already pending", "category": "learning"},
    "learn_auto_min_confidence":          {"default": 0.55,  "type": "float", "description": "Ignore auto-learned facts below this confidence", "category": "learning", "min": 0.0, "max": 1.0},
    "learn_pending_cleanup_interval_seconds": {"default": 600, "type": "int", "description": "Periodic pending cleanup interval (0 = disabled)", "category": "learning", "min": 0},
    "learn_on_correction":                {"default": True,  "type": "bool",  "description": "Auto-propose correction when user corrects info", "category": "learning"},
    "reasoning_chain_learning_enabled":   {"default": True,  "type": "bool",  "description": "Store successful multi-step reasoning chains in procedural memory for reuse", "category": "learning"},

    # ── Housekeeping ──────────────────────────────────────────────────────
    "session_memory_max_age_days":        {"default": 30,    "type": "int",   "description": "Auto-prune session files older than N days",    "category": "housekeeping", "min": 1},
    "task_done_max_age_days":             {"default": 7,     "type": "int",   "description": "Remove completed tasks older than N days",      "category": "housekeeping", "min": 1},
    "conversation_history_enabled":       {"default": True,  "type": "bool",  "description": "Keep last N exchanges in memory",              "category": "housekeeping"},
    "conversation_history_max":           {"default": 20,    "type": "int",   "description": "Max conversation exchanges kept",               "category": "housekeeping", "min": 1},
    "conversation_summary_enabled":       {"default": True,  "type": "bool",  "description": "Compress evicted history into a running summary", "category": "housekeeping"},

    # ── Approval & safety ─────────────────────────────────────────────────
    "high_risk_actions":                  {"default": ["remote_command", "open", "clearmemory"], "type": "list", "description": "Actions requiring approval/PIN", "category": "safety"},
    "high_risk_target_keywords":          {"default": ["powershell", "cmd", "terminal", "registry", "regedit", "system32", "shutdown", "format", "delete", "remove", "credential", "password", "token", "key"], "type": "list", "description": "Keywords that elevate an action to high-risk", "category": "safety"},
    "require_pin_for_high_risk":          {"default": True,  "type": "bool",  "description": "Require PIN for high-risk actions",            "category": "safety"},

    # ── Remote security & tokens ──────────────────────────────────────────
    "remote_token_enabled":               {"default": True,  "type": "bool",  "description": "Require token authentication for remote access", "category": "security"},
    "remote_token_ttl_seconds":           {"default": 300,   "type": "int",   "description": "Token time-to-live in seconds",                "category": "security", "min": 30},
    "session_approval_ttl_seconds":       {"default": 3600,  "type": "int",   "description": "Session approval validity period",             "category": "security", "min": 60},
    "remote_allow_pin_fallback":          {"default": False, "type": "bool",  "description": "Allow PIN as fallback for remote auth",        "category": "security"},
    "remote_gui_test_no_auth":            {"default": False, "type": "bool",  "description": "Skip auth for GUI testing (NEVER in production)", "category": "security", "runtime": True, "env_var": "ANORA_GUI_TEST_NO_AUTH"},
    "remote_token_purge_interval_seconds": {"default": 30,   "type": "int",   "description": "Interval for purging expired tokens",          "category": "security", "min": 5},
    "remote_auth_fail_limit":             {"default": 8,     "type": "int",   "description": "Failed auth attempts before IP block",         "category": "security", "runtime": True, "env_var": "ANORA_AUTH_FAIL_LIMIT", "min": 1},
    "remote_auth_fail_window_seconds":    {"default": 300,   "type": "int",   "description": "Time window for counting auth failures",       "category": "security", "runtime": True, "env_var": "ANORA_AUTH_FAIL_WINDOW", "min": 30},
    "remote_block_duration_seconds":      {"default": 900,   "type": "int",   "description": "IP block duration after brute-force",          "category": "security", "runtime": True, "env_var": "ANORA_BLOCK_DURATION", "min": 60},
    "shutdown_on_remote_bruteforce":      {"default": True,  "type": "bool",  "description": "Trigger shutdown on brute-force detection",    "category": "security", "runtime": True, "env_var": "ANORA_SHUTDOWN_ON_BRUTEFORCE"},
    "shutdown_on_remote_bruteforce_delay_seconds": {"default": 2, "type": "int", "description": "Delay before security shutdown",            "category": "security", "runtime": True, "env_var": "ANORA_SHUTDOWN_DELAY", "min": 0},

    # ── Security alert email ──────────────────────────────────────────────
    "security_alert_email_to":            {"default": "",    "type": "str",  "description": "Email recipient for security alerts",          "category": "email", "protected": True, "runtime": True, "env_var": "ANORA_SECURITY_ALERT_TO"},
    "security_alert_email_from":          {"default": "",    "type": "str",  "description": "Sender address for security alerts",           "category": "email", "protected": True, "runtime": True, "env_var": "ANORA_SECURITY_ALERT_FROM"},
    "security_alert_smtp_host":           {"default": "",    "type": "str",  "description": "SMTP server hostname",                        "category": "email", "protected": True, "runtime": True, "env_var": "ANORA_SMTP_HOST"},
    "security_alert_smtp_port":           {"default": 587,   "type": "int",  "description": "SMTP server port",                            "category": "email", "protected": True, "runtime": True, "env_var": "ANORA_SMTP_PORT", "min": 1, "max": 65535},
    "security_alert_smtp_user":           {"default": "",    "type": "str",  "description": "SMTP username",                               "category": "email", "protected": True, "runtime": True, "env_var": "ANORA_SMTP_USER"},
    "security_alert_smtp_pass":           {"default": "",    "type": "str",  "description": "SMTP password",                               "category": "email", "protected": True, "runtime": True, "env_var": "ANORA_SMTP_PASS"},
    "security_alert_smtp_starttls":       {"default": True,  "type": "bool", "description": "Use STARTTLS for SMTP",                       "category": "email", "protected": True, "runtime": True, "env_var": "ANORA_SMTP_STARTTLS"},
    "security_test_alert_cooldown_seconds": {"default": 3600, "type": "int", "description": "Min seconds between security-test alerts",    "category": "email", "runtime": True, "env_var": "ANORA_SECURITY_TEST_COOLDOWN"},

    # ── Runtime reliability ───────────────────────────────────────────────
    "listener_healthcheck_seconds":       {"default": 5,     "type": "int",  "description": "Seconds between listener health checks",      "category": "reliability", "min": 1},

    # ── Knowledge & internet fallback ─────────────────────────────────────
    "internet_fallback_enabled":          {"default": True,  "type": "bool",  "description": "Allow web lookups for unknown questions",     "category": "knowledge"},
    "internet_fallback_for_unknown_text": {"default": True,  "type": "bool",  "description": "Use web fallback for typed questions too",    "category": "knowledge"},
    "internet_fallback_min_tokens_unknown": {"default": 4,   "type": "int",   "description": "Min words before triggering web fallback",    "category": "knowledge", "min": 1},
    "online_variant_limit":               {"default": 3,     "type": "int",   "description": "Max search query variants to try",            "category": "knowledge", "min": 1},
    "online_lookup_timeout_seconds":      {"default": 4.0,   "type": "float", "description": "Timeout for a single web lookup",             "category": "knowledge", "min": 0.5},
    "knowledge_cache_ttl_seconds":        {"default": 86400, "type": "int",   "description": "Knowledge cache entry TTL (seconds)",         "category": "knowledge", "min": 0},
    "knowledge_cache_max_items":          {"default": 500,   "type": "int",   "description": "Max entries in knowledge cache",              "category": "knowledge", "min": 1},
    "online_jokes_enabled":               {"default": True,  "type": "bool",  "description": "Allow fetching jokes from the web",           "category": "knowledge"},
    "answer_confidence_scoring_enabled":  {"default": True,  "type": "bool",  "description": "Have the model self-rate confidence after each generated answer", "category": "knowledge"},
    "answer_confidence_low_threshold":    {"default": 0.45,  "type": "float", "description": "Confidence threshold below which fallback behavior is triggered", "category": "knowledge", "min": 0.0, "max": 1.0},
    "answer_confidence_auto_web_search":  {"default": True,  "type": "bool",  "description": "When confidence is low, retry with live web context if available", "category": "knowledge"},
    "answer_confidence_append_uncertainty": {"default": True, "type": "bool", "description": "When confidence remains low, prepend 'I'm not sure.' to the reply", "category": "knowledge"},
    "answer_confidence_medium_threshold":  {"default": 0.8,  "type": "float", "description": "Confidence below this (but above low) adds a 'not fully sure' disclaimer", "category": "knowledge", "min": 0.0, "max": 1.0},
    "answer_confidence_clarification_enabled": {"default": True, "type": "bool", "description": "When confidence is very low, ask a clarifying question instead of answering", "category": "knowledge"},
    "no_answer_phrase":                     {"default": "I don't have reliable information on that.", "type": "str", "description": "Fallback phrase when no source (web/FAISS/KB) is available for a question", "category": "knowledge"},
    "confidence_gate_enabled":              {"default": True, "type": "bool", "description": "Enforce source citation in LLM answers; use no_answer_phrase when no sources found", "category": "knowledge"},

    # ── Knowledge confidence scoring (Step 1.2) ──────────────────────────
    "knowledge_confidence_threshold":       {"default": 0.6,  "type": "float", "description": "Composite confidence >= this → answer normally", "category": "knowledge", "min": 0.0, "max": 1.0},
    "knowledge_ask_clarification_threshold": {"default": 0.4, "type": "float", "description": "Composite confidence < this → ask user for clarification before answering", "category": "knowledge", "min": 0.0, "max": 1.0},

    # ── Self-audit layer (Step 1.4) ───────────────────────────────────────
    "self_audit_enabled":                   {"default": True,  "type": "bool",  "description": "Enable post-generation self-audit (memory/session contradiction + unverifiable claim checks)", "category": "knowledge"},
    "self_audit_max_retries":               {"default": 1,     "type": "int",   "description": "Max regeneration attempts when self-audit detects issues (0 = fallback only)", "category": "knowledge", "min": 0, "max": 3},
    "self_audit_log_enabled":               {"default": True,  "type": "bool",  "description": "Log self-audit events to data/self_evolving/self_audit_log.jsonl", "category": "knowledge"},
    "self_audit_log_path":                  {"default": "data/self_evolving/self_audit_log.jsonl", "type": "str", "description": "Path to self-audit event log", "category": "paths"},

    # ── Strict factual mode (Step 3.1) ────────────────────────────────────
    "strict_factual_mode":                  {"default": True,  "type": "bool",  "description": "Enforce strict factual mode: unsure → 'I don't know', ambiguous → clarify, conflicting → show both sides. Never guess or extrapolate.", "category": "knowledge"},

    # ── Knowledge guardrails (Step 3.2) ───────────────────────────────────
    "kb_min_source_confidence":             {"default": 0.15,  "type": "float", "description": "Minimum composite source confidence to trust a KB result (below → fallback)", "category": "knowledge", "min": 0.0, "max": 1.0},
    "kb_fresh_days":                        {"default": 30,    "type": "int",   "description": "Days within which a KB result is considered fresh (recency boost)", "category": "knowledge", "min": 1},
    "kb_stale_days":                        {"default": 365,   "type": "int",   "description": "Days after which a KB result is flagged as potentially stale", "category": "knowledge", "min": 1},
    "knowledge_guardrails_enabled":         {"default": True,  "type": "bool",  "description": "Enable knowledge guardrails: source confidence scoring, stale-result notes, and KB fallback chain", "category": "knowledge"},

    # ── Ollama local LLM ──────────────────────────────────────────────────
    "local_llm_enabled":                  {"default": True,  "type": "bool",  "description": "Enable local LLM via Ollama",                "category": "ollama"},
    "ollama_url":                         {"default": "http://127.0.0.1:11434/api/chat", "type": "str", "description": "Ollama API endpoint", "category": "ollama"},
    "ollama_model":                       {"default": "llama3.1:8b",   "type": "str",  "description": "Primary Ollama model (used for complex queries)",  "category": "ollama"},
    "ollama_fast_model":                  {"default": "llama3.2:3b",   "type": "str",  "description": "Smaller/faster model for simple queries (empty = always use primary)", "category": "ollama"},
    "ollama_fast_model_intents":          {"default": ["definition", "personal", "search", "general"], "type": "list", "description": "Sub-intents routed to the fast model",  "category": "ollama"},
    "ollama_fallback_models":             {"default": ["llama3.2:3b"], "type": "list", "description": "Fallback models tried in order",      "category": "ollama"},
    "ollama_strict_json_mode":            {"default": True,  "type": "bool",  "description": "Require structured JSON from model",          "category": "ollama"},
    "ollama_memory_window":               {"default": 12,    "type": "int",   "description": "Recent exchanges sent to Ollama",             "category": "ollama", "min": 0},
    "ollama_memory_snippets_max":         {"default": 12,    "type": "int",   "description": "Relevant memory snippets injected in prompt", "category": "ollama", "min": 0},
    "ollama_timeout_seconds":             {"default": 120,   "type": "int",   "description": "Ollama API request timeout",                  "category": "ollama", "min": 5},
    "ollama_num_ctx":                     {"default": 8192,  "type": "int",   "description": "Context window for complex queries",          "category": "ollama", "min": 512},
    "ollama_num_ctx_short":               {"default": 4096,  "type": "int",   "description": "Context window for simple/factual queries (halves prompt processing time)", "category": "ollama", "min": 512},
    "ollama_num_predict":                 {"default": -1,    "type": "int",   "description": "Max output tokens for complex queries (-1 = unlimited)", "category": "ollama", "min": -1},
    "ollama_num_predict_short":           {"default": 256,   "type": "int",   "description": "Max output tokens for factual/simple answers", "category": "ollama", "min": 32},
    "ollama_num_gpu":                     {"default": None,  "type": "int",   "description": "GPU layers for Ollama (-1 = all, 0 = CPU only, None = Ollama default)", "category": "ollama"},
    "ollama_keep_alive":                  {"default": "5m",  "type": "str",   "description": "How long model stays in RAM after last use",  "category": "ollama"},
    "ollama_temperature":                 {"default": 0.4,   "type": "float", "description": "Base sampling temperature for Ollama",        "category": "ollama", "min": 0.0, "max": 2.0},
    "ollama_top_p":                       {"default": 0.9,   "type": "float", "description": "Top-p (nucleus) sampling for Ollama",         "category": "ollama", "min": 0.0, "max": 1.0},
    "ollama_repeat_penalty":              {"default": 1.1,   "type": "float", "description": "Repeat penalty for Ollama",                   "category": "ollama", "min": 0.0},

    # ── Intent classifier ─────────────────────────────────────────────────
    "intent_classifier_enabled":          {"default": True,  "type": "bool",  "description": "Enable LLM-based intent classification",      "category": "intent"},
    "intent_classifier_model":            {"default": "",    "type": "str",   "description": "Model for intent classification (empty = first fallback)", "category": "intent"},
    "intent_classifier_timeout_seconds":  {"default": 6,     "type": "int",   "description": "Intent classifier timeout (tight to not block hot path)", "category": "intent", "min": 1},
    "disambiguation_enabled":               {"default": True,  "type": "bool",  "description": "Ask clarification when intent is ambiguous (low confidence or close tie)", "category": "intent"},

    # ── Privacy / encryption ──────────────────────────────────────────────
    "encryption_enabled":                 {"default": False, "type": "bool",  "description": "Encrypt data files at rest (memory, tasks, notes, user profiles)", "category": "privacy"},
    "encryption_passphrase_env_var":      {"default": "ANORA_ENCRYPTION_KEY", "type": "str", "description": "Env var holding encryption passphrase (falls back to JARVIS_PIN)", "category": "privacy", "protected": True},

    # ── Download ingestion ────────────────────────────────────────────────
    "download_ingest_folder":             {"default": "downloads", "type": "str",  "description": "Folder to scan for ingestible documents (relative to workspace root)",  "category": "ingestion"},
    "download_ingest_enabled":            {"default": True,  "type": "bool",  "description": "Enable automatic download ingestion",         "category": "ingestion"},
    "download_ingest_interval_seconds":   {"default": 86400, "type": "int",   "description": "Seconds between ingestion scans",             "category": "ingestion", "min": 60},
}

# ---------------------------------------------------------------------------
# Derived helpers
# ---------------------------------------------------------------------------

PROTECTED_KEYS: Set[str] = frozenset(
    key for key, meta in CONFIG_SCHEMA.items() if meta.get("protected")
)

CATEGORIES: Set[str] = frozenset(
    meta["category"] for meta in CONFIG_SCHEMA.values()
)


def build_defaults() -> Dict[str, Any]:
    """Return a flat dict of key → default_value from the schema.

    Keys marked *runtime* still get their static default here; the caller
    (anora.py) is responsible for overlaying env-var / dynamic values
    on top.
    """
    return {key: meta["default"] for key, meta in CONFIG_SCHEMA.items()}


def validate_key(key: str, value: Any) -> Tuple[bool, Optional[str]]:
    """Validate a single key/value pair against the schema.

    Returns (True, None) on success or (False, reason) on failure.
    """
    if key not in CONFIG_SCHEMA:
        # Unknown keys are allowed (forward-compat) but not validated.
        return True, None

    meta = CONFIG_SCHEMA[key]
    expected = meta["type"]

    # None is acceptable for optional keys (default is None)
    if value is None and meta.get("default") is None:
        return True, None

    if value is not None:
        # Type check
        type_map = {"str": str, "int": (int,), "float": (int, float), "bool": bool, "list": list, "dict": dict}
        allowed = type_map.get(expected)
        if allowed:
            if not isinstance(value, allowed if isinstance(allowed, tuple) else (allowed,)):
                return False, f"{key}: expected {expected}, got {type(value).__name__}"

        # Range checks
        if expected in ("int", "float") and value is not None:
            lo = meta.get("min")
            hi = meta.get("max")
            if lo is not None and value < lo:
                return False, f"{key}: value {value} below minimum {lo}"
            if hi is not None and value > hi:
                return False, f"{key}: value {value} above maximum {hi}"

    return True, None


def validate_updates(updates: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Validate a batch of config updates.

    Returns (all_ok, list_of_error_strings).
    """
    errors: List[str] = []
    for key, value in updates.items():
        ok, reason = validate_key(key, value)
        if not ok:
            errors.append(reason)  # type: ignore[arg-type]
    return len(errors) == 0, errors


def export_json_schema() -> Dict[str, Any]:
    """Export a JSON-Schema-style document for documentation / tooling."""
    properties: Dict[str, Any] = {}
    for key, meta in CONFIG_SCHEMA.items():
        prop: Dict[str, Any] = {
            "description": meta["description"],
            "default": meta["default"],
        }
        t = meta["type"]
        if t == "str":
            prop["type"] = "string"
        elif t == "int":
            prop["type"] = "integer"
        elif t == "float":
            prop["type"] = "number"
        elif t == "bool":
            prop["type"] = "boolean"
        elif t == "list":
            prop["type"] = "array"
        elif t == "dict":
            prop["type"] = "object"

        if "min" in meta:
            prop["minimum"] = meta["min"]
        if "max" in meta:
            prop["maximum"] = meta["max"]
        if meta.get("protected"):
            prop["readOnly"] = True
        if meta.get("env_var"):
            prop["x-env-var"] = meta["env_var"]

        properties[key] = prop

    return {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "title": "Anora Configuration",
        "description": "Schema for data/anora_config.json — the single source of truth for all Anora configuration.",
        "type": "object",
        "properties": properties,
        "additionalProperties": False,
    }
