"""
Anora Wake-Word Listener Module
================================

Always-on voice loop that listens for wake words and handles
follow-up conversation windows.

Public API:
- wake_word_listener_loop(speaker, stop_event, cfg, ...)
"""

import threading
import time
from typing import Callable, Optional

from anora_services.stt_service import StatusThrottle, VoiceResult
from languages.voice_listener_helpers import (
    detect_wake_word,
    has_conversation_expired,
    is_addressable_utterance,
    should_emit_wake_hint,
    should_end_conversation,
)


def wake_word_listener_loop(
    speaker,
    stop_event: threading.Event,
    cfg: dict,
    accepted_wake_words_fn: Callable,
    listen_voice_once_fn: Callable,
    voice_io_manager,
    handle_command_fn: Callable,
    localized_text_fn: Callable,
    propose_facts_fn: Callable,
    looks_like_question_fn: Callable,
    audit_fn: Callable,
) -> None:
    wake_words = accepted_wake_words_fn()
    active_listen = bool(cfg.get("active_listen_mode", False))
    active_timeout = float(cfg.get("active_listen_timeout_seconds", 20))

    speaker.speak(
        localized_text_fn("wake_word_listener_enabled", assistant_name=cfg["assistant_name"])
    )

    cooldown_until = 0.0
    last_wake_hint = 0.0
    in_conversation = False
    conversation_expires = 0.0
    status_throttle = StatusThrottle()

    while not stop_event.is_set():
        try:
            if time.time() < cooldown_until:
                time.sleep(0.1)
                continue

            heard = voice_io_manager.listen() if voice_io_manager else ""
            if not voice_io_manager:
                vr = listen_voice_once_fn()
                if isinstance(vr, VoiceResult):
                    if vr.status not in ("ok", "timeout"):
                        emit, suppressed = status_throttle.should_emit(vr.status)
                        if emit:
                            _ev = {"type": "stt_listen_status", "status": vr.status}
                            if suppressed:
                                _ev["suppressed_repeats"] = suppressed
                            audit_fn(_ev)
                    heard = (vr.text or "").strip()
                else:
                    heard = (vr or "").strip()
            if not heard:
                if has_conversation_expired(in_conversation, conversation_expires, time.time()):
                    in_conversation = False
                continue

            # Barge-in: any detected user speech stops current TTS immediately.
            if voice_io_manager:
                voice_io_manager.barge_in()
            else:
                speaker.stop_speaking_now()

            print(f"[Heard] {heard}")

            is_wake = detect_wake_word(heard, wake_words)
            is_addressable = is_addressable_utterance(
                heard,
                wake_words,
                active_listen,
                in_conversation,
            )

            if not is_addressable:
                propose_facts_fn(heard)
                now = time.time()
                if should_emit_wake_hint(
                    active_listen,
                    looks_like_question_fn(heard),
                    last_wake_hint,
                    now,
                ):
                    speaker.speak(localized_text_fn("wake_hint", assistant_name=cfg["assistant_name"]))
                    last_wake_hint = now
                continue

            result = handle_command_fn(heard, speaker, bypass_wake_word=is_addressable)

            if result.message and result.message not in ("Listening.", "Yes?"):
                speaker.speak(result.message)
                if not active_listen:
                    in_conversation = True
                    conversation_expires = time.time() + active_timeout

            elif result.message in ("Yes?",):
                in_conversation = True
                conversation_expires = time.time() + active_timeout

            if should_end_conversation(heard):
                in_conversation = False
                speaker.speak(localized_text_fn("back_to_wake_word_mode"))

            cooldown_until = time.time() + float(cfg["wake_listener_cooldown_seconds"])
        except Exception as exc:
            audit_fn({"type": "wake_listener_error", "error": str(exc)})
            time.sleep(1)
