"""Tests for anora_core.network.traffic_monitor — connection scanning & threat detection."""

from __future__ import annotations

from datetime import datetime

import pytest

from anora_core.network.traffic_monitor import (
    ConnectionInfo,
    SuspiciousAlert,
    detect_suspicious,
    load_threat_ips,
    parse_netstat_output,
    parse_ss_output,
)


# ── Sample command outputs ───────────────────────────────────────────────

WINDOWS_NETSTAT_OUTPUT = """\

Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    192.168.1.5:49762      93.184.216.34:443      ESTABLISHED     1234
  TCP    192.168.1.5:49800      10.0.0.1:80            ESTABLISHED     5678
  TCP    192.168.1.5:50000      185.220.101.1:8080     ESTABLISHED     9999
  TCP    0.0.0.0:135            0.0.0.0:0              LISTENING       400
  UDP    192.168.1.5:5353       224.0.0.251:5353       *               2000
"""

LINUX_SS_OUTPUT = """\
State   Recv-Q  Send-Q  Local Address:Port  Peer Address:Port  Process
tcp   ESTAB  0  0  192.168.1.5:49762  93.184.216.34:443  users:(("firefox",pid=1234,fd=42))
tcp   ESTAB  0  0  192.168.1.5:49800  10.0.0.1:80  users:(("curl",pid=5678,fd=3))
tcp   ESTAB  0  0  192.168.1.5:50000  185.220.101.1:8080  users:(("malware",pid=9999,fd=5))
"""


# ── parse_netstat_output (Windows) ───────────────────────────────────────


class TestParseNetstatOutput:
    def test_parses_established_connections(self):
        conns = parse_netstat_output(WINDOWS_NETSTAT_OUTPUT)
        established = [c for c in conns if c.state == "ESTABLISHED"]
        assert len(established) == 3

    def test_extracts_ip_and_port(self):
        conns = parse_netstat_output(WINDOWS_NETSTAT_OUTPUT)
        first = conns[0]
        assert first.local_ip == "192.168.1.5"
        assert first.local_port == 49762
        assert first.remote_ip == "93.184.216.34"
        assert first.remote_port == 443

    def test_extracts_pid(self):
        conns = parse_netstat_output(WINDOWS_NETSTAT_OUTPUT)
        assert conns[0].pid == 1234
        assert conns[2].pid == 9999

    def test_extracts_state(self):
        conns = parse_netstat_output(WINDOWS_NETSTAT_OUTPUT)
        states = {c.state for c in conns}
        assert "ESTABLISHED" in states

    def test_skips_header_lines(self):
        conns = parse_netstat_output(WINDOWS_NETSTAT_OUTPUT)
        # Headers and blank lines are not parsed as connections
        for c in conns:
            assert c.local_ip != "Proto"

    def test_empty_input(self):
        assert parse_netstat_output("") == []

    def test_only_headers(self):
        raw = "Active Connections\n\n  Proto  Local Address  Foreign Address  State  PID\n"
        assert parse_netstat_output(raw) == []

    def test_parses_listening(self):
        conns = parse_netstat_output(WINDOWS_NETSTAT_OUTPUT)
        listening = [c for c in conns if c.state == "LISTENING"]
        assert len(listening) == 1
        assert listening[0].pid == 400


# ── parse_ss_output (Linux) ──────────────────────────────────────────────


class TestParseSsOutput:
    def test_parses_connections(self):
        conns = parse_ss_output(LINUX_SS_OUTPUT)
        assert len(conns) == 3

    def test_extracts_ip_and_port(self):
        conns = parse_ss_output(LINUX_SS_OUTPUT)
        first = conns[0]
        assert first.local_ip == "192.168.1.5"
        assert first.local_port == 49762
        assert first.remote_ip == "93.184.216.34"
        assert first.remote_port == 443

    def test_extracts_process_name(self):
        conns = parse_ss_output(LINUX_SS_OUTPUT)
        assert conns[0].process_name == "firefox"
        assert conns[1].process_name == "curl"
        assert conns[2].process_name == "malware"

    def test_extracts_pid(self):
        conns = parse_ss_output(LINUX_SS_OUTPUT)
        assert conns[0].pid == 1234
        assert conns[2].pid == 9999

    def test_extracts_state(self):
        conns = parse_ss_output(LINUX_SS_OUTPUT)
        assert conns[0].state == "ESTAB"

    def test_empty_input(self):
        assert parse_ss_output("") == []

    def test_header_only(self):
        raw = "State   Recv-Q  Send-Q  Local Address:Port  Peer Address:Port  Process\n"
        assert parse_ss_output(raw) == []

    def test_ss_no_process_info(self):
        raw = "tcp   ESTAB  0  0  192.168.1.5:8080  10.0.0.1:443\n"
        conns = parse_ss_output(raw)
        assert len(conns) == 1
        assert conns[0].process_name == ""
        assert conns[0].pid == 0


