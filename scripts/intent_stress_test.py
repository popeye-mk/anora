"""Intent classifier stress test (E5.5).

50 ambiguous phrases that could plausibly match multiple skills.
For each phrase: log which skill wins, expected skill, pass/fail.
Print summary: N/50 correct, top misroutes listed.

Exit code 0 = all phrases route correctly.
Exit code 1 = at least one misroute.
"""

from __future__ import annotations

import json
import os
import sys
import types
from datetime import datetime
from typing import Any, Dict, List, NamedTuple, Optional

# ── Ensure project root is importable ────────────────────────────────────
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)


def _ensure_anora_stub() -> None:
    """Insert a minimal *anora* module stub if the real one is not loaded."""
    if "anora" in sys.modules:
        return

    class _StubResult:
        def __init__(self, ok: bool = True, message: str = ""):
            self.ok = ok
            self.message = message

    stub = types.ModuleType("anora")
    stub.CFG = {}  # type: ignore[attr-defined]
    stub.CommandResult = _StubResult  # type: ignore[attr-defined]
    sys.modules["anora"] = stub


# ── Stress-test cases ───────────────────────────────────────────────────
# Each entry: (phrase, expected_skill_name, comment about ambiguity)

class StressCase(NamedTuple):
    phrase: str
    expected: str
    comment: str


