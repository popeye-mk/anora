"""Tests for C3 (seasonal Belgium reminders) and C4 (usage pattern detection)."""

import unittest
from datetime import date, timedelta
from unittest.mock import patch, MagicMock


class TestBelgianKeyDates(unittest.TestCase):
    """C3 — Seasonal Belgium reminders."""

    def test_easter_sunday_known_years(self):
        from anora_core.runtime.daily_brief import _easter_sunday
        # Known Easter dates
        self.assertEqual(_easter_sunday(2025), date(2025, 4, 20))
        self.assertEqual(_easter_sunday(2026), date(2026, 4, 5))
        self.assertEqual(_easter_sunday(2024), date(2024, 3, 31))

    def test_easter_dates_returns_three_holidays(self):
        from anora_core.runtime.daily_brief import _easter_dates
        holidays = _easter_dates(2026)
        self.assertEqual(len(holidays), 3)
        labels = [h[2] for h in holidays]
        self.assertIn("Easter Monday", labels)
        self.assertIn("Ascension Day", labels)
        self.assertIn("Whit Monday", labels)

    def test_easter_monday_is_day_after_easter(self):
        from anora_core.runtime.daily_brief import _easter_sunday, _easter_dates
        easter = _easter_sunday(2026)
        dates = _easter_dates(2026)
        easter_monday = next(d for d in dates if d[2] == "Easter Monday")
        self.assertEqual(date(2026, easter_monday[0], easter_monday[1]),
                         easter + timedelta(days=1))

    @patch("anora_core.runtime.daily_brief.date")
    def test_upcoming_dates_within_7_days(self, mock_date):
        from anora_core.runtime.daily_brief import get_upcoming_belgian_dates
        # Set "today" to June 24 — should find Tax-on-web deadline (June 30)
        mock_date.today.return_value = date(2026, 6, 24)
        mock_date.side_effect = lambda *a, **kw: date(*a, **kw)
        upcoming = get_upcoming_belgian_dates(days_ahead=7)
        self.assertIn("Tax-on-web filing deadline", upcoming)

    @patch("anora_core.runtime.daily_brief.date")
    def test_upcoming_dates_empty_when_none_close(self, mock_date):
        from anora_core.runtime.daily_brief import get_upcoming_belgian_dates
        # Set "today" to March 15 — no fixed dates nearby
        mock_date.today.return_value = date(2026, 3, 15)
        mock_date.side_effect = lambda *a, **kw: date(*a, **kw)
        upcoming = get_upcoming_belgian_dates(days_ahead=7)
        # March 15 is not near any fixed date in the list
        self.assertEqual(upcoming, [])

    @patch("anora_core.runtime.daily_brief.date")
    def test_upcoming_dates_includes_today(self, mock_date):
        from anora_core.runtime.daily_brief import get_upcoming_belgian_dates
        # Set "today" to July 21 — Belgian National Day itself
        mock_date.today.return_value = date(2026, 7, 21)
        mock_date.side_effect = lambda *a, **kw: date(*a, **kw)
        upcoming = get_upcoming_belgian_dates(days_ahead=7)
        self.assertIn("Belgian National Day", upcoming)

    @patch("anora_core.runtime.daily_brief.date")
    def test_upcoming_new_years_from_late_december(self, mock_date):
        from anora_core.runtime.daily_brief import get_upcoming_belgian_dates
        # Dec 28 should pick up New Year's Day (Jan 1 next year)
        mock_date.today.return_value = date(2026, 12, 28)
        mock_date.side_effect = lambda *a, **kw: date(*a, **kw)
        upcoming = get_upcoming_belgian_dates(days_ahead=7)
        self.assertIn("New Year's Day", upcoming)

    @patch("anora_core.runtime.daily_brief.date")
    def test_christmas_in_brief_text(self, mock_date):
        from anora_core.runtime.daily_brief import get_upcoming_belgian_dates
        mock_date.today.return_value = date(2026, 12, 20)
        mock_date.side_effect = lambda *a, **kw: date(*a, **kw)
        upcoming = get_upcoming_belgian_dates(days_ahead=7)
        self.assertIn("Christmas Day", upcoming)

    def test_belgian_key_dates_not_empty(self):
        from anora_core.runtime.daily_brief import BELGIAN_KEY_DATES
        self.assertGreater(len(BELGIAN_KEY_DATES), 10)

    def test_all_fixed_dates_are_valid(self):
        from anora_core.runtime.daily_brief import BELGIAN_KEY_DATES
        for month, day, label in BELGIAN_KEY_DATES:
            # Should not raise ValueError
            date(2026, month, day)


