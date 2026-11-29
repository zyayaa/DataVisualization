"""Static tests for item 003/06: what `README.md` says about running the agent with the knowledge server.

README statements are matched per section (the text between two Markdown
headings), case-insensitively, with backticks dropped and whitespace collapsed,
as in `tests/test_readme.py` and `tests/test_knowledge_readme.py`, so a reflow
of the README does not break them. Each test names its criterion (ACn) or edge case.
The README edge cases of epics 001 and 002 stay in those two files, unchanged.
"""

import re

import pytest

_HEADING = re.compile(r"^#{1,6}\s", re.MULTILINE)
_NEGATION = r"(?:\bno\b|\bnot\b|\bnever\b|n't\b|\bwithout\b|\bnor\b)"


@pytest.fixture(scope="module")
def readme(repo_root) -> str:
    path = repo_root / "README.md"
    assert path.is_file(), "README.md does not exist"
    return path.read_text(encoding="utf-8")


@pytest.fixture(scope="module")
def sections(readme) -> list[str]:
    """README sections, lowercased, backticks dropped, whitespace collapsed."""
    return [" ".join(part.replace("`", "").lower().split()) for part in _HEADING.split(readme)]


def _missing_in_best_section(sections, patterns: dict[str, str]) -> list[str]:
    """[] when one section matches every pattern; else the statements missing from the closest section."""
    best = None
    for section in sections:
        missing = [label for label, p in patterns.items() if not re.search(p, section)]
        if best is None or len(missing) < len(best):
            best = missing
    return best if best is not None else list(patterns)


def _near(a: str, b: str, gap: int = 150) -> str:
    """`a` and `b` within `gap` characters of each other, in either order."""
    return rf"(?:{a}).{{0,{gap}}}?(?:{b})|(?:{b}).{{0,{gap}}}?(?:{a})"


# ---------------------------------------------------------------- AC1


def test_ac1_readme_says_how_to_run_the_agent(sections):
    """AC1: one section says to run the agent with `uv run python src/main.py` from the repository root,
    with the stack started by `docker compose up -d`."""
    missing = _missing_in_best_section(
        sections,
        {
            "uv run python src/main.py": r"\buv run python (?:\./)?src/main\.py\b",
            "from the repository root": r"\b(?:repository|repo|project) root\b|\broot of the (?:repository|repo|project)\b",
            "docker compose up -d": r"\bdocker compose up -d\b",
        },
    )
    assert missing == [], f"no README section holds all of AC1; the closest one lacks: {missing}"


# ---------------------------------------------------------------- AC2


def test_ac2_readme_names_the_two_optional_variables_and_where_each_is_read(sections):
    """AC2: one section names `KNOWLEDGE_MCP_URL` (default `http://127.0.0.1:8765/mcp`) and `LITELLM_BASE_URL`
    (default `http://localhost:4000/v1`), says both are optional, and says `KNOWLEDGE_MCP_URL` is read by the
    agent on the host while `KNOWLEDGE_EMBEDDINGS_URL` is read in the `knowledge` container."""
    knowledge_container = (
        r"\bknowledge(?:'s)? (?:service(?:'s)? )?container\b|\bcontainer (?:of|for) (?:the )?knowledge\b"
    )
    missing = _missing_in_best_section(
        sections,
        {
            "KNOWLEDGE_MCP_URL with default http://127.0.0.1:8765/mcp": _near(
                r"\bknowledge_mcp_url\b", r"http://127\.0\.0\.1:8765/mcp\b", 120
            ),
            "LITELLM_BASE_URL with default http://localhost:4000/v1": _near(
                r"\blitellm_base_url\b", r"http://localhost:4000/v1\b", 120
            ),
            "the defaults are called defaults": r"\bdefault",
            "both are optional": r"\boptional\b",
            "KNOWLEDGE_MCP_URL is read on the host": _near(r"\bknowledge_mcp_url\b", r"\bhost\b"),
            "it is read by the agent": _near(r"\bknowledge_mcp_url\b", r"\bagent\b"),
            "KNOWLEDGE_EMBEDDINGS_URL is read in the knowledge container": _near(
                r"\bknowledge_embeddings_url\b", knowledge_container
            ),
        },
    )
    assert missing == [], f"no README section holds all of AC2; the closest one lacks: {missing}"


