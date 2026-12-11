"""Scenario tests: the generated data really contains every planted effect.

Run before any agent eval. If these pass, a failed eval points at the agent,
not the data. The session fixture regenerates data into a separate database
(<DATABASE_URL db>_scenario_test), so your working database is never touched.

    pytest tests/test_scenario.py -v
"""

import importlib.util
import json
from datetime import date
from pathlib import Path

import pytest
from sqlalchemy import create_engine, make_url, text

from bi_agent import config

ROOT = Path(__file__).resolve().parents[1]
ANSWER_KEY = ROOT / "evals" / "planted_effects.json"  # the single answer key
EFFECTS = json.loads(ANSWER_KEY.read_text(encoding="utf-8"))["effects"]

_spec = importlib.util.spec_from_file_location("generate_data", ROOT / "scripts" / "generate_data.py")
gen = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gen)
SCENARIO = gen.load_scenario()


@pytest.fixture(scope="session")
def engine():
    url = make_url(config.DATABASE_URL)
    test_url = url.set(database=f"{url.database}_scenario_test")
    admin = create_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as c:
        exists = c.execute(text("SELECT 1 FROM pg_database WHERE datname = :d"),
                           {"d": test_url.database}).scalar()
        if not exists:
            c.execute(text(f'CREATE DATABASE "{test_url.database}"'))
    admin.dispose()
    gen.write(gen.generate(SCENARIO), test_url.render_as_string(hide_password=False), verbose=False)
    eng = create_engine(test_url)
    yield eng
    eng.dispose()


def scalar(engine, sql):
    with engine.connect() as c:
        return c.execute(text(sql)).scalar()


# --- planted effects: reference SQL must land on the expected answer ---------

@pytest.mark.parametrize("effect", EFFECTS, ids=[e["id"] for e in EFFECTS])
def test_planted_effect(engine, effect):
    with engine.connect() as c:
        result = c.execute(text(effect["reference_sql"]))
        rows = result.all()
    expected, check = effect["expected"], effect["check"]

    if check == "ratio":
        got = float(rows[0][0])
        assert abs(got - expected) <= effect["tolerance"], (
            f"{effect['id']}: got {got:.4f}, expected {expected} +/- {effect['tolerance']}")
    elif check == "exact":
        assert rows[0][0] == expected, f"{effect['id']}: got {rows[0][0]!r}, expected {expected!r}"
    elif check == "set":
        if expected and isinstance(expected[0], dict):
            keys = list(expected[0])
            got = {tuple(row._mapping[k] for k in keys) for row in rows}
            want = {tuple(e[k] for k in keys) for e in expected}
        else:
            got, want = {row[0] for row in rows}, set(expected)
        assert got == want, f"{effect['id']}: got {sorted(got)}, expected {sorted(want)}"
    else:
        pytest.fail(f"unknown check type {check!r}")


def test_answer_key_is_well_formed():
    ids = [e["id"] for e in EFFECTS]
    assert len(ids) == len(set(ids)), "duplicate effect ids"
    for e in EFFECTS:
        assert {"id", "question", "check", "expected", "reference_sql"} <= set(e), e.get("id")
        assert e["check"] in ("ratio", "exact", "set"), e["id"]
        if e["check"] == "ratio":
            assert isinstance(e["tolerance"], (int, float)) and e["tolerance"] > 0, e["id"]
        if e["check"] == "set":
            assert isinstance(e["expected"], list) and e["expected"], e["id"]


def test_answer_material_not_used_by_agent():
    """The agent must never read the answer key or the scenario (which reveals the answers)."""
    forbidden = ["planted_effects", "scenario.yaml", "evals/", "evals\\"]
    for path in (ROOT / "src").rglob("*"):
        if path.suffix in (".py", ".yaml", ".yml", ".json", ".txt", ".md"):
            content = path.read_text(encoding="utf-8")
            hits = [f for f in forbidden if f in content]
            assert not hits, f"{path} references {hits}"


# --- derived values stay consistent -------------------------------------------