class TestUsagePatternDetection(unittest.TestCase):
    """C4 — Usage pattern detection."""

    def _make_episodes(self, topics_and_texts, extras=None):
        """Build a list of episodic memory entries for testing."""
        episodes = []
        for i, (intent, text) in enumerate(topics_and_texts):
            episodes.append({
                "id": f"ep_{i}",
                "type": "conversation",
                "summary": text,
                "details": {"user_text": text, "intent": intent},
            })
        if extras:
            episodes.extend(extras)
        return episodes

    @patch("anora_core.memory.store.episodic_all")
    @patch("anora_core.conversation.session_store.detect_topic")
    def test_returns_empty_below_threshold(self, mock_detect, mock_all):
        from anora_core.runtime.daily_brief import get_top_topics
        mock_all.return_value = self._make_episodes(
            [("time", "what time is it")] * 5
        )
        result = get_top_topics(min_interactions=20)
        self.assertEqual(result, [])

    @patch("anora_core.memory.store.episodic_all")
    @patch("anora_core.conversation.session_store.detect_topic")
    def test_returns_top_topics_by_frequency(self, mock_detect, mock_all):
        from anora_core.runtime.daily_brief import get_top_topics
        entries = (
            [("weather", "what is the weather")] * 10
            + [("taxes", "tax-on-web deadline")] * 8
            + [("transport", "next train to Brussels")] * 5
            + [("info", "tell me a joke")] * 2
        )
        mock_all.return_value = self._make_episodes(entries)
        def side_effect(text):
            if "weather" in text:
                return "weather"
            if "tax" in text:
                return "taxes"
            if "train" in text:
                return "transport"
            return None
        mock_detect.side_effect = side_effect

        result = get_top_topics(min_interactions=20, top_n=3)
        self.assertEqual(len(result), 3)
        self.assertEqual(result[0][0], "weather")
        self.assertEqual(result[0][1], 10)
        self.assertEqual(result[1][0], "taxes")
        self.assertEqual(result[2][0], "transport")

    @patch("anora_core.memory.store.episodic_all")
    @patch("anora_core.conversation.session_store.detect_topic")
    def test_falls_back_to_intent_when_no_topic(self, mock_detect, mock_all):
        from anora_core.runtime.daily_brief import get_top_topics
        entries = [("timer", "set a 5 minute timer")] * 25
        mock_all.return_value = self._make_episodes(entries)
        mock_detect.return_value = None

        result = get_top_topics(min_interactions=20, top_n=3)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0][0], "timer")
        self.assertEqual(result[0][1], 25)

    @patch("anora_core.memory.store.episodic_all")
    @patch("anora_core.conversation.session_store.detect_topic")
    def test_ignores_chitchat_intents(self, mock_detect, mock_all):
        from anora_core.runtime.daily_brief import get_top_topics
        entries = [("chitchat", "hello there")] * 25
        mock_all.return_value = self._make_episodes(entries)
        mock_detect.return_value = None

        result = get_top_topics(min_interactions=20, top_n=3)
        self.assertEqual(result, [])

    @patch("anora_core.memory.store.episodic_all")
    @patch("anora_core.conversation.session_store.detect_topic")
    def test_skips_non_conversation_episodes(self, mock_detect, mock_all):
        from anora_core.runtime.daily_brief import get_top_topics
        convo = self._make_episodes([("weather", "what is the weather")] * 25)
        non_convo = [{"id": f"ep_extra_{i}", "type": "session_summary",
                      "summary": "weather summary", "details": {}}
                     for i in range(10)]
        mock_all.return_value = convo + non_convo
        mock_detect.return_value = "weather"

        result = get_top_topics(min_interactions=20, top_n=3)
        self.assertEqual(result[0][1], 25)

    @patch("anora_core.memory.store.episodic_all")
    @patch("anora_core.conversation.session_store.detect_topic")
    def test_top_n_limits_results(self, mock_detect, mock_all):
        from anora_core.runtime.daily_brief import get_top_topics
        entries = (
            [("a", "topic a query")] * 10
            + [("b", "topic b query")] * 8
            + [("c", "topic c query")] * 6
            + [("d", "topic d query")] * 4
        )
        mock_all.return_value = self._make_episodes(entries)
        mock_detect.return_value = None

        result = get_top_topics(min_interactions=20, top_n=2)
        self.assertEqual(len(result), 2)


class TestBriefTextIntegration(unittest.TestCase):
    """Integration: verify C3 and C4 sections appear in build_brief_text()."""

    @patch("anora_core.runtime.daily_brief.get_top_topics")
    @patch("anora_core.runtime.daily_brief.get_upcoming_belgian_dates")
    def test_brief_includes_belgian_dates(self, mock_dates, mock_topics):
        from anora_core.runtime.daily_brief import build_brief_text
        mock_dates.return_value = ["Tax-on-web filing deadline"]
        mock_topics.return_value = []
        text = build_brief_text()
        self.assertIn("Tax-on-web filing deadline", text)
        self.assertIn("Heads up", text)

    @patch("anora_core.runtime.daily_brief.get_top_topics")
    @patch("anora_core.runtime.daily_brief.get_upcoming_belgian_dates")
    def test_brief_includes_multiple_dates(self, mock_dates, mock_topics):
        from anora_core.runtime.daily_brief import build_brief_text
        mock_dates.return_value = ["Christmas Day", "Start of Christmas school break"]
        mock_topics.return_value = []
        text = build_brief_text()
        self.assertIn("Christmas Day", text)
        self.assertIn("are coming up this week", text)

    @patch("anora_core.runtime.daily_brief.get_top_topics")
    @patch("anora_core.runtime.daily_brief.get_upcoming_belgian_dates")
    def test_brief_includes_top_topics(self, mock_dates, mock_topics):
        from anora_core.runtime.daily_brief import build_brief_text
        mock_dates.return_value = []
        mock_topics.return_value = [("weather", 15), ("taxes", 10), ("transport", 5)]
        text = build_brief_text()
        self.assertIn("Your most frequent topics lately", text)
        self.assertIn("weather", text)
        self.assertIn("taxes", text)

    @patch("anora_core.runtime.daily_brief.get_top_topics")
    @patch("anora_core.runtime.daily_brief.get_upcoming_belgian_dates")
    def test_brief_omits_sections_when_empty(self, mock_dates, mock_topics):
        from anora_core.runtime.daily_brief import build_brief_text
        mock_dates.return_value = []
        mock_topics.return_value = []
        text = build_brief_text()
        self.assertNotIn("Heads up", text)
        self.assertNotIn("most frequent topics", text)


if __name__ == "__main__":
    unittest.main()
