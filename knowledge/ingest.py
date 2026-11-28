"""Polls /pdfs every 5 seconds and keeps `documents` and `chunks` in step with it."""

import hashlib
import io
import json
import os
import time
import traceback
import urllib.request
from pathlib import Path

import psycopg
from pypdf import PdfReader

from core import DOCUMENT_PREFIX, EMBEDDING_DIM, chunk_pages, is_pdf_name, reconcile, stable_names

PDF_DIR = Path("/pdfs")
EMBEDDINGS_URL = "http://litellm:4000/v1/embeddings"
SCAN_SECONDS = 5


class Skip(Exception):
    """The document can never be embedded as it is: logged once, not retried until its content changes."""


def log(message: str) -> None:
    print(message, flush=True)


def embed(text: str) -> list[float]:
    body = json.dumps({"model": "nomic-embed-text", "input": DOCUMENT_PREFIX + text}).encode()
    request = urllib.request.Request(
        EMBEDDINGS_URL,
        data=body,
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {os.environ['LITELLM_MASTER_KEY']}"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        vector = json.load(response)["data"][0]["embedding"]
    if len(vector) != EMBEDDING_DIM:
        raise ValueError(f"embedding has {len(vector)} values, expected {EMBEDDING_DIM}")
    return vector


def extract(data: bytes) -> list[str]:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted:
            raise Skip("encrypted")
        return [page.extract_text() or "" for page in reader.pages]
    except Skip:
        raise
    except Exception as e:  # pypdf raises many types on corrupt input
        raise Skip(f"unreadable ({type(e).__name__})") from e


def store(conn: psycopg.Connection, name: str, digest: str, pages: list[str], chunks: list[tuple[int, str]], vectors: list[list[float]]) -> None:
    with conn.transaction():
        conn.execute("DELETE FROM documents WHERE file_name = %s", (name,))
        doc_id = conn.execute(
            "INSERT INTO documents (file_name, sha256, pages) VALUES (%s, %s, %s) RETURNING id", (name, digest, len(pages))
        ).fetchone()[0]
        ordinals: dict[int, int] = {}
        for (page, text), vector in zip(chunks, vectors):
            ordinals[page] = ordinals.get(page, 0) + 1
            conn.execute(
                "INSERT INTO chunks (document_id, page, ordinal, text, embedding) VALUES (%s, %s, %s, %s, %s::vector)",
                (doc_id, page, ordinals[page], text, "[" + ",".join(map(repr, vector)) + "]"),
            )


def scan(conn: psycopg.Connection, state: dict) -> None:
    current = {}
    for entry in PDF_DIR.iterdir():
        if is_pdf_name(entry.name) and entry.is_file() and not entry.is_symlink():
            try:
                stat = entry.stat()
            except OSError:
                continue
            current[entry.name] = (stat.st_size, stat.st_mtime_ns)
    stable = stable_names(state["previous"], current)
    state["previous"] = current

    hashes = {}
    for name in stable:
        key = (name, current[name])
        if key not in state["hashes"]:
            try:
                state["hashes"][key] = hashlib.sha256((PDF_DIR / name).read_bytes()).hexdigest()
            except OSError:
                continue
        hashes[name] = state["hashes"][key]
    state["hashes"] = {k: v for k, v in state["hashes"].items() if current.get(k[0]) == k[1]}

    stored = dict(conn.execute("SELECT file_name, sha256 FROM documents").fetchall())
    to_embed, to_delete = reconcile(current, hashes, stored, state["skipped"])

    for name in to_delete:
        conn.execute("DELETE FROM documents WHERE file_name = %s", (name,))
        log(f"deleted {name}")
    for name in to_embed:
        digest = hashes[name]
        try:
            pages = extract((PDF_DIR / name).read_bytes())
            chunks = chunk_pages(pages)
            if not chunks:
                raise Skip("no text")
            vectors = [embed(text) for _, text in chunks]
            store(conn, name, digest, pages, chunks, vectors)
            log(f"embedded {name} ({len(pages)} pages, {len(chunks)} chunks)")
        except Skip as e:
            state["skipped"].add((name, digest))
            log(f"skipped {name}: {e}")
        except Exception as e:  # retried at the next scan; the message may hold a URL but never a key or chunk text
            log(f"failed {name}: {type(e).__name__}: {e}")


def run(connect) -> None:
    """Never returns: an error in one scan is logged and the next scan goes on."""
    state = {"previous": {}, "hashes": {}, "skipped": set()}
    conn = None
    while True:
        try:
            if conn is None or conn.closed:
                conn = connect()
            scan(conn, state)
        except Exception:
            log("scan failed: " + traceback.format_exc().strip().splitlines()[-1])
            if conn is not None:
                conn.close()
            conn = None
        time.sleep(SCAN_SECONDS)
