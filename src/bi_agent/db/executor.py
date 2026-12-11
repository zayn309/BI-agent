"""Sandboxed query execution: timeouts, row caps, results as DataFrame.

    from bi_agent.db.executor import run_query

    result = run_query("SELECT name, target_revenue FROM regions")
    result.df          # pandas DataFrame
    result.truncated   # True if the query returned more than MAX_ROWS rows

A failing query raises QueryError with Postgres's own message, which the agent
passes back to the LLM to repair the SQL.
"""

import time
from dataclasses import dataclass

import pandas as pd
import psycopg
from sqlalchemy import Engine

from bi_agent import config
from bi_agent.db.engine import get_engine


class QueryError(Exception):
    """The database rejected or stopped the query (syntax error, timeout, permission)."""


@dataclass
class QueryResult:
    df: pd.DataFrame
    truncated: bool
    elapsed_s: float


def run_query(sql: str, engine: Engine | None = None, max_rows: int | None = None) -> QueryResult:
    """Run one query and return at most max_rows rows (default config.MAX_ROWS)."""
    engine = engine or get_engine()
    max_rows = max_rows or config.MAX_ROWS
    start = time.perf_counter()
    try:
        with engine.connect() as conn:  # rolled back on exit; nothing is ever committed
            # Raw psycopg cursor with no parameters: the SQL is sent exactly as written,
            # so ":name" and "%" (e.g. LIKE 'SaaS%') are never read as placeholders.
            cur = conn.connection.driver_connection.cursor()
            cur.execute(sql)
            if cur.description is None:  # statement returned no result set
                rows, columns = [], []
            else:
                rows = cur.fetchmany(max_rows + 1)  # one extra row tells us it was cut
                columns = [d.name for d in cur.description]
    except psycopg.Error as e:
        raise QueryError(str(e).strip()) from e
    truncated = len(rows) > max_rows
    df = pd.DataFrame(rows[:max_rows], columns=columns)
    return QueryResult(df, truncated, round(time.perf_counter() - start, 3))
