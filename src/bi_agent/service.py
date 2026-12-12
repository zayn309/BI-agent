"""Public entry point: ask(question, history) -> AnswerResult.

The app talks to the agent only through here.

    result = ask("Revenue by region in 2026?")
    result.answer, result.sql, result.df

    for event in ask_stream("Revenue by region in 2026?"):
        if isinstance(event, StepEvent):     # a node started or finished
            print(event.status, event.label)
        else:                                # the AnswerResult, always last
            print(event.answer)
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Literal

import pandas as pd

from bi_agent.agent.graph import get_graph
from bi_agent.agent.nodes import STEP_LABELS
from bi_agent.agent.state import Turn


@dataclass
class StepEvent:
    node: str
    label: str                       # human text, e.g. "Querying the database"
    status: Literal["start", "end"]


@dataclass
class AnswerResult:
    answer: str
    route: str = ""
    question: str = ""               # standalone version of the question
    sql: str | None = None           # the SQL that ran (after the guard)
    df: pd.DataFrame | None = None
    truncated: bool = False
    warnings: list[str] = field(default_factory=list)

    def as_turn(self, user_question: str) -> Turn:
        return {"question": user_question, "sql": self.sql, "answer": self.answer}


def ask_stream(question: str, history: list[Turn] | None = None) -> Iterator[StepEvent | AnswerResult]:
    """Run the graph, yielding a StepEvent as each node starts and ends, then the AnswerResult."""
    state = {"user_question": question, "history": history or []}
    final: dict = {}
    for mode, data in get_graph().stream(state, stream_mode=["tasks", "values"]):
        if mode == "values":
            final = data
        else:
            status = "end" if "result" in data else "start"
            yield StepEvent(data["name"], STEP_LABELS.get(data["name"], data["name"]), status)
    yield AnswerResult(
        answer=final.get("answer") or "Sorry, I couldn't produce an answer.",
        route=final.get("route", ""),
        question=final.get("question", question),
        sql=final.get("safe_sql"),
        df=final.get("df"),
        truncated=final.get("truncated", False),
        warnings=final.get("warnings") or [],
    )


def ask(question: str, history: list[Turn] | None = None) -> AnswerResult:
    """Run the graph to the end and return the answer."""
    *_, result = ask_stream(question, history)
    return result
