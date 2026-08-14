import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

import anora


class TestSecurityAlertAsync(unittest.TestCase):
    def test_securitytest_dispatches_alert_asynchronously(self):
        speaker = SimpleNamespace(enabled=False)
        original_send = anora.send_security_alert
        original_cfg = {
            "security_alert_email_to": anora.CFG.get("security_alert_email_to"),
            "security_alert_smtp_host": anora.CFG.get("security_alert_smtp_host"),
            "security_alert_smtp_user": anora.CFG.get("security_alert_smtp_user"),
            "security_alert_smtp_pass": anora.CFG.get("security_alert_smtp_pass"),
            "security_test_alert_cooldown_seconds": anora.CFG.get("security_test_alert_cooldown_seconds"),
        }

        called = threading.Event()

        def slow_send_security_alert(event):
            # Simulate slow SMTP/network path and capture invocation.
            time.sleep(2.0)
            called.set()

        try:
            anora.CFG["security_alert_email_to"] = "security@example.com"
            anora.CFG["security_alert_smtp_host"] = "smtp.example.com"
            anora.CFG["security_alert_smtp_user"] = "smtp-user"
            anora.CFG["security_alert_smtp_pass"] = "smtp-pass"
            anora.CFG["security_test_alert_cooldown_seconds"] = 0  # disable cooldown for test
            anora.send_security_alert = slow_send_security_alert

            started = time.perf_counter()
            result = anora.skill_securitytest("", speaker)
            elapsed = time.perf_counter() - started

            self.assertTrue(result.ok)
            self.assertLess(
                elapsed,
                1.0,
                msg=f"securitytest took too long and appears synchronous: {elapsed:.3f}s",
            )
            self.assertTrue(
                called.wait(timeout=5.0),
                msg="security alert sender was not invoked in background thread",
            )
        finally:
            anora.send_security_alert = original_send
            for key, value in original_cfg.items():
                anora.CFG[key] = value

    def test_securitytest_returns_error_when_alert_email_is_not_configured(self):
        speaker = SimpleNamespace(enabled=False)
        original_cfg = {
            "security_alert_email_to": anora.CFG.get("security_alert_email_to"),
            "security_alert_smtp_host": anora.CFG.get("security_alert_smtp_host"),
            "security_alert_smtp_user": anora.CFG.get("security_alert_smtp_user"),
            "security_alert_smtp_pass": anora.CFG.get("security_alert_smtp_pass"),
        }

        try:
            anora.CFG["security_alert_email_to"] = ""
            anora.CFG["security_alert_smtp_host"] = ""
            anora.CFG["security_alert_smtp_user"] = ""
            anora.CFG["security_alert_smtp_pass"] = ""

            result = anora.skill_securitytest("", speaker)

            self.assertFalse(result.ok)
            self.assertIn("Security alert email is not configured.", result.message)
            self.assertIn("ANORA_SECURITY_ALERT_TO", result.message)
        finally:
            for key, value in original_cfg.items():
                anora.CFG[key] = value