# ---------------------------------------------------------------- AC3


def test_ac3_readme_says_what_happens_when_the_knowledge_server_is_down(sections):
    """AC3: one section says that when the knowledge server cannot be reached at startup, the agent prints
    a warning that names the URL and runs without the knowledge tools."""
    unreachable = (
        r"\b(?:cannot|can't|can not|could not|couldn't|not|un)\s?(?:be )?reach\w*"
        r"|\bis (?:down|stopped|not running)\b"
    )
    startup = r"\bstart ?-?up\b|\bat start\b|\bon start\b|\bwhen (?:the agent|it) starts\b"
    missing = _missing_in_best_section(
        sections,
        {
            "the knowledge server": r"\bknowledge (?:mcp )?server\b",
            "cannot be reached": unreachable,
            "at startup": startup,
            "a warning that names the URL": _near(r"\bwarn", r"\burl\b|\bknowledge_mcp_url\b|https?://"),
            "runs without the knowledge tools": r"\b(?:runs?|running|continues?|carries on|goes on|works)\b"
            r".{0,40}?\bwithout\b.{0,20}?\bknowledge tools\b",
        },
    )
    assert missing == [], f"no README section holds all of AC3; the closest one lacks: {missing}"


# ---------------------------------------------------------------- AC4


def test_ac4_readme_says_knowledge_results_are_sent_to_anthropic(sections):
    """AC4: one section says the text of the PDF chunks `search` finds, and the file names `list` returns,
    are sent to Anthropic through the proxy."""
    missing = _missing_in_best_section(
        sections,
        {
            "the text of the PDF chunks": _near(r"\btext\b", r"\bchunks?\b", 80),
            "PDF": r"\bpdfs?\b",
            "search finds them": r"\bsearch\b",
            "the file names list returns": _near(r"\bfile ?names?\b|\bfile_name\b", r"\blist\b", 80),
            "sent to Anthropic": r"\b(?:sent|sends?|go(?:es)?|pass(?:es|ed)?|forward\w*|reach\w*)\b"
            r".{0,80}?\banthropic\b",
            "through the proxy": r"\bproxy\b|\blitellm\b",
        },
    )
    assert missing == [], f"no README section holds all of AC4; the closest one lacks: {missing}"


# ---------------------------------------------------------------- edge case


def test_edge_readme_checks_once_at_startup_reports_later_failures_never_promises_reconnect(readme, sections):
    """Edge case: the README says the server is checked once, at startup, and that a call that fails later
    is reported to the developer, without promising a reconnect."""
    missing = _missing_in_best_section(
        sections,
        {
            "checked once, at startup": _near(r"\bonce\b", r"\bstart ?-?up\b|\bat start\b|\bwhen (?:the agent|it) starts\b", 60),
            "a call that fails later": _near(r"\bfail\w*|\berror\w*", r"\blater\b|\bafterwards\b|\bduring the run\b|\bmid-run\b", 80),
            "is reported to the developer": _near(r"\bfail\w*|\berror\w*", r"\bdeveloper\b"),
        },
    )
    assert missing == [], f"no README section holds the startup-only check; the closest one lacks: {missing}"
    text = " ".join(readme.replace("`", "").lower().split())
    promises = [
        text[max(0, m.start() - 60) : m.end() + 20]
        for m in re.finditer(r"\b(?:re-?connect\w*|retr(?:y|ies|ied|ying))\b", text)
        if not re.search(_NEGATION, text[max(0, m.start() - 60) : m.start()])
    ]
    assert promises == [], f"the README promises a reconnect or retry: {promises}"
