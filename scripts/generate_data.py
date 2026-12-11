"""Generate the BI demo database (lite schema, 8 tables) from data/scenario.yaml.

Usage:
    python scripts/generate_data.py                       # writes to DATABASE_URL from .env
    python scripts/generate_data.py --database-url URL    # writes somewhere else

Deterministic: every random choice comes from one RNG seeded with meta.seed, so
the same scenario always produces the same rows. The scenario's planted effects
are applied here and checked by tests/test_scenario.py.

Derived values are computed, never sampled, so they always agree:
  sales.revenue              = unit_price * quantity * (1 - discount), to the cent
  sales.unit_price           = the product's price on the sale date (price history)
  subscriptions.monthly_price = the product's price on the start date
  regions.target_revenue     = Jan-Nov 2026 revenue / achievement_2026
  operating_budget.actual_spend = SUM(expenses.amount) for that department and quarter
  operating_budget.allocated_budget = actual_spend / ratio
"""

from __future__ import annotations

import argparse
import bisect
import random
from collections import defaultdict
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import yaml
from sqlalchemy import create_engine

ROOT = Path(__file__).resolve().parents[1]
SCENARIO_PATH = ROOT / "data" / "scenario.yaml"
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
CENT = Decimal("0.01")

DDL = """
DROP TABLE IF EXISTS sales, customers, products, regions, marketing, subscriptions,
    support_tickets, inventory, employee_performance, website_traffic, expenses,
    competitor_metrics, churn_analysis, product_reviews, operating_budget CASCADE;

CREATE TABLE regions (
    region_id      INTEGER PRIMARY KEY,
    name           TEXT NOT NULL UNIQUE,
    manager        TEXT,
    target_revenue NUMERIC(14,2)
);

CREATE TABLE products (
    product_id INTEGER PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE,
    category   TEXT,
    list_price NUMERIC(10,2)
);

CREATE TABLE customers (
    customer_id         INTEGER PRIMARY KEY,
    name                TEXT NOT NULL,
    country             TEXT,
    signup_date         DATE NOT NULL,
    loyalty_tier        TEXT,
    acquisition_channel TEXT
);

CREATE TABLE sales (
    sale_id     INTEGER PRIMARY KEY,
    sale_date   DATE NOT NULL,
    region_id   INTEGER NOT NULL REFERENCES regions,
    product_id  INTEGER NOT NULL REFERENCES products,
    customer_id INTEGER NOT NULL REFERENCES customers,
    quantity    INTEGER,
    unit_price  NUMERIC(10,2),
    discount    NUMERIC(4,2),
    revenue     NUMERIC(12,2)
);

CREATE TABLE subscriptions (
    sub_id        INTEGER PRIMARY KEY,
    customer_id   INTEGER NOT NULL REFERENCES customers,
    product_id    INTEGER NOT NULL REFERENCES products,
    monthly_price NUMERIC(10,2),
    start_date    DATE NOT NULL,
    end_date      DATE,
    status        TEXT NOT NULL,
    churn_reason  TEXT,
    CHECK (end_date >= start_date),
    CHECK ((status = 'Canceled') = (end_date IS NOT NULL)),
    CHECK ((status = 'Canceled') = (churn_reason IS NOT NULL))
);

CREATE TABLE marketing (
    campaign_id   INTEGER PRIMARY KEY,
    channel       TEXT,
    region_id     INTEGER REFERENCES regions,
    spend         NUMERIC(12,2),
    conversions   INTEGER,
    campaign_date DATE NOT NULL
);

CREATE TABLE expenses (
    expense_id     INTEGER PRIMARY KEY,
    category       TEXT,
    amount         NUMERIC(12,2),
    expense_date   DATE NOT NULL,
    department     TEXT,
    tax_deductible BOOLEAN
);

CREATE TABLE operating_budget (
    budget_id        INTEGER PRIMARY KEY,
    year             INTEGER NOT NULL,
    quarter          TEXT NOT NULL,
    department       TEXT NOT NULL,
    allocated_budget NUMERIC(14,2),
    actual_spend     NUMERIC(14,2),
    UNIQUE (year, quarter, department)
);
"""