class TestSecurityAlertSmtp(unittest.TestCase):
    def test_send_security_alert_sends_email_when_smtp_is_configured(self):
        original_cfg = {
            "security_alert_email_to": anora.CFG.get("security_alert_email_to"),
            "security_alert_email_from": anora.CFG.get("security_alert_email_from"),
            "security_alert_smtp_host": anora.CFG.get("security_alert_smtp_host"),
            "security_alert_smtp_port": anora.CFG.get("security_alert_smtp_port"),
            "security_alert_smtp_user": anora.CFG.get("security_alert_smtp_user"),
            "security_alert_smtp_pass": anora.CFG.get("security_alert_smtp_pass"),
            "security_alert_smtp_starttls": anora.CFG.get("security_alert_smtp_starttls"),
        }

        smtp_client = MagicMock()
        smtp_context = MagicMock()
        smtp_context.__enter__.return_value = smtp_client
        smtp_context.__exit__.return_value = None

        try:
            anora.CFG["security_alert_email_to"] = "security@example.com"
            anora.CFG["security_alert_email_from"] = "anora@example.com"
            anora.CFG["security_alert_smtp_host"] = "smtp.example.com"
            anora.CFG["security_alert_smtp_port"] = 587
            anora.CFG["security_alert_smtp_user"] = "smtp-user"
            anora.CFG["security_alert_smtp_pass"] = "smtp-pass"
            anora.CFG["security_alert_smtp_starttls"] = True

            event = {"type": "remote_bruteforce_blocked", "ip": "127.0.0.1"}

            with patch("anora.smtplib.SMTP", return_value=smtp_context) as smtp_ctor, patch(
                "anora.audit"
            ) as audit_mock:
                anora.send_security_alert(event)

            smtp_ctor.assert_called_once_with("smtp.example.com", 587, timeout=15)
            smtp_client.starttls.assert_called_once_with()
            smtp_client.login.assert_called_once_with("smtp-user", "smtp-pass")
            smtp_client.send_message.assert_called_once()

            sent_message = smtp_client.send_message.call_args.args[0]
            self.assertEqual(sent_message["To"], "security@example.com")
            self.assertEqual(sent_message["From"], "anora@example.com")
            self.assertEqual(
                sent_message["Subject"],
                "[URGENT] Anora security alert: remote_bruteforce_blocked",
            )
            self.assertIn("Urgent Anora security alert", sent_message.get_content())

            audit_mock.assert_called_once_with(
                {
                    "type": "security_email_sent",
                    "to": "security@example.com",
                    "event_type": "remote_bruteforce_blocked",
                }
            )
        finally:
            for key, value in original_cfg.items():
                anora.CFG[key] = value

    def test_send_security_alert_uses_smtp_ssl_for_port_465(self):
        original_cfg = {
            "security_alert_email_to": anora.CFG.get("security_alert_email_to"),
            "security_alert_email_from": anora.CFG.get("security_alert_email_from"),
            "security_alert_smtp_host": anora.CFG.get("security_alert_smtp_host"),
            "security_alert_smtp_port": anora.CFG.get("security_alert_smtp_port"),
            "security_alert_smtp_user": anora.CFG.get("security_alert_smtp_user"),
            "security_alert_smtp_pass": anora.CFG.get("security_alert_smtp_pass"),
            "security_alert_smtp_starttls": anora.CFG.get("security_alert_smtp_starttls"),
        }

        smtp_ssl_client = MagicMock()
        smtp_ssl_context = MagicMock()
        smtp_ssl_context.__enter__.return_value = smtp_ssl_client
        smtp_ssl_context.__exit__.return_value = None

        try:
            anora.CFG["security_alert_email_to"] = "security@example.com"
            anora.CFG["security_alert_email_from"] = "anora@example.com"
            anora.CFG["security_alert_smtp_host"] = "smtp.example.com"
            anora.CFG["security_alert_smtp_port"] = 465
            anora.CFG["security_alert_smtp_user"] = "smtp-user"
            anora.CFG["security_alert_smtp_pass"] = "smtp-pass"
            anora.CFG["security_alert_smtp_starttls"] = True

            event = {"type": "remote_bruteforce_blocked", "ip": "127.0.0.1"}

            with patch("anora.smtplib.SMTP") as smtp_ctor, patch(
                "anora.smtplib.SMTP_SSL", return_value=smtp_ssl_context
            ) as smtp_ssl_ctor, patch("anora.audit") as audit_mock:
                anora.send_security_alert(event)

            smtp_ctor.assert_not_called()
            smtp_ssl_ctor.assert_called_once_with("smtp.example.com", 465, timeout=15)
            smtp_ssl_client.starttls.assert_not_called()
            smtp_ssl_client.login.assert_called_once_with("smtp-user", "smtp-pass")
            smtp_ssl_client.send_message.assert_called_once()
            audit_mock.assert_called_once_with(
                {
                    "type": "security_email_sent",
                    "to": "security@example.com",
                    "event_type": "remote_bruteforce_blocked",
                }
            )
        finally:
            for key, value in original_cfg.items():
                anora.CFG[key] = value

    def test_send_security_alert_audits_failure_when_smtp_raises(self):
        original_cfg = {
            "security_alert_email_to": anora.CFG.get("security_alert_email_to"),
            "security_alert_email_from": anora.CFG.get("security_alert_email_from"),
            "security_alert_smtp_host": anora.CFG.get("security_alert_smtp_host"),
            "security_alert_smtp_port": anora.CFG.get("security_alert_smtp_port"),
            "security_alert_smtp_user": anora.CFG.get("security_alert_smtp_user"),
            "security_alert_smtp_pass": anora.CFG.get("security_alert_smtp_pass"),
            "security_alert_smtp_starttls": anora.CFG.get("security_alert_smtp_starttls"),
        }

        smtp_client = MagicMock()
        smtp_client.login.side_effect = RuntimeError("auth failed")
        smtp_context = MagicMock()
        smtp_context.__enter__.return_value = smtp_client
        smtp_context.__exit__.return_value = None

        try:
            anora.CFG["security_alert_email_to"] = "security@example.com"
            anora.CFG["security_alert_email_from"] = "anora@example.com"
            anora.CFG["security_alert_smtp_host"] = "smtp.example.com"
            anora.CFG["security_alert_smtp_port"] = 587
            anora.CFG["security_alert_smtp_user"] = "smtp-user"
            anora.CFG["security_alert_smtp_pass"] = "smtp-pass"
            anora.CFG["security_alert_smtp_starttls"] = True

            event = {"type": "remote_bruteforce_blocked", "ip": "127.0.0.1"}

            with patch("anora.smtplib.SMTP", return_value=smtp_context), patch(
                "anora.audit"
            ) as audit_mock:
                anora.send_security_alert(event)

            self.assertGreaterEqual(audit_mock.call_count, 1)
            failure_event = audit_mock.call_args_list[-1].args[0]
            self.assertEqual(failure_event["type"], "security_email_failed")
            self.assertEqual(failure_event["to"], "security@example.com")
            self.assertEqual(failure_event["event_type"], "remote_bruteforce_blocked")
            self.assertIn("auth failed", failure_event["error"])
        finally:
            for key, value in original_cfg.items():
                anora.CFG[key] = value


if __name__ == "__main__":
    unittest.main(verbosity=2)
