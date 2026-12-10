import asyncio
import os

from dotenv import load_dotenv
load_dotenv()

import sys

from langchain_openai import ChatOpenAI
from opentelemetry import trace
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from pydantic import SecretStr

from agents.developer import Developer
from agents.reviewer import Reviewer

from langgraph.prebuilt import ToolNode
from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from langgraph.constants import START
from langgraph.graph import StateGraph
from agents.agentstate import AgentState
from tools.knowledge import load_knowledge_tools

litellmUrl = os.getenv("LITELLM_BASE_URL") or "http://localhost:4000/v1"
knowledgeMcpUrl = os.getenv("KNOWLEDGE_MCP_URL") or "http://127.0.0.1:8765/mcp"
litellmMasterKey = os.getenv("LITELLM_MASTER_KEY")

if not litellmMasterKey:
    raise ValueError("Environment variable LITELLM_MASTER_KEY not set")

maxRoundsRaw = os.getenv("REVIEWER_MAX_ROUNDS")
try:
    maxRounds = int(maxRoundsRaw) if maxRoundsRaw else 3
except ValueError:
    maxRounds = 0
if maxRounds < 1:
    raise ValueError(f"Environment variable REVIEWER_MAX_ROUNDS must be a positive integer, got {maxRoundsRaw!r}")

AGENT_NAME = "data-visualization-agent"

# Traces go to Lens only when an OTLP endpoint is configured; LangSmith's OTel mode reuses this provider.
if os.getenv("OTEL_EXPORTER_OTLP_TRACES_ENDPOINT"):
    tracerProvider = TracerProvider()
    tracerProvider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter()))
    trace.set_tracer_provider(tracerProvider)
tracer = trace.get_tracer(AGENT_NAME)

# The root agent span covers the whole run, including loading the knowledge tools.
@tracer.start_as_current_span(
    f"invoke_agent {AGENT_NAME}",
    attributes={"gen_ai.operation.name": "invoke_agent", "gen_ai.agent.name": AGENT_NAME},
)
async def main() -> None:
    llm = ChatOpenAI(
            model="haiku",
            base_url=litellmUrl,
            api_key=SecretStr(litellmMasterKey),
            max_retries=2
        )

    knowledge_tools = await load_knowledge_tools(knowledgeMcpUrl)

    developerAgent = Developer(llm, knowledge_tools)
    reviewerAgent = Reviewer(llm, maxRounds)

    # ty cannot match a TypedDict to LangGraph's StateLike protocol; pyright and mypy accept it
    graph_builder = StateGraph(AgentState)  # ty: ignore[invalid-argument-type]
    graph_builder.add_node("developer", developerAgent.node)
    graph_builder.add_node("developer_tools", ToolNode(developerAgent.tools))
    graph_builder.add_node("reviewer", reviewerAgent.node)

    graph_builder.add_edge(START, "developer")
    graph_builder.add_conditional_edges("developer", developerAgent.next)
    graph_builder.add_edge("developer_tools", "developer")
    graph_builder.add_conditional_edges("reviewer", reviewerAgent.next)

    graph = graph_builder.compile()

    # An optional command-line request replaces the default one (used for short runs).
    request = " ".join(sys.argv[1:]) or (
        "Explore all .parquet files in /workspace folder. "
        "Focus only on \"Vila Nova de Famalicao\" data. "
        "Identify the principal trends and anomalies. "
        "Use Seaborn library to generate the charts of the most important findings. "
        "Generate one Heatmap for categoric data. "
        "Generate one Treemap for nested data. "
        "Generate one Scatterplot with correlation analysis. "
        "Generate one line chart to temporal evolution. "
    )

    humanMessage = HumanMessage(content=request)
    config = RunnableConfig(recursion_limit=500)

    printed = 0
    async for event in graph.astream(
            AgentState(messages=[humanMessage], approved=False, attempts=0),
            config=config,
            stream_mode="values",
    ):
        for message in event["messages"][printed:]:
            message.pretty_print()
        printed = len(event["messages"])


if __name__ == "__main__":
    asyncio.run(main())
