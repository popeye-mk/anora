"""
Tests for anora_core/utils.py — Phase 2A.1
==========================================

Covers:
- load_json(): valid file, missing file, corrupt file, permission error
- save_json(): write + read-back, atomic write (.tmp pattern)
- data_path(): relative resolution, nested dirs, empty input, absolute passthrough
- request_with_retry(): success, non-200 status, timeout, retry behavior (mock HTTP)
"""

import json
import importlib
import os
import stat
import sys
import textwrap
import time
from unittest import mock

import pytest
import requests

# ---------------------------------------------------------------------------
# Ensure the project root is on sys.path so imports work from any CWD.
# ---------------------------------------------------------------------------
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# Guard: if another test module injected a fake anora_core (or sub-modules),
# clear them all so the real package can be imported cleanly.
_ac = sys.modules.get("anora_core")
if _ac is not None and not hasattr(_ac, "__file__"):
    for _key in [k for k in sys.modules if k == "anora_core" or k.startswith("anora_core.")]:
        del sys.modules[_key]

from anora_core.utils import (
    BASE_DIR,
    data_path,
    load_json,
    request_with_retry,
    save_json,
)


# ===================================================================
# load_json
# ===================================================================


class TestLoadJson:
    """Tests for load_json()."""

    def test_valid_file(self, tmp_path):
        """load_json returns parsed data from a valid JSON file."""
        p = tmp_path / "good.json"
        payload = {"greeting": "hello", "count": 42}
        p.write_text(json.dumps(payload), encoding="utf-8")

        result = load_json(str(p), default={})
        assert result == payload

    def test_missing_file_returns_default(self, tmp_path):
        """load_json returns default when the file does not exist."""
        missing = str(tmp_path / "no_such_file.json")
        sentinel = {"fallback": True}

        result = load_json(missing, default=sentinel)
        assert result is sentinel

    def test_corrupt_file_returns_default(self, tmp_path):
        """load_json returns default when the file contains invalid JSON."""
        p = tmp_path / "corrupt.json"
        p.write_text("{not valid json!!!", encoding="utf-8")

        result = load_json(str(p), default=[])
        assert result == []

    def test_permission_error_returns_default(self, tmp_path):
        """load_json returns default when the file cannot be read."""
        p = tmp_path / "locked.json"
        p.write_text('{"ok": true}', encoding="utf-8")

        # Simulate PermissionError via mock — portable across OSes
        with mock.patch("builtins.open", side_effect=PermissionError("denied")):
            result = load_json(str(p), default="fallback")

        assert result == "fallback"

    def test_empty_file_returns_default(self, tmp_path):
        """load_json returns default when the file is zero-length."""
        p = tmp_path / "empty.json"
        p.write_text("", encoding="utf-8")

        result = load_json(str(p), default={})
        assert result == {}


# ===================================================================
# save_json
# ===================================================================


class TestSaveJson:
    """Tests for save_json()."""

    def test_write_and_read_back(self, tmp_path):
        """save_json writes valid JSON that can be read back identically."""
        p = tmp_path / "output.json"
        payload = {"items": [1, 2, 3], "nested": {"a": "b"}}

        save_json(str(p), payload)

        with open(str(p), "r", encoding="utf-8") as fh:
            result = json.load(fh)

        assert result == payload

    def test_creates_parent_directories(self, tmp_path):
        """save_json creates intermediate directories if they don't exist."""
        p = tmp_path / "sub" / "deep" / "file.json"

        save_json(str(p), {"ok": True})

        assert p.exists()
        assert json.loads(p.read_text(encoding="utf-8")) == {"ok": True}

    def test_atomic_write_no_leftover_tmp(self, tmp_path):
        """save_json does not leave a .tmp file after a successful write."""
        p = tmp_path / "atomic.json"
        save_json(str(p), {"x": 1})

        tmp_file = tmp_path / "atomic.json.tmp"
        assert not tmp_file.exists(), ".tmp file should be cleaned up after write"
        assert p.exists()

    def test_atomic_write_uses_tmp_file(self, tmp_path):
        """save_json writes to a .tmp file before replacing the target."""
        p = tmp_path / "target.json"
        observed_tmp_exists = []

        original_replace = os.replace

        def spy_replace(src, dst):
            # At the moment of replacement, the .tmp file should exist
            observed_tmp_exists.append(os.path.exists(src))
            return original_replace(src, dst)

        with mock.patch("anora_core.utils._replace_with_retry", side_effect=spy_replace):
            save_json(str(p), {"val": 99})

        assert observed_tmp_exists == [True], "tmp file should exist at replace time"

    def test_overwrite_existing_file(self, tmp_path):
        """save_json overwrites an existing file without error."""
        p = tmp_path / "overwrite.json"
        save_json(str(p), {"v": 1})
        save_json(str(p), {"v": 2})

        assert json.loads(p.read_text(encoding="utf-8")) == {"v": 2}


