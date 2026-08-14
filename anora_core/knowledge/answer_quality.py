"""Answer quality logging (E5.8).

Logs every LLM answer to ``data/logs/answer_quality.log`` in pipe-delimited
format and provides a summary function for the daily brief.

Log format (one line per answer)::

    timestamp | query | source_used | faiss_score | temperature | response_length | language

Config keys (anora_config.json):
    answer_quality_logging_enabled  – bool, default True
    answer_quality_in_daily_brief   – bool, default False
"""

import logging
import os
import time
from datetime import datetime, timedelta
from typing import Any, Dict

_log = logging.getLogger(__name__)

_ANSWER_QUALITY_LOG_PATH = os.path.join("data", "logs", "answer_quality.log")

# Valid source_used values
_VALID_SOURCES = frozenset({"web", "faiss", "kb", "none"})


# ---------------------------------------------------------------------------
# Logging
# ---------------------------------------------------------------------------

def log_answer_quality(
    query: str,
    source_used: str,
    faiss_score: float,
    temperature_used: float,
    response_length_chars: int,
    language_detected: str,
    cfg: Dict[str, Any],
) -> None:
    """Append an answer quality entry to the log file.

    Silently returns if logging is disabled via config.
    """
    if not cfg.get("answer_quality_logging_enabled", True):
        return
    try:
        os.makedirs(os.path.dirname(_ANSWER_QUALITY_LOG_PATH), exist_ok=True)
        ts = time.strftime("%Y-%m-%d %H:%M:%S")
        safe_query = query.replace("\n", " ").replace("|", "/")[:200]
        src = source_used if source_used in _VALID_SOURCES else "none"
        line = (
            f"{ts} | {safe_query} | {src} | {faiss_score:.4f}"
            f" | {temperature_used:.2f} | {response_length_chars} | {language_detected}\n"
        )
        with open(_ANSWER_QUALITY_LOG_PATH, "a", encoding="utf-8") as f:
            f.write(line)
    except Exception:
        _log.debug("Answer quality log write failed", exc_info=True)


# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

def get_answer_quality_summary(days: int = 7, log_path: str | None = None) -> Dict[str, Any]:
    """Parse the answer quality log and return aggregate statistics.

    Parameters
    ----------
    days : int
        Number of past days to include (default 7).
    log_path : str or None
        Override log path (useful for testing).

    Returns
    -------
    dict with keys:
        total_queries, pct_from_web, pct_from_faiss,
        pct_from_kb, pct_no_answer, avg_response_length
    """
    path = log_path or _ANSWER_QUALITY_LOG_PATH
    cutoff = datetime.now() - timedelta(days=days)

    total = 0
    source_counts: Dict[str, int] = {"web": 0, "faiss": 0, "kb": 0, "none": 0}
    total_length = 0

    try:
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                parts = [p.strip() for p in line.split("|")]
                if len(parts) < 7:
                    continue
                try:
                    ts = datetime.strptime(parts[0], "%Y-%m-%d %H:%M:%S")
                except ValueError:
                    continue
                if ts < cutoff:
                    continue

                total += 1
                src = parts[2] if parts[2] in _VALID_SOURCES else "none"
                source_counts[src] = source_counts.get(src, 0) + 1
                try:
                    total_length += int(parts[5])
                except (ValueError, IndexError):
                    pass
    except FileNotFoundError:
        pass
    except Exception:
        _log.debug("Answer quality summary parse failed", exc_info=True)

    if total == 0:
        return {
            "total_queries": 0,
            "pct_from_web": 0.0,
            "pct_from_faiss": 0.0,
            "pct_from_kb": 0.0,
            "pct_no_answer": 0.0,
            "avg_response_length": 0.0,
        }

    return {
        "total_queries": total,
        "pct_from_web": round(source_counts["web"] / total * 100, 1),
        "pct_from_faiss": round(source_counts["faiss"] / total * 100, 1),
        "pct_from_kb": round(source_counts["kb"] / total * 100, 1),
        "pct_no_answer": round(source_counts["none"] / total * 100, 1),
        "avg_response_length": round(total_length / total, 1),
    }