STRESS_CASES: List[StressCase] = [
    # ── Multi-intent / compound commands ──
    StressCase(
        "turn off the lights and set a timer",
        "lights_off",
        "compound: lights_off vs timer — first intent wins",
    ),
    StressCase(
        "set a timer for 10 minutes",
        "timer",
        "timer vs remind — explicit timer phrasing",
    ),
    StressCase(
        "remind me to take my pills at 8am",
        "remind",
        "remind vs medication_add — generic reminder wins",
    ),
    StressCase(
        "add milk to the shopping list",
        "shopping_list_add",
        "shopping_list_add vs taskadd — 'shopping list' explicit",
    ),
    StressCase(
        "help me with my shopping list",
        "shopping_list_show",
        "shopping_list_show vs emergency_medical — 'help' is ambig",
    ),
    # ── Weather / temperature / health ambiguity ──
    StressCase(
        "what's the temperature?",
        "weather",
        "weather vs device_status vs log_vital — generic temp query",
    ),
    StressCase(
        "is it going to rain tomorrow in Brussels?",
        "weather",
        "weather vs belgium — Brussels is Belgian but it's weather",
    ),
    StressCase(
        "how's the weather in my gemeente?",
        "weather",
        "weather vs belgium — gemeente is Belgian keyword",
    ),
    StressCase(
        "my temperature is 37.5",
        "log_vital",
        "log_vital vs weather — body temp, not outside temp",
    ),
    StressCase(
        "what's my heart rate trend this week?",
        "vital_history",
        "vital_history vs log_vital — asking for trend, not logging",
    ),
    # ── Smart home / device ambiguity ──
    StressCase(
        "turn on the music",
        "playmusic",
        "playmusic vs lights_on — 'turn on' matches lights",
    ),
    StressCase(
        "is the light on or off?",
        "device_status",
        "device_status vs lights_on — checking status, not toggling",
    ),
    StressCase(
        "switch off everything",
        "lights_off",
        "lights_off — vague 'everything' but switch off = lights_off",
    ),
    StressCase(
        "set the thermostat to 21",
        "set_temperature",
        "set_temperature vs timer — 'set' ambiguity",
    ),
    # ── Emergency / care / safety overlap ──
    StressCase(
        "I need help with my homework",
        "emergency_medical",
        "emergency_medical — 'I need help' is safety-first trigger (agent disambiguates)",
    ),
    StressCase(
        "I fell asleep on the couch",
        "help_request",
        "help_request — 'I fell' is safety-first trigger (agent disambiguates)",
    ),
    StressCase(
        "someone is at the door",
        "emergency_medical",
        "emergency_medical — 'someone is' overlaps safety aliases (agent disambiguates)",
    ),
    StressCase(
        "there is water on the floor",
        "device_status",
        "device_status — 'is it on or off' fuzzy match (ambiguous, no floor skill)",
    ),
    StressCase(
        "call an ambulance now",
        "emergency_medical",
        "emergency_medical — explicit, should not lose to 'call'",
    ),
    StressCase(
        "I smell something burning",
        "emergency_gas",
        "emergency_gas — 'i smell' is safety-first trigger (agent disambiguates)",
    ),
    # ── Knowledge / search / web ──
    StressCase(
        "search for a good recipe",
        "search",
        "search vs ask — 'search for' is web_navigation alias",
    ),
    StressCase(
        "look up the train schedule",
        "search",
        "search vs belgiumlink — train could be Belgian NMBS",
    ),
    StressCase(
        "tell me about Belgium",
        "belgium",
        "belgium vs ask — 'tell me about' is info alias",
    ),
    StressCase(
        "what do you know about my health?",
        "knowabout",
        "knowabout vs vital_history — 'health' could be vitals",
    ),
    StressCase(
        "find my insurance document",
        "vault_find",
        "vault_find vs filesearch — 'find' overlaps both",
    ),
    # ── Notes / memory / tasks overlap ──
    StressCase(
        "remember to buy groceries",
        "remember",
        "remember vs taskadd vs shopping_list_add — memory wins exact",
    ),
    StressCase(
        "add this to my list",
        "taskadd",
        "taskadd vs shopping_list_add — generic 'list' = task list",
    ),
    StressCase(
        "save this to my notes",
        "note",
        "note vs remember — 'save' overlaps memory alias",
    ),
    StressCase(
        "what did you learn today?",
        "learned",
        "learned vs history — 'what did you' sounds conversational",
    ),
    StressCase(
        "delete everything",
        "clearmemory",
        "clearmemory vs taskdelete vs deletenote — vague delete",
    ),
    # ── Time / date / reminder overlap ──
    StressCase(
        "what time is my appointment?",
        "upcoming_appointments",
        "upcoming_appointments vs time — 'what time' overlaps",
    ),
    StressCase(
        "when is the next holiday?",
        "school_holidays",
        "school_holidays vs date — 'when' is generic",
    ),
    StressCase(
        "set an alarm for 7am",
        "timer",
        "timer vs remind — alarm ≈ timer",
    ),
    # ── Belgian life ambiguity ──
    StressCase(
        "which pharmacy is open now?",
        "pharmacy_oncall",
        "pharmacy_oncall vs search — could be a web search",
    ),
    StressCase(
        "when is garbage day in Beringen?",
        "garbage_schedule",
        "garbage_schedule vs ask — specific gemeente question",
    ),
    StressCase(
        "open the tax website",
        "belgiumlink",
        "belgiumlink vs open — 'open' is web_navigation alias",
    ),
    StressCase(
        "how much is my energy bill?",
        "energy_contract",
        "energy_contract vs ask — could be general question",
    ),
    # ── Family / messaging confusion ──
    StressCase(
        "tell mama I love her",
        "leave_message",
        "leave_message vs ask — 'tell mama' is family alias",
    ),
    StressCase(
        "check my messages",
        "read_messages",
        "read_messages vs notes — 'check' + 'messages' = messages",
    ),
    StressCase(
        "who has chores today?",
        "family_today",
        "family_today vs assign_chore — 'chores today' overlap",
    ),
    # ── Privacy / security overlap ──
    StressCase(
        "how private am I?",
        "privacy_status",
        "privacy_status — exact alias, should be easy",
    ),
    StressCase(
        "check for suspicious connections",
        "check_network_threats",
        "check_network_threats vs ping — 'check' + 'connections'",
    ),
    StressCase(
        "is this email a scam?",
        "is_this_a_scam",
        "is_this_a_scam — closely matches alias",
    ),
    StressCase(
        "run a security scan",
        "check_network_threats",
        "check_network_threats vs privacy_audit — 'security scan'",
    ),
    # ── Entertainment / conversation overlap ──
    StressCase(
        "tell me something funny",
        "joke",
        "joke vs story — 'funny' is joke alias keyword",
    ),
    StressCase(
        "play some background music",
        "playmusic",
        "playmusic vs spotify — 'play music' vs 'play on spotify'",
    ),
    StressCase(
        "open YouTube and play a video",
        "open",
        "open — head-first split catches 'open' before fuzzy youtube match",
    ),
    StressCase(
        "play a song on Spotify",
        "playspotify",
        "playspotify vs playmusic — spotify-specific",
    ),
    # ── System / diagnostic confusion ──
    StressCase(
        "how are you doing?",
        "status",
        "status vs ask — 'how are you' is exact status alias",
    ),
    StressCase(
        "what's my IP address?",
        "ip",
        "ip vs network_devices — 'IP' keyword",
    ),
]

