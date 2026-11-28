"""Unit tests for item 002/02: `knowledge/core.py`, the pure logic of the knowledge service.

`knowledge/` is not a package, so the module is loaded by its path with
`importlib`. Each test names the acceptance criterion (ACn) or edge case it checks.
"""

import ast
import importlib.util
import random
import sys

import pytest

CHUNK = 1500
OVERLAP = 150


@pytest.fixture(scope="module")
def core_path(repo_root):
    path = repo_root / "knowledge" / "core.py"
    if not path.is_file():
        pytest.fail(f"{path} does not exist")
    return path


@pytest.fixture(scope="module")
def core(core_path):
    spec = importlib.util.spec_from_file_location("knowledge_core_under_test", core_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _collapsed(page: str) -> str:
    """The plan's cleaning rule: drop NUL, collapse whitespace runs, strip the ends."""
    return " ".join(page.replace("\x00", "").split())


def _by_page(result) -> dict[int, list[str]]:
    pages: dict[int, list[str]] = {}
    for number, text in result:
        pages.setdefault(number, []).append(text)
    return pages


def _overlap(previous_chunk: str) -> str:
    return previous_chunk[-OVERLAP:].lstrip()


# ---------------------------------------------------------------- AC1


def test_ac1_imports_only_stdlib_and_defines_constants(core_path, core):
    tree = ast.parse(core_path.read_text(encoding="utf-8"))
    imported = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            imported.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0, "knowledge/ is not a package: no relative import"
            imported.add(node.module.split(".")[0])
    foreign = sorted(name for name in imported if name not in sys.stdlib_module_names)
    assert foreign == [], f"non-standard-library imports: {foreign}"

    expected = {
        "CHUNK_CHARS": 1500,
        "OVERLAP_CHARS": 150,
        "EMBEDDING_DIM": 768,
        "DOCUMENT_PREFIX": "search_document: ",
        "QUERY_PREFIX": "search_query: ",
    }
    for name, value in expected.items():
        assert hasattr(core, name), f"core.py defines no {name}"
        actual = getattr(core, name)
        assert type(actual) is type(value) and actual == value, f"{name} is {actual!r}, expected {value!r}"


# ---------------------------------------------------------------- AC2

AC2_ROWS = [
    ([], []),
    (["", "  \n\t ", "b"], [(3, "b")]),
    (["one", "two"], [(1, "one"), (2, "two")]),
    (["a  \n\n b\x00c"], [(1, "a bc")]),
]


@pytest.mark.parametrize(("pages", "expected"), AC2_ROWS, ids=[repr(r[0]) for r in AC2_ROWS])
def test_ac2_pages_stay_apart_numbered_from_one_and_cleaned(core, pages, expected):
    assert core.chunk_pages(pages) == expected


# ---------------------------------------------------------------- AC3

_NON_SPACE = "abcdefghijklmnopqrstuvwxyz0123456789"


def _non_space(n: int, offset: int = 0) -> str:
    return "".join(_NON_SPACE[(i + offset) % len(_NON_SPACE)] for i in range(n))


def _ac3_exact_1500(chunks):
    page = _non_space(1500)
    assert chunks(page) == [(1, page)]


def _ac3_1501(chunks):
    page = _non_space(1501)
    result = chunks(page)
    assert len(result) == 2, result
    assert all(number == 1 for number, _ in result)
    first, second = result[0][1], result[1][1]
    assert first == page[:1500]
    assert second.startswith(first[-150:])
    assert len(second) <= 1500


def _ac3_words_4000(chunks):
    words = [f"w{i:04d}" for i in range(700)]
    page = " ".join(words)[:4000]
    whole_words = set(words)
    result = chunks(page)
    assert len(result) >= 3, result
    assert all(number == 1 for number, _ in result)
    texts = [text for _, text in result]
    for i, text in enumerate(texts):
        assert len(text) <= 1500, f"chunk {i} has {len(text)} characters"
    for i, text in enumerate(texts[:-1]):
        assert text.split(" ")[-1] in whole_words, f"chunk {i} does not end at a word boundary"
        # Ends at the *last* space within its 1,500 characters: no further whole word fits.
        assert len(text) + 1 + 5 > 1500, f"chunk {i} ({len(text)} chars) is not cut at the last space"
    for i in range(1, len(texts)):
        assert texts[i].startswith(_overlap(texts[i - 1])), f"chunk {i} does not begin with the overlap"


def _ac3_space_at_100(chunks):
    page = _non_space(100) + " " + _non_space(2000, offset=7)
    result = chunks(page)
    assert len(result) >= 2, result
    assert result[0] == (1, page[:1500]), "first chunk is not cut hard at 1,500"
    assert result[1][1].startswith(page[1350:1500])


def _ac3_wide_characters(chunks):
    for page in ("é" * 1500, "漢" * 1500, "àé漢字ü" * 300):
        assert chunks(page) == [(1, page)], f"{page[:5]!r}... is not one chunk"


AC3_ROWS = {
    "1500 non-space characters": _ac3_exact_1500,
    "1501 non-space characters": _ac3_1501,
    "4000 characters of words": _ac3_words_4000,
    "space at position 100 then 2000 non-space": _ac3_space_at_100,
    "1500 accented or CJK characters": _ac3_wide_characters,
}


@pytest.mark.parametrize("row", list(AC3_ROWS), ids=list(AC3_ROWS))
def test_ac3_long_page_cut_by_size_overlap_and_whitespace(core, row):
    AC3_ROWS[row](lambda page: core.chunk_pages([page]))


# ---------------------------------------------------------------- AC4


def _random_page(rng: random.Random) -> str:
    kind = rng.random()
    if kind < 0.1:
        return rng.choice(["", " ", "\n\t \r", "\x00", " \x00 "])
    target = rng.choice([50, 800, 1500, 1501, 2600, 4500, 7000])
    parts = []
    length = 0
    alphabet = "abcdefghijklmnopqrstuvwxyzéü漢字0123456789.,"
    while length < target:
        if rng.random() < 0.03:
            word_len = rng.randint(140, 2100)  # long tokens force hard cuts
        else:
            word_len = rng.randint(1, 14)
        word = "".join(rng.choice(alphabet) for _ in range(word_len))
        if rng.random() < 0.05:
            pos = rng.randint(0, len(word))
            word = word[:pos] + "\x00" + word[pos:]
        separator = rng.choice([" ", " ", " ", "  ", "\n", "\t", " \n\n ", "\r\n", " \x00 "])
        parts.append(word + separator)
        length += len(word) + len(separator)
    return rng.choice(["", " ", "\n"]) + "".join(parts)


def _rebuilds(chunks: list[str], text: str) -> str | None:
    """None when the chunks, overlaps removed, give back `text` up to single spaces at cuts."""
    if not text.startswith(chunks[0]):
        return "first chunk is not the start of the page"
    pos = len(chunks[0])
    for i in range(1, len(chunks)):
        overlap = _overlap(chunks[i - 1])
        if not chunks[i].startswith(overlap):
            return f"chunk {i} does not begin with the previous chunk's overlap"
        rest = chunks[i][len(overlap) :]
        if text.startswith(rest, pos):
            pos += len(rest)
        elif text[pos : pos + 1] == " " and text.startswith(rest, pos + 1):
            pos += 1 + len(rest)
        else:
            return f"chunk {i} without its overlap does not continue the page at {pos}"
    if pos != len(text):
        return f"chunks end at {pos}, page has {len(text)} characters"
    return None


def test_ac4_deterministic_trimmed_and_rebuild_the_page(core):
    rng = random.Random(20021)
    for case in range(120):
        pages = [_random_page(rng) for _ in range(rng.randint(0, 4))]
        first = core.chunk_pages(pages)
        second = core.chunk_pages(list(pages))
        assert first == second, f"case {case}: two calls differ"
        numbers = [number for number, _ in first]
        assert numbers == sorted(numbers), f"case {case}: not in page order"
        for number, text in first:
            assert text and text == text.strip(), f"case {case}: chunk {text[:20]!r} has outer whitespace"
            assert len(text) <= 1500, f"case {case}: chunk of {len(text)} characters"
        by_page = _by_page(first)
        for index, page in enumerate(pages, start=1):
            collapsed = _collapsed(page)
            if not collapsed:
                assert index not in by_page, f"case {case}: empty page {index} gave chunks"
                continue
            assert index in by_page, f"case {case}: page {index} gave no chunk"
            problem = _rebuilds(by_page[index], collapsed)
            assert problem is None, f"case {case}, page {index}: {problem}"
        assert set(by_page) <= set(range(1, len(pages) + 1)), f"case {case}: unknown page numbers"


# ---------------------------------------------------------------- AC5

AC5_ROWS = [
    ("report.pdf", True),
    ("REPORT.PDF", True),
    ("a.Pdf", True),
    ("report.pdf.txt", False),
    ("notes.txt", False),
    ("pdf", False),
    ("report.pdfx", False),
    ("sub/report.pdf", False),  # "only for a top-level name"
]


@pytest.mark.parametrize(("name", "expected"), AC5_ROWS, ids=[r[0] for r in AC5_ROWS])
def test_ac5_is_pdf_name(core, name, expected):
    assert core.is_pdf_name(name) is expected


# ---------------------------------------------------------------- AC6

AC6_ROWS = {
    "same name and pair in both": ({"a.pdf": (10, 100)}, {"a.pdf": (10, 100)}, {"a.pdf"}),
    "name only in current": ({}, {"a.pdf": (10, 100)}, set()),
    "size differs": ({"a.pdf": (10, 100)}, {"a.pdf": (11, 100)}, set()),
    "time differs": ({"a.pdf": (10, 100)}, {"a.pdf": (10, 101)}, set()),
    "name only in previous": ({"a.pdf": (10, 100)}, {}, set()),
    "all together": (
        {"same.pdf": (1, 2), "size.pdf": (1, 2), "time.pdf": (1, 2), "gone.pdf": (1, 2)},
        {"same.pdf": (1, 2), "size.pdf": (3, 2), "time.pdf": (1, 3), "new.pdf": (1, 2)},
        {"same.pdf"},
    ),
}


@pytest.mark.parametrize("row", list(AC6_ROWS), ids=list(AC6_ROWS))
def test_ac6_stable_names(core, row):
    previous, current, expected = AC6_ROWS[row]
    assert set(core.stable_names(previous, current)) == expected
    assert isinstance(core.stable_names(previous, current), (set, frozenset))


# ---------------------------------------------------------------- AC7

# (on_disk, hashes, stored, skipped) -> (to_embed, to_delete)
AC7_ROWS = {
    "stable, no stored row": ((["a.pdf"], {"a.pdf": "h1"}, {}, []), (["a.pdf"], [])),
    "stable, stored with the same hash": ((["a.pdf"], {"a.pdf": "h1"}, {"a.pdf": "h1"}, []), ([], [])),
    "stable, stored with another hash": ((["a.pdf"], {"a.pdf": "h2"}, {"a.pdf": "h1"}, []), (["a.pdf"], [])),
    "stored, not on disk": (([], {}, {"a.pdf": "h1"}, []), ([], ["a.pdf"])),
    "on disk not stable, stored": ((["a.pdf"], {}, {"a.pdf": "h1"}, []), ([], [])),
    "on disk not stable, not stored": ((["a.pdf"], {}, {}, []), ([], [])),
    "stable, skipped with that hash": ((["a.pdf"], {"a.pdf": "h1"}, {}, [("a.pdf", "h1")]), ([], [])),
    "stable, skipped with another hash": ((["a.pdf"], {"a.pdf": "h2"}, {}, [("a.pdf", "h1")]), (["a.pdf"], [])),
    "everything empty": (([], {}, {}, []), ([], [])),
    "sorted by name": (
        (
            ["c.pdf", "a.pdf", "b.pdf"],
            {"c.pdf": "h", "a.pdf": "h", "b.pdf": "h"},
            {"z.pdf": "h", "x.pdf": "h", "y.pdf": "h"},
            [],
        ),
        (["a.pdf", "b.pdf", "c.pdf"], ["x.pdf", "y.pdf", "z.pdf"]),
    ),
}


@pytest.mark.parametrize("row", list(AC7_ROWS), ids=list(AC7_ROWS))
def test_ac7_reconcile(core, row):
    (on_disk, hashes, stored, skipped), expected = AC7_ROWS[row]
    assert core.reconcile(on_disk, hashes, stored, skipped) == expected


# ---------------------------------------------------------------- edge cases


def test_edge_cut_at_space_must_leave_more_than_the_overlap(core):
    # Space at index 150: cutting there leaves 150 characters, not more, so cut hard.
    hard = _non_space(150) + " " + _non_space(2000, offset=3)
    assert core.chunk_pages([hard])[0] == (1, hard[:1500])
    # Space at index 151: cutting there leaves 151 characters, so cut at the space.
    soft = _non_space(151) + " " + _non_space(2000, offset=3)
    assert core.chunk_pages([soft])[0] == (1, soft[:151])


def test_edge_characters_not_bytes(core):
    page = "漢" * 1501
    result = core.chunk_pages([page])
    assert [len(text) for _, text in result][0] == 1500
    assert len(result) == 2


def test_edge_reconcile_never_deletes_a_name_on_disk(core):
    on_disk = ["changing.pdf", "stable.pdf", "same.pdf"]
    hashes = {"stable.pdf": "new", "same.pdf": "h"}
    stored = {"changing.pdf": "old", "stable.pdf": "old", "same.pdf": "h", "gone.pdf": "h"}
    to_embed, to_delete = core.reconcile(on_disk, hashes, stored, [])
    assert to_delete == ["gone.pdf"]
    assert to_embed == ["stable.pdf"]


def test_edge_empty_page_still_counted(core):
    assert core.chunk_pages(["x", "\x00 \n", "", "y"]) == [(1, "x"), (4, "y")]
