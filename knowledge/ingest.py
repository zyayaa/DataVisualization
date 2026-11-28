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
EMBEDDINGS_URL = os.environ.get("KNOWLEDGE_EMBEDDINGS_URL", "http://litellm:4000/v1/embeddings")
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
        for ordinal, ((page, text), vector) in enumerate(zip(chunks, vectors), start=1):
            conn.execute(
                "INSERT INTO chunks (document_id, page, ordinal, text, embedding) VALUES (%s, %s, %s, %s, %s::vector)",
                (doc_id, page, ordinal, text, vector),
            )


def file_digest(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def skip(conn, name: str, digest: str, skipped: set, reason: str) -> None:
    """A skipped PDF is never listed: drop what an earlier version of it stored."""
    conn.execute("DELETE FROM documents WHERE file_name = %s", (name,))
    skipped.add((name, digest))
    log(f"skipped {name}: {reason}")


def ingest_one(conn, name: str, digest: str, skipped: set) -> None:
    try:
        data = (PDF_DIR / name).read_bytes()
    except OSError:
        return  # vanished; the next scan decides
    if hashlib.sha256(data).hexdigest() != digest:
        return  # changed since it was hashed; the next scan hashes it again
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise ValueError("encrypted")
        pages = [page.extract_text() or "" for page in reader.pages]
    except Exception as e:  # pypdf raises many types on corrupt input
        skip(conn, name, digest, skipped, f"unreadable ({type(e).__name__})")
        return
    chunks = chunk_pages(pages)
    if not chunks:
        skip(conn, name, digest, skipped, "no text")
        return
    try:
        vectors = []
        for i, (_, text) in enumerate(chunks, start=1):
            vectors.append(embed(text))
            log(f"embedding {name}: chunk {i}/{len(chunks)}")
        store(conn, name, digest, len(pages), chunks, vectors)
    except Exception as e:
        log(f"failed {name}: {type(e).__name__}")
        return
    log(f"embedded {name} ({len(pages)} pages, {len(chunks)} chunks)")


def scan_once(conn, previous, skipped: set, cache: dict):
    current = scan_disk()
    hashes = {}
    for name in stable_names(previous, current):
        if name not in cache or cache[name][0] != current[name]:  # hash only new or changed files
            try:
                cache[name] = (current[name], file_digest(PDF_DIR / name))
            except OSError:
                continue  # vanished between scan and read; the next scan decides
        hashes[name] = cache[name][1]
    for name in set(cache) - set(current):
        del cache[name]
    stored = dict(conn.execute("SELECT file_name, sha256 FROM documents").fetchall())
    to_embed, to_delete = reconcile(current, hashes, stored, skipped)
    for name in to_delete:
        conn.execute("DELETE FROM documents WHERE file_name = %s", (name,))
        log(f"deleted {name}")
    for name in to_embed:
        ingest_one(conn, name, hashes[name], skipped)
    return current


def run(connect) -> None:
    """Never returns: an error in one scan is logged and the next scan goes on."""
    previous: dict[str, tuple[int, int]] = {}
    skipped: set[tuple[str, str]] = set()
    cache: dict[str, tuple[tuple[int, int], str]] = {}  # name -> (size, mtime_ns), sha256
    conn = None
    while True:
        try:
            if conn is None or conn.closed:
                conn = connect()
            previous = scan_once(conn, previous, skipped, cache)
        except Exception as e:
            log(f"scan failed: {type(e).__name__}")
            if conn is not None:
                conn.close()
                conn = None
        time.sleep(SCAN_SECONDS)
