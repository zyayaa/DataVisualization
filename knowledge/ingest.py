"""Polling loop: PDFs in /pdfs are embedded through the proxy and stored in pgvector."""

import hashlib
import io
import json
import os
import time
import urllib.request
from pathlib import Path

from pypdf import PdfReader

from core import DOCUMENT_PREFIX, EMBEDDING_DIM, chunk_pages, is_pdf_name, reconcile, stable_names

PDF_DIR = Path("/pdfs")
EMBEDDINGS_URL = "http://litellm:4000/v1/embeddings"
SCAN_SECONDS = 5


def log(message: str) -> None:
    print(message, flush=True)


def embed(text: str) -> str:
    """One prefixed chunk to the proxy; returns the vector as a pgvector literal."""
    request = urllib.request.Request(
        EMBEDDINGS_URL,
        data=json.dumps({"model": "nomic-embed-text", "input": DOCUMENT_PREFIX + text}).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {os.environ['LITELLM_MASTER_KEY']}"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        vector = json.load(response)["data"][0]["embedding"]
    if len(vector) != EMBEDDING_DIM:
        raise ValueError(f"embedding has {len(vector)} values, expected {EMBEDDING_DIM}")
    return "[" + ",".join(repr(float(v)) for v in vector) + "]"


def scan_disk() -> dict[str, tuple[int, int]]:
    found = {}
    for entry in PDF_DIR.iterdir():
        if is_pdf_name(entry.name) and entry.is_file():
            st = entry.stat()
            found[entry.name] = (st.st_size, st.st_mtime_ns)
    return found


def store(conn, name: str, digest: str, pages: int, chunks, vectors) -> None:
    with conn.transaction():
        conn.execute("DELETE FROM documents WHERE file_name = %s", (name,))
        doc_id = conn.execute(
            "INSERT INTO documents (file_name, sha256, pages) VALUES (%s, %s, %s) RETURNING id", (name, digest, pages)
        ).fetchone()[0]
        ordinals: dict[int, int] = {}
        for (page, text), vector in zip(chunks, vectors):
            ordinals[page] = ordinals.get(page, 0) + 1
            conn.execute(
                "INSERT INTO chunks (document_id, page, ordinal, text, embedding) VALUES (%s, %s, %s, %s, %s::vector)",
                (doc_id, page, ordinals[page], text, vector),
            )


def ingest_one(conn, name: str, digest: str, data: bytes, skipped: set) -> None:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ValueError("encrypted")
        pages = [page.extract_text() or "" for page in reader.pages]
    except Exception as e:  # pypdf raises many types on corrupt input
        skipped.add((name, digest))
        log(f"skipped {name}: unreadable ({type(e).__name__})")
        return
    chunks = chunk_pages(pages)
    if not chunks:
        skipped.add((name, digest))
        log(f"skipped {name}: no text")
        return
    try:
        vectors = [embed(text) for _, text in chunks]
        store(conn, name, digest, len(pages), chunks, vectors)
    except Exception as e:
        log(f"failed {name}: {type(e).__name__}")
        return
    log(f"embedded {name} ({len(pages)} pages, {len(chunks)} chunks)")


def scan_once(conn, previous, skipped: set):
    current = scan_disk()
    hashes, contents = {}, {}
    for name in stable_names(previous, current):
        try:
            contents[name] = (PDF_DIR / name).read_bytes()
        except OSError:
            continue  # vanished between scan and read; the next scan decides
        hashes[name] = hashlib.sha256(contents[name]).hexdigest()
    stored = dict(conn.execute("SELECT file_name, sha256 FROM documents").fetchall())
    to_embed, to_delete = reconcile(current, hashes, stored, skipped)
    for name in to_delete:
        conn.execute("DELETE FROM documents WHERE file_name = %s", (name,))
        log(f"deleted {name}")
    for name in to_embed:
        ingest_one(conn, name, hashes[name], contents[name], skipped)
    return current


def run(connect) -> None:
    """Never returns: an error in one scan is logged and the next scan goes on."""
    previous: dict[str, tuple[int, int]] = {}
    skipped: set[tuple[str, str]] = set()
    conn = None
    while True:
        try:
            if conn is None or conn.closed:
                conn = connect()
            previous = scan_once(conn, previous, skipped)
        except Exception as e:
            log(f"scan failed: {type(e).__name__}")
            if conn is not None:
                conn.close()
                conn = None
        time.sleep(SCAN_SECONDS)
