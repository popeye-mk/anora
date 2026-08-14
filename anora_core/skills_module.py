"""Remaining legacy skill functions that haven't been migrated to skills/ plugins.

Provides: skill_help, skill_calc, skill_convert, try_answer_math_text.
"""

import ast
import re
from typing import Any, Callable, Dict, Optional


def _safe_eval(node: Any) -> Any:
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.BinOp):
        ops = {
            ast.Add: lambda a, b: a + b,
            ast.Sub: lambda a, b: a - b,
            ast.Mult: lambda a, b: a * b,
            ast.Div: lambda a, b: a / b,
            ast.Mod: lambda a, b: a % b,
            ast.Pow: lambda a, b: a ** b,
            ast.FloorDiv: lambda a, b: a // b,
        }
        fn = ops.get(type(node.op))
        if fn is None:
            raise ValueError("Unsupported operator")
        return fn(_safe_eval(node.left), _safe_eval(node.right))
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub):
        return -_safe_eval(node.operand)
    raise ValueError(f"Unsupported node: {type(node)}")


def try_answer_math_text(text: str) -> Optional[str]:
    raw = (text or "").strip().lower()
    if not raw:
        return None

    normalized = raw
    replacements = [
        ("multiplied by", "*"),
        ("times", "*"),
        ("x", "*"),
        ("divided by", "/"),
        ("plus", "+"),
        ("minus", "-"),
        ("over", "/"),
    ]
    for src, dst in replacements:
        normalized = normalized.replace(src, dst)

    prefixes = ["what is ", "how much is ", "calculate ", "solve "]
    for prefix in prefixes:
        if normalized.startswith(prefix):
            normalized = normalized[len(prefix):].strip()
            break

    normalized = normalized.replace("?", " ").replace("=", " ").strip()
    normalized = re.sub(r"\s+", "", normalized)

    if not normalized or not re.fullmatch(r"[\d\+\-\*\/\(\)\.\^%]+", normalized):
        return None

    try:
        expr_eval = normalized.replace("^", "**")
        tree = ast.parse(expr_eval, mode="eval")
        result = _safe_eval(tree.body)
        return f"{normalized} = {result}"
    except Exception:
        return None


def make_skill_help(
    best_belgium_topic_match: Callable,
    online_quick_answer: Callable,
    localized_text: Callable,
    reg: Any,
    CommandResult: type,
) -> Callable:
    """Return a skill_help function bound to the given runtime helpers."""

    def skill_help(args: str, speaker: Any) -> Any:
        query = (args or "").strip().lower()

        topic, score = best_belgium_topic_match(query)
        if query and topic and score >= 4:
            _belgium_fn = reg.skills.get("belgium")
            if _belgium_fn:
                result = _belgium_fn(query, speaker)
                if result.ok:
                    return result

        if query:
            answer = online_quick_answer(f"How to {query}")
            if answer:
                return CommandResult(True, answer)

        return CommandResult(True, localized_text("help_default"))

    return skill_help


def make_skill_calc(CommandResult: type) -> Callable:
    """Return a skill_calc function."""

    def skill_calc(args: str, speaker: Any) -> Any:
        del speaker
        expr = (args or "").strip()
        if not expr:
            return CommandResult(False, "Use: calc <expression>  e.g. calc 2+2")
        expr = expr.replace("^", "**")
        try:
            tree = ast.parse(expr, mode="eval")
            result = _safe_eval(tree.body)
            return CommandResult(True, f"{expr} = {result}")
        except Exception:
            return CommandResult(False, f"Could not evaluate: {expr}")

    return skill_calc


def make_skill_convert(CommandResult: type) -> Callable:
    """Return a skill_convert function."""

    def skill_convert(args: str, speaker: Any) -> Any:
        del speaker
        text = (args or "").strip().lower()
        m = re.match(r'^([\d\.]+)\s+(\w+)\s+to\s+(\w+)$', text)
        if not m:
            return CommandResult(False, "Use: convert <value> <unit> to <unit>  e.g. convert 5 km to miles")
        val = float(m.group(1))
        frm = m.group(2)
        to = m.group(3)
        conversions = {
            ("km", "miles"): lambda x: x * 0.621371,
            ("miles", "km"): lambda x: x * 1.60934,
            ("kg", "lbs"): lambda x: x * 2.20462,
            ("lbs", "kg"): lambda x: x * 0.453592,
            ("m", "ft"): lambda x: x * 3.28084,
            ("ft", "m"): lambda x: x * 0.3048,
            ("cm", "inches"): lambda x: x / 2.54,
            ("inches", "cm"): lambda x: x * 2.54,
            ("c", "f"): lambda x: x * 9 / 5 + 32,
            ("f", "c"): lambda x: (x - 32) * 5 / 9,
            ("l", "gal"): lambda x: x * 0.264172,
            ("gal", "l"): lambda x: x * 3.78541,
        }
        fn = conversions.get((frm, to))
        if not fn:
            return CommandResult(False, f"Don't know how to convert {frm} to {to}.")
        return CommandResult(True, f"{val} {frm} = {round(fn(val), 4)} {to}")

    return skill_convert
