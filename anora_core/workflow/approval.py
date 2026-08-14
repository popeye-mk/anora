"""
Anora Approval & Conversation History Module
===========================================

Approval workflow and in-memory conversation ring buffer extracted from anora.py.

Public API:
- approval_risk(action, target)
- require_approval(action, target, speaker)
- conversation_add(role, text)
- conversation_get()
- conversation_summary_get()
- conversation_summary_set(summary)
"""

from typing import Any, Dict, List, Tuple


# Conversation history (in-memory ring buffer)
_conversation_history: List[dict] = []
# Running summary of evicted conversation turns
_conversation_summary: str = ""


def _runtime() -> Tuple[Dict[str, Any], Dict[str, Any]]:
    from anora import CFG, audit, load_json, normalize_pin_value, now_ts, save_json

    deps = {
        "audit": audit,
        "load_json": load_json,
        "normalize_pin_value": normalize_pin_value,
        "now_ts": now_ts,
        "save_json": save_json,
    }
    state = {"CFG": CFG}
    return state, deps


def approval_risk(action: str, target: str) -> str:
    state, _ = _runtime()
    cfg = state["CFG"]

    action_l = (action or "").strip().lower()
    target_l = (target or "").strip().lower()

    if action_l in set(cfg.get("high_risk_actions", [])):
        return "high"

    if any(keyword in target_l for keyword in cfg.get("high_risk_target_keywords", [])):
        return "high"

    if action_l in ("open", "search", "wiki", "weather", "news", "ping"):
        return "medium"
    return "low"


def require_approval(action: str, target: str, speaker: Any) -> bool:
    # SECURITY GATE: Explicit user consent required via Dual-Mode Speaker
    # for blind-accessibility.  Every open/link/GPS/microphone action must
    # pass through this gate.  The Speaker reads the risk level aloud so
    # visually-impaired users can make an informed decision before any
    # external resource is accessed.  High-risk actions additionally
    # require PIN confirmation.

    # E+8.4b: Auto-approve in eval mode — the eval harness uses a dummy
    # speaker that cannot prompt for input, and input() would block.
    try:
        from anora_core.knowledge.web import _is_eval_mode
        if _is_eval_mode():
            return True
    except Exception:
        pass

    state, deps = _runtime()
    cfg = state["CFG"]

    approvals = deps["load_json"](cfg["approvals_file"], {"remembered": {}})
    if not isinstance(approvals.get("remembered"), dict):
        approvals["remembered"] = {}

    key = f"{action}:{target}".lower().strip()
    risk = approval_risk(action, target)

    if cfg.get("remember_approvals", True) and approvals["remembered"].get(key) is True:
        deps["audit"](
            {
                "type": "approval_auto",
                "action": action,
                "target": target,
                "risk": risk,
                "approved": True,
            }
        )
        return True

    # Authenticated remote/GUI session: no terminal is attached, so the
    # input() prompt below can never be answered — it used to silently
    # auto-fail every approval-gated skill ("Cancelled."). The user
    # authenticated with PIN+token and typed the command themselves, which
    # is stronger consent than a y/n prompt. Low/medium risk auto-approves;
    # high-risk still requires the CLI (PIN re-entry at the terminal).
    try:
        from anora import _active_request_context
        _req_ctx = _active_request_context[0]
        _client_data = getattr(_req_ctx, "client_data", None) or {}
        if _client_data.get("session_approved") and risk in ("low", "medium"):
            deps["audit"](
                {
                    "type": "approval_session_auto",
                    "action": action,
                    "target": target,
                    "risk": risk,
                    "approved": True,
                }
            )
            return True
    except Exception:
        pass

    speaker.speak(f"Approve '{action}' for '{target}'? Risk: {risk}.")
    try:
        answer = input("Approve? (yes/no/always) > ").strip().lower()
    except Exception:
        answer = ""

    approved = answer in ("yes", "y", "always")

    if approved and risk == "high" and cfg.get("require_pin_for_high_risk", True):
        try:
            pin_try = input("High-risk action. Enter PIN to confirm > ").strip()
        except Exception:
            pin_try = ""
        normalized_pin_try = deps["normalize_pin_value"](pin_try)
        normalized_pin = deps["normalize_pin_value"](str(cfg.get("pin", "")))
        approved = normalized_pin_try == normalized_pin

    if answer == "always" and approved and cfg.get("remember_approvals", True):
        approvals["remembered"][key] = True
        deps["save_json"](cfg["approvals_file"], approvals)

    deps["audit"](
        {
            "type": "approval_prompt",
            "action": action,
            "target": target,
            "risk": risk,
            "answer": answer,
            "approved": approved,
        }
    )
    return approved


def conversation_add(role: str, text: str) -> List[dict]:
    """Add a message to conversation history. Returns any evicted entries."""
    state, deps = _runtime()
    cfg = state["CFG"]

    if not cfg.get("conversation_history_enabled"):
        return []

    _conversation_history.append({"role": role, "text": text, "ts": deps["now_ts"]()})
    max_history = int(cfg.get("conversation_history_max", 20))
    evicted: List[dict] = []
    while len(_conversation_history) > max_history:
        evicted.append(_conversation_history.pop(0))
    return evicted


def conversation_get() -> List[dict]:
    return list(_conversation_history)


def conversation_summary_get() -> str:
    """Return the running conversation summary."""
    return _conversation_summary


def conversation_summary_set(summary: str) -> None:
    """Update the running conversation summary."""
    global _conversation_summary
    _conversation_summary = summary


def maybe_summarize_evicted(
    evicted: list,
    cfg: dict,
    summarize_fn,
) -> None:
    """Summarize evicted conversation entries into the running summary.

    Intended to be called in a background thread so the main request path
    is not blocked.  *summarize_fn* should be
    ``ollama_service.summarize_conversation_history`` (or None when the
    service is unavailable).
    """
    if not evicted or not summarize_fn:
        return
    if not cfg.get("conversation_summary_enabled", True):
        return
    try:
        old_summary = conversation_summary_get()
        new_summary = summarize_fn(evicted, old_summary, cfg)
        if new_summary:
            conversation_summary_set(new_summary)
    except Exception:
        pass  # non-critical — keep going without updated summary
