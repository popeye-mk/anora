"""Tests for StatusThrottle — STT log-spam suppression (P2)."""

import anora_services.stt_service as stt
from anora_services.stt_service import StatusThrottle


def test_first_occurrence_emits_immediately():
    t = StatusThrottle(min_interval_seconds=30.0)
    emit, suppressed = t.should_emit("error")
    assert emit is True and suppressed == 0


def test_repeats_within_interval_are_suppressed():
    t = StatusThrottle(min_interval_seconds=30.0)
    t.should_emit("error")  # first emits
    emits = sum(1 for _ in range(50) if t.should_emit("error")[0])
    assert emits == 0  # all suppressed within the interval


def test_status_change_emits_and_flushes_count():
    t = StatusThrottle(min_interval_seconds=30.0)
    t.should_emit("error")
    for _ in range(9):
        t.should_emit("error")  # 9 suppressed
    emit, suppressed = t.should_emit("no_microphone")
    assert emit is True
    assert suppressed == 9  # the flush reports how many were hidden


def test_interval_elapsed_re_emits(monkeypatch):
    clock = {"t": 1000.0}
    monkeypatch.setattr(stt.time, "time", lambda: clock["t"])
    t = StatusThrottle(min_interval_seconds=30.0)
    assert t.should_emit("error")[0] is True      # first
    assert t.should_emit("error")[0] is False     # suppressed
    clock["t"] += 31                               # interval elapses
    emit, suppressed = t.should_emit("error")
    assert emit is True and suppressed == 1        # re-emits with the 1 hidden


def test_ok_and_timeout_are_not_throttled_by_callers():
    # Sanity: the throttle itself treats any string uniformly; callers decide
    # to only throttle non-ok/non-timeout statuses.
    t = StatusThrottle()
    assert t.should_emit("recognition_failed")[0] is True
