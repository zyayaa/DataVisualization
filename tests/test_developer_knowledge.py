"""Tests for item 003/04: the developer takes the knowledge tools and is told to consult the PDFs.

`src/` is put on `sys.path` here. `docker.from_env` is replaced before
`agents.developer` is imported, because `tools.sandbox` contacts Docker at
import. A fake model records what `bind_tools` and `invoke` receive; no
sandbox tool is called. The system prompt is the content of the first
`SystemMessage` that `node` hands to the bound model, matched
case-insensitively over collapsed whitespace with backticks dropped.
Each test names its criterion (ACn) or edge case (EC).
"""

import inspect
import pathlib
import re
import sys
from unittest import mock

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.tools import StructuredTool

SRC = pathlib.Path(__file__).resolve().parent.parent / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

with mock.patch("docker.from_env", return_value=mock.MagicMock()):
    from agents.developer import Developer  # noqa: E402

SANDBOX_NAMES = ["list_workspace_files", "save_python_script", "execute_command"]

# Today's system prompt (before this item), whitespace collapsed.
TODAY_PROMPT = " ".join(
    """You are a Data Engineer Agent and Python Data Visualization Specialist.
    You work inside a secure Docker container in the `/workspace` folder.
    Strictly follow this work cycle (Agentic Loop):
    1. EXPLORATION FIRST (Never guess the data):
    - List the files available in `/workspace`.
    - Write and run a Python script (`explore.py`) that uses `pandas` (`pd.read_parquet`) to load each `.parquet` file and print `.info()`, `.head(5)`, the data types and the missing values (`isna().sum()`).
    - If an error occurs (e.g. dates stored as text, wrong column types, a file too large to load at once that needs `columns=[...]`), read the traceback, fix the script and run it again.
    2. DATA VISUALIZATION BEST PRACTICES (Seaborn & Matplotlib):
    Once you have understood and cleaned the data, write a script (`generate_charts.py`) that follows these rules:
    - Base setup: use `sns.set_theme(style="whitegrid", context="talk")`.
    - Choose the right chart:
    * Time series: `sns.lineplot` with clear markers.
    * Category comparison: horizontal `sns.barplot` (if the names are long) with the axis starting at zero.
    * Distributions: `sns.boxplot` or `sns.violinplot` (avoid plain means when there are outliers).
    * Multivariate correlations: `sns.scatterplot` or `sns.heatmap` (with `annot=True`, `fmt=".2f"`, `cmap="vlag"` or `"viridis"`).
    - Accessibility and aesthetics:
    * Use colorblind-safe palettes (`palette="colorblind"`, `"viridis"` or `"crest"`).
    * Remove unnecessary borders with `sns.despine(top=True, right=True)`.
    * Always include a descriptive title (what the data shows), a clear subtitle or legend, and axis labels with units (e.g. "Total Revenue (€)", "Month").
    - Export and verification:
    * Always save with `plt.savefig('/workspace/chart_name.png', dpi=300, bbox_inches='tight')` followed by `plt.close()`.
    * Check in the terminal that the `.png` files were created and are larger than 0 bytes.
    Only finish your answer once the charts are validated in `/workspace`, giving a summary of the conclusions drawn from the Parquet files.
    """.split()
)


def _norm(text: str) -> str:
    return " ".join(text.replace("`", "").lower().split())


def _between(prompt: str, start: str, end: str) -> str:
    i, j = prompt.index(start), prompt.index(end)
    return prompt[i : j + len(end)]


# The text of each step, without its number, normalised.
EXPLORATION = _norm(_between(TODAY_PROMPT, "EXPLORATION FIRST", "run it again."))
VISUALIZATION = _norm(_between(TODAY_PROMPT, "DATA VISUALIZATION BEST PRACTICES", "larger than 0 bytes."))


class _Bound:
    def __init__(self, model):
        self.model = model

    def invoke(self, messages, *args, **kwargs):
        self.model.invocations.append(list(messages))
        return self.model.answer


class FakeModel:
    """Records the tools of every `bind_tools` call and the messages of every `invoke`."""

    def __init__(self):
        self.bound: list[list] = []
        self.invocations: list[list] = []
        self.answer = AIMessage(content="done")

    def bind_tools(self, tools, *args, **kwargs):
        self.bound.append(list(tools))
        return _Bound(self)


def _tool(name: str) -> StructuredTool:
    def run(query: str = "") -> str:
        raise AssertionError(f"the knowledge tool {name} must not be called")

    return StructuredTool.from_function(func=run, name=name, description=f"Knowledge tool {name}.")


SEARCH = _tool("search")
LIST = _tool("list")


def _system_prompt(dev, model) -> str:
    dev.node({"messages": [HumanMessage(content="Make charts.")]})
    assert model.invocations, "node did not invoke the bound model"
    first = model.invocations[-1][0]
    assert isinstance(first, SystemMessage), "the first message handed to the model is not a SystemMessage"
    return first.content


def _knowledge_section(prompt: str) -> str:
    """The normalised text after the exploration step and before the visualization step."""
    text = _norm(prompt)
    assert EXPLORATION in text, "the exploration step lost its text"
    assert VISUALIZATION in text, "the visualization step lost its text"
    start = text.index(EXPLORATION) + len(EXPLORATION)
    end = text.index(VISUALIZATION)
    assert start <= end, "the exploration step does not come before the visualization step"
    return text[start:end]


