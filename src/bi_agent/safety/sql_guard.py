"""Static SQL validation: single SELECT only, allowed tables, enforced LIMIT.

The first lock on the agent's SQL (the read-only database user is the second).
It runs before the query reaches Postgres and either returns a safe version of
the SQL or raises GuardError with a reason the LLM can act on.

    from bi_agent.safety.sql_guard import guard_sql

    guard_sql("SELECT * FROM sales", allowed_tables={"sales"})
    # 'SELECT * FROM sales LIMIT 1000'
    guard_sql("DELETE FROM sales", allowed_tables={"sales"})
    # GuardError: only SELECT queries are allowed, got DELETE

Column names are left to Postgres: its "column x does not exist" message is
precise and goes straight back to the LLM for repair.
"""

from collections.abc import Iterable

import sqlglot
from sqlglot import exp

from bi_agent import config


class GuardError(ValueError):
    """The SQL is not allowed to run."""


# Statements that write or change anything, wherever they appear (also inside a CTE).
WRITE_NODES = (exp.Insert, exp.Update, exp.Delete, exp.Merge, exp.Create, exp.Drop,
               exp.Alter, exp.TruncateTable, exp.Command, exp.Into, exp.Lock)

# Functions that read the server's files, sleep, change settings or reach other servers.
BLOCKED_FUNCTIONS = {
    "pg_sleep", "pg_sleep_for", "pg_sleep_until",
    "pg_read_file", "pg_read_binary_file", "pg_ls_dir", "pg_stat_file",
    "pg_terminate_backend", "pg_cancel_backend", "pg_reload_conf",
    "set_config", "current_setting",
    "lo_import", "lo_export", "lo_get",
    "dblink", "dblink_exec", "query_to_xml", "pg_advisory_lock",
}


def guard_sql(sql: str, allowed_tables: Iterable[str], max_rows: int | None = None) -> str:
    """Return the SQL with a LIMIT of at most max_rows, or raise GuardError."""
    max_rows = max_rows or config.MAX_ROWS
    allowed = {t.lower() for t in allowed_tables}

    try:
        statements = [s for s in sqlglot.parse(sql, read="postgres") if s is not None]
    except sqlglot.errors.ParseError as e:
        raise GuardError(f"could not parse the SQL: {str(e).splitlines()[0]}") from e
    if len(statements) != 1:
        raise GuardError(f"exactly one statement is allowed, got {len(statements)}")
    tree = statements[0]

    if not isinstance(tree, exp.Query):
        raise GuardError(f"only SELECT queries are allowed, got {tree.key.upper()}")
    for node in tree.walk():
        if isinstance(node, WRITE_NODES):
            raise GuardError(f"only SELECT queries are allowed, found {node.key.upper()}")
        if isinstance(node, exp.Func):
            name = (node.name if isinstance(node, exp.Anonymous) else node.sql_name()).lower()
            if name in BLOCKED_FUNCTIONS:
                raise GuardError(f"function {name} is not allowed")

    cte_names = {cte.alias_or_name.lower() for cte in tree.find_all(exp.CTE)}
    for table in tree.find_all(exp.Table):
        name = table.name.lower()
        schema = table.db.lower()
        if schema and schema != "public":
            raise GuardError(f"schema {schema} is not allowed; use only the listed tables")
        if not name:  # e.g. FROM generate_series(...)
            continue
        if name not in allowed and not (not schema and name in cte_names):
            raise GuardError(f"unknown table {name}; allowed tables: {', '.join(sorted(allowed))}")

    limit = tree.args.get("limit")
    current = limit.expression if limit else None
    if not (isinstance(current, exp.Literal) and current.is_int and int(current.name) <= max_rows):
        tree = tree.limit(max_rows)
    return tree.sql(dialect="postgres")
