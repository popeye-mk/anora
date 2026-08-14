"""Alias deduplication audit for skills/*.py.

Scans all skills/*.py files for SKILLS list definitions, extracts every
alias from every skill entry, and detects aliases that appear in more
than one skill file.

Exit code 0 = no duplicates found.
Exit code 1 = conflicts found (printed to stdout).
"""

from __future__ import annotations

import ast
import os
import sys
from collections import defaultdict
from typing import NamedTuple


class AliasInfo(NamedTuple):
    alias: str
    file: str
    line: int
    skill_name: str


def _extract_aliases_from_file(filepath: str) -> list[AliasInfo]:
    """Parse *filepath* with AST and return all aliases from SKILLS list."""
    with open(filepath, encoding="utf-8") as fh:
        source = fh.read()
    try:
        tree = ast.parse(source, filename=filepath)
    except SyntaxError:
        print(f"[WARNING] Syntax error in {filepath}, skipping", file=sys.stderr)
        return []

    results: list[AliasInfo] = []
    basename = os.path.basename(filepath)

    for node in ast.walk(tree):
        # Look for: SKILLS = [ ... ]
        if not isinstance(node, ast.Assign):
            continue
        for target in node.targets:
            if not (isinstance(target, ast.Name) and target.id == "SKILLS"):
                continue
            if not isinstance(node.value, ast.List):
                continue
            # Each element is a dict {...}
            for elt in node.value.elts:
                if not isinstance(elt, ast.Dict):
                    continue
                skill_name = ""
                aliases_node = None
                for key, val in zip(elt.keys, elt.values):
                    if isinstance(key, ast.Constant) and key.value == "name":
                        if isinstance(val, ast.Constant):
                            skill_name = str(val.value)
                    if isinstance(key, ast.Constant) and key.value == "aliases":
                        aliases_node = val

                if aliases_node is None:
                    continue
                if isinstance(aliases_node, ast.List):
                    for alias_node in aliases_node.elts:
                        if isinstance(alias_node, ast.Constant) and isinstance(
                            alias_node.value, str
                        ):
                            results.append(
                                AliasInfo(
                                    alias=alias_node.value.lower(),
                                    file=basename,
                                    line=alias_node.lineno,
                                    skill_name=skill_name,
                                )
                            )
    return results


def audit_skill_aliases(
    skills_dir: str,
) -> dict[str, list[AliasInfo]]:
    """Return a dict of alias → list[AliasInfo] for duplicates only."""
    alias_map: dict[str, list[AliasInfo]] = defaultdict(list)

    for filename in sorted(os.listdir(skills_dir)):
        if not filename.endswith(".py") or filename.startswith("_"):
            continue
        filepath = os.path.join(skills_dir, filename)
        for info in _extract_aliases_from_file(filepath):
            alias_map[info.alias].append(info)

    # Keep only aliases that appear in more than one FILE
    duplicates: dict[str, list[AliasInfo]] = {}
    for alias, infos in alias_map.items():
        files = {i.file for i in infos}
        if len(files) > 1:
            duplicates[alias] = infos
    return duplicates


def format_report(duplicates: dict[str, list[AliasInfo]]) -> str:
    """Format the duplicate report for console output."""
    if not duplicates:
        return "No duplicate aliases found across skill files."

    lines = [
        f"ALIAS CONFLICT REPORT — {len(duplicates)} duplicate(s) found",
        "=" * 60,
    ]
    for alias in sorted(duplicates):
        infos = duplicates[alias]
        lines.append(f'  "{alias}"')
        for info in infos:
            lines.append(
                f"    {info.file}:{info.line}  (skill: {info.skill_name})"
            )
    lines.append("=" * 60)
    return "\n".join(lines)


def main(skills_dir: str | None = None) -> int:
    """Run the audit. Returns 0 if clean, 1 if conflicts found."""
    if skills_dir is None:
        skills_dir = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "skills",
        )
    duplicates = audit_skill_aliases(skills_dir)
    report = format_report(duplicates)
    print(report)
    return 1 if duplicates else 0


if __name__ == "__main__":
    sys.exit(main())