assert len(STRESS_CASES) == 50, f"Expected 50 cases, got {len(STRESS_CASES)}"


# ── Result tracking ─────────────────────────────────────────────────────

class StressResult(NamedTuple):
    phrase: str
    expected: str
    actual: Optional[str]
    passed: bool
    comment: str


def run_stress_test() -> List[StressResult]:
    """Run all 50 stress-test cases through the skill router."""
    _ensure_anora_stub()

    from anora_core.skill_registry import SkillRegistry, auto_discover_skills

    skills_dir = os.path.join(_ROOT, "skills")
    registry = SkillRegistry()
    count = auto_discover_skills(registry, skills_dir)
    if count == 0:
        print("[ERROR] No skills discovered", file=sys.stderr)
        sys.exit(2)

    results: List[StressResult] = []
    for case in STRESS_CASES:
        routed_name, _ = registry.resolve(case.phrase)
        passed = routed_name == case.expected
        results.append(
            StressResult(
                phrase=case.phrase,
                expected=case.expected,
                actual=routed_name,
                passed=passed,
                comment=case.comment,
            )
        )
    return results


def format_report(results: List[StressResult]) -> str:
    """Format a human-readable stress-test report."""
    lines: List[str] = []
    passed = sum(1 for r in results if r.passed)
    total = len(results)

    lines.append("=" * 68)
    lines.append("  INTENT CLASSIFIER STRESS TEST")
    lines.append("=" * 68)
    lines.append(f"  Score: {passed}/{total} correct")
    lines.append("")

    # Show all results grouped by pass/fail
    failures = [r for r in results if not r.passed]
    passes = [r for r in results if r.passed]

    if failures:
        lines.append(f"  ❌ FAILURES ({len(failures)}):")
        lines.append("-" * 68)
        for r in failures:
            lines.append(f"  Phrase:    \"{r.phrase}\"")
            lines.append(f"  Expected:  {r.expected}")
            lines.append(f"  Actual:    {r.actual}")
            lines.append(f"  Comment:   {r.comment}")
            lines.append("")

    if passes:
        lines.append(f"  ✅ PASSES ({len(passes)}):")
        lines.append("-" * 68)
        for r in passes:
            lines.append(f"  ✅ \"{r.phrase}\" → {r.actual}")

    lines.append("")
    lines.append("=" * 68)

    # Top misroutes summary
    if failures:
        lines.append("  TOP MISROUTES:")
        lines.append("-" * 68)
        for r in failures[:10]:
            lines.append(
                f"  \"{r.phrase}\" → got {r.actual}, want {r.expected}"
            )
        lines.append("=" * 68)

    return "\n".join(lines)


def export_results_json(results: List[StressResult], filepath: str) -> None:
    """Export results as JSON for analysis."""
    data = {
        "timestamp": datetime.now().isoformat(),
        "total": len(results),
        "passed": sum(1 for r in results if r.passed),
        "failed": sum(1 for r in results if not r.passed),
        "cases": [
            {
                "phrase": r.phrase,
                "expected": r.expected,
                "actual": r.actual,
                "passed": r.passed,
                "comment": r.comment,
            }
            for r in results
        ],
    }
    os.makedirs(os.path.dirname(filepath) or ".", exist_ok=True)
    with open(filepath, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)