# --- helpers ----------------------------------------------------------------

def load_scenario(path: Path = SCENARIO_PATH) -> dict:
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f)


def money(x) -> Decimal:
    return Decimal(str(x)).quantize(CENT, rounding=ROUND_HALF_UP)


def allocate(total: int, weights: list[float]) -> list[int]:
    """Split an integer total in proportion to weights; parts sum exactly to total."""
    s = sum(weights)
    raw = [total * w / s for w in weights]
    counts = [int(r) for r in raw]
    by_remainder = sorted(range(len(raw)), key=lambda i: raw[i] - counts[i], reverse=True)
    for i in by_remainder[: total - sum(counts)]:
        counts[i] += 1
    return counts


def quota(rng: random.Random, shares: dict, n: int) -> list:
    """Exactly-proportioned labels in random order (no sampling noise in the mix)."""
    labels = list(shares)
    out = [lab for lab, k in zip(labels, allocate(n, list(shares.values()))) for _ in range(k)]
    rng.shuffle(out)
    return out


def date_between(rng: random.Random, lo: date, hi: date) -> date:
    return lo + timedelta(days=rng.randint(0, (hi - lo).days))


def add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    return date(d.year + m // 12, m % 12 + 1, min(d.day, 28))


def month_range(start: date, end: date) -> list[tuple[int, int]]:
    out, y, m = [], start.year, start.month
    while (y, m) <= (end.year, end.month):
        out.append((y, m))
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)
    return out


def month_bounds(y: int, m: int, start: date, end: date) -> tuple[date, date]:
    first = date(y, m, 1)
    last = add_months(first, 1) - timedelta(days=1)
    return max(first, start), min(last, end)


def cutoff_from_key(key: str) -> date:
    """'before_2025_07_01' / 'from_2025_07_01' -> date(2025, 7, 1)."""
    y, m, d = key.split("_")[-3:]
    return date(int(y), int(m), int(d))


def quarter_of(d: date) -> str:
    return f"Q{(d.month - 1) // 3 + 1}"


class PriceBook:
    def __init__(self, products: list[dict]):
        self.history = {}
        for p in products:
            hist = p.get("price_history") or [{"from": date.min, "price": p["list_price"]}]
            hist = sorted(hist, key=lambda h: h["from"])
            self.history[p["id"]] = ([h["from"] for h in hist], [money(h["price"]) for h in hist])

    def price(self, product_id: int, on: date) -> Decimal:
        dates, prices = self.history[product_id]
        return prices[bisect.bisect_right(dates, on) - 1]

    def list_price(self, product_id: int) -> Decimal:
        return self.history[product_id][1][-1]


class CustomerPool:
    """Customers sorted by signup; picks only customers already signed up on a date."""

    def __init__(self, customers: list[dict], weight_of):
        self.customers = customers
        self.signups = [c["signup_date"] for c in customers]
        self.cum, total = [], 0.0
        for c in customers:
            total += weight_of(c)
            self.cum.append(total)

    def pick(self, rng: random.Random, on: date, weighted: bool) -> tuple[dict, date]:
        k = bisect.bisect_right(self.signups, on)
        if k == 0:  # nobody signed up yet: move the event to the first signup
            on = self.signups[0]
            k = bisect.bisect_right(self.signups, on)
        if weighted:
            idx = bisect.bisect_right(self.cum, rng.random() * self.cum[k - 1])
        else:
            idx = rng.randrange(k)
        return self.customers[min(idx, k - 1)], on


# --- generation -------------------------------------------------------------

