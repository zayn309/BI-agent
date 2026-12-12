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

import logging
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Literal

import pandas as pd

from bi_agent.agent.graph import get_graph
from bi_agent.agent.nodes import STEP_LABELS
from bi_agent.agent.state import Turn

log = logging.getLogger(__name__)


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
    kind: str = "normal"             # "breakdown" when the result follows the analysis.py contract
    facts: list[str] = field(default_factory=list)

    def as_turn(self, user_question: str) -> Turn:
        return {"question": user_question, "sql": self.sql, "answer": self.answer}


def ask_stream(question: str, history: list[Turn] | None = None) -> Iterator[StepEvent | AnswerResult]:
    """Run the graph, yielding a StepEvent as each node starts and ends, then the AnswerResult."""
    state = {"user_question": question, "history": history or []}
    final: dict = {}
    t0 = started = time.perf_counter()
    log.info("QUESTION %r (history: %d turns)", question, len(history or []))
    for mode, data in get_graph().stream(state, stream_mode=["tasks", "values"]):
        if mode == "values":
            final = data
            continue
        node = data["name"]
        if "result" not in data:
            started = time.perf_counter()
            yield StepEvent(node, STEP_LABELS.get(node, node), "start")
            continue
        _log_step(node, time.perf_counter() - started, dict(data["result"] or {}))
        yield StepEvent(node, STEP_LABELS.get(node, node), "end")
    log.info("DONE in %.1fs: route=%s, attempts=%s, rows=%s",
             time.perf_counter() - t0, final.get("route"), final.get("attempts", 0),
             None if final.get("df") is None else len(final["df"]))
    yield AnswerResult(
        answer=final.get("answer") or "Sorry, I couldn't produce an answer.",
        route=final.get("route", ""),
        question=final.get("question", question),
        sql=final.get("safe_sql"),
        df=final.get("df"),
        truncated=final.get("truncated", False),
        warnings=final.get("warnings") or [],
        kind=final.get("kind") or "normal",
        facts=final.get("facts") or [],
    )


def _log_step(node: str, secs: float, out: dict) -> None:
    """One log line per finished node, with what matters for debugging it."""
    detail = ""
    if out.get("error"):
        detail = f"ERROR {out['error']}"
    elif node == "orchestrator":
        detail = f"route={out.get('route')} question={out.get('question')!r}"
    elif node == "sql_agent":
        detail = f"attempt={out.get('attempts', 0)} kind={out.get('kind')} sql={' '.join(str(out.get('sql')).split())}"
    elif node == "execute":
        detail = f"rows={len(out['df']) if out.get('df') is not None else 0} truncated={out.get('truncated')}"
    elif node == "verify" and (out.get("warnings") or out.get("facts")):
        detail = f"warnings={out.get('warnings')} facts={out.get('facts')}"
    log.info("  %-12s %6.1fs  %s", node, secs, detail)


def ask(question: str, history: list[Turn] | None = None) -> AnswerResult:
    """Run the graph to the end and return the answer."""
    *_, result = ask_stream(question, history)
    return result
