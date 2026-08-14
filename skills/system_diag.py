"""System diagnostics skills: status, doctor, voicediag, securitytest."""

import os
import threading
import time

from anora_core.security import security_alert_config_status, send_security_alert
from anora_core.voice.operations import get_tts_diagnostics
from anora_core.utils import data_path, load_json, now_ts, save_json


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def skill_status(args, speaker):
    del args
    rt = _rt()
    memory = rt.memory_all()
    pending = rt.list_pending()
    notes = rt.notes_all()
    tasks = rt.task_list(show_all=True)
    reminders = rt.reminder_list()
    done_count = len([t for t in tasks if t.get("done")])
    todo_count = len(tasks) - done_count
    language_profile = rt.get_language_profile()
    typed_language_profile = rt.get_language_profile(str(rt.CFG.get("typed_language", "english")))
    alerts_ready, missing_alert_fields = security_alert_config_status()
    lines = [
        rt.localized_text("status_header"),
        f"- voice_output: {'on' if speaker.enabled else 'off'}",
        f"- speech_language (audio): {language_profile['display']} ({language_profile['default_stt']})",
        f"- typed_language (keyboard): {typed_language_profile['display']}",
        f"- wake_word_required: {rt.CFG['wake_word_required']}",
        f"- active_listen_mode: {rt.CFG.get('active_listen_mode', False)}",
        f"- stt_providers: {', '.join(rt.CFG.get('stt_provider_order', []))}",
        f"- internet_fallback_enabled: {rt.CFG.get('internet_fallback_enabled', True)}",
        f"- internet_fallback_for_unknown_text: {rt.CFG.get('internet_fallback_for_unknown_text', True)}",
        f"- knowledge_cache_items: {rt.knowledge_cache_count()}",
        f"- knowledge_cache_ttl_seconds: {rt.CFG.get('knowledge_cache_ttl_seconds', 86400)}",
        f"- known_memory_items: {len(memory)}",
        f"- pending_facts: {len(pending)}",
        f"- learn_auto_approve: {'on' if rt.CFG.get('learn_auto_approve_enabled', False) else 'off'}",
        f"- notes: {len(notes)}",
        f"- tasks: {todo_count} todo / {done_count} done",
        f"- reminders: {len(reminders)}",
        f"- remote_server: {'on' if rt.CFG.get('server_enabled', True) else 'off'}:{rt.CFG.get('server_port', 8787)}",
        f"- remote_tokens: {'on' if rt.CFG.get('remote_token_enabled', True) else 'off'} (ttl {rt.CFG.get('remote_token_ttl_seconds', 300)}s)",
        (
            "- security_alert_email: ready"
            if alerts_ready
            else "- security_alert_email: not configured (missing " + ", ".join(missing_alert_fields) + ")"
        ),
    ]
    return rt.CommandResult(True, "\n".join(lines))


def skill_doctor(args, speaker):
    del args, speaker
    rt = _rt()
    checks = []
    alerts_ready, missing_alert_fields = security_alert_config_status()

    def mark(ok: bool, label: str, detail: str = "") -> None:
        state = "OK" if ok else "WARN"
        suffix = f" - {detail}" if detail else ""
        checks.append(f"[{state}] {label}{suffix}")

    mark(os.path.exists(rt.CFG["memory_file"]), "memory file", rt.CFG["memory_file"])
    mark(os.path.exists(rt.CFG["pending_file"]), "pending file", rt.CFG["pending_file"])
    mark(os.path.exists(rt.CFG["notes_file"]), "notes file", rt.CFG["notes_file"])
    mark(os.path.exists(rt.CFG["tasks_file"]), "tasks file", rt.CFG["tasks_file"])
    mark(os.path.exists(rt.CFG["reminders_file"]), "reminders file", rt.CFG["reminders_file"])

    try:
        import speech_recognition  # noqa: F401
        mark(True, "speech_recognition")
    except Exception:
        mark(False, "speech_recognition", "pip install SpeechRecognition pyaudio")

    try:
        import pyttsx3  # noqa: F401
        mark(True, "pyttsx3")
    except Exception:
        mark(False, "pyttsx3", "pip install pyttsx3")

    if "sphinx" in rt.CFG.get("stt_provider_order", []):
        try:
            import pocketsphinx  # noqa: F401
            mark(True, "pocketsphinx (offline STT)")
        except Exception:
            mark(False, "pocketsphinx (offline STT)", "pip install pocketsphinx")

    mark(bool(rt.CFG.get("server_enabled", True)), "remote server enabled")
    mark(bool(rt.CFG.get("remote_token_enabled", True)), "remote tokens enabled")
    mark(bool(rt.CFG.get("require_pin_for_high_risk", True)), "PIN challenge on high-risk approvals")
    mark(alerts_ready, "security alert email", "configured" if alerts_ready else "missing " + ", ".join(missing_alert_fields))

    return rt.CommandResult(True, "Diagnostics:\n" + "\n".join(checks))


