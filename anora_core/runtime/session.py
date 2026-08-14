"""Session recording – background-threaded session-turn persistence."""

import atexit
import concurrent.futures
from typing import Any, Callable, Dict, Optional


_session_store = None
_SESSION_USER = "local-user"
_session_cfg: Dict[str, Any] = {}
_session_audit_cb: Optional[Callable[[dict], None]] = None


_session_write_executor = concurrent.futures.ThreadPoolExecutor(
    max_workers=1, thread_name_prefix="anora-session-writer",
)
atexit.register(_session_write_executor.shutdown, wait=True)


def init_session_store(
    extensions_available: bool,
    cfg: Optional[Dict[str, Any]] = None,
    audit_cb: Optional[Callable[[dict], None]] = None,
) -> None:
    """Initialise the session memory store (no-op when extensions unavailable)."""
    global _session_store, _session_cfg, _session_audit_cb
    _session_cfg = cfg or {}
    _session_audit_cb = audit_cb
    if not extensions_available:
        return
    try:
        from anora_core.anora_extensions import SessionMemoryStore
        _session_store = SessionMemoryStore(base_path="data/memory/session_memories")
    except Exception as exc:
        print(f"[WARNING] Could not initialize session store: {exc}")
        _session_store = None


def record_session_turn(
    user_text: str, bot_response: str, intent: str, language: str,
) -> None:
    """Enqueue a session-turn write to the background executor (non-blocking).

    After persisting the turn, checks whether the session has crossed the
    summary turn threshold and schedules a summary if so.
    """
    if not _session_store:
        return

    def _do_write() -> None:
        try:
            session = _session_store.get_or_create(_SESSION_USER)
            session.add_turn(
                user_text=user_text,
                bot_response=bot_response,
                intent=intent,
                language=language,
            )
            _session_store.save(_SESSION_USER)

            # Threshold-based session summary (A4)
            if _session_cfg:
                try:
                    from anora_core.conversation.summaries import maybe_summarize_session
                    maybe_summarize_session(
                        session, _session_cfg, audit_cb=_session_audit_cb,
                    )
                except Exception as exc:
                    print(f"[WARNING] Session summary check failed: {exc}")

        except Exception as exc:
            print(f"[WARNING] Session store write failed: {exc}")

    _session_write_executor.submit(_do_write)


def end_session_summary() -> Optional[str]:
    """Generate a final session summary (called on exit / goodbye).

    Returns the summary string or ``None``.
    """
    if not _session_store or not _session_cfg:
        return None
    try:
        session = _session_store.get_or_create(_SESSION_USER)
        if not session.turns:
            return None
        from anora_core.conversation.summaries import maybe_summarize_session
        return maybe_summarize_session(
            session, _session_cfg, force=True, audit_cb=_session_audit_cb,
        )
    except Exception as exc:
        print(f"[WARNING] End-of-session summary failed: {exc}")
        return None