# ── load_threat_ips ──────────────────────────────────────────────────────


class TestLoadThreatIps:
    def test_load_from_file(self, tmp_path):
        p = tmp_path / "threats.txt"
        p.write_text("1.2.3.4\n5.6.7.8\n", encoding="utf-8")
        result = load_threat_ips(str(p))
        assert result == {"1.2.3.4", "5.6.7.8"}

    def test_ignores_blank_lines(self, tmp_path):
        p = tmp_path / "threats.txt"
        p.write_text("1.2.3.4\n\n\n5.6.7.8\n", encoding="utf-8")
        result = load_threat_ips(str(p))
        assert result == {"1.2.3.4", "5.6.7.8"}

    def test_ignores_comments(self, tmp_path):
        p = tmp_path / "threats.txt"
        p.write_text("# This is a comment\n1.2.3.4\n# Another\n5.6.7.8\n", encoding="utf-8")
        result = load_threat_ips(str(p))
        assert result == {"1.2.3.4", "5.6.7.8"}

    def test_missing_file_returns_empty(self, tmp_path):
        result = load_threat_ips(str(tmp_path / "nonexistent.txt"))
        assert result == set()

    def test_empty_file(self, tmp_path):
        p = tmp_path / "threats.txt"
        p.write_text("", encoding="utf-8")
        assert load_threat_ips(str(p)) == set()

    def test_deduplication(self, tmp_path):
        p = tmp_path / "threats.txt"
        p.write_text("1.2.3.4\n1.2.3.4\n1.2.3.4\n", encoding="utf-8")
        assert load_threat_ips(str(p)) == {"1.2.3.4"}


# ── detect_suspicious ────────────────────────────────────────────────────


def _make_conn(
    remote_ip: str = "93.184.216.34",
    remote_port: int = 443,
    pid: int = 1234,
    process_name: str = "firefox",
    state: str = "ESTABLISHED",
) -> ConnectionInfo:
    """Helper to build a ConnectionInfo with sensible defaults."""
    return ConnectionInfo(
        local_ip="192.168.1.5",
        local_port=49762,
        remote_ip=remote_ip,
        remote_port=remote_port,
        pid=pid,
        process_name=process_name,
        state=state,
    )