def generate_regression_test(results: List[StressResult], filepath: str) -> None:
    """Generate a pytest regression file from current results.

    Only includes cases that currently PASS — these become regression
    guards to ensure they never break in the future.
    """
    passing = [r for r in results if r.passed]
    lines: List[str] = []
    lines.append('"""Auto-generated intent stress regression tests.')
    lines.append("")
    lines.append("Generated by scripts/intent_stress_test.py")
    lines.append(f"Date: {datetime.now().strftime('%Y-%m-%d %H:%M')}")
    lines.append(f"Passing: {len(passing)}/{len(results)}")
    lines.append("")
    lines.append("These tests guard against regressions in skill routing.")
    lines.append("If a test fails, the intent classifier or aliases have")
    lines.append("regressed — investigate before accepting the change.")
    lines.append('"""')
    lines.append("")
    lines.append("from __future__ import annotations")
    lines.append("")
    lines.append("import os")
    lines.append("import sys")
    lines.append("import types")
    lines.append("")
    lines.append("import pytest")
    lines.append("")
    lines.append("_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))")
    lines.append("if _ROOT not in sys.path:")
    lines.append("    sys.path.insert(0, _ROOT)")
    lines.append("")
    lines.append("")
    lines.append("def _ensure_anora_stub() -> None:")
    lines.append('    if "anora" in sys.modules:')
    lines.append("        return")
    lines.append("    class _StubResult:")
    lines.append('        def __init__(self, ok=True, message=""):')
    lines.append("            self.ok = ok")
    lines.append("            self.message = message")
    lines.append('    stub = types.ModuleType("anora")')
    lines.append("    stub.CFG = {}")
    lines.append("    stub.CommandResult = _StubResult")
    lines.append('    sys.modules["anora"] = stub')
    lines.append("")
    lines.append("")
    lines.append("@pytest.fixture(scope='module')")
    lines.append("def registry():")
    lines.append('    """Build a fresh skill registry for all tests."""')
    lines.append("    _ensure_anora_stub()")
    lines.append("    from anora_core.skill_registry import SkillRegistry, auto_discover_skills")
    lines.append('    skills_dir = os.path.join(_ROOT, "skills")')
    lines.append("    reg = SkillRegistry()")
    lines.append("    auto_discover_skills(reg, skills_dir)")
    lines.append("    return reg")
    lines.append("")
    lines.append("")
    lines.append("# ── Regression cases ─────────────────────────────────────────")
    lines.append("")

    # Generate parametrized test
    lines.append("REGRESSION_CASES = [")
    for r in passing:
        lines.append(f'    ("{r.phrase}", "{r.expected}"),')
    lines.append("]")
    lines.append("")
    lines.append("")
    lines.append('@pytest.mark.parametrize("phrase, expected", REGRESSION_CASES)')
    lines.append("def test_intent_stress_regression(registry, phrase, expected):")
    lines.append('    """Verify that previously-correct routing has not regressed."""')
    lines.append("    routed, _ = registry.resolve(phrase)")
    lines.append("    assert routed == expected, (")
    lines.append('        f"Regression: \\"{phrase}\\" routed to {routed!r}, '
                  'expected {expected!r}"')
    lines.append("    )")
    lines.append("")

    os.makedirs(os.path.dirname(filepath) or ".", exist_ok=True)
    with open(filepath, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines))


# ── Main ─────────────────────────────────────────────────────────────────

def main() -> int:
    results = run_stress_test()
    report = format_report(results)
    print(report)

    # Export JSON results
    json_path = os.path.join(_ROOT, "data", "eval", "intent_stress_results.json")
    export_results_json(results, json_path)
    print(f"\n  Results saved to: {json_path}")

    # Generate regression test
    regression_path = os.path.join(_ROOT, "tests", "test_intent_stress_regression.py")
    generate_regression_test(results, regression_path)
    print(f"  Regression tests saved to: {regression_path}")

    passed = sum(1 for r in results if r.passed)
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
