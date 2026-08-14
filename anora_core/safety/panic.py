"""Panic word engine — detect panic phrases and trigger emergency protocols."""

import json
import logging
import os
import re
from typing import Dict, Optional

_log = logging.getLogger(__name__)

# Default config path
DEFAULT_CONFIG_PATH = os.path.join(
    os.path.dirname(__file__), os.pardir, os.pardir, "data", "runtime", "panic_config.json"
)
DEFAULT_CONFIG_PATH = os.path.normpath(DEFAULT_CONFIG_PATH)

# Default panic words mapped to emergency protocol names
DEFAULT_WORDS: Dict[str, str] = {
    # English
    "red alert": "intruder",
    "code red": "intruder",
    "panic": "medical",
    # Dutch
    "code rood": "intruder",
    "noodgeval": "medical",
    "paniek": "medical",
    # French
    "code rouge": "intruder",
    "alerte rouge": "intruder",
    "panique": "medical",
}


def _default_config() -> dict:
    """Return the default panic configuration."""
    return {"words": dict(DEFAULT_WORDS)}


# ---------------------------------------------------------------------------
# Load / Save
# ---------------------------------------------------------------------------

def load_panic_config(path: str) -> dict:
    """Load panic configuration from *path*.

    If the file does not exist, create it with defaults and return those.
    """
    if not os.path.isfile(path):
        cfg = _default_config()
        save_panic_config(path, cfg)
        return cfg
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    # Ensure the 'words' key exists
    if "words" not in data or not isinstance(data.get("words"), dict):
        data["words"] = {}
    return data


def save_panic_config(path: str, config: dict) -> None:
    """Persist *config* to *path* (creates directories if needed)."""
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(config, fh, indent=2, ensure_ascii=False)


# ---------------------------------------------------------------------------
# Register / Remove
# ---------------------------------------------------------------------------

def register_panic_word(word: str, protocol_name: str, config_path: str) -> None:
    """Add a panic *word* that triggers *protocol_name*."""
    cfg = load_panic_config(config_path)
    cfg["words"][word.lower().strip()] = protocol_name
    save_panic_config(config_path, cfg)
    _log.info("Registered panic word %r → %s", word, protocol_name)


def remove_panic_word(word: str, config_path: str) -> None:
    """Remove a panic *word* from the config. No-op if not present."""
    cfg = load_panic_config(config_path)
    key = word.lower().strip()
    if key in cfg["words"]:
        del cfg["words"][key]
        save_panic_config(config_path, cfg)
        _log.info("Removed panic word %r", word)


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------

def check_panic_trigger(utterance: str, config_path: str) -> Optional[str]:
    """Check *utterance* for any registered panic word.

    Returns the protocol name for the first match, or ``None`` if no
    panic word is found.  Matching is case-insensitive and requires a
    whole-word/phrase boundary so that partial matches like
    ``"red alerting"`` do **not** trigger on ``"red alert"``.
    """
    cfg = load_panic_config(config_path)
    words = cfg.get("words", {})
    if not words:
        return None

    text = utterance.lower()

    # Sort by longest phrase first so multi-word phrases match before
    # their single-word substrings (e.g. "red alert" before "alert").
    for phrase in sorted(words, key=len, reverse=True):
        pattern = r"(?<!\w)" + re.escape(phrase) + r"(?!\w)"
        if re.search(pattern, text):
            _log.info("Panic trigger matched: %r → %s", phrase, words[phrase])
            return words[phrase]

    return None