class TestDetectSuspicious:
    def test_threat_ip_flagged(self):
        threat_ips = {"185.220.101.1"}
        conns = [_make_conn(remote_ip="185.220.101.1")]
        alerts = detect_suspicious(conns, threat_ips)
        assert len(alerts) == 1
        assert alerts[0].reason == "connection to threat IP"
        assert alerts[0].severity == "critical"

    def test_normal_connection_not_flagged(self):
        threat_ips = {"185.220.101.1"}
        conns = [_make_conn(remote_ip="93.184.216.34")]
        # No known_devices → skip unknown-device check; normal hours
        alerts = detect_suspicious(
            conns, threat_ips, now=datetime(2026, 4, 7, 12, 0)
        )
        assert len(alerts) == 0

    def test_odd_hour_flagged(self):
        conns = [_make_conn()]
        # 3 AM is outside default normal hours (6–23)
        alerts = detect_suspicious(
            conns, set(), now=datetime(2026, 4, 7, 3, 0)
        )
        odd = [a for a in alerts if a.reason == "odd-hour traffic"]
        assert len(odd) == 1
        assert odd[0].severity == "medium"

    def test_normal_hour_not_flagged_as_odd(self):
        conns = [_make_conn()]
        alerts = detect_suspicious(
            conns, set(), now=datetime(2026, 4, 7, 14, 0)
        )
        odd = [a for a in alerts if a.reason == "odd-hour traffic"]
        assert len(odd) == 0

    def test_configurable_normal_hours(self):
        conns = [_make_conn()]
        # Normal hours 22–5 (night shift).  3 AM should be NORMAL.
        alerts = detect_suspicious(
            conns, set(), normal_hours=(22, 5),
            now=datetime(2026, 4, 7, 3, 0),
        )
        odd = [a for a in alerts if a.reason == "odd-hour traffic"]
        assert len(odd) == 0

    def test_configurable_normal_hours_outside(self):
        conns = [_make_conn()]
        # Normal hours 22–5.  10 AM should be ODD for night shift.
        alerts = detect_suspicious(
            conns, set(), normal_hours=(22, 5),
            now=datetime(2026, 4, 7, 10, 0),
        )
        odd = [a for a in alerts if a.reason == "odd-hour traffic"]
        assert len(odd) == 1

    def test_boundary_hour_start(self):
        conns = [_make_conn()]
        # Hour 6 is the start of normal hours — should be normal
        alerts = detect_suspicious(
            conns, set(), now=datetime(2026, 4, 7, 6, 0),
        )
        odd = [a for a in alerts if a.reason == "odd-hour traffic"]
        assert len(odd) == 0

    def test_boundary_hour_end(self):
        conns = [_make_conn()]
        # Hour 23 is the end of normal hours — should be normal
        alerts = detect_suspicious(
            conns, set(), now=datetime(2026, 4, 7, 23, 0),
        )
        odd = [a for a in alerts if a.reason == "odd-hour traffic"]
        assert len(odd) == 0

    def test_unknown_device_outbound(self):
        known = {"10.0.0.1", "192.168.1.1"}
        conns = [_make_conn(remote_ip="8.8.8.8")]
        alerts = detect_suspicious(
            conns, set(), known_devices=known,
            now=datetime(2026, 4, 7, 12, 0),
        )
        unknown = [a for a in alerts if "8.8.8.8" in a.reason]
        assert len(unknown) == 1
        assert unknown[0].severity == "low"
        # Reason should contain the IP and either a service name or 'unknown remote endpoint'
        assert "8.8.8.8" in unknown[0].reason

    def test_known_device_not_flagged_as_unknown(self):
        known = {"93.184.216.34", "10.0.0.1"}
        conns = [_make_conn(remote_ip="93.184.216.34")]
        alerts = detect_suspicious(
            conns, set(), known_devices=known,
            now=datetime(2026, 4, 7, 12, 0),
        )
        unknown = [a for a in alerts if "outbound to" in a.reason or "unknown remote endpoint" in a.reason]
        assert len(unknown) == 0

    def test_private_ip_not_flagged_as_unknown(self):
        known: set[str] = set()  # empty — but private IPs should be skipped
        conns = [
            _make_conn(remote_ip="192.168.1.1"),
            _make_conn(remote_ip="10.0.0.1"),
            _make_conn(remote_ip="172.16.0.1"),
            _make_conn(remote_ip="127.0.0.1"),
        ]
        alerts = detect_suspicious(
            conns, set(), known_devices=known,
            now=datetime(2026, 4, 7, 12, 0),
        )
        unknown = [a for a in alerts if "outbound to" in a.reason or "unknown remote endpoint" in a.reason]
        assert len(unknown) == 0

    def test_no_known_devices_skips_unknown_check(self):
        # known_devices=None → skip the check entirely
        conns = [_make_conn(remote_ip="8.8.8.8")]
        alerts = detect_suspicious(
            conns, set(), known_devices=None,
            now=datetime(2026, 4, 7, 12, 0),
        )
        unknown = [a for a in alerts if "outbound to" in a.reason or "unknown remote endpoint" in a.reason]
        assert len(unknown) == 0

    def test_empty_connection_list(self):
        alerts = detect_suspicious([], {"1.2.3.4"})
        assert alerts == []

    def test_threat_ip_skips_lower_checks(self):
        """A threat-IP match should not also flag unknown-device or odd-hour."""
        threat_ips = {"185.220.101.1"}
        known: set[str] = set()
        conns = [_make_conn(remote_ip="185.220.101.1")]
        alerts = detect_suspicious(
            conns, threat_ips, known_devices=known,
            now=datetime(2026, 4, 7, 3, 0),  # odd hour
        )
        assert len(alerts) == 1
        assert alerts[0].reason == "connection to threat IP"

    def test_multiple_connections_mixed(self):
        threat_ips = {"185.220.101.1"}
        conns = [
            _make_conn(remote_ip="185.220.101.1", pid=1),
            _make_conn(remote_ip="93.184.216.34", pid=2),
            _make_conn(remote_ip="10.0.0.1", pid=3),
        ]
        alerts = detect_suspicious(
            conns, threat_ips, now=datetime(2026, 4, 7, 12, 0),
        )
        assert len(alerts) == 1
        assert alerts[0].connection.pid == 1

    def test_all_reasons_represented(self):
        """Ensure different connections can produce all three reason types."""
        threat_ips = {"185.220.101.1"}
        known: set[str] = set()
        conns = [
            _make_conn(remote_ip="185.220.101.1", pid=1),  # threat
            _make_conn(remote_ip="8.8.8.8", pid=2),        # unknown + odd
        ]
        alerts = detect_suspicious(
            conns, threat_ips, known_devices=known,
            now=datetime(2026, 4, 7, 3, 0),
        )
        reasons = {a.reason for a in alerts}
        assert "connection to threat IP" in reasons
        assert any("outbound to" in r or "unknown remote endpoint" in r for r in reasons)
        assert "odd-hour traffic" in reasons


