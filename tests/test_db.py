"""Tests against the real database, as the agent's read-only user: executor and catalog.
Read-only: nothing here writes. Skipped when the database is not reachable.

    pytest tests/test_db.py -v
"""

import pytest
from sqlalchemy.exc import OperationalError

from bi_agent.catalog.metadata import build_context, check, load_docs
from bi_agent.catalog.schema import introspect
from bi_agent.db.engine import get_engine
from bi_agent.db.executor import QueryError, run_query

TABLES = {"sales", "regions", "products", "customers", "subscriptions", "marketing",
          "expenses", "operating_budget"}


@pytest.fixture(scope="module")
def engine():
    try:
        with get_engine().connect():
            pass
    except OperationalError as e:
        pytest.skip(f"database not reachable: {e}")
    return get_engine()


@pytest.fixture(scope="module")
def tables(engine):
    return introspect(engine)


# --- executor --------------------------------------------------------------------

def test_runs_a_query(engine):
    r = run_query("SELECT name FROM regions ORDER BY name")
    assert list(r.df.columns) == ["name"] and len(r.df) > 0 and not r.truncated


def test_cuts_at_max_rows(engine):
    r = run_query("SELECT * FROM generate_series(1, 10) g", max_rows=3)
    assert len(r.df) == 3 and r.truncated


def test_percent_and_colon_are_not_placeholders(engine):
    r = run_query("SELECT name FROM products WHERE name LIKE 'SaaS%' AND ':x' = ':x'")
    assert len(r.df) > 0


def test_numeric_comes_back_as_float(engine):
    assert isinstance(run_query("SELECT 1.5::numeric AS x").df.iat[0, 0], float)


def test_database_error_becomes_query_error(engine):
    with pytest.raises(QueryError, match="no_such_column"):
        run_query("SELECT no_such_column FROM regions")


def test_session_is_read_only_with_a_timeout(engine):
    settings = run_query("SELECT current_setting('default_transaction_read_only') AS ro, "
                         "current_setting('statement_timeout') AS timeout").df.iloc[0]
    assert settings["ro"] == "on" and settings["timeout"] != "0"


def test_agent_user_cannot_write(engine):
    sql = ("SELECT bool_or(has_table_privilege(current_user, c.oid, 'INSERT,UPDATE,DELETE,TRUNCATE')) "
           "AS can_write FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
           "WHERE n.nspname = 'public' AND c.relkind = 'r'")
    assert not run_query(sql).df.iat[0, 0]


# --- catalog ---------------------------------------------------------------------

def test_introspect_finds_the_tables_and_keys(tables):
    assert TABLES <= tables.keys()
    sales = tables["sales"]
    assert sales.primary_key and sales.row_count > 0
    assert {fk.ref_table for fk in sales.foreign_keys} >= {"products", "regions", "customers"}


def test_small_text_columns_list_their_values(tables):
    tier = next(c for c in tables["customers"].columns if c.name == "loyalty_tier")
    assert set(tier.values) == {"Bronze", "Silver", "Gold"}


def test_docs_match_the_database(tables):
    assert check(tables, load_docs()) == []


def test_context_mentions_every_table(tables):
    context = build_context(tables, load_docs())
    assert all(name in context for name in TABLES)
