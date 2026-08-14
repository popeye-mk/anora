"""
Anora Security & Audit Module
============================

Security event logging, audit trail management, and security alert email delivery.

Public API:
- audit(event)
- security_alert_config_status()
- send_security_alert(event)
- trim_audit_log(max_lines)
"""

import json
import smtplib
from email.message import EmailMessage
from typing import Any, Dict, List, Tuple


_audit_call_counter = [0]


def _runtime() -> Tuple[Dict[str, Any], Dict[str, Any]]:
    from anora import CFG, _redact_sensitive_audit_data, data_path, now_ts

    deps = {
        "_redact_sensitive_audit_data": _redact_sensitive_audit_data,
        "data_path": data_path,
        "now_ts": now_ts,
    }
    state = {"CFG": CFG}
    return state, deps


def audit(event: dict) -> None:
    """Log audit event with sensitive data redacted."""
    state, deps = _runtime()
    cfg = state["CFG"]

    safe_event = deps["_redact_sensitive_audit_data"](event)
    line = f"{deps['now_ts']()} {json.dumps(safe_event, ensure_ascii=False)}\n"
    with open(deps["data_path"](cfg["audit_log"]), "a", encoding="utf-8") as handle:
        handle.write(line)
    _audit_call_counter[0] += 1
    if _audit_call_counter[0] % 100 == 0:
        trim_audit_log()


def security_alert_config_status() -> Tuple[bool, List[str]]:
    """Return whether security alert email delivery is fully configured."""
    state, _ = _runtime()
    cfg = state["CFG"]

    missing_fields: List[str] = []
    required_fields = {
        "ANORA_SECURITY_ALERT_TO": str(cfg.get("security_alert_email_to", "")).strip(),
        "ANORA_SMTP_HOST": str(cfg.get("security_alert_smtp_host", "")).strip(),
        "ANORA_SMTP_USER": str(cfg.get("security_alert_smtp_user", "")).strip(),
        "ANORA_SMTP_PASS": str(cfg.get("security_alert_smtp_pass", "")).strip(),
    }
    for env_name, value in required_fields.items():
        if not value:
            missing_fields.append(env_name)
    return len(missing_fields) == 0, missing_fields


def send_security_alert(event: dict) -> None:
    """Send urgent security alert email for brute-force or abuse events."""
    state, deps = _runtime()
    cfg = state["CFG"]

    configured, missing_fields = security_alert_config_status()
    recipient = str(cfg.get("security_alert_email_to", "")).strip()

    event_type = str(event.get("type", "security_event"))
    host = str(cfg.get("server_host", "127.0.0.1"))
    port = int(cfg.get("server_port", 8787))
    subject = f"[URGENT] Anora security alert: {event_type}"

    body = (
        "Urgent Anora security alert\n\n"
        f"Timestamp: {deps['now_ts']()}\n"
        f"Event: {event_type}\n"
        f"Server: {host}:{port}\n"
        f"Details: {json.dumps(deps['_redact_sensitive_audit_data'](event), ensure_ascii=False)}\n"
    )

    smtp_host = str(cfg.get("security_alert_smtp_host", "")).strip()
    smtp_user = str(cfg.get("security_alert_smtp_user", "")).strip()
    smtp_pass = str(cfg.get("security_alert_smtp_pass", "")).strip()
    smtp_port = int(cfg.get("security_alert_smtp_port", 587))
    smtp_starttls = bool(cfg.get("security_alert_smtp_starttls", True))
    sender = str(cfg.get("security_alert_email_from", "")).strip() or smtp_user or "anora@localhost"

    if not configured:
        audit({
            "type": "security_email_not_configured",
            "to": recipient,
            "event_type": event_type,
            "reason": "missing_required_security_alert_settings",
            "missing_fields": missing_fields,
        })
        return

    msg = EmailMessage()
    msg["From"] = sender
    msg["To"] = recipient
    msg["Subject"] = subject
    msg.set_content(body)

    try:
        smtp_client_factory = smtplib.SMTP_SSL if smtp_port == 465 else smtplib.SMTP
        with smtp_client_factory(smtp_host, smtp_port, timeout=15) as smtp:
            if smtp_starttls and smtp_port != 465:
                smtp.starttls()
            smtp.login(smtp_user, smtp_pass)
            smtp.send_message(msg)
        audit({"type": "security_email_sent", "to": recipient, "event_type": event_type})
    except Exception as exc:
        audit({"type": "security_email_failed", "to": recipient, "event_type": event_type, "error": str(exc)})


def trim_audit_log(max_lines: int = 5000) -> None:
    """Keep the audit log from growing unbounded. Trims to the last max_lines lines."""
    state, deps = _runtime()
    cfg = state["CFG"]

    log_path = deps["data_path"](cfg["audit_log"])
    try:
        with open(log_path, "r", encoding="utf-8") as f:
            lines = f.readlines()
        if len(lines) > max_lines:
            with open(log_path, "w", encoding="utf-8") as f:
                f.writelines(lines[-max_lines:])
    except FileNotFoundError:
        pass
