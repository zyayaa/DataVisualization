"""Static tests for item 002/05: the `search` stack module and the README's knowledge sections.

README statements are matched per section (the text between two Markdown
headings), case-insensitively, with backticks dropped and whitespace collapsed,
as in epic 001's `tests/test_readme.py`. The stack module is run under pytest
without `STACK_TESTS`. Nothing touches Docker or `.env`.
Each test names its criterion (ACn) or edge case.
"""

import os
import re
import subprocess
import sys
import xml.etree.ElementTree as ET

import pytest

_HEADING = re.compile(r"^#{1,6}\s", re.MULTILINE)
STACK_KNOWLEDGE_SEARCH_TESTS = {
    "test_mcp_offers_search_and_list",
    "test_search_finds_the_page_of_a_phrase",
    "test_search_rejects_bad_arguments",
    "test_search_during_embedding_outage_is_a_tool_error",
}
SERVICES = ("litellm", "db", "sandbox", "vectordb", "knowledge")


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


# ---------------------------------------------------------------- AC1


def test_ac1_stack_knowledge_search_tests_are_skipped_without_stack_tests(repo_root, tmp_path):
    """AC1: without `STACK_TESTS`, `tests/stack/test_knowledge_search.py` exits 0, runs nothing, and skips the four contract tests."""
    module = "tests/stack/test_knowledge_search.py"
    assert (repo_root / module).is_file(), f"{module} does not exist"
    env = {k: v for k, v in os.environ.items() if k != "STACK_TESTS"}
    report = tmp_path / "report.xml"
    result = subprocess.run(
        [sys.executable, "-m", "pytest", "-p", "no:cacheprovider", f"--junitxml={report}", module],
        check=False,
        cwd=repo_root,
        env=env,
        capture_output=True,
        text=True,
        timeout=300,
    )
    assert result.returncode == 0, f"pytest exited {result.returncode}"
    outcomes = {}
    for case in ET.parse(report).getroot().iter("testcase"):
        children = {child.tag for child in case}
        outcomes[case.get("name")] = "skipped" if "skipped" in children else "ran"
    ran = sorted(name for name, outcome in outcomes.items() if outcome != "skipped")
    assert ran == [], f"tests that ran without STACK_TESTS: {ran}"
    missing = sorted(STACK_KNOWLEDGE_SEARCH_TESTS - {n for n, o in outcomes.items() if o == "skipped"})
    assert missing == [], f"contract tests not reported as skipped: {missing}"


# ---------------------------------------------------------------- AC2


def test_ac2_readme_knowledge_section_ollama_pdfs_url_logs(sections):
    """AC2: one section says the model must already be pulled on Ollama at 11435 (`ollama pull nomic-embed-text`),
    the stack never pulls it, PDFs go into `knowledge/pdfs/`, and gives the MCP URL and `docker compose logs knowledge`."""
    missing = _missing_in_best_section(
        sections,
        {
            "Ollama at port 11435": r"ollama.{0,200}?\b11435\b|\b11435\b.{0,200}?ollama",
            "ollama pull nomic-embed-text": r"ollama pull nomic-embed-text\b",
            "the model must already be pulled": r"\balready\b.{0,60}?\bpull|\bpull\w*.{0,60}?\b(?:already|beforehand|before|first)\b",
            "the stack never pulls it": r"\b(?:never|not|doesn't|does not|won't|will not)\b.{0,40}?\bpull",
            "drop PDFs into knowledge/pdfs/": r"\b(?:drop|copy|put|place|add|save|move)\w*\b.{0,80}?knowledge/pdfs\b",
            "http://127.0.0.1:8765/mcp": r"http://127\.0\.0\.1:8765/mcp\b",
            "docker compose logs knowledge": r"docker compose logs (?:-f )?knowledge\b",
        },
    )
    assert missing == [], f"no README section holds all of AC2; the closest one lacks: {missing}"


# ---------------------------------------------------------------- AC3


def test_ac3_readme_knowledge_password_and_volume(sections):
    """AC3: one section names `KNOWLEDGE_DB_PASSWORD`, says `knowledge_pgdata` holds the PDF chunks and `docker compose down -v` deletes it."""
    missing = _missing_in_best_section(
        sections,
        {
            "KNOWLEDGE_DB_PASSWORD": r"\bknowledge_db_password\b",
            "the volume knowledge_pgdata": r"\bknowledge_pgdata\b",
            "it holds the PDF chunks": r"\bpdf.{0,60}?\bchunk|\bchunk\w*.{0,60}?\bpdf",
            "docker compose down -v deletes it": r"docker compose down -v\b.{0,60}?\b(?:delet|remov|eras|wip|destroy)"
            r"|\b(?:delet|remov|eras|wip|destroy)\w*.{0,60}?docker compose down -v\b",
        },
    )
    assert missing == [], f"no README section holds all of AC3; the closest one lacks: {missing}"


# ---------------------------------------------------------------- AC4


def test_ac4_readme_no_auth_loopback_no_ocr_docker_desktop_macos(sections):
    """AC4: one section says the MCP server has no authentication and is reachable from this machine only,
    PDFs without a text layer are skipped (no OCR), and the stack is set up for Docker Desktop on macOS."""
    local = r"(?:this machine|this computer|this host|loopback|127\.0\.0\.1|localhost)"
    missing = _missing_in_best_section(
        sections,
        {
            "the MCP server": r"\bmcp\b",
            "no authentication": r"\b(?:no|without|not)\b.{0,30}?\bauth|\bunauthenticated\b",
            "reachable from this machine only": rf"\bonly\b.{{0,60}}?{local}|{local}.{{0,60}}?\bonly\b",
            "PDFs without a text layer are skipped": r"\btext layer\b.{0,80}?\bskip|\bskip\w*.{0,80}?\btext layer\b",
            "no OCR": r"\b(?:no|not|never|without)\b.{0,30}?\bocr\b",
            "Docker Desktop on macOS": r"docker desktop.{0,60}?\bmac ?os\b|\bmac ?os\b.{0,60}?docker desktop",
        },
    )
    assert missing == [], f"no README section holds all of AC4; the closest one lacks: {missing}"


# ---------------------------------------------------------------- edge case


def test_edge_readme_opening_line_names_five_services(readme):
    """Edge case: the README's opening line, which said the stack runs three services, now names all five."""
    lines = [line.strip() for line in readme.splitlines() if line.strip() and not line.lstrip().startswith("#")]
    assert lines, "README has no opening line"
    opening = lines[0].replace("`", "").lower()
    absent = [name for name in SERVICES if not re.search(rf"(?<![\w-]){name}(?![\w-])", opening)]
    assert absent == [], f"the README's opening line does not name the services {absent}"
    assert not re.search(r"\bthree services\b", opening), "the README's opening line still says three services"
