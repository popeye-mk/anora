"""Apply runtime / environment-variable overlays to CFG at startup."""

import os

from anora_core.security.auth import get_lan_allowed_origins, load_pin


def apply_runtime_overlays(cfg: dict) -> None:
    """Overlay environment-variable and computed values onto *cfg*.

    Called once at import time from anora.py after ``build_defaults()``.
    """
    cfg["pin"] = load_pin()

    cfg["server_host"] = os.environ.get("ANORA_SERVER_HOST", "0.0.0.0")
    cfg["server_https_enabled"] = (
        os.environ.get("ANORA_SERVER_HTTPS", "1").strip().lower()
        not in ("0", "false", "no")
    )
    cfg["safe_folder"] = os.path.abspath("JarvisSafe")
    _gui_no_auth_requested = (
        os.environ.get("ANORA_GUI_TEST_NO_AUTH", "0").strip().lower()
        in ("1", "true", "yes", "on")
    )
    _is_dev_mode = (
        os.environ.get("ANORA_ENV", "").strip().lower() == "development"
    )
    # Auth bypass is ONLY honoured when ANORA_ENV=development.
    cfg["remote_gui_test_no_auth"] = _gui_no_auth_requested and _is_dev_mode
    cfg["remote_allowed_origins"] = (
        [
            item.strip()
            for item in os.environ["ANORA_ALLOWED_ORIGINS"].split(",")
            if item.strip()
        ]
        if os.environ.get("ANORA_ALLOWED_ORIGINS", "").strip()
        else get_lan_allowed_origins(port=8787)
    )
    cfg["remote_auth_fail_limit"] = int(
        os.environ.get("ANORA_AUTH_FAIL_LIMIT", "8")
    )
    cfg["remote_auth_fail_window_seconds"] = int(
        os.environ.get("ANORA_AUTH_FAIL_WINDOW", "300")
    )
    cfg["remote_block_duration_seconds"] = int(
        os.environ.get("ANORA_BLOCK_DURATION", "900")
    )
    cfg["shutdown_on_remote_bruteforce"] = (
        os.environ.get("ANORA_SHUTDOWN_ON_BRUTEFORCE", "1").strip()
        not in ("0", "false", "False")
    )
    cfg["shutdown_on_remote_bruteforce_delay_seconds"] = int(
        os.environ.get("ANORA_SHUTDOWN_DELAY", "2")
    )
    cfg["security_alert_email_to"] = os.environ.get(
        "ANORA_SECURITY_ALERT_TO", ""
    ).strip()
    cfg["security_alert_email_from"] = os.environ.get(
        "ANORA_SECURITY_ALERT_FROM", ""
    ).strip()
    cfg["security_alert_smtp_host"] = os.environ.get(
        "ANORA_SMTP_HOST", ""
    ).strip()
    cfg["security_alert_smtp_port"] = int(
        os.environ.get("ANORA_SMTP_PORT", "587")
    )
    cfg["security_alert_smtp_user"] = os.environ.get(
        "ANORA_SMTP_USER", ""
    ).strip()
    cfg["security_alert_smtp_pass"] = os.environ.get(
        "ANORA_SMTP_PASS", ""
    ).strip()
    cfg["security_alert_smtp_starttls"] = (
        os.environ.get("ANORA_SMTP_STARTTLS", "1").strip()
        not in ("0", "false", "False")
    )
    cfg["security_test_alert_cooldown_seconds"] = int(
        os.environ.get("ANORA_SECURITY_TEST_COOLDOWN", "3600")
    )

    # Keep wake-word matching strictly on Anora branding.
    cfg["legacy_wake_words"] = []