# ===================================================================
# data_path
# ===================================================================


class TestDataPath:
    """Tests for data_path()."""

    def test_relative_path_resolved_to_base_dir(self):
        """data_path joins relative paths with BASE_DIR."""
        result = data_path("data/memory/memory.json")
        expected = os.path.join(BASE_DIR, "data", "memory", "memory.json")
        assert os.path.normpath(result) == os.path.normpath(expected)

    def test_absolute_path_returned_unchanged(self, tmp_path):
        """data_path returns absolute paths as-is."""
        abs_path = str(tmp_path / "some_file.json")
        assert data_path(abs_path) == abs_path

    def test_empty_input_returns_data_json(self):
        """data_path returns BASE_DIR/data.json for empty or blank input."""
        assert data_path("") == os.path.join(BASE_DIR, "data.json")
        assert data_path("   ") == os.path.join(BASE_DIR, "data.json")

    def test_nested_relative_path(self):
        """data_path handles deeply nested relative paths correctly."""
        result = data_path("data/a/b/c/file.json")
        expected = os.path.join(BASE_DIR, "data", "a", "b", "c", "file.json")
        assert os.path.normpath(result) == os.path.normpath(expected)


# ===================================================================
# request_with_retry
# ===================================================================


class TestRequestWithRetry:
    """Tests for request_with_retry() — all HTTP calls are mocked."""

    @mock.patch("anora_core.utils.requests.get")
    def test_success_on_first_attempt(self, mock_get):
        """Returns response immediately when status is 200."""
        mock_resp = mock.Mock()
        mock_resp.status_code = 200
        mock_get.return_value = mock_resp

        result = request_with_retry("https://example.com", max_retries=2, timeout=5)

        assert result is mock_resp
        assert mock_get.call_count == 1

    @mock.patch("anora_core.utils.time.sleep")  # skip actual delays
    @mock.patch("anora_core.utils.requests.get")
    def test_retries_on_timeout(self, mock_get, mock_sleep):
        """Retries on Timeout exception and returns None after exhaustion."""
        mock_get.side_effect = requests.Timeout("timed out")

        result = request_with_retry("https://example.com", max_retries=2, timeout=1)

        assert result is None
        assert mock_get.call_count == 3  # initial + 2 retries

    @mock.patch("anora_core.utils.time.sleep")
    @mock.patch("anora_core.utils.requests.get")
    def test_retries_on_connection_error(self, mock_get, mock_sleep):
        """Retries on ConnectionError and eventually returns None."""
        mock_get.side_effect = requests.ConnectionError("refused")

        result = request_with_retry("https://example.com", max_retries=1, timeout=1)

        assert result is None
        assert mock_get.call_count == 2

    @mock.patch("anora_core.utils.time.sleep")
    @mock.patch("anora_core.utils.requests.get")
    def test_retries_on_non_200_then_succeeds(self, mock_get, mock_sleep):
        """Retries when status != 200 and succeeds on later attempt."""
        fail_resp = mock.Mock()
        fail_resp.status_code = 503

        ok_resp = mock.Mock()
        ok_resp.status_code = 200

        mock_get.side_effect = [fail_resp, ok_resp]

        result = request_with_retry("https://example.com", max_retries=2, timeout=5)

        assert result is ok_resp
        assert mock_get.call_count == 2

    @mock.patch("anora_core.utils.time.sleep")
    @mock.patch("anora_core.utils.requests.get")
    def test_exponential_backoff_delays(self, mock_get, mock_sleep):
        """Sleep durations follow exponential backoff: 1s, 2s."""
        mock_get.side_effect = requests.Timeout("timeout")

        request_with_retry("https://example.com", max_retries=2, timeout=1)

        # After attempt 0: sleep(2^0=1), after attempt 1: sleep(2^1=2)
        assert mock_sleep.call_count == 2
        mock_sleep.assert_any_call(1)
        mock_sleep.assert_any_call(2)

    @mock.patch("anora_core.utils.requests.get")
    def test_custom_headers_forwarded(self, mock_get):
        """Custom headers are passed through to requests.get."""
        mock_resp = mock.Mock()
        mock_resp.status_code = 200
        mock_get.return_value = mock_resp

        headers = {"Authorization": "Bearer token123"}
        request_with_retry("https://api.example.com", headers=headers)

        _, kwargs = mock_get.call_args
        assert kwargs["headers"] == headers
