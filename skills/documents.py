"""Document skill: summarize local documents using Ollama.

Reads a local file (TXT, PDF, DOCX, PPTX, XLSX, and many code formats),
extracts its text via ``anora_core.memory.ingest.extract_text``, and
sends it to the local LLM for summarization.
"""

import os

from anora_core.memory.ingest import extract_text, SUPPORTED_EXTENSIONS


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

_MAX_CHARS_FOR_LLM = 12_000  # Truncate very large documents before sending


# ---------------------------------------------------------------------------
# Skill
# ---------------------------------------------------------------------------

def skill_summarize_file(args: str, speaker) -> "CommandResult":
    """Summarize a local document using the local LLM."""
    rt = _rt()
    del speaker

    filepath = (args or "").strip().strip('"').strip("'")
    if not filepath:
        return rt.CommandResult(False, "Use: summarize <filepath>")

    # Expand user home and env vars, normalise
    filepath = os.path.normpath(os.path.expanduser(os.path.expandvars(filepath)))

    if not os.path.isfile(filepath):
        return rt.CommandResult(False, f"File not found: {filepath}")

    ext = os.path.splitext(filepath)[1].lower()
    if ext not in SUPPORTED_EXTENSIONS:
        return rt.CommandResult(
            False,
            f"Unsupported file type '{ext}'. Supported: "
            + ", ".join(sorted(SUPPORTED_EXTENSIONS)),
        )

    # --- extract text -------------------------------------------------------
    text = extract_text(filepath)
    if not text or not text.strip():
        return rt.CommandResult(False, f"Could not extract text from {os.path.basename(filepath)}.")

    # Truncate if necessary so we stay within LLM context limits
    original_len = len(text)
    if original_len > _MAX_CHARS_FOR_LLM:
        text = text[:_MAX_CHARS_FOR_LLM]
        truncated = True
    else:
        truncated = False

    # --- summarize via Ollama -----------------------------------------------
    filename = os.path.basename(filepath)
    prompt = (
        f"Summarize the following document titled '{filename}'. "
        "Provide a clear, concise summary covering the key points.\n\n"
        f"{text}"
    )

    summary = rt.try_local_llm(prompt, llm_sub_intent="summary", fast_mode=False)
    if not summary:
        return rt.CommandResult(
            False,
            "Ollama is not available or did not return a summary. "
            "Make sure Ollama is running and enabled (`ollama on`).",
        )

    note = f" (truncated from {original_len:,} chars)" if truncated else ""
    header = f"Summary of {filename}{note}:\n\n"
    return rt.CommandResult(True, header + summary)


SKILLS = [
    {
        "name": "summarize",
        "fn": skill_summarize_file,
        "aliases": [
            "summarize file", "summarise", "summarise file",
            "document summary", "file summary", "sum up file",
            "tldr", "tl;dr",
        ],
    },
]
