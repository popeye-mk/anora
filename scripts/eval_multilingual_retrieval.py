"""E5c.6 Part A — Multilingual retrieval equivalence test.

Takes queries from ground_truth.json that exist in all 3 languages
(EN, NL, FR), runs FAISS search for each, and compares whether all
3 languages return the same top-3 documents.

Score: equivalence_pct = matching_triplets / total_triplets
Target: equivalence_pct > 80 %
Output: data/eval/multilingual_equivalence.json

Usage::

    python scripts/eval_multilingual_retrieval.py
    python scripts/eval_multilingual_retrieval.py --top-k 3 --output data/eval/multilingual_equivalence.json
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import re
import sys
from collections import defaultdict
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

_log = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
#  Helpers
# ---------------------------------------------------------------------------

_LANGUAGES = ("en", "nl", "fr")

# IDs follow the pattern ``{lang}_{suffix}`` – e.g. ``en_safety_001``.
_ID_RE = re.compile(r"^(en|nl|fr)_(.+)$")


def load_ground_truth(path: str = "data/eval/ground_truth.json") -> List[Dict[str, Any]]:
    """Load and return the ground-truth evaluation dataset."""
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, list):
        raise ValueError("ground_truth.json must be a JSON array")
    return data


def find_triplets(
    cases: List[Dict[str, Any]],
    max_triplets: int = 20,
) -> List[Dict[str, Dict[str, Any]]]:
    """Return up to *max_triplets* complete (EN+NL+FR) query groups.

    Each returned item maps language → eval-case dict.
    Triplets are identified by matching the ID suffix across the three
    language prefixes (e.g. ``en_safety_001``, ``nl_safety_001``,
    ``fr_safety_001``).
    """
    by_suffix: Dict[str, Dict[str, Dict[str, Any]]] = defaultdict(dict)

    for case in cases:
        case_id = case.get("id", "")
        m = _ID_RE.match(case_id)
        if m:
            lang, suffix = m.group(1), m.group(2)
        else:
            # Fall back to the ``language`` field
            lang = case.get("language", "")
            suffix = case_id
        if lang in _LANGUAGES:
            by_suffix[suffix][lang] = case

    complete: List[Dict[str, Dict[str, Any]]] = []
    for suffix in sorted(by_suffix):
        group = by_suffix[suffix]
        if all(lang in group for lang in _LANGUAGES):
            complete.append(group)
            if len(complete) >= max_triplets:
                break

    return complete


def _result_keys(results: List[Dict[str, Any]]) -> List[str]:
    """Extract a comparable list of document keys from search results."""
    return [r.get("key", "") for r in results]


def evaluate_triplet(
    triplet: Dict[str, Dict[str, Any]],
    search_fn: Callable[[str], List[Dict[str, Any]]],
    top_k: int = 3,
) -> Dict[str, Any]:
    """Run *search_fn* for each language in the triplet and compare results.

    Returns a detail dict with per-language results and whether the
    top-*top_k* document keys matched across all three languages.
    """
    per_lang: Dict[str, List[Dict[str, Any]]] = {}
    per_lang_keys: Dict[str, List[str]] = {}

    for lang in _LANGUAGES:
        case = triplet[lang]
        query = case.get("query", "")
        results = search_fn(query)[:top_k]
        per_lang[lang] = results
        per_lang_keys[lang] = _result_keys(results)

    # A triplet is "equivalent" when all three languages produce
    # the same set of top-k document keys (order-insensitive).
    key_sets: List[Set[str]] = [set(per_lang_keys[l]) for l in _LANGUAGES]
    equivalent = len(set(frozenset(s) for s in key_sets)) == 1

    suffix_id = ""
    for lang in _LANGUAGES:
        m = _ID_RE.match(triplet[lang].get("id", ""))
        if m:
            suffix_id = m.group(2)
            break

    return {
        "suffix_id": suffix_id,
        "equivalent": equivalent,
        "per_language": {
            lang: {
                "query": triplet[lang].get("query", ""),
                "result_keys": per_lang_keys[lang],
            }
            for lang in _LANGUAGES
        },
    }


def compute_equivalence(
    triplets: List[Dict[str, Dict[str, Any]]],
    search_fn: Callable[[str], List[Dict[str, Any]]],
    top_k: int = 3,
) -> Tuple[float, List[Dict[str, Any]]]:
    """Compute multilingual retrieval equivalence across *triplets*.

    Returns ``(equivalence_pct, details)`` where *equivalence_pct* is in
    [0.0, 1.0] and *details* is a list of per-triplet detail dicts.
    """
    if not triplets:
        return 0.0, []

    details: List[Dict[str, Any]] = []
    matching = 0

    for triplet in triplets:
        detail = evaluate_triplet(triplet, search_fn, top_k=top_k)
        details.append(detail)
        if detail["equivalent"]:
            matching += 1

    equivalence_pct = matching / len(triplets)
    return equivalence_pct, details


def write_output(
    equivalence_pct: float,
    details: List[Dict[str, Any]],
    output_path: str = "data/eval/multilingual_equivalence.json",
) -> None:
    """Write results to *output_path* as JSON."""
    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
    payload = {
        "equivalence_pct": round(equivalence_pct, 4),
        "total_triplets": len(details),
        "matching_triplets": sum(1 for d in details if d["equivalent"]),
        "target": 0.80,
        "pass": equivalence_pct >= 0.80,
        "details": details,
    }
    with open(output_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, ensure_ascii=False)
    _log.info(
        "Multilingual equivalence written to %s (%d triplets, %.1f%%)",
        output_path,
        len(details),
        equivalence_pct * 100,
    )


# ---------------------------------------------------------------------------
#  CLI entry-point
# ---------------------------------------------------------------------------

def main(argv: Optional[List[str]] = None) -> int:
    """Run multilingual retrieval equivalence evaluation."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--ground-truth",
        default="data/eval/ground_truth.json",
        help="Path to ground_truth.json",
    )
    parser.add_argument("--top-k", type=int, default=3, help="Top-K results to compare")
    parser.add_argument("--max-triplets", type=int, default=20, help="Max triplets to evaluate")
    parser.add_argument(
        "--output",
        default="data/eval/multilingual_equivalence.json",
        help="Output JSON path",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(message)s")

    # Load ground truth
    cases = load_ground_truth(args.ground_truth)
    _log.info("Loaded %d eval cases from %s", len(cases), args.ground_truth)

    # Find complete triplets
    triplets = find_triplets(cases, max_triplets=args.max_triplets)
    _log.info("Found %d complete EN/NL/FR triplets", len(triplets))

    if not triplets:
        _log.warning("No complete triplets found — cannot evaluate.")
        return 1

    # Build a search function using semantic_search_memory
    try:
        from anora_services.memory_semantic import semantic_search_memory
    except ImportError:
        _log.error("Cannot import semantic_search_memory — is the project on sys.path?")
        return 1

    # Load memory data
    memory_path = "data/memory/memory.json"
    if os.path.exists(memory_path):
        with open(memory_path, encoding="utf-8") as fh:
            memory = json.load(fh)
    else:
        _log.warning("No memory file at %s — using empty memory", memory_path)
        memory = {}

    def search_fn(query: str) -> List[Dict[str, Any]]:
        return semantic_search_memory(memory, query, top_k=args.top_k)

    # Evaluate
    equivalence_pct, details = compute_equivalence(
        triplets, search_fn, top_k=args.top_k,
    )

    # Write output
    write_output(equivalence_pct, details, output_path=args.output)

    # Print summary
    matching = sum(1 for d in details if d["equivalent"])
    print(f"\n{'=' * 50}")
    print(f"  Multilingual Retrieval Equivalence")
    print(f"{'=' * 50}")
    print(f"  Triplets evaluated:  {len(details)}")
    print(f"  Matching triplets:   {matching}")
    print(f"  Equivalence:         {equivalence_pct:.1%}")
    print(f"  Target:              80%")
    print(f"  Result:              {'PASS' if equivalence_pct >= 0.80 else 'FAIL'}")
    print(f"{'=' * 50}\n")

    return 0 if equivalence_pct >= 0.80 else 1


if __name__ == "__main__":
    sys.exit(main())
