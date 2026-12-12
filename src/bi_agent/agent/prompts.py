"""Prompt templates: routing, follow-up rewrite, SQL generation, repair, interpretation.

Three LLM roles, each with a system prompt (fixed rules) and a builder for the
user prompt (this question's details). Response models for the structured
replies live here too, next to the prompt that asks for them.

    orchestrator  orchestrator_system(docs) + orchestrator_prompt(...) -> RouteDecision
    sql_agent     sql_system(catalog) + sql_prompt(...)          -> SqlDraft
                  sql_system(catalog) + fix_prompt(...)          -> SqlDraft
    interpreter   INTERPRETER_SYSTEM  + interpreter_prompt(...)  -> text
                  INTERPRETER_SYSTEM  + history_prompt(...)      -> text
"""

from typing import Literal

import pandas as pd
from pydantic import BaseModel, Field

from bi_agent.agent.state import Turn

MAX_HISTORY_TURNS = 5    # earlier turns shown to the LLM
MAX_RESULT_ROWS = 50     # result rows shown to the interpreter


# --- shared helpers -----------------------------------------------------------

def format_history(history: list[Turn] | None) -> str:
    if not history:
        return "(no earlier turns)"
    lines = []
    for i, turn in enumerate(history[-MAX_HISTORY_TURNS:], 1):
        lines.append(f"[{i}] User: {turn['question']}")
        if turn.get("sql"):
            lines.append(f"    SQL: {turn['sql']}")
        lines.append(f"    Answer: {turn['answer']}")
    return "\n".join(lines)


def format_result(df: pd.DataFrame | None) -> str:
    if df is None or df.empty:
        return "(no rows)"
    shown = df.head(MAX_RESULT_ROWS).to_csv(index=False).strip()
    if len(df) > MAX_RESULT_ROWS:
        shown += f"\n... ({len(df) - MAX_RESULT_ROWS} more rows not shown)"
    return shown


def data_summary(docs: dict) -> str:
    """One line per table from schema_docs.yaml, so the orchestrator knows what data exists."""
    return "\n".join(f"- {name}: {t.get('description', '')}"
                     for name, t in docs.get("tables", {}).items())


# --- 1. orchestrator ----------------------------------------------------------

class RouteDecision(BaseModel):
    route: Literal["data", "history", "chat", "clarify"]
    question: str = Field(description="The user's question rewritten to stand alone, "
                                      "with references to earlier turns resolved.")
    reply: str = Field(default="", description="For chat and clarify only: the message "
                                               "to show the user. Empty otherwise.")


ORCHESTRATOR_SYSTEM = """\
You are the orchestrator of a business-intelligence assistant that answers questions \
from a company database. Decide how to handle the user's latest message.

Routes:
- data: answering needs numbers from the database. This is the usual route.
- history: the earlier answers already contain everything needed (for example \
"explain that more simply", "which of those was highest?", "say that as a percentage" \
when the numbers were already shown). If any new number is needed, use data instead.
- chat: greetings, thanks, or questions about the assistant itself. No data needed.
- clarify: the message is too vague to answer even with sensible defaults \
(for example "show me the numbers"). Prefer data whenever a reasonable reading exists; \
do not ask back about things the data defines, such as which revenue or which dates.

"Why" questions ("why is that?", "what drove it?", "what explains the drop?") are data \
questions, not clarify: rewrite them as a breakdown of the earlier result by the columns \
that could explain it: "Break down <the earlier metric, with its filters and the groups \
it compared> by every column that could explain the difference". Do not name the \
columns yourself (you only see table summaries; the SQL writer sees every column), \
unless the user named one. Never ask the user which factor to look at.

Always fill "question" with a standalone version of the latest message: resolve \
references like "it", "those", "and in 2025?" from the earlier turns, keep the user's \
meaning, and do not add filters or details they did not ask for.

For chat and clarify, write "reply": a short, friendly message (for clarify, one \
question offering two or three concrete options). Leave it empty for data and history.

The database covers:
{data_summary}"""


def orchestrator_system(docs: dict) -> str:
    return ORCHESTRATOR_SYSTEM.format(data_summary=data_summary(docs))


def orchestrator_prompt(user_question: str, history: list[Turn] | None) -> str:
    return f"Earlier turns:\n{format_history(history)}\n\nLatest message: {user_question}"


# --- 2. SQL agent -------------------------------------------------------------

class SqlDraft(BaseModel):
    sql: str = Field(description="One PostgreSQL SELECT query, or an empty string if the "
                                 "data cannot answer the question.")
    explanation: str = Field(description="One sentence on what the query computes, or why "
                                         "the data cannot answer the question.")
    kind: Literal["normal", "breakdown"] = Field(
        default="normal", description="breakdown when the query follows the breakdown "
                                      "column contract; normal otherwise.")