def skill_voicediag(args, speaker):
    del args, speaker
    rt = _rt()
    info = get_tts_diagnostics()
    lines = [
        "Voice diagnostics:",
        f"- language: {info.get('display', info.get('language', 'unknown'))}",
        f"- effective_backend: {info.get('effective_backend', 'none')}",
        f"- effective_voice: {info.get('effective_voice', '') or 'none'}",
        f"- selection_reason: {info.get('effective_reason', 'none')}",
    ]
    sapi_name = str(info.get("sapi_selected_name", "") or "")
    if sapi_name:
        sapi_lang = str(info.get("sapi_selected_language", "") or "")
        sapi_reason = str(info.get("sapi_reason", "") or "")
        lines.append(f"- sapi_candidate: {sapi_name} ({sapi_lang}) [{sapi_reason}]")
    sys_name = str(info.get("system_speech_selected_name", "") or "")
    if sys_name:
        sys_culture = str(info.get("system_speech_selected_culture", "") or "")
        sys_reason = str(info.get("system_speech_reason", "") or "")
        lines.append(f"- system_speech_candidate: {sys_name} ({sys_culture}) [{sys_reason}]")
    sapi_err = str(info.get("sapi_error", "") or "")
    if sapi_err:
        lines.append(f"- sapi_error: {sapi_err}")
    sys_err = str(info.get("system_speech_error", "") or "")
    if sys_err:
        lines.append(f"- system_speech_error: {sys_err}")
    generic_err = str(info.get("error", "") or "")
    if generic_err:
        lines.append(f"- diagnostics_error: {generic_err}")
    return rt.CommandResult(True, "\n".join(lines))


def skill_securitytest(args, speaker):
    del args, speaker
    rt = _rt()
    alerts_ready, missing_alert_fields = security_alert_config_status()
    recipient = str(rt.CFG.get("security_alert_email_to", "")).strip()
    if not alerts_ready:
        missing_list = ", ".join(missing_alert_fields)
        return rt.CommandResult(False, f"Security alert email is not configured. Set: {missing_list}.")

    now = time.time()
    cooldown_seconds = max(0, int(rt.CFG.get("security_test_alert_cooldown_seconds", 3600)))
    state_path = data_path(str(rt.CFG.get("security_test_state_file", "data/security/security_test_state.json")))
    state = load_json(state_path, {"last_sent_at": 0})
    last_sent_at = float(state.get("last_sent_at", 0.0))
    remaining = int((last_sent_at + cooldown_seconds) - now)
    if cooldown_seconds > 0 and remaining > 0:
        rt.audit({
            "type": "security_test_alert_cooldown_blocked",
            "to": recipient,
            "remaining_seconds": remaining,
            "cooldown_seconds": cooldown_seconds,
        })
        return rt.CommandResult(
            False,
            f"Security test alert is in cooldown. Try again in about {remaining} seconds.",
        )

    event = {
        "type": "security_test_alert",
        "source": "admin_command",
        "note": "Manual test alert requested by user",
        "timestamp": now_ts(),
    }

    def _dispatch_alert() -> None:
        try:
            rt.send_security_alert(event)
        except Exception as exc:
            rt.audit({"type": "security_test_alert_dispatch_error", "error": str(exc)})

    state["last_sent_at"] = now
    save_json(state_path, state)
    threading.Thread(target=_dispatch_alert, daemon=True).start()
    rt.audit({"type": "security_test_alert_dispatched", "to": recipient})
    return rt.CommandResult(
        True,
        "Triggered test security alert email asynchronously. Check audit log for security_test_alert_dispatched and security_email_sent/security_email_failed.",
    )


SKILLS = [
    {
        "name": "status",
        "fn": skill_status,
        "aliases": [
            "how are you", "anora status", "are you ok",
            "status", "hoe gaat het", "gaat het goed", "etat", "ca va",
        ],
    },
    {
        "name": "doctor",
        "fn": skill_doctor,
        "aliases": ["diagnostics", "health", "check health", "status report"],
    },
    {
        "name": "voicediag",
        "fn": skill_voicediag,
        "aliases": [
            "voice diagnostics", "tts diagnostics", "voice debug", "voice status",
            "check voice", "which voice", "selected voice",
        ],
    },
    {
        "name": "securitytest",
        "fn": skill_securitytest,
        "aliases": [
            "test alert email", "test security alert", "send test alert",
            "send test security email", "security email test", "test mail",
        ],
    },
]
