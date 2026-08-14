from typing import Any, Callable, Dict, Optional, Union

from anora_services.stt_service import StatusThrottle, VoiceResult


class VoiceIOManager:
    """Lightweight orchestration facade for listen -> respond -> speak."""

    def __init__(
        self,
        listen_cb: Callable[[], Union[VoiceResult, str]],
        llm_reply_cb: Callable[[str], Optional[str]],
        speak_cb: Callable[[str], None],
        stop_speaking_cb: Callable[[], None],
        audit_cb: Callable[[Dict[str, Any]], None],
    ):
        self._listen_cb = listen_cb
        self._llm_reply_cb = llm_reply_cb
        self._speak_cb = speak_cb
        self._stop_speaking_cb = stop_speaking_cb
        self._audit_cb = audit_cb
        self._status_throttle = StatusThrottle()

    def listen(self) -> str:
        raw = self._listen_cb()
        if isinstance(raw, VoiceResult):
            if raw.status not in ("ok", "timeout"):
                emit, suppressed = self._status_throttle.should_emit(raw.status)
                if emit:
                    event = {"type": "stt_listen_status", "status": raw.status}
                    if suppressed:
                        event["suppressed_repeats"] = suppressed
                    self._audit_cb(event)
            return (raw.text or "").strip()
        return (raw or "").strip()

    def transcribe(self, speech_text: str) -> str:
        # STT already returns text in current architecture; keep this hook for future audio-frame STT.
        return (speech_text or "").strip()

    def respond(self, text: str) -> Optional[str]:
        payload = (text or "").strip()
        if not payload:
            return None
        return self._llm_reply_cb(payload)

    def speak(self, text: str) -> None:
        message = (text or "").strip()
        if message:
            self._speak_cb(message)

    def barge_in(self) -> None:
        self._stop_speaking_cb()
        self._audit_cb({"type": "voice_barge_in"})

    def run_turn(self, text: str) -> Optional[str]:
        normalized = self.transcribe(text)
        if not normalized:
            return None
        reply = self.respond(normalized)
        if reply:
            self.speak(reply)
        return reply
