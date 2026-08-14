"""
Anora Download Ingestion Module
================================

Daily scan of a configurable download folder for ingestible documents
(PDF, DOCX, PPTX, XLSX, TXT).  Extracted text is chunked and stored
in Anora's FAISS semantic memory so it becomes searchable.

Lifecycle:
    1. Scan folder for supported files not yet ingested.
    2. Extract text, chunk it, write chunks to memory.
    3. Mark file as ingested in the tracker (source file is NOT deleted).
    4. User can later manually delete source files once satisfied.

Public API:
    - scan_and_ingest(folder, cfg, audit_cb) -> dict  (run on demand or daily)
    - list_ingested(tracker_path) -> list
    - remove_ingested_entry(tracker_path, filename) -> bool
"""

import hashlib
import json
import os
import re
import time
from typing import Any, Callable, Dict, List, Optional

# ---------------------------------------------------------------------------
# Optional heavy imports â€” degrade gracefully
# ---------------------------------------------------------------------------

_PDF_AVAILABLE = False
try:
    from pypdf import PdfReader  # type: ignore
    _PDF_AVAILABLE = True
except ImportError:
    pass

_DOCX_AVAILABLE = False
try:
    import docx  # type: ignore  (python-docx)
    _DOCX_AVAILABLE = True
except ImportError:
    pass

_PPTX_AVAILABLE = False
try:
    import pptx  # type: ignore  (python-pptx)
    _PPTX_AVAILABLE = True
except ImportError:
    pass

_XLSX_AVAILABLE = False
try:
    import openpyxl  # type: ignore
    _XLSX_AVAILABLE = True
except ImportError:
    pass

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".pptx", ".xlsx", ".txt",
                        ".ps1", ".py", ".js", ".ts", ".sh", ".bat", ".cmd",
                        ".json", ".yaml", ".yml", ".xml", ".csv", ".md",
                        ".html", ".css", ".sql", ".ini", ".cfg", ".conf",
                        ".cs", ".java", ".cpp", ".c", ".h", ".go", ".rs",
                        ".rb", ".php", ".r", ".toml"}
DEFAULT_TRACKER_PATH = "data/runtime/download_ingested.json"
CHUNK_MAX_CHARS = 800  # Max characters per memory chunk
CHUNK_OVERLAP_CHARS = 120  # Sentence-level overlap between consecutive chunks

# Files that should never be ingested (installers, binaries, archives)
_SKIP_EXTENSIONS = {".exe", ".msi", ".zip", ".7z", ".rar", ".iso", ".pka", ".log"}


# ---------------------------------------------------------------------------
# Text extraction
# ---------------------------------------------------------------------------

def _extract_text_pdf(path: str) -> str:
    if not _PDF_AVAILABLE:
        return ""
    try:
        with open(path, "rb") as fh:
            reader = PdfReader(fh)
            pages = []
            for page in reader.pages:
                text = (page.extract_text() or "").strip()
                if text:
                    pages.append(text)
            return "\n\n".join(pages)
    except Exception:
        return ""


def _extract_text_docx(path: str) -> str:
    if not _DOCX_AVAILABLE:
        return ""
    try:
        document = docx.Document(path)
        return "\n".join(p.text for p in document.paragraphs if p.text.strip())
    except Exception:
        return ""


def _extract_text_pptx(path: str) -> str:
    if not _PPTX_AVAILABLE:
        return ""
    try:
        presentation = pptx.Presentation(path)
        texts = []
        for slide in presentation.slides:
            for shape in slide.shapes:
                if shape.has_text_frame:
                    for para in shape.text_frame.paragraphs:
                        line = para.text.strip()
                        if line:
                            texts.append(line)
        return "\n".join(texts)
    except Exception:
        return ""


def _extract_text_xlsx(path: str) -> str:
    if not _XLSX_AVAILABLE:
        return ""
    try:
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        rows = []
        for sheet in wb.sheetnames:
            ws = wb[sheet]
            for row in ws.iter_rows(values_only=True):
                cells = [str(c).strip() for c in row if c is not None]
                if cells:
                    rows.append(" | ".join(cells))
        wb.close()
        return "\n".join(rows)
    except Exception:
        return ""


