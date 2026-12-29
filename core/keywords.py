"""Private, user-configured names for local reference documents."""
import json
import hashlib
from io import BytesIO
from threading import Lock
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

FILE = Path(os.environ.get("LOCALAPPDATA", Path.home()/".config"))/"Shadow"/"keywords.json"
TYPES = {".pdf", ".txt", ".md", ".csv", ".docx", ".xlsx"}
_parsed = {}
_cache_lock = Lock()


def load():
    if FILE.is_file():
        return json.loads(FILE.read_text(encoding="utf-8"))
    return {}


def validate(items):
    if not isinstance(items, dict) or len(items) > 100:
        raise ValueError("Use up to 100 keyword links.")
    result = {}
    for name, value in items.items():
        if not isinstance(name, str) or not isinstance(value, str):
            raise ValueError("Supply a keyword and local file path.")
        name = " ".join(name.casefold().split())
        if not re.fullmatch(r"[\w][\w '.-]{0,79}", name) or name in result:
            raise ValueError("Use unique short keyword names.")
        path = Path(value.strip().strip('"'))
        if (not path.is_absolute() or str(path).startswith(("\\\\", "//")) or
                ":" in str(path)[len(path.drive):] or path.suffix.lower() not in TYPES):
            raise ValueError("Use a local absolute PDF, TXT, MD, CSV, DOCX or XLSX path.")
        if not path.is_file():
            raise ValueError(f"File missing for {name}.")
        result[name] = str(path.resolve())
    return result


def save(items):
    data = validate(items)
    FILE.parent.mkdir(exist_ok=True, parents=True)
    with NamedTemporaryFile(mode="w", dir=FILE.parent, delete=False, encoding="utf-8") as tmp:
        json.dump(data, tmp, ensure_ascii=False)
    os.replace(tmp.name, FILE)
    with _cache_lock:
        _parsed.clear()
    return data


def matches(request):
    request = " ".join(request.casefold().split())
    return [key for key in load() if re.search(r"(?<!\w)"+re.escape(key)+r"(?!\w)", request)]


def question_source(request):
    """Bind a single explicitly named reference for read-only QA.

    Mixed requests go to the desktop planner. Source text can only enter
    the answer model, never the planner that can issue inputs.
    """
    keys = matches(request)
    if len(keys) != 1 or not re.search(
            r"\b(what|when|which|who|why|how|where|summari[sz]e|read|list|describe|explain|tell me)\b|\?",
            request, re.I):
        return None
    if re.search(r"\b(open|launch|write|type|draft|save|export|edit|update|create|add|delete|copy|move|"
                 r"email|send|whatsapp|post|share|paste|attach|search|compare|print|click|schedule a)\b",
                 request, re.I):
        return None
    return keys[0]


def read(key, request):
    if key not in matches(request):
        raise ValueError("Use the exact linked keyword in your request.")
    path = Path(load()[key])
    if not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f"The file linked to {key} is missing or empty. Replace it or update Keywords.")
    if path.stat().st_size > 20_000_000:
        raise ValueError("The linked document exceeds 20 MB.")
    ext = path.suffix.lower()
    # Recheck the actual file on every request. Keep only bounded extracted
    # text in memory, never answers, and never rely on timestamps for freshness.
    if ext not in (".pdf", ".docx", ".xlsx"):
        return _extract(path, ext)
    data = path.read_bytes()
    identity = (ext, hashlib.sha256(data).digest())
    with _cache_lock:
        if identity in _parsed:
            return _parsed[identity]
    text = _extract(BytesIO(data), ext)
    with _cache_lock:
        if len(_parsed) >= 4:
            _parsed.pop(next(iter(_parsed)))
        _parsed[identity] = text
    return text


def _extract(path, ext):
    if ext == ".pdf":
        from pypdf import PdfReader
        pdf = PdfReader(path)
        pages = [page.extract_text(extraction_mode="layout") for page in pdf.pages[:30]]
        text = "\n".join(pages)
        if len(pdf.pages)>30:
            text += "\n[Additional pages omitted]"
    elif ext == ".docx":
        from docx import Document
        doc = Document(path)
        text = "\n".join([p.text for p in doc.paragraphs] +
                         [" | ".join(c.text for c in row.cells) for t in doc.tables for row in t.rows])
    elif ext == ".xlsx":
        from openpyxl import load_workbook
        book = load_workbook(path, read_only=True, data_only=True)
        try:
            text = "\n".join(sheet.title+"\n" + "\n".join(
                " | ".join("" if v is None else str(v) for v in row)
                for row in sheet.iter_rows(max_row=500, max_col=40, values_only=True) if any(row))
                for sheet in book.worksheets[:5])
        finally:
            book.close()
    elif ext in TYPES:
        text = path.read_text(encoding="utf-8-sig")
    else:
        raise ValueError("Unsupported document type.")
    if not text.strip():
        raise ValueError("No readable text in the linked file. Use a text-based document.")
    return text[:24000] + ("\n[Remaining text omitted]" if len(text)>24000 else "")
