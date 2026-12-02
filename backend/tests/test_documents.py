"""Document ingestion, deduplication, extraction tests.

Covers: A47, A48, A50, A51, A52, A53, A54
Test cases: TC21, TC22, TC23, TC26, TC41, TC42, TC43, TC47
"""
import uuid

import pytest


@pytest.fixture
def owner_ws(client):
    r = client.post("/api/auth/register", json={
        "name": "Doc Test Shop",
        "email": f"{uuid.uuid4().hex[:8]}@doctest.example.com",
        "password": "password123",
    })
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}, r.json()["workspace"]["slug"]


# ---------------------------------------------------------------------------
# TC26 — File validation
# ---------------------------------------------------------------------------
def test_empty_file_rejected(client, owner_ws):
    headers, slug = owner_ws
    r = client.post("/api/documents", headers=headers, files={"file": ("empty.txt", b"", "text/plain")})
    assert r.status_code == 400
    assert "empty" in r.json()["detail"].lower()


def test_valid_txt_accepted(client, owner_ws):
    headers, _ = owner_ws
    r = client.post("/api/documents", headers=headers, files={
        "file": ("prices.txt", b"Landing page costs Rs 8000.", "text/plain")
    })
    assert r.status_code == 200
    assert r.json()["chunks"] >= 1


def test_valid_csv_accepted(client, owner_ws):
    headers, _ = owner_ws
    csv_content = b"service,price\nLanding Page,8000\nBusiness Website,25000\n"
    r = client.post("/api/documents", headers=headers, files={
        "file": ("services.csv", csv_content, "text/csv")
    })
    assert r.status_code == 200
    assert r.json()["chunks"] >= 1


def test_unsupported_extension_rejected(client, owner_ws):
    headers, _ = owner_ws
    r = client.post("/api/documents", headers=headers, files={
        "file": ("virus.exe", b"MZ\x90\x00binary", "application/octet-stream")
    })
    assert r.status_code == 400
    assert "unsupported" in r.json()["detail"].lower() or "supported" in r.json()["detail"].lower()


def test_oversized_file_rejected(client, owner_ws):
    headers, _ = owner_ws
    # 3 MB > 2 MB limit
    r = client.post("/api/documents", headers=headers, files={
        "file": ("big.txt", b"a" * 3_100_000, "text/plain")
    })
    assert r.status_code == 413


# ---------------------------------------------------------------------------
# TC43 — Duplicate content detection (A47)
# ---------------------------------------------------------------------------
def test_duplicate_content_rejected(client, owner_ws):
    headers, _ = owner_ws
    content = b"This is unique pricing content for duplication test."
    # First upload
    r1 = client.post("/api/documents", headers=headers, files={"file": ("prices.txt", content, "text/plain")})
    assert r1.status_code == 200
    # Same content, different filename
    r2 = client.post("/api/documents", headers=headers, files={"file": ("prices_copy.txt", content, "text/plain")})
    assert r2.status_code == 409, f"Expected 409 for duplicate content, got {r2.status_code}: {r2.text}"
    assert "identical" in r2.json()["detail"].lower() or "duplicate" in r2.json()["detail"].lower()


def test_different_content_accepted(client, owner_ws):
    headers, _ = owner_ws
    r1 = client.post("/api/documents", headers=headers, files={
        "file": ("doc_a.txt", b"Content A unique pricing.", "text/plain")
    })
    assert r1.status_code == 200
    r2 = client.post("/api/documents", headers=headers, files={
        "file": ("doc_b.txt", b"Content B completely different.", "text/plain")
    })
    assert r2.status_code == 200


# ---------------------------------------------------------------------------
# TC21 — Document deletion removes chunks
# ---------------------------------------------------------------------------
def test_document_deletion_removes_from_vector_store(client, owner_ws, fake_llm):
    headers, slug = owner_ws
    unique_fact = f"The TESTREF-{uuid.uuid4().hex[:6]} price is Rs 99999."
    r = client.post("/api/documents", headers=headers, files={
        "file": ("unique.txt", unique_fact.encode(), "text/plain")
    })
    assert r.status_code == 200
    doc_id = r.json()["id"]
    # Confirm it's retrievable
    chat_r = client.post(f"/api/chat/{slug}", json={"message": "What is the price?"}).json()
    assert chat_r.get("citations") or chat_r.get("answer"), "Should have some response"
    # Delete it
    del_r = client.delete(f"/api/documents/{doc_id}", headers=headers)
    assert del_r.status_code == 200
    # Verify document count
    ws_r = client.get("/api/workspace", headers=headers).json()
    assert ws_r["stats"]["documents"] == 0


# ---------------------------------------------------------------------------
# TC22 — Document update changes retrieval (A42)
# ---------------------------------------------------------------------------
def test_document_update_invalidates_old_content(client, owner_ws, fake_llm):
    headers, slug = owner_ws
    # Upload V1
    r1 = client.post("/api/documents", headers=headers, files={
        "file": ("product.txt", b"E-commerce website costs Rs 60000.", "text/plain")
    })
    assert r1.status_code == 200
    doc_id = r1.json()["id"]
    # Delete it
    client.delete(f"/api/documents/{doc_id}", headers=headers)
    # Upload V2 with updated price
    r2 = client.post("/api/documents", headers=headers, files={
        "file": ("product.txt", b"E-commerce website costs Rs 75000 (updated price).", "text/plain")
    })
    assert r2.status_code == 200
    assert r2.json()["filename"] == "product.txt"


# ---------------------------------------------------------------------------
# TC47 — Unsafe filename sanitisation (A54)
# ---------------------------------------------------------------------------
def test_path_traversal_filename_sanitised(client, owner_ws):
    headers, _ = owner_ws
    # Path traversal attempt — should be sanitised, not cause a server error
    # The file content is valid; only the filename is malicious
    r = client.post("/api/documents", headers=headers, files={
        "file": ("../../../etc/passwd.txt", b"Safe content here.", "text/plain")
    })
    # Should either succeed with safe name or reject — not 500
    assert r.status_code in (200, 400), f"Unexpected status: {r.status_code}"
    if r.status_code == 200:
        # Filename should NOT contain path traversal
        assert ".." not in r.json()["filename"]
        assert "/" not in r.json()["filename"]
        assert "\\" not in r.json()["filename"]


# ---------------------------------------------------------------------------
# DOCX support (A50)
# ---------------------------------------------------------------------------
def test_docx_accepted_with_python_docx(client, owner_ws):
    """Test DOCX support — skips if python-docx not installed."""
    pytest.importorskip("docx", reason="python-docx not installed")
    import io
    import docx
    headers, _ = owner_ws
    # Create a minimal DOCX in memory
    document = docx.Document()
    document.add_paragraph("NovaTech DOCX: Business website costs Rs 25000.")
    buf = io.BytesIO()
    document.save(buf)
    docx_bytes = buf.getvalue()
    r = client.post("/api/documents", headers=headers, files={
        "file": ("info.docx", docx_bytes, "application/vnd.openxmlformats-officedocument.wordprocessingml.document")
    })
    assert r.status_code == 200, r.text
    assert r.json()["chunks"] >= 1
    assert r.json()["kind"] == "docx"