def _extract_text_txt(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except Exception:
        return ""


_CODE_TEXT_EXTENSIONS = {
    ".ps1", ".py", ".js", ".ts", ".sh", ".bat", ".cmd",
    ".json", ".yaml", ".yml", ".xml", ".csv", ".md",
    ".html", ".css", ".sql", ".ini", ".cfg", ".conf",
    ".cs", ".java", ".cpp", ".c", ".h", ".go", ".rs",
    ".rb", ".php", ".r", ".toml",
}

_EXTRACTORS = {
    ".pdf": _extract_text_pdf,
    ".docx": _extract_text_docx,
    ".pptx": _extract_text_pptx,
    ".xlsx": _extract_text_xlsx,
    ".txt": _extract_text_txt,
    **{ext: _extract_text_txt for ext in _CODE_TEXT_EXTENSIONS},
}


def extract_text(path: str) -> str:
    ext = os.path.splitext(path)[1].lower()
    extractor = _EXTRACTORS.get(ext)
    if extractor is None:
        return ""
    return extractor(path)


# ---------------------------------------------------------------------------
# Chunking (sentence-aware, Upgrade 4)
# ---------------------------------------------------------------------------

_SENTENCE_BREAK_RE = re.compile(r'(?<=[.!?])\s+')
_HEADING_RE = re.compile(r'^(?:\d+[.\)]\s|#{1,3}\s|[A-Z][A-Z\s:]{5,}$)')


def _split_into_sentences(text: str) -> List[str]:
    """Split raw text into sentence-level segments, keeping headings
    attached to the paragraph that follows them."""
    paragraphs: List[str] = []
    buf: List[str] = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            if buf:
                paragraphs.append(" ".join(buf))
                buf = []
        else:
            buf.append(stripped)
    if buf:
        paragraphs.append(" ".join(buf))

    # Attach short heading-like paragraphs to the next paragraph
    merged: List[str] = []
    i = 0
    while i < len(paragraphs):
        para = paragraphs[i]
        if (len(para) < 80 and _HEADING_RE.match(para)
                and i + 1 < len(paragraphs)):
            merged.append(f"{para} \u2014 {paragraphs[i + 1]}")
            i += 2
        else:
            merged.append(para)
            i += 1

    # Split each paragraph into sentences
    sentences: List[str] = []
    for para in merged:
        parts = _SENTENCE_BREAK_RE.split(para)
        for p in parts:
            p = p.strip()
            if p:
                sentences.append(p)
    return sentences


def _chunk_text(text: str, source_label: str) -> List[Dict[str, str]]:
    """Split text into sentence-aware overlapping chunks.

    Compared to the original character-based splitter this:
    * never cuts inside a sentence,
    * groups related sentences into ~800-char chunks,
    * overlaps by repeating the last sentence(s) of the previous chunk,
    * keeps section headings attached to their content.
    """
    if not text or not text.strip():
        return []

    sentences = _split_into_sentences(text)
    if not sentences:
        return []

    chunks: List[Dict[str, str]] = []
    part = 1
    current: List[str] = []
    current_len = 0

    for sent in sentences:
        sent_len = len(sent) + 1  # +1 for joining space

        # If adding this sentence overflows, flush the current chunk
        if current_len + sent_len > CHUNK_MAX_CHARS and current:
            chunk_text = " ".join(current)
            chunks.append({"key": f"doc:{source_label}:part{part}",
                           "value": chunk_text})
            part += 1

            # Sentence-level overlap: carry last sentence(s) within budget
            overlap: List[str] = []
            ol = 0
            for s in reversed(current):
                if ol + len(s) + 1 > CHUNK_OVERLAP_CHARS:
                    break
                overlap.insert(0, s)
                ol += len(s) + 1
            current = overlap
            current_len = sum(len(s) + 1 for s in current)

        # Handle an individual sentence longer than the max
        if sent_len > CHUNK_MAX_CHARS:
            words = sent.split()
            sub: List[str] = []
            sub_len = 0
            for w in words:
                wl = len(w) + 1
                if sub_len + wl > CHUNK_MAX_CHARS and sub:
                    piece = " ".join(current + sub)
                    chunks.append({"key": f"doc:{source_label}:part{part}",
                                   "value": piece})
                    part += 1
                    current = []
                    current_len = 0
                    sub = []
                    sub_len = 0
                sub.append(w)
                sub_len += wl
            current.extend(sub)
            current_len += sub_len
        else:
            current.append(sent)
            current_len += sent_len

    # Flush remaining
    if current:
        chunk_text = " ".join(current).strip()
        if chunk_text:
            chunks.append({"key": f"doc:{source_label}:part{part}",
                           "value": chunk_text})

    return chunks


def _remove_old_doc_chunks(
    source_label: str,
    memory_all_fn: Callable,
    save_json_fn: Callable,
    memory_file: str,
) -> int:
    """Remove existing doc chunks for *source_label* from memory.

    Returns the number of keys removed.
    """
    prefix = f"doc:{source_label}:part"
    mem = memory_all_fn()
    to_remove = [k for k in mem if k.startswith(prefix)]
    if not to_remove:
        return 0
    for k in to_remove:
        del mem[k]
    save_json_fn(memory_file, mem)
    return len(to_remove)


# ---------------------------------------------------------------------------
# Tracker persistence
# ---------------------------------------------------------------------------

def _load_tracker(tracker_path: str) -> Dict[str, Any]:
    if not os.path.exists(tracker_path):
        return {"ingested": {}}
    try:
        with open(tracker_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        if not isinstance(data, dict):
            return {"ingested": {}}
        if not isinstance(data.get("ingested"), dict):
            data["ingested"] = {}
        return data
    except Exception:
        return {"ingested": {}}


def _save_tracker(tracker_path: str, tracker: Dict[str, Any]) -> None:
    os.makedirs(os.path.dirname(tracker_path) or ".", exist_ok=True)
    with open(tracker_path, "w", encoding="utf-8") as fh:
        json.dump(tracker, fh, ensure_ascii=False, indent=2)


def _file_hash(path: str) -> str:
    """SHA-256 of first 64 KB â€” fast fingerprint to detect changes."""
    h = hashlib.sha256()
    try:
        with open(path, "rb") as fh:
            h.update(fh.read(65536))
    except Exception:
        pass
    return h.hexdigest()


# ---------------------------------------------------------------------------
# Public: list / remove ingested entries
# ---------------------------------------------------------------------------

def list_ingested(tracker_path: str = DEFAULT_TRACKER_PATH) -> List[Dict[str, Any]]:
    tracker = _load_tracker(tracker_path)
    result = []
    for filename, info in tracker["ingested"].items():
        result.append({"filename": filename, **info})
    return sorted(result, key=lambda r: r.get("ingested_at", ""))


def remove_ingested_entry(tracker_path: str, filename: str) -> bool:
    tracker = _load_tracker(tracker_path)
    if filename in tracker["ingested"]:
        del tracker["ingested"][filename]
        _save_tracker(tracker_path, tracker)
        return True
    return False


# ---------------------------------------------------------------------------
# Core: scan and ingest
# ---------------------------------------------------------------------------

def scan_and_ingest(
    folder: str,
    cfg: Dict[str, Any],
    audit_cb: Optional[Callable[[dict], None]] = None,
) -> Dict[str, Any]:
    """Scan *folder* for new ingestible documents and add them to FAISS memory.

    Returns a summary dict: {"scanned": N, "ingested": N, "skipped": N, "errors": [...]}
    """
    # Lazy imports to avoid circular dependency at module load time
    from anora_core.memory.store import memory_all, memory_get, memory_set_many, refresh_semantic_memory_index
    from anora import save_json as _save_json_fn

    def _audit(event: dict) -> None:
        if audit_cb:
            audit_cb(event)

    tracker_path = str(cfg.get("download_tracker_file", DEFAULT_TRACKER_PATH))
    tracker = _load_tracker(tracker_path)
    summary: Dict[str, Any] = {"scanned": 0, "ingested": 0, "skipped": 0, "errors": []}

    if not os.path.isdir(folder):
        summary["errors"].append(f"Folder not found: {folder}")
        _audit({"type": "download_ingest_folder_missing", "folder": folder})
        return summary

    files = []
    for name in os.listdir(folder):
        fp = os.path.join(folder, name)
        if not os.path.isfile(fp):
            continue
        ext = os.path.splitext(name)[1].lower()
        if ext in _SKIP_EXTENSIONS:
            continue
        if ext not in SUPPORTED_EXTENSIONS:
            continue
        files.append((name, fp))

    summary["scanned"] = len(files)

    new_memory_entries: Dict[str, Any] = {}

    for filename, filepath in files:
        fhash = _file_hash(filepath)

        # Already ingested and unchanged?
        existing = tracker["ingested"].get(filename)
        if existing and existing.get("hash") == fhash:
            summary["skipped"] += 1
            continue

        text = extract_text(filepath)
        if not text or len(text.strip()) < 20:
            summary["skipped"] += 1
            continue

        label = os.path.splitext(filename)[0]

        # Clean up old chunks when re-ingesting a changed file
        if existing:
            _remove_old_doc_chunks(
                label, memory_all, _save_json_fn,
                cfg.get("memory_file", "data/memory/memory.json"),
            )

        chunks = _chunk_text(text, label)
        if not chunks:
            summary["skipped"] += 1
            continue

        for chunk in chunks:
            new_memory_entries[chunk["key"]] = chunk["value"]

        tracker["ingested"][filename] = {
            "hash": fhash,
            "chunks": len(chunks),
            "chars": len(text),
            "ingested_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }
        summary["ingested"] += 1

    if new_memory_entries:
        memory_set_many(new_memory_entries, triggered_by="download_ingest", refresh_semantic_index=False)
        refresh_semantic_memory_index(triggered_by="download_ingest_batch")

    _save_tracker(tracker_path, tracker)

    _audit({
        "type": "download_ingest_complete",
        "folder": folder,
        "scanned": summary["scanned"],
        "ingested": summary["ingested"],
        "skipped": summary["skipped"],
        "new_chunks": len(new_memory_entries),
    })

    return summary