def generate(scn: dict) -> dict[str, list[dict]]:
    """Build every table's rows from the scenario. Dict order = FK-safe insert order."""
    meta = scn["meta"]
    rng = random.Random(meta["seed"])
    start, end, scale = meta["start_date"], meta["end_date"], meta["scale"]
    months = month_range(start, end)
    prices = PriceBook(scn["products"])

    # Products
    products = [dict(product_id=p["id"], name=p["name"], category=p["category"],
                     list_price=prices.list_price(p["id"])) for p in scn["products"]]

    # Customers: exact country / tier mix, signup year by weight, ids in signup order
    cs = scn["customers"]
    n_cust = scale["customers"]
    years = list(cs["signup_year_weights"])
    signups = []
    for year, k in zip(years, allocate(n_cust, list(cs["signup_year_weights"].values()))):
        lo, hi = max(date(year, 1, 1), start), min(date(year, 12, 31), end)
        signups += [date_between(rng, lo, hi) for _ in range(k)]
    signups.sort()
    countries = quota(rng, cs["countries"], n_cust)
    # Tiers are assigned in blocks of 100 in signup order, so every period has the
    # exact tier mix (a plain shuffle can leave early signups short of Gold).
    tier_shares = {t: v["share"] for t, v in cs["loyalty_tiers"].items()}
    tiers = []
    for block_start in range(0, n_cust, 100):
        tiers += quota(rng, tier_shares, min(100, n_cust - block_start))
    customers = [dict(customer_id=i + 1, name=f"Customer_{i + 1}", country=countries[i],
                      signup_date=signups[i], loyalty_tier=tiers[i],
                      acquisition_channel=rng.choice(cs["acquisition_channels"]))
                 for i in range(n_cust)]
    multiplier = {t: v["purchase_multiplier"] for t, v in cs["loyalty_tiers"].items()}
    pool = CustomerPool(customers, lambda c: multiplier[c["loyalty_tier"]])
    # Each customer has one home region; all their sales are recorded there.
    # Blocks of 100 in signup order keep the region mix the same in every period.
    region_shares = {r["id"]: r["sales_weight"] for r in scn["regions"]}
    home_regions = []
    for block_start in range(0, n_cust, 100):
        home_regions += quota(rng, region_shares, min(100, n_cust - block_start))
    home_region = {c["customer_id"]: home_regions[i] for i, c in enumerate(customers)}

    # Sales: monthly counts from yearly x monthly factors, Black Friday discounts
    ss = scn["sales"]
    month_weights = [ss["yearly_volume_factor"][y] * ss["monthly_factor"][MONTHS[m - 1]]
                     for y, m in months]
    prod_ids = [p["id"] for p in scn["products"]]
    prod_w = [p["sales_weight"] for p in scn["products"]]
    qty_range = {p["id"]: p["quantity"] for p in scn["products"]}
    reg_ids = [r["id"] for r in scn["regions"]]
    disc_vals = list(ss["base_discount_weights"])
    disc_w = list(ss["base_discount_weights"].values())
    bf = ss["black_friday"]
    sales = []
    for (y, m), k in zip(months, allocate(scale["sales"], month_weights)):
        lo, hi = month_bounds(y, m, start, end)
        bf_start = date(y, 11, 30) - timedelta(days=6)  # last 7 days of November
        # Exact product mix per month: a few Enterprise sales more or less would
        # otherwise swing monthly revenue enough to blur the planted effects.
        month_products = quota(rng, dict(zip(prod_ids, prod_w)), k)
        for pid in month_products:
            cust, d = pool.pick(rng, date_between(rng, lo, hi), weighted=True)
            qty = rng.randint(*qty_range[pid])
            if m == 11 and d >= bf_start and rng.random() < bf["probability"]:
                discount = bf["discount"]
            else:
                discount = rng.choices(disc_vals, disc_w)[0]
            unit_price = prices.price(pid, d)
            discount = Decimal(str(discount)).quantize(CENT)
            sales.append(dict(
                sale_date=d, region_id=home_region[cust["customer_id"]], product_id=pid,
                customer_id=cust["customer_id"], quantity=qty, unit_price=unit_price,
                discount=discount,
                revenue=(unit_price * qty * (1 - discount)).quantize(CENT, ROUND_HALF_UP),
            ))
    sales.sort(key=lambda s: s["sale_date"])
    for i, s in enumerate(sales, 1):
        s["sale_id"] = i
    sales = [{"sale_id": s.pop("sale_id"), **s} for s in sales]

    # Regions: target derived from actual Jan-Nov 2026 revenue and planted achievement
    rev_2026 = defaultdict(Decimal)
    for s in sales:
        if s["sale_date"].year == 2026:
            rev_2026[s["region_id"]] += s["revenue"]
    regions = [dict(region_id=r["id"], name=r["name"], manager=r["manager"],
                    target_revenue=(rev_2026[r["id"]] / Decimal(str(r["achievement_2026"])))
                    .quantize(CENT, ROUND_HALF_UP))
               for r in scn["regions"]]

    # Subscriptions: exact cancel counts and churn-reason mix per period
    sb = scn["subscriptions"]
    sub_pids = list(sb["product_weights"])
    sub_w = list(sb["product_weights"].values())
    terms = list(sb["term_months_weights"])
    term_w = list(sb["term_months_weights"].values())
    cutoff = cutoff_from_key(next(iter(sb["cancel_probability"])))
    subs = []
    held = set()  # (customer_id, product_id): a customer holds each plan at most once
    for _ in range(scale["subscriptions"]):
        pid = rng.choices(sub_pids, sub_w)[0]
        for _attempt in range(100):
            cust, d = pool.pick(rng, date_between(rng, start, end), weighted=False)
            if (cust["customer_id"], pid) not in held:
                break
        else:
            raise ValueError("could not find a customer without this plan; lower scale.subscriptions")
        held.add((cust["customer_id"], pid))
        subs.append(dict(customer_id=cust["customer_id"], product_id=pid,
                         monthly_price=prices.price(pid, d), start_date=d, end_date=None,
                         status="Active", churn_reason=None,
                         _term=rng.choices(terms, term_w)[0]))
    for key, p_cancel in sb["cancel_probability"].items():
        before = key.startswith("before")
        group = [s for s in subs if (s["start_date"] < cutoff) == before]
        canceled = rng.sample(group, round(p_cancel * len(group)))
        reason_key = next(k for k in sb["churn_reasons"] if k.startswith("before") == before)
        for s, reason in zip(canceled, quota(rng, sb["churn_reasons"][reason_key], len(canceled))):
            boundaries, k = [], 1
            while add_months(s["start_date"], k * s["_term"]) <= end:
                boundaries.append(add_months(s["start_date"], k * s["_term"]))
                k += 1
            s["end_date"] = rng.choice(boundaries) if boundaries else date_between(rng, s["start_date"], end)
            s["status"], s["churn_reason"] = "Canceled", reason
    subs.sort(key=lambda s: s["start_date"])
    subscriptions = [dict(sub_id=i, customer_id=s["customer_id"], product_id=s["product_id"],
                          monthly_price=s["monthly_price"], start_date=s["start_date"],
                          end_date=s["end_date"], status=s["status"], churn_reason=s["churn_reason"])
                     for i, s in enumerate(subs, 1)]

    # Marketing: conversions = spend * channel rate * noise; Twitter declines yearly
    channels = scn["marketing"]["channels"]
    campaigns = []
    for ch in quota(rng, {c: 1 for c in channels}, scale["marketing_campaigns"]):
        cfg = channels[ch]
        d = date_between(rng, start, end)
        spend = money(rng.uniform(*cfg["spend"]))
        rate = cfg["conversions_per_dollar"] * (1 - cfg.get("yearly_decline", 0)) ** (d.year - start.year)
        campaigns.append(dict(channel=ch, region_id=rng.choice(reg_ids), spend=spend,
                              conversions=round(float(spend) * rate * rng.uniform(0.85, 1.15)),
                              campaign_date=d))
    campaigns.sort(key=lambda c: c["campaign_date"])
    marketing = [{"campaign_id": i, **c} for i, c in enumerate(campaigns, 1)]

    # Expenses: department monthly base split by that department's category mix,
    # then into individual rows
    ex = scn["expenses"]
    mixes = ex["department_category_share"]
    for dept, mix in mixes.items():
        if abs(sum(mix.values()) - 1) > 0.001:
            raise ValueError(f"department_category_share for {dept} sums to {sum(mix.values()):.3f}, not 1")
    cells = []  # (year, month, department, category, amount)
    for y, m in months:
        for dept, base in ex["department_monthly_base"].items():
            total = base * rng.uniform(0.95, 1.05)
            for cat, share in mixes[dept].items():
                lift = ex["marketing_category_lift_nov_dec"] if cat == "Marketing" and m in (11, 12) else 1.0
                cells.append((y, m, dept, cat, money(total * share * lift)))
    if scale["expense_rows"] < len(cells):  # every amount needs at least one row
        raise ValueError(f"expense_rows={scale['expense_rows']} is too small: need at least {len(cells)} "
                         f"(one row per month, department and category)")
    rows_per_cell = [scale["expense_rows"] // len(cells)] * len(cells)
    for i in rng.sample(range(len(cells)), scale["expense_rows"] - sum(rows_per_cell)):
        rows_per_cell[i] += 1
    exp_rows = []
    for (y, m, dept, cat, amount), k in zip(cells, rows_per_cell):
        lo, hi = month_bounds(y, m, start, end)
        weights = [rng.uniform(0.5, 1.5) for _ in range(k)]
        parts = [money(float(amount) * w / sum(weights)) for w in weights[:-1]]
        parts.append(amount - sum(parts, Decimal(0)))  # parts sum exactly to the cell amount
        for part in parts:
            exp_rows.append(dict(category=cat, amount=part, expense_date=date_between(rng, lo, hi),
                                 department=dept,
                                 tax_deductible=rng.random() < ex["tax_deductible_share"][cat]))
    exp_rows.sort(key=lambda e: e["expense_date"])
    expenses = [{"expense_id": i, **e} for i, e in enumerate(exp_rows, 1)]

    # Operating budget: actual = SUM(expenses); allocated = actual / ratio
    ob = scn["operating_budget"]
    planted = {(o["department"], o["year"], o["quarter"]): o["ratio"] for o in ob["planted_overruns"]}
    actual = defaultdict(Decimal)
    for e in expenses:
        d = e["expense_date"]
        actual[(e["department"], d.year, quarter_of(d))] += e["amount"]
    budget = []
    for (dept, year, q) in sorted(actual, key=lambda k: (k[1], k[2], k[0])):
        ratio = planted.get((dept, year, q)) or rng.uniform(*ob["normal_ratio"])
        spent = actual[(dept, year, q)]
        budget.append(dict(budget_id=len(budget) + 1, year=year, quarter=q, department=dept,
                           allocated_budget=(spent / Decimal(str(ratio))).quantize(CENT, ROUND_HALF_UP),
                           actual_spend=spent))

    return {"regions": regions, "products": products, "customers": customers, "sales": sales,
            "subscriptions": subscriptions, "marketing": marketing, "expenses": expenses,
            "operating_budget": budget}


# --- load into Postgres -----------------------------------------------------

def write(tables: dict[str, list[dict]], database_url: str, verbose: bool = True) -> None:
    engine = create_engine(database_url)
    try:
        with engine.begin() as conn:  # one transaction: all or nothing
            for stmt in DDL.split(";"):
                if stmt.strip():
                    conn.exec_driver_sql(stmt)
            for name, rows in tables.items():
                cols = list(rows[0])
                sql = (f"INSERT INTO {name} ({', '.join(cols)}) "
                       f"VALUES ({', '.join(f'%({c})s' for c in cols)})")
                conn.exec_driver_sql(sql, rows)
                if verbose:
                    print(f"  {name:18} {len(rows):>6} rows")
    finally:
        engine.dispose()


def run(database_url: str, scenario_path: Path = SCENARIO_PATH, verbose: bool = True) -> None:
    scn = load_scenario(scenario_path)
    if verbose:
        print(f"Generating from {scenario_path.name} (seed={scn['meta']['seed']}, "
              f"{scn['meta']['start_date']} to {scn['meta']['end_date']})...")
    write(generate(scn), database_url, verbose)
    if verbose:
        print("Done.")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--database-url", help="defaults to DATABASE_URL from .env")
    parser.add_argument("--scenario", type=Path, default=SCENARIO_PATH)
    args = parser.parse_args()
    if args.database_url:
        url = args.database_url
    else:
        from bi_agent import config
        url = config.DATABASE_URL
    run(url, args.scenario)


if __name__ == "__main__":
    main()
