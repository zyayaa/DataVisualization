"""Pure logic of the knowledge service: chunking and the embed/delete decision. Standard library only."""

import re

CHUNK_CHARS = 1500
OVERLAP_CHARS = 150
EMBEDDING_DIM = 768
DOCUMENT_PREFIX = "search_document: "
QUERY_PREFIX = "search_query: "


def chunk_pages(pages):
    """Return (1-based page, chunk) pairs; chunks are at most CHUNK_CHARS, overlapping by OVERLAP_CHARS."""
    out = []
    for number, page in enumerate(pages, 1):
        cur = re.sub(r"\s+", " ", page.replace("\x00", "")).strip()
        while len(cur) > CHUNK_CHARS:
            cut = cur.rfind(" ", 0, CHUNK_CHARS)
            if cut <= OVERLAP_CHARS:  # also guards that the next chunk moves forward
                cut = CHUNK_CHARS
            chunk = cur[:cut]
            out.append((number, chunk))
            cur = chunk[-OVERLAP_CHARS:].lstrip() + cur[cut:]
        if cur:
            out.append((number, cur))
    return out


def is_pdf_name(name):
    return "/" not in name and "\\" not in name and name.lower().endswith(".pdf")


def stable_names(previous, current):
    return {n for n, pair in current.items() if previous.get(n) == pair}


def reconcile(on_disk, hashes, stored, skipped):
    on_disk = set(on_disk)
    skipped = set(skipped)
    to_embed = sorted(
        n for n, h in hashes.items() if stored.get(n) != h and (n, h) not in skipped
    )
    to_delete = sorted(n for n in stored if n not in on_disk)
    return to_embed, to_delete