def test_revenue_formula(engine):
    assert scalar(engine, """SELECT COUNT(*) FROM sales
        WHERE revenue <> ROUND(unit_price * quantity * (1 - discount), 2)""") == 0


def test_unit_price_is_price_on_sale_date(engine):
    prices = gen.PriceBook(SCENARIO["products"])
    with engine.connect() as c:
        rows = c.execute(text("SELECT product_id, sale_date, unit_price FROM sales")).all()
    assert all(prices.price(pid, d) == price for pid, d, price in rows)


def test_budget_actual_equals_expenses(engine):
    assert scalar(engine, """
        SELECT COUNT(*) FROM operating_budget b
        LEFT JOIN (SELECT department, EXTRACT(YEAR FROM expense_date)::int AS year,
                          'Q' || EXTRACT(QUARTER FROM expense_date) AS quarter, SUM(amount) AS spent
                   FROM expenses GROUP BY 1, 2, 3) e USING (department, year, quarter)
        WHERE e.spent IS NULL OR b.actual_spend <> e.spent""") == 0


def test_no_normal_budget_cell_over_10pct(engine):
    planted = {(o["department"], o["year"], o["quarter"])
               for o in SCENARIO["operating_budget"]["planted_overruns"]}
    with engine.connect() as c:
        over = c.execute(text("""SELECT department, year, quarter FROM operating_budget
                                 WHERE actual_spend > allocated_budget * 1.10""")).all()
    assert {tuple(r) for r in over} == planted


def test_region_achievement(engine):
    with engine.connect() as c:
        rows = c.execute(text("""
            SELECT r.name, SUM(s.revenue) / r.target_revenue FROM sales s JOIN regions r USING (region_id)
            WHERE EXTRACT(YEAR FROM s.sale_date) = 2026 GROUP BY r.name, r.target_revenue""")).all()
    want = {r["name"]: r["achievement_2026"] for r in SCENARIO["regions"]}
    for name, achieved in rows:
        assert abs(float(achieved) - want[name]) < 0.001, name


def test_row_counts(engine):
    scale = SCENARIO["meta"]["scale"]
    for table, key in [("customers", "customers"), ("sales", "sales"), ("subscriptions", "subscriptions"),
                       ("marketing", "marketing_campaigns"), ("expenses", "expense_rows")]:
        assert scalar(engine, f"SELECT COUNT(*) FROM {table}") == scale[key], table
    # One budget row per department per quarter in the data range (2023 Q1 - 2026 Q4 = 16 x 7 = 112)
    start, end = SCENARIO["meta"]["start_date"], SCENARIO["meta"]["end_date"]
    quarters = (end.year - start.year) * 4 + (end.month - 1) // 3 - (start.month - 1) // 3 + 1
    departments = len(SCENARIO["expenses"]["department_monthly_base"])
    assert scalar(engine, "SELECT COUNT(*) FROM operating_budget") == quarters * departments == 112


def test_dates_in_range_and_ordered(engine):
    start, end = SCENARIO["meta"]["start_date"], SCENARIO["meta"]["end_date"]
    for table, col in [("sales", "sale_date"), ("customers", "signup_date"), ("subscriptions", "start_date"),
                       ("subscriptions", "end_date"), ("marketing", "campaign_date"), ("expenses", "expense_date")]:
        lo, hi = _minmax(engine, table, col)
        assert start <= lo and hi <= end, f"{table}.{col}: {lo}..{hi}"
    assert scalar(engine, """SELECT COUNT(*) FROM sales s JOIN customers c USING (customer_id)
                             WHERE s.sale_date < c.signup_date""") == 0
    assert scalar(engine, """SELECT COUNT(*) FROM subscriptions s JOIN customers c USING (customer_id)
                             WHERE s.start_date < c.signup_date""") == 0


def _minmax(engine, table, col) -> tuple[date, date]:
    with engine.connect() as c:
        return c.execute(text(f"SELECT MIN({col}), MAX({col}) FROM {table}")).one()


def test_generation_is_deterministic():
    assert gen.generate(SCENARIO) == gen.generate(SCENARIO)
