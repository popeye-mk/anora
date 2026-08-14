"""File-search skill: search local files by name or content.

Searches only user-configured folders (``filesearch_folders`` in
``anora_config.json``).  Default scope: ``~/Documents``.
"""

import os
import re


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_DEFAULT_FOLDERS = [os.path.expanduser("~/Documents")]
_MAX_RESULTS = 25
_MAX_FILE_SIZE = 2 * 1024 * 1024  # 2 MB – skip huge files for content search
_BINARY_EXTENSIONS = frozenset({
    ".exe", ".dll", ".bin", ".iso", ".zip", ".gz", ".tar", ".7z",
    ".rar", ".png", ".jpg", ".jpeg", ".gif", ".bmp", ".mp3",
    ".mp4", ".avi", ".mov", ".pdf", ".doc", ".docx", ".xls",
    ".xlsx", ".ppt", ".pptx", ".pyc", ".pyd", ".so", ".o",
})


def _configured_folders(cfg: dict) -> list[str]:
    """Return the list of folders to search, expanded and validated."""
    raw = cfg.get("filesearch_folders") or _DEFAULT_FOLDERS
    folders: list[str] = []
    for p in raw:
        expanded = os.path.expanduser(os.path.expandvars(p))
        expanded = os.path.normpath(expanded)
        if os.path.isdir(expanded):
            folders.append(expanded)
    return folders or _DEFAULT_FOLDERS


def _is_searchable(path: str) -> bool:
    """Return True if the file should be read for content search."""
    ext = os.path.splitext(path)[1].lower()
    if ext in _BINARY_EXTENSIONS:
        return False
    try:
        return os.path.getsize(path) <= _MAX_FILE_SIZE
    except OSError:
        return False


# ---------------------------------------------------------------------------
# Core search
# ---------------------------------------------------------------------------

def _search_by_name(folders: list[str], pattern: str) -> list[str]:
    """Walk *folders* and return paths whose basename matches *pattern*."""
    results: list[str] = []
    pat = re.compile(re.escape(pattern), re.IGNORECASE)
    for folder in folders:
        for root, _dirs, files in os.walk(folder):
            for fname in files:
                if pat.search(fname):
                    results.append(os.path.join(root, fname))
                    if len(results) >= _MAX_RESULTS:
                        return results
    return results


def _search_by_content(folders: list[str], query: str) -> list[str]:
    """Walk *folders* and return paths of files containing *query*."""
    results: list[str] = []
    q_lower = query.lower()
    for folder in folders:
        for root, _dirs, files in os.walk(folder):
            for fname in files:
                fpath = os.path.join(root, fname)
                if not _is_searchable(fpath):
                    continue
                try:
                    with open(fpath, "r", encoding="utf-8", errors="replace") as fh:
                        if q_lower in fh.read().lower():
                            results.append(fpath)
                            if len(results) >= _MAX_RESULTS:
                                return results
                except OSError:
                    continue
    return results


# ---------------------------------------------------------------------------
# Skill entry-points
# ---------------------------------------------------------------------------

def skill_filesearch(args: str, speaker) -> "CommandResult":
    """Search for files by name or content in configured folders."""
    rt = _rt()
    del speaker
    query = (args or "").strip()
    if not query:
        return rt.CommandResult(False, "Use: filesearch <query>  or  filesearch content:<text>")

    cfg = rt.CFG
    folders = _configured_folders(cfg)

    if query.lower().startswith("content:"):
        text = query[len("content:"):].strip()
        if not text:
            return rt.CommandResult(False, "Use: filesearch content:<text to find>")
        hits = _search_by_content(folders, text)
        kind = "content"
    else:
        hits = _search_by_name(folders, query)
        kind = "name"

    if not hits:
        return rt.CommandResult(True, f"No files matched by {kind}: '{query}'.")

    summary = f"Found {len(hits)} file(s) matching by {kind}:\n"
    summary += "\n".join(f"  {h}" for h in hits)
    return rt.CommandResult(True, summary)


SKILLS = [
    {
        "name": "filesearch",
        "fn": skill_filesearch,
        "aliases": [
            "file search", "find file", "search files", "find files",
            "search file", "search documents", "find document",
        ],
    },
]
