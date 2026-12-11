"""Tests for safety.sql_guard. No database needed.

    pytest tests/test_sql_guard.py -v
"""

import pytest

from bi_agent.safety.sql_guard import GuardError, guard_sql

TABLES = {"sales", "regions", "products", "customers", "subscriptions",
          "marketing", "expenses", "operating_budget"}


def ok(sql, max_rows=1000):
    return guard_sql(sql, TABLES, max_rows=max_rows)


def blocked(sql, reason):
    with pytest.raises(GuardError, match=reason):
        ok(sql)


# --- allowed -------------------------------------------------------------------

@pytest.mark.parametrize("sql", [
    "SELECT * FROM sales",
    "select r.name, sum(s.revenue) from sales s join regions r using (region_id) group by 1",
    "WITH t AS (SELECT region_id, SUM(revenue) AS rev FROM sales GROUP BY 1) SELECT * FROM t",
    "SELECT channel FROM marketing UNION SELECT acquisition_channel FROM customers",
    "SELECT * FROM public.sales",
    "SELECT name FROM products WHERE name LIKE 'SaaS%'",
    "SELECT date_trunc('month', sale_date)::date AS m, COUNT(*) FROM sales GROUP BY 1",
    "SELECT COUNT(*) FILTER (WHERE status = 'Canceled') FROM subscriptions",
    "SELECT * FROM generate_series(1, 3)",
    "SELECT * FROM sales;",  # trailing semicolon is fine
])
def test_allowed(sql):
    assert ok(sql)


# --- LIMIT ---------------------------------------------------------------------

def test_adds_limit():
    assert ok("SELECT * FROM sales").endswith("LIMIT 1000")


def test_keeps_smaller_limit():
    assert ok("SELECT * FROM sales LIMIT 10").endswith("LIMIT 10")


def test_lowers_bigger_limit():
    out = ok("SELECT * FROM sales LIMIT 50000")
    assert out.endswith("LIMIT 1000") and "50000" not in out


def test_limit_on_union():
    assert ok("SELECT 1 FROM sales UNION SELECT 2 FROM regions").endswith("LIMIT 1000")


def test_limit_all_replaced():
    assert ok("SELECT * FROM sales LIMIT ALL").endswith("LIMIT 1000")


# --- blocked -------------------------------------------------------------------

@pytest.mark.parametrize("sql", [
    "DELETE FROM sales",
    "UPDATE sales SET revenue = 0",
    "INSERT INTO regions VALUES (9, 'X', 'Y', 1)",
    "DROP TABLE sales",
    "TRUNCATE sales",
    "CREATE TABLE x AS SELECT * FROM sales",
    "ALTER TABLE sales ADD COLUMN x int",
    "SET default_transaction_read_only = off",
    "GRANT ALL ON sales TO public",
    "COPY sales TO '/tmp/x.csv'",
])
def test_blocks_writes_and_commands(sql):
    with pytest.raises(GuardError):
        ok(sql)


def test_blocks_select_into():
    blocked("SELECT * INTO copy_of_sales FROM sales", "only SELECT")


def test_blocks_write_inside_cte():
    blocked("WITH d AS (DELETE FROM sales RETURNING *) SELECT * FROM d", "only SELECT")


def test_blocks_for_update():
    blocked("SELECT * FROM sales FOR UPDATE", "only SELECT")


def test_blocks_two_statements():
    blocked("SELECT 1 FROM sales; DROP TABLE sales", "exactly one statement")


def test_blocks_unknown_table():
    blocked("SELECT * FROM orders", "unknown table orders")


def test_blocks_system_schema():
    blocked("SELECT * FROM pg_catalog.pg_roles", "schema pg_catalog")
    blocked("SELECT * FROM information_schema.tables", "schema information_schema")


def test_blocks_system_table_without_schema():
    blocked("SELECT * FROM pg_shadow", "unknown table pg_shadow")


def test_cte_name_cannot_hide_schema():
    blocked("WITH pg_roles AS (SELECT 1) SELECT * FROM pg_catalog.pg_roles", "schema pg_catalog")


@pytest.mark.parametrize("fn", ["pg_sleep(10)", "pg_read_file('/etc/passwd')",
                                "set_config('x', 'y', false)", "current_setting('data_directory')"])
def test_blocks_dangerous_functions(fn):
    blocked(f"SELECT {fn} FROM sales", "not allowed")


def test_blocks_unparseable():
    blocked("SELEC * FROM sales", "could not parse")
