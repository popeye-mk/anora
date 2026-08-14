"""System and network skills: sysinfo, ping, ip, speedtest."""

import platform
import re
import subprocess


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


def skill_sysinfo(args, speaker):
    rt = _rt()
    del args, speaker
    try:
        uname = platform.uname()
        lines = [
            f"OS: {uname.system} {uname.release}",
            f"Machine: {uname.machine}",
            f"Node: {uname.node}",
            f"Python: {platform.python_version()}",
        ]
        try:
            import psutil
            mem = psutil.virtual_memory()
            cpu = psutil.cpu_percent(interval=0.5)
            lines.append(f"CPU usage: {cpu}%")
            lines.append(f"RAM: {mem.used // (1024**2)}MB / {mem.total // (1024**2)}MB")
        except ImportError:
            pass
        return rt.CommandResult(True, "\n".join(lines))
    except Exception as exc:
        return rt.CommandResult(False, f"sysinfo failed: {exc}")


def skill_ping(args, speaker):
    rt = _rt()
    host = (args or "").strip().split()[0] if (args or "").strip() else ""
    if not host:
        return rt.CommandResult(False, "Use: ping <host>  e.g. ping google.com")
    if not re.match(r'^[\w\.\-]+$', host):
        return rt.CommandResult(False, "Invalid host.")
    if not rt.require_approval("ping", host, speaker):
        return rt.CommandResult(False, "Cancelled.")
    try:
        param = "-n" if platform.system().lower() == "windows" else "-c"
        result = subprocess.run(
            ["ping", param, "3", host],
            capture_output=True, text=True, timeout=10
        )
        lines = [l for l in result.stdout.splitlines() if l.strip()][-4:]
        return rt.CommandResult(True, "\n".join(lines) or "No output.")
    except subprocess.TimeoutExpired:
        return rt.CommandResult(False, f"Ping to {host} timed out.")
    except Exception as exc:
        return rt.CommandResult(False, f"Ping failed: {exc}")


def skill_ip(args, speaker):
    rt = _rt()
    del args, speaker
    try:
        resp = rt.request_with_retry("https://api.ipify.org?format=json", max_retries=2, timeout=5)
        if resp:
            ip = resp.json().get("ip", "unknown")
            return rt.CommandResult(True, f"Your public IP: {ip}")
    except Exception:
        pass
    import socket
    try:
        local_ip = socket.gethostbyname(socket.gethostname())
        return rt.CommandResult(True, f"Local IP: {local_ip} (public IP lookup unavailable)")
    except Exception as exc:
        return rt.CommandResult(False, f"IP lookup failed: {str(exc)[:50]}. Check your internet connection.")


def skill_speedtest(args, speaker):
    rt = _rt()
    del args
    if not rt.require_approval("speedtest", "internet speed check", speaker):
        return rt.CommandResult(False, "Cancelled.")
    try:
        import speedtest as st
        s = st.Speedtest()
        s.get_best_server()
        down = s.download() / 1_000_000
        up = s.upload() / 1_000_000
        ping_ms = s.results.ping
        return rt.CommandResult(True, f"Download: {down:.1f} Mbps | Upload: {up:.1f} Mbps | Ping: {ping_ms:.0f} ms")
    except ImportError:
        return rt.CommandResult(False, "Install speedtest-cli first: pip install speedtest-cli")
    except Exception as exc:
        return rt.CommandResult(False, f"Speed test failed: {exc}")


SKILLS = [
    {
        "name": "sysinfo",
        "fn": skill_sysinfo,
        "aliases": [
            "system info", "system", "system information", "computer info",
            "pc info", "specs",
        ],
    },
    {
        "name": "ping",
        "fn": skill_ping,
        "aliases": ["test connection", "ping host"],
    },
    {
        "name": "ip",
        "fn": skill_ip,
        "aliases": ["my ip", "ip address", "what's my ip", "ip info"],
    },
    {
        "name": "speedtest",
        "fn": skill_speedtest,
        "aliases": [
            "internet speed", "speed test", "check speed", "bandwidth",
        ],
    },
]