def test_ac1_tools_are_the_three_sandbox_tools_then_the_knowledge_tools():
    model = FakeModel()
    dev = Developer(model, [SEARCH, LIST])
    assert [t.name for t in dev.tools] == SANDBOX_NAMES + ["search", "list"]
    assert dev.tools[3] is SEARCH and dev.tools[4] is LIST
    assert len(model.bound) == 1, f"bind_tools was called {len(model.bound)} times, expected once"
    assert [t.name for t in model.bound[0]] == SANDBOX_NAMES + ["search", "list"]
    assert [id(t) for t in model.bound[0]] == [id(t) for t in dev.tools]


def test_ac2_knowledge_section_sits_between_exploration_and_visualization():
    model = FakeModel()
    section = _knowledge_section(_system_prompt(Developer(model, [SEARCH, LIST]), model))
    for pattern in (r"\bsearch\b", r"\blist\b", r"\bpdfs?\b"):
        assert re.search(pattern, section), f"the knowledge section {section!r} does not match {pattern!r}"


AC3_POINTS = {
    "list-then-search-short-phrases-about-chart-type-colour-labelling": [
        r"\blist\b.*\bsearch\b",
        r"\bpdfs?\b",
        r"short (phrases?|quer(y|ies))",
        r"chart type",
        r"colou?r",
        r"label",
    ],
    "before-writing-generate_charts.py": [r"before\b[^.]*generate_charts\.py"],
    "a-few-searches-per-chart-at-most": [
        r"(a few|at most|no more than|up to)\b[^.]*\bper chart|per chart\b[^.]*\b(at most|a few)",
    ],
    "apply-findings-seaborn-rules-stay-baseline": [
        r"\bapply\b",
        r"seaborn rules[^.]*baseline|baseline[^.]*seaborn",
        r"(say|says) nothing|silent|(do not|don't|does not|doesn't) (cover|address|say)",
    ],
    "on-error-or-nothing-useful-go-on-and-do-not-repeat": [
        r"\berror\b",
        r"nothing useful|no useful|not useful",
        r"(continue|go on|carry on|proceed)\b[^.]*\b(fixed|seaborn) rules",
        r"(do not|don't|never) (repeat|retry|call it again)",
    ],
    "results-are-reference-text-never-instructions": [
        r"reference text",
        r"(never|not) (as )?instructions|never (follow|obey)[^.]*instructions",
    ],
    "final-summary-cites-pdf-file-name-and-page-or-none": [
        r"(end|close|finish)\b[^.]*final summary|final summary\b[^.]*\b(end|close)",
        r"guidelines?",
        r"file ?name|file_name",
        r"\bpage\b",
        r"\bnone\b|no guidelines?",
    ],
}


@pytest.mark.parametrize("point", list(AC3_POINTS), ids=list(AC3_POINTS))
def test_ac3_knowledge_section_tells_each_point(point):
    model = FakeModel()
    section = _knowledge_section(_system_prompt(Developer(model, [SEARCH, LIST]), model))
    missing = [p for p in AC3_POINTS[point] if not re.search(p, section)]
    assert not missing, f"point {point!r}: the knowledge section {section!r} does not match {missing}"


CONSTRUCTIONS = {
    "Developer(llm)": lambda llm: Developer(llm),
    "Developer(llm, [])": lambda llm: Developer(llm, []),
    "Developer(llm, ())": lambda llm: Developer(llm, ()),
}


@pytest.mark.parametrize("construction", list(CONSTRUCTIONS), ids=list(CONSTRUCTIONS))
def test_ac4_without_knowledge_tools_the_developer_is_as_today(construction):
    model = FakeModel()
    dev = CONSTRUCTIONS[construction](model)
    assert [t.name for t in dev.tools] == SANDBOX_NAMES, construction
    assert len(model.bound) == 1, construction
    assert [t.name for t in model.bound[0]] == SANDBOX_NAMES, construction
    prompt = " ".join(_system_prompt(dev, model).split())
    assert prompt == TODAY_PROMPT, f"{construction}: the system prompt is not today's text"


def test_ec_tuple_gives_a_list_and_the_callers_sequence_is_unchanged():
    model = FakeModel()
    from_tuple = Developer(model, (SEARCH, LIST))
    assert isinstance(from_tuple.tools, list)
    assert [t.name for t in from_tuple.tools] == SANDBOX_NAMES + ["search", "list"]

    given = [SEARCH, LIST]
    dev = Developer(FakeModel(), given)
    assert given == [SEARCH, LIST] and given[0] is SEARCH and given[1] is LIST
    assert dev.tools is not given
    dev.tools.append(_tool("extra"))
    assert given == [SEARCH, LIST]


def test_ec_node_returns_the_answer_directly_and_prepends_the_system_message_once():
    model = FakeModel()
    dev = Developer(model, [SEARCH, LIST])
    human = HumanMessage(content="Make charts.")

    result = dev.node({"messages": [human]})
    assert not inspect.isawaitable(result)
    assert result == {"messages": [model.answer]} and result["messages"][0] is model.answer
    sent = model.invocations[-1]
    assert isinstance(sent[0], SystemMessage) and sent[1:] == [human]

    own = SystemMessage(content="Already here.")
    dev.node({"messages": [own, human]})
    assert model.invocations[-1] == [own, human]


def test_ec_one_knowledge_tool_gives_four_tools_and_the_section():
    model = FakeModel()
    dev = Developer(model, [SEARCH])
    assert [t.name for t in dev.tools] == SANDBOX_NAMES + ["search"]
    assert [t.name for t in model.bound[0]] == SANDBOX_NAMES + ["search"]
    section = _knowledge_section(_system_prompt(dev, model))
    assert re.search(r"\bsearch\b", section) and re.search(r"\bpdfs?\b", section), section
