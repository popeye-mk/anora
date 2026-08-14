"""Application entry point extracted from anora.py.

Uses a lazy ``import anora`` inside run_main() so that anora_core can be
imported by anora.py without creating a circular dependency.  By the time
run_main() is ever invoked, anora is already fully loaded in sys.modules.
"""
import atexit
import os
import sys
import threading
import time

from anora_core.utils import backup_critical_files


def run_main() -> None:
    import anora as a

    def _run_backup(reason: str) -> None:
        try:
            backed_up = backup_critical_files()
            a.audit({"type": "critical_backup", "reason": reason, "count": len(backed_up)})
        except Exception as exc:
            a.audit({"type": "critical_backup_error", "reason": reason, "error": str(exc)})

    def _backup_loop() -> None:
        while True:
            time.sleep(6 * 60 * 60)
            _run_backup("timer_6h")

    a._error_logger.info("=" * 60)
    a._error_logger.info("Anora session started")
    a._error_logger.info("=" * 60)
    stdin_interactive = bool(getattr(sys, "stdin", None)) and bool(sys.stdin.isatty())

    # Load persisted configuration first (before validation)
    a.load_persisted_config()

    # Troubleshooting: when debug_reraise_errors is set, report_error() re-raises
    # reported exceptions instead of letting hot-path handlers swallow them, so
    # normally-hidden failures surface. Default off. (Env ANORA_DEBUG_RERAISE
    # also works without editing config.)
    try:
        from anora_core.reporting import set_debug_reraise
        set_debug_reraise(bool(a.CFG.get("debug_reraise_errors", False)))
    except Exception as exc:
        a.audit({"type": "debug_reraise_wiring_error", "error": str(exc)})

    # GUI mode (launched via start-anora.sh --gui, which sets ANORA_GUI_MODE=1):
    # run the browser GUI + server as the sole interface. The host does NOT start
    # the wake-word microphone listener and stays silent for its own prompts, so
    # it can't fight the browser's audio (Option B) — no mic feedback, no double
    # voice. The typed CLI loop still runs but is dormant unless you type in the
    # terminal. Set ANORA_GUI_MODE=0 (or unset) for full host CLI + voice.
    gui_mode = os.environ.get("ANORA_GUI_MODE", "").strip().lower() in ("1", "true", "yes", "on")
    if gui_mode:
        a.audit({"type": "startup_mode", "mode": "gui", "host_voice": "disabled"})

    if bool(a.CFG.get("remote_gui_test_no_auth", False)):
        _warn = (
            "\n"
            "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!\n"
            "!!  SECURITY WARNING — AUTH BYPASS ACTIVE                !!\n"
            "!!  remote_gui_test_no_auth = true                      !!\n"
            "!!  ALL remote GUI requests skip PIN authentication.     !!\n"
            "!!  This is allowed ONLY because ANORA_ENV=development.  !!\n"
            "!!  NEVER run production with this flag enabled.         !!\n"
            "!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!!\n"
        )
        print(_warn)
        a.report_warning("SECURITY", "AUTH BYPASS ACTIVE — remote_gui_test_no_auth=true (ANORA_ENV=development).")
        a.audit({"type": "security_auth_bypass_enabled", "reason": "ANORA_ENV=development"})

    ok, msg = a.validate_config()
    if not ok:
        print(f"[STARTUP ERROR] {msg}")
        a.report_error("STARTUP", msg)
        return

    a.ensure_safe_folder()
    a.migrate_legacy_data_files()
    _run_backup("startup")
    threading.Thread(target=_backup_loop, daemon=True, name="anora-backup-timer").start()
    atexit.register(lambda: _run_backup("atexit"))
    a.validate_critical_memory_files()
    a.ensure_default_memory_facts()
    a.load_language_preference()
    a.initialize_semantic_memory_index()

    alerts_ready, missing_alert_fields = a.security_alert_config_status()
    if not alerts_ready:
        a.audit({
            "type": "security_alert_config_invalid",
            "missing_fields": missing_alert_fields,
        })

    # -- Microphone health check (voice is optional) --
    _mic_available = False
    try:
        import speech_recognition as _sr
        _sr.Microphone()
        _mic_available = True
        a.audit({"type": "mic_health_check", "result": "available"})
    except (OSError, AttributeError, ImportError):
        print("[STARTUP] No microphone detected — voice input will be unavailable.")
        a.audit({"type": "mic_health_check", "result": "not_found"})

    speaker = a.Speaker(enabled=a.CFG["tts_enabled"])

    if a._ANORA_SERVICES_AVAILABLE:
        try:
            a._voice_io_manager = a._SvcVoiceIOManager(
                listen_cb=lambda: a.listen_voice_once(),
                llm_reply_cb=lambda q: a.try_local_llm(q),
                speak_cb=lambda t: speaker.speak(t),
                stop_speaking_cb=lambda: speaker.stop_speaking_now(),
                audit_cb=a.audit,
            )
            a.audit({"type": "voice_io_manager_ready"})
        except Exception as exc:
            a._voice_io_manager = None
            a.audit({"type": "voice_io_manager_error", "error": str(exc)})
            a.report_error("VOICE_IO", "Voice I/O manager failed to initialize", exc=exc)

    # -- EmergencyManager wiring (B2.3c) --
    if a.CFG.get("emergency_manager_enabled", True):
        try:
            from anora_core.safety.emergency import EmergencyManager
            import skills.emergency as _skill_emergency

            _emgr_protocols = os.path.normpath(
                os.path.join(os.path.dirname(__file__), os.pardir, os.pardir, "data", "runtime", "emergency_protocols.json")
            )
            _emgr_contacts = os.path.normpath(
                os.path.join(os.path.dirname(__file__), os.pardir, os.pardir, "data", "runtime", "emergency_contacts.json")
            )

            a._emergency_mgr = EmergencyManager(
                _emgr_protocols,
                _emgr_contacts,
                speak_cb=speaker.speak,
                smart_home_cb=None,  # SmartHomeAgent dispatch — wired when SafetyAgent is ready
                send_alert_cb=a.send_security_alert,
                audit_cb=a.audit,
            )

            # Let skills/emergency.py reuse the startup-initialised instance.
            _skill_emergency.set_startup_manager(a._emergency_mgr)

            a.audit({"type": "emergency_manager_ready"})
        except Exception as exc:
            a._emergency_mgr = None
            a.audit({"type": "emergency_manager_error", "error": str(exc)})
            a.report_error("EMERGENCY", "EmergencyManager failed to initialize", exc=exc)
    else:
        a._emergency_mgr = None

    # -- EvolutionScheduler wiring (K1.2) --
    a._evolution_scheduler = None
    if a.CFG.get("evolution_scheduler_enabled", True):
        try:
            from anora_core.self_evolving.scheduler import EvolutionScheduler

            a._evolution_scheduler = EvolutionScheduler(
                coordinator=getattr(a, '_evolution_coordinator', None),
                config_path=os.path.join("data", "anora_config.json"),
                speaker_cb=speaker.speak,
            )
            a._evolution_scheduler.start()
            a.audit({"type": "evolution_scheduler_started"})
        except Exception as exc:
            a._evolution_scheduler = None
            a.audit({"type": "evolution_scheduler_error", "error": str(exc)})
            a.report_error("EVOLUTION", "EvolutionScheduler failed to initialize", exc=exc)
    else:
        a.audit({"type": "evolution_scheduler_disabled"})

    if not gui_mode:
        speaker.speak(a.localized_text("jarvis_online_local"))

    stop_event = threading.Event()

    threading.Thread(target=a.reminder_poll_loop, args=(speaker, stop_event), daemon=True).start()

    # -- Check-in poll loop (C1.2) --
    if a.CFG.get("checkin_enabled", True):
        try:
            from anora_core.care.checkin import CheckInManager, check_in_poll_loop
            _checkin_mgr = CheckInManager()
            _checkin_interval = max(60.0, float(a.CFG.get("checkin_poll_interval_seconds", 300)))
            threading.Thread(
                target=check_in_poll_loop,
                args=(_checkin_mgr, stop_event),
                kwargs={
                    "speak_cb": speaker.speak,
                    "send_alert_cb": a.send_security_alert,
                    "audit_cb": a.audit,
                    "interval_seconds": _checkin_interval,
                },
                daemon=True,
                name="anora-checkin-poll",
            ).start()
            a.audit({
                "type": "checkin_poll_started",
                "interval_seconds": int(_checkin_interval),
            })
        except Exception as exc:
            a.audit({"type": "checkin_poll_start_error", "error": str(exc)})
            a.report_error("CHECKIN", "Check-in poll loop failed to start", exc=exc)

    # -- Network device scanner (A3.3) --
    if a.CFG.get("network_scan_enabled", True):
        from anora_core.network.device_poller import network_device_poll_loop
        threading.Thread(
            target=network_device_poll_loop,
            args=(speaker, stop_event),
            kwargs={"cfg": a.CFG, "audit_cb": a.audit},
            daemon=True,
            name="anora-network-scanner",
        ).start()
        a.audit({"type": "network_scanner_started", "interval_minutes": int(a.CFG.get("network_scan_interval_minutes", 5))})

    a.start_remote_server(speaker)

    voice_thread = None
    if gui_mode:
        # GUI mode: host mic listener stays OFF so it can't hear (and react to)
        # the browser's audio. Voice input happens in the browser instead.
        a.audit({"type": "wake_listener_skipped", "reason": "gui_mode"})
    elif a.CFG["voice_input_enabled"]:
        voice_thread = threading.Thread(
            target=a.wake_word_listener_loop,
            args=(speaker, stop_event),
            daemon=True,
        )
        voice_thread.start()
    else:
        speaker.speak(a.localized_text("voice_input_disabled"))

    if not gui_mode:
        speaker.speak(a.localized_text("type_commands_anytime"))

    # Daily brief — first interaction of the day (C1)
    try:
        from anora_core.runtime.daily_brief import maybe_deliver_brief
        maybe_deliver_brief(speaker)
    except Exception as _brief_exc:
        a.audit({"type": "daily_brief_error", "error": str(_brief_exc)})

    last_healthcheck = 0.0
    last_pending_cleanup = 0.0
    last_auth_cache_purge = 0.0
    last_housekeeping = 0.0
    last_download_ingest = 0.0

    while True:
        now = time.time()
        if now - last_healthcheck >= float(a.CFG.get("listener_healthcheck_seconds", 5)):
            last_healthcheck = now
            if a.CFG["voice_input_enabled"] and voice_thread is not None and not voice_thread.is_alive():
                a.audit({"type": "voice_listener_restart"})
                speaker.speak(a.localized_text("voice_listener_restarted"))
                voice_thread = threading.Thread(
                    target=a.wake_word_listener_loop,
                    args=(speaker, stop_event),
                    daemon=True,
                )
                voice_thread.start()

            purge_interval = max(1.0, float(a.CFG.get("remote_token_purge_interval_seconds", 30)))
            if now - last_auth_cache_purge >= purge_interval:
                last_auth_cache_purge = now
                a.TOKENS.purge()
                a.SESSION_APPROVALS.purge()

            cleanup_interval = max(0.0, float(a.CFG.get("learn_pending_cleanup_interval_seconds", 600)))
            if cleanup_interval > 0 and (now - last_pending_cleanup >= cleanup_interval):
                last_pending_cleanup = now
                try:
                    removed, _ = a.clean_pending_facts(triggered_by="periodic_auto")
                    if removed > 0:
                        a.audit({
                            "type": "learn_pending_periodic_cleanup",
                            "removed": int(removed),
                            "interval_seconds": cleanup_interval,
                        })
                except Exception as exc:
                    a.audit({"type": "learn_pending_periodic_cleanup_error", "error": str(exc)})

            # --- Periodic download folder ingestion ---
            if a.CFG.get("download_ingest_enabled", False):
                ingest_interval = max(3600.0, float(a.CFG.get("download_ingest_interval_seconds", 86400)))
                if now - last_download_ingest >= ingest_interval:
                    last_download_ingest = now
                    try:
                        from anora_core.memory.ingest import scan_and_ingest as _dl_ingest
                        _dl_result = _dl_ingest(
                            str(a.CFG.get("download_ingest_folder", "downloads")),
                            a.CFG,
                            audit_cb=a.audit,
                        )
                        if _dl_result.get("ingested", 0) > 0:
                            a.audit({
                                "type": "download_ingest_periodic",
                                "ingested": _dl_result["ingested"],
                                "scanned": _dl_result["scanned"],
                            })
                    except Exception as exc:
                        a.audit({"type": "download_ingest_periodic_error", "error": str(exc)})

            # --- Periodic housekeeping (session files, old tasks, backups) ---
            housekeeping_interval = 3600.0  # once per hour
            if now - last_housekeeping >= housekeeping_interval:
                last_housekeeping = now
                try:
                    a._utils_periodic_housekeeping(a.CFG, audit_cb=a.audit)
                except Exception as exc:
                    a.audit({"type": "housekeeping_error", "error": str(exc)})

        if not stdin_interactive:
            time.sleep(0.25)
            continue

        try:
            raw = input("> ").strip()
        except (KeyboardInterrupt, EOFError):
            stop_event.set()
            # K1.2: Graceful shutdown of EvolutionScheduler
            if a._evolution_scheduler is not None:
                try:
                    a._evolution_scheduler.stop()
                    a.audit({"type": "evolution_scheduler_stopped"})
                except Exception:
                    pass
            # Generate a session summary before exiting (A4).
            from anora_core.runtime.session import end_session_summary
            end_session_summary()
            speaker.speak(a.localized_text("goodbye"))
            speaker.shutdown()
            break

        if not raw:
            continue

        # Typed input also interrupts any ongoing speech.
        speaker.stop_speaking_now()
        try:
            result = a.handle_command(raw, speaker, typed_input=True)
        except Exception as _main_exc:
            a.report_error("MAIN_LOOP", f"Critical error handling input: {raw!r}", exc=_main_exc)
            result = a.CommandResult(False, "A critical error occurred. It has been logged.")
        if result.message and result.message != "Listening.":
            tts_lang = a.resolve_language_name(str(a.CFG.get("speech_language", "english"))) or "english"
            speaker.speak(a.localize_response_message(result.message, tts_lang))
