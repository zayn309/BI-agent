"""SQLAlchemy engine creation for PostgreSQL, read-only connections.

The agent always connects as the read-only user (AGENT_DATABASE_URL). Each
session is also set read-only with a statement timeout, so a slow or writing
query is stopped by Postgres even if the guard misses it.
"""

from functools import lru_cache

from psycopg.types.numeric import FloatLoader
from sqlalchemy import Engine, create_engine, event

from bi_agent import config


@lru_cache(maxsize=1)
def get_engine() -> Engine:
    """The agent's shared engine (created once)."""
    timeout_ms = config.QUERY_TIMEOUT_S * 1000
    engine = create_engine(
        config.AGENT_DATABASE_URL,
        pool_pre_ping=True,
        connect_args={
            "options": f"-c statement_timeout={timeout_ms} -c default_transaction_read_only=on",
        },
    )

    @event.listens_for(engine, "connect")
    def _numeric_as_float(dbapi_conn, _record):
        # NUMERIC comes back as float instead of Decimal, so pandas and Plotly treat it as numbers.
        dbapi_conn.adapters.register_loader("numeric", FloatLoader)

    return engine
