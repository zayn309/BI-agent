"""Route decision (data / history / chat / clarify) and follow-up question rewrite.

The first node of the graph. One fast LLM call decides how to handle the
message and rewrites follow-ups to stand alone:

    "and in 2024?"  ->  route=data, question="Total sales revenue by category in 2024?"
    "hi"            ->  route=chat, answer="Hello! How can I help ...?"
"""

from functools import lru_cache

from bi_agent import config
from bi_agent.agent import prompts as P
from bi_agent.agent.state import AgentState
from bi_agent.catalog.metadata import load_docs
from bi_agent.llm import generate_json


@lru_cache(maxsize=1)
def _system() -> str:
    return P.orchestrator_system(load_docs())


def orchestrator(state: AgentState) -> dict:
    """LLM (fast): pick the route and rewrite the question to stand alone."""
    decision = generate_json(
        P.orchestrator_prompt(state["user_question"], state.get("history")),
        P.RouteDecision, system=_system(), model=config.LLM_MODEL_FAST,
    )
    out = {"route": decision.route, "question": decision.question or state["user_question"],
           "attempts": 0, "error": None}
    if decision.route in ("chat", "clarify"):
        out["answer"] = decision.reply  # these routes end here, with this reply
    return out


def route_after_orchestrator(state: AgentState) -> str:
    """data -> metadata, history -> interpreter, chat / clarify -> end."""
    return {"data": "metadata", "history": "interpreter"}.get(state["route"], "end")
