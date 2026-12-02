"""Turn uploaded files into cited chunks: PDF pages, text/markdown/CSV, DOCX and images (via vision model).

Improvements (A47, A48, A49, A50, A51, A52, A53, A54):
- DOCX support via python-docx
- Content-hash for duplicate detection
- Safe filename sanitisation
- Path traversal protection
- File size limit enforced before processing
- Per-type error messages
"""
import base64
import hashlib
import io
import re
from pathlib import Path

from langchain_text_splitters import RecursiveCharacterTextSplitter

from . import llm, vectors

TEXT = {".txt", ".md", ".markdown"}
CSV_EXTS = {".csv"}
DOCX_EXTS = {".docx"}
IMAGES = {".png", ".jpg", ".jpeg", ".webp"}
ALL_SUPPORTED = TEXT | CSV_EXTS | DOCX_EXTS | IMAGES | {".pdf"}

splitter = RecursiveCharacterTextSplitter(
    chunk_size=800,
    chunk_overlap=120,
    separators=["\n## ", "\n### ", "\n\n", "\n", ". ", " "],
)


class IngestError(ValueError):
    pass


def safe_filename(filename: str) -> str:
    """Sanitise filename: strip path components, limit characters (A54)."""
    name = Path(filename).name  # strip any directory components
    # Remove characters that are not safe on all OS/URLs
    name = re.sub(r"[^\w.\- ]", "_", name)
    return name[:200] or "upload.txt"


def content_hash(data: bytes) -> str:
    """SHA-256 hex digest of raw file bytes (A47)."""
    return hashlib.sha256(data).hexdigest()


def kind_of(filename: str) -> str:
    ext = ""
    if "." in filename:
        ext = "." + filename.rsplit(".", 1)[-1].lower()
    if ext == ".pdf":
        return "pdf"
    if ext in TEXT:
        return "text"
    if ext in CSV_EXTS:
        return "csv"
    if ext in DOCX_EXTS:
        return "docx"
    if ext in IMAGES:
        return "image"
    supported = ", ".join(sorted(ALL_SUPPORTED))
    raise IngestError(
        f"Unsupported file type '{ext or filename}'. "
        f"Supported formats: PDF, TXT, MD, CSV, DOCX, PNG, JPG. "
        f"(Got: {filename})"
    )


def _extract_pdf(data: bytes) -> list[tuple[int | None, str]]:
    """Extract text from PDF pages. Each page is returned separately for citation (A52)."""
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(data))
        result = []
        for i, page in enumerate(reader.pages):
            text = page.extract_text() or ""
            result.append((i + 1, text))
        return result
    except Exception as e:
        raise IngestError(f"Could not read PDF: {e}. If it's a scanned PDF, please use a text-based one.")


def _extract_csv(data: bytes) -> list[tuple[int | None, str]]:
    """Convert CSV to readable text rows (A53)."""
    try:
        import csv
        text = data.decode("utf-8", errors="replace")
        reader = csv.DictReader(io.StringIO(text))
        rows = list(reader)
        if not rows:
            return [(None, text)]
        # Format as readable key:value lines
        lines = []
        for row in rows:
            line = "; ".join(f"{k}: {v}" for k, v in row.items() if v is not None)
            if line:
                lines.append(line)
        return [(None, "\n".join(lines))]
    except Exception:
        # Fallback: treat as plain text
        return [(None, data.decode("utf-8", errors="replace"))]


def _extract_docx(data: bytes) -> list[tuple[int | None, str]]:
    """Extract text from DOCX (A50)."""
    try:
        import docx  # python-docx
        doc = docx.Document(io.BytesIO(data))
        paragraphs = [p.text for p in doc.paragraphs if p.text.strip()]
        # Include table cells
        for table in doc.tables:
            for row in table.rows:
                cells = [cell.text.strip() for cell in row.cells if cell.text.strip()]
                if cells:
                    paragraphs.append(" | ".join(cells))
        return [(None, "\n".join(paragraphs))]
    except ImportError:
        raise IngestError(
            "DOCX files require the python-docx library. "
            "Please convert to PDF or TXT and upload again."
        )
    except Exception as e:
        raise IngestError(f"Could not read DOCX file: {e}")


def pages(filename: str, data: bytes) -> list[tuple[int | None, str]]:
    kind = kind_of(filename)
    if kind == "pdf":
        return _extract_pdf(data)
    if kind == "text":
        return [(None, data.decode("utf-8", errors="replace"))]
    if kind == "csv":
        return _extract_csv(data)
    if kind == "docx":
        return _extract_docx(data)
    # image
    mime = "image/png" if filename.lower().endswith(".png") else "image/jpeg"
    return [(None, llm.describe_image(base64.b64encode(data).decode(), mime))]


def chunk(filename: str, data: bytes) -> list[dict]:
    out = []
    for page, text in pages(filename, data):
        for piece in splitter.split_text(text):
            if piece.strip():
                out.append({"text": piece.strip(), "source": filename, "page": page})
    if not out:
        raise IngestError(
            "No readable text found in this file. "
            "Scanned PDFs need text-based content; images need a vision model (VISION_MODEL env variable)."
        )
    return out


def ingest(workspace_id: int, doc_id: int, filename: str, data: bytes) -> int:
    chunks = chunk(filename, data)
    vectors.upsert(workspace_id, doc_id, chunks)
    return len(chunks)