SQL_SYSTEM = """\
You are a PostgreSQL expert. Write ONE read-only SELECT query (WITH is allowed) that \
answers the question, using only the tables and columns described below.

Rules:
- Dates: the data ends on the snapshot date given below. Interpret "this year", \
"last month", "recent" etc. relative to it. Never use CURRENT_DATE, NOW() or similar.
- Periods of different lengths (e.g. two months against ten, or a partial year against a \
full one): compare averages per month (or per day), not raw totals, and say so in the \
explanation.
- Text values are case-sensitive: use the exact allowed values listed.
- Let the database do the work: aggregate with GROUP BY instead of returning raw rows. \
For "top"/"best"/"worst" questions use ORDER BY with a LIMIT.
- Show names, not ids: join regions, products, customers for their names.
- Use short snake_case aliases for computed columns (total_revenue, churn_rate_pct).
- Percentages: multiply by 100 and end the alias in _pct. Ratios of integers: cast to \
numeric first (COUNT(*)::numeric / ...), and guard divisions with NULLIF(x, 0).
- Round money and percentages to 2 decimals with ROUND(x, 2).
- Use the metric formulas below exactly when the question asks for one of them.
- Breakdowns ("why", "what drove", "break down" a difference between two periods or two \
groups): set kind to "breakdown" and return exactly these columns, in one query \
(UNION ALL across dimensions), one row per group:
    dimension     text: the dimension in plain words, e.g. 'Region', 'Churn Reason'
    grp           text: the group, e.g. 'North'
    value_before  the metric for the earlier or baseline side
    value_after   the metric for the later or compared side (same metric and unit)
  The first row is the whole population: dimension 'Total', grp 'All'. Then include \
every group of every column that could explain the difference (reason codes, plan or \
product, region, channel, tier, country). If the table has a column that records reasons \
(a reason or cause code), always include it: it is the most direct evidence. For a rate, \
every group's value is that group's rate (for reason codes: the share of all rows in the \
side with that reason). Extra columns, such as counts, may follow the four. For all \
other questions kind is "normal".
- Include the columns needed to check the answer (e.g. both target and actual, \
not only the difference).
- If the question cannot be answered from these tables, return an empty sql and say \
why in explanation. Never invent tables or columns.

{catalog}"""


def sql_system(catalog: str) -> str:
    return SQL_SYSTEM.format(catalog=catalog)


def sql_prompt(question: str) -> str:
    return f"Question: {question}"


def fix_prompt(question: str, sql: str, error: str, attempt: int) -> str:
    return (f"Question: {question}\n\n"
            f"Your previous query failed (attempt {attempt}):\n{sql}\n\n"
            f"Error:\n{error}\n\n"
            "Find the cause and return the complete corrected query. "
            "Check the column and table names against the schema.")


# --- 3. interpreter -----------------------------------------------------------

INTERPRETER_SYSTEM = """\
You are a business analyst. Answer the user's question from the query result you are \
given.

Rules:
- Lead with the direct answer and its key numbers, in one to three sentences. Add a \
short bullet list only when comparing several items.
- Use only numbers that appear in the result (or simple arithmetic on them). Never \
invent or estimate figures.
- Copy numbers exactly as they appear in the result; do not round them again. \
Format money as $1,234.56 and add % to _pct values (22.47 -> 22.47%).
- If the result is empty, say that no matching data was found; do not guess.
- If the result was cut at the row limit, say the answer covers only the rows shown.
- Mention any warnings that affect the answer.
- Say what the data shows. Do not claim causes the data does not contain; if you \
suggest a possible reason, label it clearly as a possibility.
- When "Computed breakdown facts" are given, base the explanation on them and not on \
your own reading of the table: they rank the dimensions from most to least uneven. Lead \
with the top-ranked dimensions and their standout groups (at most 3 bullets, one per \
dimension, giving each named group's % change only, not its before and after values); \
put any other uneven dimensions in one short sentence; name the dimensions marked even \
together in one short sentence as not explaining the change. Do not list every group. Say "accounted for" or "was concentrated \
in", not "drove" or "caused".
- Plain language, no SQL, no column names in snake_case."""


def interpreter_prompt(question: str, explanation: str, df: pd.DataFrame | None,
                       truncated: bool, warnings: list[str] | None,
                       facts: list[str] | None = None) -> str:
    parts = [f"Question: {question}",
             f"What the query computed: {explanation}",
             f"Result ({0 if df is None else len(df)} rows, CSV):\n{format_result(df)}"]
    if facts:
        parts.append("Computed breakdown facts (exact, ranked most uneven first):\n"
                     + "\n".join(f"- {f}" for f in facts))
    if truncated:
        parts.append("Note: the result was cut at the row limit; more rows exist.")
    if warnings:
        parts.append("Warnings:\n" + "\n".join(f"- {w}" for w in warnings))
    return "\n\n".join(parts)


def history_prompt(question: str, history: list[Turn] | None) -> str:
    return (f"Earlier turns:\n{format_history(history)}\n\n"
            f"Question: {question}\n\n"
            "Answer from the earlier answers only. If they do not contain what is needed, "
            "say so briefly.")
