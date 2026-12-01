"""Turn uploaded files into cited chunks: PDF pages, text/markdown, and images (via a vision model)."""
import base64
import io

from langchain_text_splitters import RecursiveCharacterTextSplitter

from . import llm, vectors

TEXT = {".txt", ".md", ".markdown", ".csv"}
IMAGES = {".png", ".jpg", ".jpeg", ".webp"}
splitter = RecursiveCharacterTextSplitter(chunk_size=800, chunk_overlap=120, separators=["\n## ", "\n### ", "\n\n", "\n", ". ", " "])


class IngestError(ValueError):
    pass


def kind_of(filename: str) -> str:
    ext = "." + filename.rsplit(".", 1)[-1].lower() if "." in filename else ""
    if ext == ".pdf":
        return "pdf"
    if ext in TEXT:
        return "text"
    if ext in IMAGES:
        return "image"
    raise IngestError(f"Unsupported file type '{ext or filename}'. Use PDF, TXT, MD, CSV, PNG or JPG.")


def pages(filename: str, data: bytes) -> list[tuple[int | None, str]]:
    kind = kind_of(filename)
    if kind == "pdf":
        from pypdf import PdfReader
        return [(i + 1, p.extract_text() or "") for i, p in enumerate(PdfReader(io.BytesIO(data)).pages)]
    if kind == "text":
        return [(None, data.decode("utf-8", errors="replace"))]
    mime = "image/png" if filename.lower().endswith(".png") else "image/jpeg"
    return [(None, llm.describe_image(base64.b64encode(data).decode(), mime))]


def chunk(filename: str, data: bytes) -> list[dict]:
    out = []
    for page, text in pages(filename, data):
        for piece in splitter.split_text(text):
            if piece.strip():
                out.append({"text": piece.strip(), "source": filename, "page": page})
    if not out:
        raise IngestError("No readable text found in this file (scanned PDFs need OCR first).")
    return out


def ingest(workspace_id: int, doc_id: int, filename: str, data: bytes) -> int:
    chunks = chunk(filename, data)
    vectors.upsert(workspace_id, doc_id, chunks)
    return len(chunks)
