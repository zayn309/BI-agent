"""Graph nodes: metadata, sql_agent, guard, execute, verify, interpreter, fail.

The orchestrator, the first node, lives in orchestrator.py.
Each node takes the AgentState and returns only the fields it changes.
The route_* functions decide which node runs next; graph.py wires them up.

    orchestrator --data--> metadata -> sql_agent -> guard -> execute -> verify -> interpreter
         |--history--> interpreter                  |  error   |  error
         |--chat / clarify--> END                   v          v
                                                 sql_agent (fix)  or  fail (too many attempts)
"""

from functools import lru_cache

from bi_agent import config
from bi_agent.agent import prompts as P
from bi_agent.agent.state import AgentState
from bi_agent.analysis import breakdown_facts
from bi_agent.catalog.metadata import build_context, load_docs
from bi_agent.catalog.schema import Table, introspect
from bi_agent.db.engine import get_engine
from bi_agent.db.executor import QueryError, run_query
from bi_agent.llm import generate_json, generate_text
from bi_agent.safety.sql_guard import GuardError, guard_sql
from bi_agent.safety.verify import check_result

# Shown by the frontend while a node runs.
STEP_LABELS = {
    "orchestrator": "Understanding your question",
    "metadata": "Reading the data catalog",
    "sql_agent": "Thinking about the query",
    "guard": "Checking the query is safe",
    "execute": "Querying the database",
    "verify": "Checking the results",
    "interpreter": "Analysing the results",
    "fail": "Wrapping up",
}


@lru_cache(maxsize=1)
def _catalog() -> tuple[dict[str, Table], dict, str]:
    """Tables, docs and catalog text, read once per process."""
    tables = introspect(get_engine())
    docs = load_docs()
    return tables, docs, build_context(tables, docs)


# --- nodes --------------------------------------------------------------------

def metadata(state: AgentState) -> dict:
    """Catalog text for the SQL agent (the full catalog for now)."""
    return {"catalog": _catalog()[2]}


def sql_agent(state: AgentState) -> dict:
    """LLM (SQL model): write the query, or fix it when the last attempt failed."""
    system = P.sql_system(state["catalog"])
    if state.get("error"):
        attempts = state.get("attempts", 0) + 1
        prompt = P.fix_prompt(state["question"], state["sql"], state["error"], attempts)
    else:
        attempts = state.get("attempts", 0)
        prompt = P.sql_prompt(state["question"])
    draft = generate_json(prompt, P.SqlDraft, system=system)
    out = {"sql": draft.sql.strip(), "explanation": draft.explanation, "kind": draft.kind,
           "attempts": attempts, "error": None}
    if not out["sql"]:  # the model says the data cannot answer this
        out["answer"] = draft.explanation
    return out


def guard(state: AgentState) -> dict:
    """Python: allow only a safe single SELECT on known tables, with a LIMIT."""
    tables, _, _ = _catalog()
    try:
        return {"safe_sql": guard_sql(state["sql"], tables), "error": None}
    except GuardError as e:
        return {"error": f"Query rejected by the safety check: {e}"}


def execute(state: AgentState) -> dict:
    """Python: run the safe SQL on the read-only connection."""
    try:
        result = run_query(state["safe_sql"])
    except QueryError as e:
        return {"error": f"Database error: {e}"}
    return {"df": result.df, "truncated": result.truncated, "error": None}


def verify(state: AgentState) -> dict:
    """Python: flag empty, NULL, cut or implausible results; for breakdowns, compute
    which dimensions changed unevenly so the interpreter does not judge it by eye."""
    warnings = check_result(state.get("df"), state.get("truncated", False))
    facts = []
    if state.get("kind") == "breakdown" and state.get("df") is not None and not state["df"].empty:
        facts, more = breakdown_facts(state["df"])
        warnings += more
    return {"warnings": warnings, "facts": facts}


def interpreter(state: AgentState) -> dict:
    """LLM (fast): turn the result (or earlier turns, for history) into the answer."""
    if state["route"] == "history":
        prompt = P.history_prompt(state["question"], state.get("history"))
    else:
        prompt = P.interpreter_prompt(state["question"], state.get("explanation", ""),
                                      state.get("df"), state.get("truncated", False),
                                      state.get("warnings"), state.get("facts"))
    answer = generate_text(prompt, system=P.INTERPRETER_SYSTEM, model=config.LLM_MODEL_FAST)
    return {"answer": answer}


def fail(state: AgentState) -> dict:
    """Python: the query still failed after the last allowed fix."""
    return {"answer": "Sorry, I couldn't build a working query for that question "
                      f"after {state.get('attempts', 0)} attempts to fix it. "
                      f"Last error: {state.get('error')}. Try rephrasing it."}


# --- routing (conditional edges) ----------------------------------------------

def route_after_sql_agent(state: AgentState) -> str:
    return "guard" if state.get("sql") else "end"  # empty sql: the data can't answer


def _on_error(state: AgentState, next_node: str) -> str:
    if not state.get("error"):
        return next_node
    return "sql_agent" if state.get("attempts", 0) < config.MAX_REPAIR_ATTEMPTS else "fail"


def route_after_guard(state: AgentState) -> str:
    return _on_error(state, "execute")


def route_after_execute(state: AgentState) -> str:
    return _on_error(state, "verify")