# ── update_threat_feed (scripts/update_threat_ips.py) ────────────────────


import json

from scripts.update_threat_ips import (
    _extract_ips,
    _load_feed_urls,
    update_threat_feed,
)


class TestLoadThreatIpsFromFile:
    """B4.2 — load_threat_ips reads the file produced by update_threat_feed."""

    def test_load_threat_ips_from_generated_file(self, tmp_path):
        """Threat IPs written by update_threat_feed are loadable."""
        dest = tmp_path / "threat_ips.txt"
        # Simulate what update_threat_feed writes.
        dest.write_text(
            "# Threat IPs — auto-generated, 3 entries\n"
            "1.2.3.4\n5.6.7.8\n9.10.11.12\n",
            encoding="utf-8",
        )
        result = load_threat_ips(str(dest))
        assert result == {"1.2.3.4", "5.6.7.8", "9.10.11.12"}

    def test_load_threat_ips_skips_header_comment(self, tmp_path):
        dest = tmp_path / "threat_ips.txt"
        dest.write_text(
            "# auto-generated header\n1.1.1.1\n",
            encoding="utf-8",
        )
        assert load_threat_ips(str(dest)) == {"1.1.1.1"}


class TestUpdateThreatFeed:
    """B4.2 — update_threat_feed downloads, deduplicates, and writes IPs."""

    def _fake_download(self, responses: dict):
        """Return a download function that returns canned text per URL."""
        def _download(url: str, timeout: int = 30) -> str:
            return responses.get(url, "")
        return _download

    def test_writes_valid_ip_list(self, tmp_path):
        dest = tmp_path / "threat_ips.txt"
        config = tmp_path / "config.json"
        config.write_text(
            json.dumps({"threat_feed_urls": ["http://feed1", "http://feed2"]}),
            encoding="utf-8",
        )
        responses = {
            "http://feed1": "# comment\n1.2.3.4\n5.6.7.8\n",
            "http://feed2": "9.10.11.12\n",
        }
        count = update_threat_feed(
            str(dest), str(config),
            _download_fn=self._fake_download(responses),
        )
        assert count == 3
        content = dest.read_text(encoding="utf-8")
        assert "1.2.3.4" in content
        assert "5.6.7.8" in content
        assert "9.10.11.12" in content

    def test_deduplication_of_ips(self, tmp_path):
        dest = tmp_path / "threat_ips.txt"
        config = tmp_path / "config.json"
        config.write_text(
            json.dumps({"threat_feed_urls": ["http://a", "http://b"]}),
            encoding="utf-8",
        )
        responses = {
            "http://a": "1.2.3.4\n5.6.7.8\n1.2.3.4\n",
            "http://b": "5.6.7.8\n9.10.11.12\n1.2.3.4\n",
        }
        count = update_threat_feed(
            str(dest), str(config),
            _download_fn=self._fake_download(responses),
        )
        assert count == 3
        ips = load_threat_ips(str(dest))
        assert ips == {"1.2.3.4", "5.6.7.8", "9.10.11.12"}

    def test_skips_invalid_lines(self, tmp_path):
        dest = tmp_path / "threat_ips.txt"
        config = tmp_path / "config.json"
        config.write_text(
            json.dumps({"threat_feed_urls": ["http://f"]}),
            encoding="utf-8",
        )
        responses = {
            "http://f": "# header\nnot-an-ip\n999.999.999.999\n1.2.3.4\n\n",
        }
        count = update_threat_feed(
            str(dest), str(config),
            _download_fn=self._fake_download(responses),
        )
        assert count == 1
        assert load_threat_ips(str(dest)) == {"1.2.3.4"}

    def test_handles_download_failure_gracefully(self, tmp_path):
        dest = tmp_path / "threat_ips.txt"
        config = tmp_path / "config.json"
        config.write_text(
            json.dumps({"threat_feed_urls": ["http://ok", "http://bad"]}),
            encoding="utf-8",
        )

        def _download(url, timeout=30):
            if url == "http://bad":
                raise ConnectionError("timeout")
            return "1.2.3.4\n"

        count = update_threat_feed(
            str(dest), str(config), _download_fn=_download,
        )
        assert count == 1
        assert load_threat_ips(str(dest)) == {"1.2.3.4"}

    def test_empty_feeds_produces_empty_file(self, tmp_path):
        dest = tmp_path / "threat_ips.txt"
        config = tmp_path / "config.json"
        config.write_text(
            json.dumps({"threat_feed_urls": ["http://empty"]}),
            encoding="utf-8",
        )
        count = update_threat_feed(
            str(dest), str(config),
            _download_fn=self._fake_download({"http://empty": "# only comments\n"}),
        )
        assert count == 0
        assert load_threat_ips(str(dest)) == set()

    def test_uses_fallback_urls_when_config_missing(self, tmp_path):
        """When config has no threat_feed_urls, fallback URLs are used."""
        dest = tmp_path / "threat_ips.txt"
        config = tmp_path / "config.json"
        config.write_text("{}", encoding="utf-8")

        called_urls = []

        def _capture(url, timeout=30):
            called_urls.append(url)
            return ""

        update_threat_feed(str(dest), str(config), _download_fn=_capture)
        assert len(called_urls) == 2
        assert "feodotracker.abuse.ch" in called_urls[0]
        assert "urlhaus.abuse.ch" in called_urls[1]


