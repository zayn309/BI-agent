"""AgentState TypedDict shared across graph nodes.

One question flows through the graph and each node fills in its part:

    orchestrator -> route, question
    metadata     -> catalog
    sql_agent    -> sql, explanation, kind  (after an error: fixes the SQL, attempts + 1)
    guard        -> safe_sql          (or error)
    execute      -> df, truncated     (or error)
    verify       -> warnings, facts
    interpreter  -> answer

Every field except user_question and history is optional: a node only sets
the fields it owns, and LangGraph merges them into the state.
"""

from typing import Literal, TypedDict

import pandas as pd


class Turn(TypedDict):
    """One earlier question and answer in the chat, used to resolve follow-ups."""
    question: str
    sql: str | None
    answer: str


class AgentState(TypedDict, total=False):
    # Input
    user_question: str           # exactly what the user typed
    history: list[Turn]          # earlier turns, oldest first

    # Routing
    # data: query the database; history: answer from earlier turns, no new query;
    # chat: just reply ("hi"); clarify: ask back ("show me the numbers" -> which numbers?)
    route: Literal["data", "history", "chat", "clarify"]
    question: str                # standalone version, e.g. "and in 2025?" -> "Revenue by region in 2025?"

    # Metadata
    catalog: str                 # schema + docs text for the SQL agent (full catalog for now)

    # SQL
    sql: str                    # as the LLM wrote it
    explanation: str             # the LLM's one-line description of the query
    kind: Literal["normal", "breakdown"]  # breakdown: result follows the analysis.py contract
    safe_sql: str                # after the guard (LIMIT enforced); this is what runs
    error: str | None            # guard or database error, fed to repair; None when fixed
    attempts: int                # SQL fix attempts so far (max config.MAX_REPAIR_ATTEMPTS)

    # Result
    df: pd.DataFrame | None
    truncated: bool              # more rows than MAX_ROWS existed; the result is cut
    warnings: list[str]          # from verify, e.g. "result is empty"
    facts: list[str]             # from verify, breakdowns only: dimensions ranked by unevenness

    # Output
    answer: str                  # final text shown to the user
