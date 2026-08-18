"""Text extraction from uploaded documents. Pure local parsing, no network."""
from __future__ import annotations

import csv
import io
import json
import logging
from pathlib import Path

logger = logging.getLogger(__name__)

PLAIN_SUFFIXES = {
    ".txt", ".md", ".markdown", ".rst", ".log", ".py", ".js", ".jsx", ".ts", ".tsx",
    ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".sh", ".zsh", ".rb", ".go",
    ".rs", ".java", ".c", ".h", ".cpp", ".hpp", ".swift", ".kt", ".sql", ".css",
    ".scss", ".xml", ".tex", ".env",
}
SUPPORTED_SUFFIXES = PLAIN_SUFFIXES | {".pdf", ".docx", ".csv", ".tsv", ".html", ".htm"}

MAX_BYTES = 64 * 1024 * 1024


class ExtractionError(Exception):
    pass


def _read_text(path: Path) -> str:
    data = path.read_bytes()
    for encoding in ("utf-8", "utf-16", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _extract_pdf(path: Path) -> list[tuple[int | None, str]]:
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover
        raise ExtractionError("PDF support requires pypdf") from exc
    try:
        reader = PdfReader(str(path))
    except Exception as exc:
        raise ExtractionError(f"Unreadable PDF: {exc}") from exc
    if getattr(reader, "is_encrypted", False):
        try:
            reader.decrypt("")
        except Exception as exc:
            raise ExtractionError("This PDF is password protected.") from exc
    pages: list[tuple[int | None, str]] = []
    for number, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:
            text = ""
        if text.strip():
            pages.append((number, text))
    if not pages:
        raise ExtractionError("No selectable text found. This looks like a scanned PDF; OCR is not enabled.")
    return pages


def _extract_docx(path: Path) -> str:
    try:
        import docx
    except ImportError as exc:  # pragma: no cover
        raise ExtractionError("DOCX support requires python-docx") from exc
    document = docx.Document(str(path))
    parts = [p.text for p in document.paragraphs if p.text.strip()]
    for table in document.tables:
        for row in table.rows:
            cells = [cell.text.strip() for cell in row.cells]
            if any(cells):
                parts.append(" | ".join(cells))
    return "\n\n".join(parts)


def _extract_html(path: Path) -> str:
    try:
        from bs4 import BeautifulSoup
    except ImportError:  # pragma: no cover
        return _read_text(path)
    soup = BeautifulSoup(_read_text(path), "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    return soup.get_text("\n")


def _extract_delimited(path: Path, delimiter: str) -> str:
    text = _read_text(path)
    rows = list(csv.reader(io.StringIO(text), delimiter=delimiter))
    if not rows:
        return ""
    header = rows[0]
    lines = [" | ".join(header)]
    for row in rows[1:]:
        # Label each cell so a row remains meaningful in isolation after chunking.
        lines.append("; ".join(f"{h}: {v}" for h, v in zip(header, row) if v.strip()))
    return "\n".join(lines)


def extract(path: Path) -> list[tuple[int | None, str]]:
    """Return [(page_or_None, text)] segments for a file."""
    if not path.exists():
        raise ExtractionError("File not found.")
    if path.stat().st_size > MAX_BYTES:
        raise ExtractionError("File is larger than the 64 MB limit.")

    suffix = path.suffix.lower()
    if suffix == ".pdf":
        return _extract_pdf(path)
    if suffix == ".docx":
        return [(None, _extract_docx(path))]
    if suffix in {".html", ".htm"}:
        return [(None, _extract_html(path))]
    if suffix == ".csv":
        return [(None, _extract_delimited(path, ","))]
    if suffix == ".tsv":
        return [(None, _extract_delimited(path, "\t"))]
    if suffix == ".json":
        try:
            return [(None, json.dumps(json.loads(_read_text(path)), indent=2, ensure_ascii=False))]
        except json.JSONDecodeError:
            return [(None, _read_text(path))]
    if suffix in PLAIN_SUFFIXES or not suffix:
        return [(None, _read_text(path))]
    raise ExtractionError(f"Unsupported file type '{suffix or path.name}'.")