class TestExtractIps:
    """Unit tests for the _extract_ips helper."""

    def test_valid_ips(self):
        text = "1.2.3.4\n10.0.0.1\n"
        assert _extract_ips(text) == {"1.2.3.4", "10.0.0.1"}

    def test_skips_comments_and_blanks(self):
        text = "# comment\n\n1.2.3.4\n"
        assert _extract_ips(text) == {"1.2.3.4"}

    def test_rejects_out_of_range_octets(self):
        text = "999.0.0.1\n1.2.3.4\n"
        assert _extract_ips(text) == {"1.2.3.4"}

    def test_rejects_non_ip_text(self):
        text = "hello world\nexample.com\n"
        assert _extract_ips(text) == set()

    def test_deduplication(self):
        text = "1.2.3.4\n1.2.3.4\n1.2.3.4\n"
        assert _extract_ips(text) == {"1.2.3.4"}


class TestLoadFeedUrls:
    """Unit tests for _load_feed_urls config loading."""

    def test_loads_from_config(self, tmp_path):
        cfg = tmp_path / "cfg.json"
        cfg.write_text(
            json.dumps({"threat_feed_urls": ["http://a", "http://b"]}),
            encoding="utf-8",
        )
        assert _load_feed_urls(str(cfg)) == ["http://a", "http://b"]

    def test_fallback_when_key_missing(self, tmp_path):
        cfg = tmp_path / "cfg.json"
        cfg.write_text("{}", encoding="utf-8")
        urls = _load_feed_urls(str(cfg))
        assert len(urls) == 2
        assert "feodotracker" in urls[0]

    def test_fallback_when_file_missing(self, tmp_path):
        urls = _load_feed_urls(str(tmp_path / "nope.json"))
        assert len(urls) == 2
