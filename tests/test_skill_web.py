"""Tests for skills/web_navigation.py — search, wiki, youtube, open, playmusic."""

import sys
import types
import unittest
from dataclasses import dataclass
from unittest.mock import MagicMock, patch


# ---------------------------------------------------------------------------
# Lightweight stubs so the skill module can import without the full app.
# ---------------------------------------------------------------------------

@dataclass
class CommandResult:
    ok: bool
    message: str = ""


class _FakeCtx:
    typed_input = False


# --- Fake anora module ----------------------------------------------------

_fake_anora = types.ModuleType("anora")
_fake_anora.CommandResult = CommandResult
_fake_anora.audit = MagicMock()
_fake_anora.require_approval = MagicMock(return_value=True)
_fake_anora.wiki_summary = MagicMock(return_value=None)
_fake_anora.request_with_retry = MagicMock(return_value=None)
_fake_anora._active_ctx = MagicMock(return_value=_FakeCtx())

# -- conftest.py reads these dicts to force-inject fakes into sys.modules --
_FAKE_SYS_MODULES = {
    "anora": _fake_anora,
}

_SKILL_REBINDS = {
    "skills.web_navigation": [
        "skill_search", "skill_wiki", "skill_youtube",
        "skill_open", "skill_playmusic", "_normalize_web_target",
    ],
}

# Placeholders — conftest re-imports skills.web_navigation and binds these names.
skill_search = skill_wiki = skill_youtube = skill_open = skill_playmusic = None
_normalize_web_target = None


# =========================================================================
# _normalize_web_target helper
# =========================================================================

class TestNormalizeWebTarget(unittest.TestCase):
    """Strip filler phrases from voice/typed web targets."""

    def test_strips_phone_phrases(self):
        self.assertEqual(_normalize_web_target("open on the phone"), "open")

    def test_plain_query_unchanged(self):
        self.assertEqual(_normalize_web_target("python tutorials"), "python tutorials")

    def test_empty_input(self):
        self.assertEqual(_normalize_web_target(""), "")


# =========================================================================
# skill_search
# =========================================================================

class TestSkillSearch(unittest.TestCase):
    """skill_search() opens a Google search in the browser."""

    @patch("webbrowser.open")
    def test_search_valid_query(self, mock_open):
        result = skill_search("python requests library", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("python requests library", result.message)
        mock_open.assert_called_once()
        url_arg = mock_open.call_args[0][0]
        self.assertIn("google.com/search", url_arg)

    def test_search_empty_query(self):
        result = skill_search("", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("Use:", result.message)

    @patch("webbrowser.open", side_effect=OSError("no browser"))
    def test_search_browser_error(self, _mock_open):
        result = skill_search("test", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("failed", result.message.lower())


# =========================================================================
# skill_wiki
# =========================================================================

class TestSkillWiki(unittest.TestCase):
    """skill_wiki() returns a Wikipedia summary or opens the page."""

    def test_wiki_with_summary(self):
        _fake_anora.wiki_summary = MagicMock(return_value="Belgium is a country in Western Europe.")
        result = skill_wiki("Belgium", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("Belgium", result.message)
        _fake_anora.wiki_summary.assert_called_with("Belgium")

    @patch("webbrowser.open")
    def test_wiki_no_summary_opens_browser(self, mock_open):
        _fake_anora.wiki_summary = MagicMock(return_value=None)
        result = skill_wiki("Obscure_topic", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("Wikipedia", result.message)
        mock_open.assert_called_once()

    def test_wiki_empty_query(self):
        result = skill_wiki("", MagicMock())
        self.assertFalse(result.ok)
        self.assertIn("Use:", result.message)


# =========================================================================
# skill_youtube
# =========================================================================

class TestSkillYouTube(unittest.TestCase):
    """skill_youtube() opens YouTube or searches on YouTube."""

    @patch("webbrowser.open")
    def test_youtube_with_query(self, mock_open):
        result = skill_youtube("cooking recipes", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("cooking recipes", result.message)

    @patch("webbrowser.open")
    def test_youtube_no_query_opens_main(self, mock_open):
        result = skill_youtube("", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("YouTube", result.message)


# =========================================================================
# skill_open — URL detection + search fallback
# =========================================================================

class TestSkillOpen(unittest.TestCase):
    """skill_open() routes to URL open or web search."""

    @patch("webbrowser.open")
    def test_open_url(self, mock_open):
        result = skill_open("https://example.com", MagicMock())
        self.assertTrue(result.ok)
        mock_open.assert_called_once()
        self.assertIn("example.com", mock_open.call_args[0][0])

    @patch("webbrowser.open")
    def test_open_domain_adds_https(self, mock_open):
        result = skill_open("example.com", MagicMock())
        self.assertTrue(result.ok)
        url_arg = mock_open.call_args[0][0]
        self.assertTrue(url_arg.startswith("https://"))

    @patch("webbrowser.open")
    def test_open_generic_falls_back_to_search(self, mock_open):
        """Non-URL text triggers a Google search fallback."""
        result = skill_open("best pizza near me", MagicMock())
        self.assertTrue(result.ok)
        url_arg = mock_open.call_args[0][0]
        self.assertIn("google.com/search", url_arg)


# =========================================================================
# skill_playmusic — radio stream lookup
# =========================================================================

class TestSkillPlayMusic(unittest.TestCase):
    """skill_playmusic() finds an open radio stream or falls back."""

    def test_playmusic_no_genre_prompts(self):
        result = skill_playmusic("", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("genre", result.message.lower())

    @patch("webbrowser.open")
    def test_playmusic_no_stream_fallback(self, mock_open):
        _fake_anora.request_with_retry = MagicMock(return_value=None)
        result = skill_playmusic("jazz", MagicMock())
        self.assertTrue(result.ok)
        self.assertIn("could not find", result.message.lower())
        mock_open.assert_called_once()
        self.assertIn("openverse", mock_open.call_args[0][0])


if __name__ == "__main__":
    unittest.main()
