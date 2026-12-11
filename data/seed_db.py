"""Seed the Postgres BI database with deterministic synthetic data.

Usage:  python data/seed_db.py

Reads DATABASE_URL from .env, drops and recreates all 15 tables, and fills them.
Every run produces identical data (fixed seed, fixed snapshot date), so eval
gold answers stay valid.
"""

import random
from collections import defaultdict
from datetime import date, datetime, time, timedelta

from sqlalchemy import create_engine

from bi_agent import config

SEED = 42
START = date(2023, 1, 1)
AS_OF = date(2026, 11, 30)  # snapshot date: nothing happens after this
AS_OF_END = datetime.combine(AS_OF, time(23, 59, 59))

REGIONS = ["North", "South", "East", "West"]
DEPARTMENTS = ["IT", "HR", "Sales", "Marketing", "Finance", "Operations", "R&D"]
CHANNELS = ["FB", "GAds", "LI", "Twitter", "Organic", "Referral", "Email"]
COUNTRIES = ["USA", "UK", "India", "Canada"]
WAREHOUSES = ["WH_North", "WH_South", "WH_Main", "WH_East"]
SUPPLIERS = ["Supplier_A", "Supplier_B", "Supplier_C", "Supplier_D"]
CHURN_REASONS = ["Price", "Service", "Competitor", "No Usage"]
SECONDARY_REASONS = CHURN_REASONS + ["Missing Features", "Onboarding"]

# (name, category, base_price, production_cost) -- list order defines product_id
PRODUCTS = [
    ("SaaS Pro", "Software", 99.99, 10.00),
    ("SaaS Elite", "Software", 199.99, 15.00),
    ("SaaS Basic", "Software", 49.99, 5.00),
    ("Enterprise Plan", "Enterprise", 999.99, 100.00),
    ("Consulting Hr", "Service", 150.00, 100.00),
    ("Hardware Key", "Hardware", 25.00, 5.00),
    ("Training Pack", "Content", 500.00, 50.00),
]
PRODUCT_SALES_WEIGHTS = [25, 15, 30, 5, 10, 8, 7]
SUBSCRIPTION_PLANS = ["SaaS Basic", "SaaS Pro", "SaaS Elite", "Enterprise Plan"]
SHELF_LIFE_DAYS = {"Hardware": 1825, "Content": 730}  # NULL for everything else
RESOLUTION_HOURS = {"High": (0.5, 8), "Medium": (2, 24), "Low": (8, 72)}
ROLE_QUOTA = {"Sales Rep": 50_000, "Senior Sales Rep": 75_000, "Account Executive": 100_000}

DDL = """
DROP TABLE IF EXISTS sales, customers, products, regions, marketing, subscriptions,
    support_tickets, inventory, employee_performance, website_traffic, expenses,
    competitor_metrics, churn_analysis, product_reviews, operating_budget CASCADE;

CREATE TABLE regions (
    region_id           INTEGER PRIMARY KEY,
    name                TEXT NOT NULL UNIQUE,
    manager             TEXT,
    budget_allocated    NUMERIC(14,2),
    target_revenue      NUMERIC(14,2),
    active_reps         INTEGER,
    population_coverage INTEGER,
    office_count        INTEGER,
    tax_rate            NUMERIC(6,4),
    seasonality_factor  NUMERIC(4,2)
);

CREATE TABLE products (
    product_id      INTEGER PRIMARY KEY,
    name            TEXT NOT NULL UNIQUE,
    category        TEXT,
    base_price      NUMERIC(10,2),
    production_cost NUMERIC(10,2),
    stock_level     INTEGER,
    release_date    DATE,
    rating          NUMERIC(3,2),
    returns_count   INTEGER,
    shelf_life_days INTEGER
);

CREATE TABLE customers (
    customer_id         INTEGER PRIMARY KEY,
    name                TEXT NOT NULL,
    email               TEXT UNIQUE,
    country             TEXT,
    signup_date         DATE NOT NULL,
    loyalty_tier        TEXT,
    total_spend         NUMERIC(12,2),
    acquisition_channel TEXT,
    last_login          DATE,
    age                 INTEGER,
    CHECK (last_login >= signup_date)
);

CREATE TABLE sales (
    transaction_id INTEGER PRIMARY KEY,
    revenue        NUMERIC(12,2),
    date           DATE NOT NULL,
    region_id      INTEGER NOT NULL REFERENCES regions,
    product_id     INTEGER NOT NULL REFERENCES products,
    customer_id    INTEGER NOT NULL REFERENCES customers,
    discount       NUMERIC(4,2),
    quantity       INTEGER,
    unit_price     NUMERIC(10,2),
    tax            NUMERIC(12,2)
);

CREATE TABLE subscriptions (
    sub_id        INTEGER PRIMARY KEY,
    customer_id   INTEGER NOT NULL REFERENCES customers,
    plan_name     TEXT NOT NULL,
    monthly_price NUMERIC(10,2),
    start_date    DATE NOT NULL,
    expiry_date   DATE NOT NULL,
    status        TEXT NOT NULL,
    renewal_count INTEGER,
    churn_reason  TEXT,
    auto_renew    BOOLEAN,
    CHECK (expiry_date >= start_date)
);

CREATE TABLE churn_analysis (
    churn_id             INTEGER PRIMARY KEY,
    customer_id          INTEGER NOT NULL REFERENCES customers,
    sub_id               INTEGER NOT NULL REFERENCES subscriptions,
    churn_date           DATE NOT NULL,
    primary_reason       TEXT NOT NULL,
    secondary_reason     TEXT,
    retention_offered    BOOLEAN,
    feedback_score       INTEGER,
    account_age_months   INTEGER,
    switch_to_competitor BOOLEAN,
    refund_granted       BOOLEAN
);

CREATE TABLE support_tickets (
    ticket_id             INTEGER PRIMARY KEY,
    customer_id           INTEGER NOT NULL REFERENCES customers,
    issue_type            TEXT,
    priority              TEXT,
    status                TEXT NOT NULL,
    created_date          TIMESTAMP NOT NULL,
    resolved_date         TIMESTAMP,
    agent_name            TEXT,
    resolution_time_hrs   NUMERIC(6,2),
    customer_satisfaction INTEGER,
    CHECK (resolved_date >= created_date),
    CHECK ((status = 'Open') = (resolved_date IS NULL))
);

CREATE TABLE product_reviews (
    review_id         INTEGER PRIMARY KEY,
    product_id        INTEGER NOT NULL REFERENCES products,
    customer_id       INTEGER NOT NULL REFERENCES customers,
    rating            INTEGER,
    review_date       DATE,
    sentiment_score   NUMERIC(4,2),
    verified_purchase BOOLEAN,
    helpful_votes     INTEGER,
    review_length     INTEGER,
    platform          TEXT
);

CREATE TABLE inventory (
    entry_id           INTEGER PRIMARY KEY,
    product_id         INTEGER NOT NULL REFERENCES products,
    warehouse_location TEXT,
    quantity_on_hand   INTEGER,
    reorder_point      INTEGER,
    supplier_name      TEXT,
    last_restock_date  DATE,
    unit_weight        NUMERIC(6,2),
    storage_cost       NUMERIC(8,2),
    bin_number         TEXT
);

CREATE TABLE employee_performance (
    emp_id             INTEGER PRIMARY KEY,
    name               TEXT NOT NULL,
    role               TEXT,
    department         TEXT,
    quota              NUMERIC(12,2),
    actual_sales       NUMERIC(12,2),
    bonus_percentage   NUMERIC(6,2),
    join_date          DATE,
    training_completed BOOLEAN,
    review_score       NUMERIC(3,2)
);

CREATE TABLE website_traffic (
    traffic_id            INTEGER PRIMARY KEY,
    date                  DATE NOT NULL,
    sessions              INTEGER,
    users                 INTEGER,
    bounce_rate           NUMERIC(5,2),
    avg_session_duration  NUMERIC(7,2),
    pageviews_per_session NUMERIC(5,2),
    conversion_rate       NUMERIC(5,2),
    conversions           INTEGER,
    device_type           TEXT,
    traffic_source        TEXT,
    UNIQUE (date, device_type)
);

CREATE TABLE expenses (
    expense_id      INTEGER PRIMARY KEY,
    category        TEXT,
    amount          NUMERIC(12,2),
    date            DATE NOT NULL,
    department      TEXT,
    vendor_name     TEXT,
    payment_method  TEXT,
    tax_deductible  BOOLEAN,
    approval_status TEXT,
    description     TEXT
);

CREATE TABLE operating_budget (
    budget_id        INTEGER PRIMARY KEY,
    year             INTEGER NOT NULL,
    quarter          TEXT NOT NULL,
    department       TEXT NOT NULL,
    allocated_budget NUMERIC(14,2),
    actual_spend     NUMERIC(14,2),
    variance         NUMERIC(14,2),
    approved_by      TEXT,
    last_updated     DATE,
    notes            TEXT,
    UNIQUE (year, quarter, department)
);

CREATE TABLE marketing (
    campaign_id INTEGER PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,
    channel     TEXT,
    spend       NUMERIC(12,2),
    clicks      INTEGER,
    conversions INTEGER,
    date        DATE NOT NULL,
    impressions INTEGER,
    roi         NUMERIC(8,2),
    region_id   INTEGER REFERENCES regions
);

CREATE TABLE competitor_metrics (
    comp_id           INTEGER PRIMARY KEY,
    competitor_name   TEXT NOT NULL,
    product_name      TEXT,
    market_price      NUMERIC(10,2),
    market_share      NUMERIC(5,2),
    rating            NUMERIC(3,2),
    year              INTEGER,
    tech_score        NUMERIC(4,2),
    region            TEXT,
    ad_spend_estimate NUMERIC(12,2)
);
"""


# --- date helpers ---------------------------------------------------------

def date_between(rng: random.Random, lo: date, hi: date) -> date:
    return lo + timedelta(days=rng.randint(0, (hi - lo).days))


def add_months(d: date, n: int) -> date:
    m = d.month - 1 + n
    return date(d.year + m // 12, m % 12 + 1, min(d.day, 28))


def months_between(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + b.month - a.month - (b.day < a.day)


# --- data generation (pure: same seed -> same rows) -----------------------

def generate(seed: int = SEED) -> dict[str, list[dict]]:
    """Build every table's rows. Dict order is foreign-key-safe insert order."""
    rng = random.Random(seed)
    t: dict[str, list[dict]] = {}

    # Regions
    t["regions"] = []
    for i, name in enumerate(REGIONS, 1):
        budget = round(rng.uniform(800_000, 1_500_000), 2)
        t["regions"].append(dict(
            region_id=i, name=name, manager=f"Manager_{name}",
            budget_allocated=budget,
            target_revenue=round(rng.uniform(90_000, 115_000), 2),  # 2026 target
            active_reps=rng.randint(5, 20),
            population_coverage=rng.randint(10_000, 500_000),
            office_count=rng.randint(1, 4),
            tax_rate=rng.choice([0.06, 0.07, 0.08, 0.0825, 0.09]),
            seasonality_factor=round(rng.uniform(0.9, 1.3), 2),
        ))
    tax_rate = {r["region_id"]: r["tax_rate"] for r in t["regions"]}

    # Products (stock_level and rating are derived further down)
    t["products"] = []
    for i, (name, category, price, cost) in enumerate(PRODUCTS, 1):
        t["products"].append(dict(
            product_id=i, name=name, category=category,
            base_price=price, production_cost=cost, stock_level=0,
            release_date=date_between(rng, date(2019, 1, 1), date(2022, 12, 31)),
            rating=None, returns_count=rng.randint(0, 50),
            shelf_life_days=SHELF_LIFE_DAYS.get(category),
        ))

    # Customers (total_spend and loyalty_tier are derived from sales)
    t["customers"] = []
    for i in range(1, 501):
        signup = date_between(rng, START, date(2025, 12, 31))
        t["customers"].append(dict(
            customer_id=i, name=f"Customer_{i}", email=f"user{i}@example.com",
            country=rng.choice(COUNTRIES), signup_date=signup,
            loyalty_tier=None, total_spend=0.0,
            acquisition_channel=rng.choice(CHANNELS),
            last_login=max(signup, AS_OF - timedelta(days=rng.randint(0, 365))),
            age=rng.randint(20, 60),
        ))
    customers = {c["customer_id"]: c for c in t["customers"]}

    # Sales: product_id / region_id keys, price from products, tax from region
    t["sales"] = []
    spend: dict[int, float] = defaultdict(float)
    purchased: set[tuple[int, int]] = set()
    for i in range(1, 2001):
        product = rng.choices(t["products"], weights=PRODUCT_SALES_WEIGHTS)[0]
        cust = customers[rng.randint(1, 500)]
        region_id = rng.randint(1, len(REGIONS))
        qty = rng.randint(1, 5)
        discount = rng.choice([0.0, 0.05, 0.1, 0.2])
        revenue = round(product["base_price"] * qty * (1 - discount), 2)
        t["sales"].append(dict(
            transaction_id=i, revenue=revenue,
            date=date_between(rng, cust["signup_date"], AS_OF),
            region_id=region_id, product_id=product["product_id"],
            customer_id=cust["customer_id"], discount=discount, quantity=qty,
            unit_price=product["base_price"],
            tax=round(revenue * tax_rate[region_id], 2),
        ))
        spend[cust["customer_id"]] += revenue
        purchased.add((cust["customer_id"], product["product_id"]))

    # total_spend = SUM(sales.revenue); tier = rank by spend (top 100 Gold, next 150 Silver)
    ranked = sorted(t["customers"], key=lambda c: spend[c["customer_id"]], reverse=True)
    for rank, c in enumerate(ranked):
        c["total_spend"] = round(spend[c["customer_id"]], 2)
        c["loyalty_tier"] = "Gold" if rank < 100 else "Silver" if rank < 250 else "Bronze"

    # Subscriptions: expiry derived from start; active ones expire after AS_OF
    plans = [p for p in t["products"] if p["name"] in SUBSCRIPTION_PLANS]
    t["subscriptions"] = []
    for i in range(1, 801):
        cust = customers[rng.randint(1, 500)]
        plan = rng.choice(plans)
        start = date_between(rng, cust["signup_date"], date(2025, 12, 31))
        elapsed = months_between(start, AS_OF)
        if rng.random() < 0.7:
            status, reason, auto_renew = "Active", None, rng.random() < 0.85
            months = elapsed + 1
            while add_months(start, months) <= AS_OF:
                months += 1
        else:
            status, reason, auto_renew = "Canceled", rng.choice(CHURN_REASONS), False
            months = rng.randint(1, elapsed)
        t["subscriptions"].append(dict(
            sub_id=i, customer_id=cust["customer_id"], plan_name=plan["name"],
            monthly_price=plan["base_price"], start_date=start,
            expiry_date=add_months(start, months), status=status,
            renewal_count=months - 1, churn_reason=reason, auto_renew=auto_renew,
        ))

    # Churn analysis: one row per sampled canceled subscription
    canceled = [s for s in t["subscriptions"] if s["status"] == "Canceled"]
    chosen = sorted(rng.sample(canceled, 100), key=lambda s: s["sub_id"])
    t["churn_analysis"] = []
    for i, sub in enumerate(chosen, 1):
        primary = sub["churn_reason"]
        secondary = rng.choice([r for r in SECONDARY_REASONS if r != primary] + [None])
        switched = "Competitor" in (primary, secondary) or rng.random() < 0.1
        t["churn_analysis"].append(dict(
            churn_id=i, customer_id=sub["customer_id"], sub_id=sub["sub_id"],
            churn_date=sub["expiry_date"], primary_reason=primary,
            secondary_reason=secondary, retention_offered=rng.random() < 0.5,
            feedback_score=rng.randint(1, 10),
            account_age_months=months_between(
                customers[sub["customer_id"]]["signup_date"], sub["expiry_date"]),
            switch_to_competitor=switched, refund_granted=rng.random() < 0.3,
        ))

    # Support tickets: resolved = created + resolution time; open tickets unresolved
    t["support_tickets"] = []
    for i in range(1, 301):
        cust = customers[rng.randint(1, 500)]
        priority = rng.choice(list(RESOLUTION_HOURS))
        created = datetime.combine(
            date_between(rng, cust["signup_date"], AS_OF),
            time(rng.randint(8, 19), rng.randint(0, 59)),
        )
        hours = round(rng.uniform(*RESOLUTION_HOURS[priority]), 2)
        resolved = created + timedelta(hours=hours)
        recent = created.date() > AS_OF - timedelta(days=30)
        is_open = rng.random() < (0.6 if recent else 0.03) or resolved > AS_OF_END
        satisfaction = max(1, min(5, 5 - int(hours // 12) + rng.randint(-1, 1)))
        t["support_tickets"].append(dict(
            ticket_id=i, customer_id=cust["customer_id"],
            issue_type=rng.choice(["Bug", "Feature", "Billing", "Login"]),
            priority=priority, status="Open" if is_open else "Closed",
            created_date=created,
            resolved_date=None if is_open else resolved,
            agent_name=rng.choice(["Agent Smith", "Agent Doe", "Agent Johnson"]),
            resolution_time_hrs=None if is_open else hours,
            customer_satisfaction=None if is_open else satisfaction,
        ))

    # Product reviews: verified_purchase = customer actually bought the product
    t["product_reviews"] = []
    ratings: dict[int, list[int]] = defaultdict(list)
    for i in range(1, 201):
        product_id = rng.randint(1, len(PRODUCTS))
        cust = customers[rng.randint(1, 500)]
        rating = rng.randint(1, 5)
        sentiment = max(-1.0, min(1.0, (rating - 3) * 0.4 + rng.uniform(-0.15, 0.15)))
        t["product_reviews"].append(dict(
            review_id=i, product_id=product_id, customer_id=cust["customer_id"],
            rating=rating,
            review_date=date_between(rng, max(cust["signup_date"], date(2024, 1, 1)), AS_OF),
            sentiment_score=round(sentiment, 2),
            verified_purchase=(cust["customer_id"], product_id) in purchased,
            helpful_votes=rng.randint(0, 10), review_length=rng.randint(20, 800),
            platform=rng.choice(["Web", "iOS", "Android"]),
        ))
        ratings[product_id].append(rating)
    for p in t["products"]:  # products.rating = AVG(product_reviews.rating)
        r = ratings[p["product_id"]]
        p["rating"] = round(sum(r) / len(r), 2) if r else None

    # Inventory: products.stock_level = SUM(inventory.quantity_on_hand)
    t["inventory"] = []
    entry_id = 0
    for p in t["products"]:
        supplier = rng.choice(SUPPLIERS)
        weight = round(rng.uniform(0.1, 2.0), 2)
        for wh in WAREHOUSES:
            entry_id += 1
            qty = rng.randint(0, 40) if rng.random() < 0.2 else rng.randint(0, 500)
            t["inventory"].append(dict(
                entry_id=entry_id, product_id=p["product_id"], warehouse_location=wh,
                quantity_on_hand=qty, reorder_point=rng.randint(50, 100),
                supplier_name=supplier,
                last_restock_date=date_between(rng, AS_OF - timedelta(days=180), AS_OF),
                unit_weight=weight, storage_cost=round(rng.uniform(1, 10), 2),
                bin_number=f"Bin_{rng.choice('ABCD')}{rng.randint(1, 20)}",
            ))
            p["stock_level"] += qty

    # Employee performance (sales team)
    t["employee_performance"] = []
    for i in range(1, 21):
        role = rng.choice(list(ROLE_QUOTA))
        quota = ROLE_QUOTA[role]
        actual = round(quota * rng.uniform(0.4, 1.6), 2)
        t["employee_performance"].append(dict(
            emp_id=i, name=f"Rep_{i}", role=role, department="Sales",
            quota=quota, actual_sales=actual,
            bonus_percentage=round(actual / quota * 10, 2),
            join_date=date_between(rng, date(2018, 1, 1), date(2025, 6, 30)),
            training_completed=rng.random() < 0.8,
            review_score=round(rng.uniform(3.0, 5.0), 2),
        ))

    # Website traffic: one row per day per device
    t["website_traffic"] = []
    day, traffic_id = START, 0
    while day <= AS_OF:
        for device in ["Desktop", "Mobile"]:
            traffic_id += 1
            mobile = device == "Mobile"
            sessions = rng.randint(1000, 5000)
            conversions = int(sessions * rng.uniform(0.005, 0.03 if mobile else 0.05))
            t["website_traffic"].append(dict(
                traffic_id=traffic_id, date=day, sessions=sessions,
                users=int(sessions * rng.uniform(0.6, 0.9)),
                bounce_rate=round(rng.uniform(45, 65) if mobile else rng.uniform(30, 50), 2),
                avg_session_duration=round(rng.uniform(60, 180) if mobile else rng.uniform(150, 300), 2),
                pageviews_per_session=round(rng.uniform(2, 6), 2),
                conversion_rate=round(conversions / sessions * 100, 2),
                conversions=conversions, device_type=device,
                traffic_source=rng.choice(CHANNELS),
            ))
        day += timedelta(days=1)

    # Expenses
    t["expenses"] = []
    for i in range(1, 501):
        category = rng.choice(["Travel", "Software", "Marketing", "Office Supplies", "Salaries", "Utilities"])
        amount = round(rng.uniform(100, 10_000), 2)
        dept = rng.choice(DEPARTMENTS)
        t["expenses"].append(dict(
            expense_id=i, category=category, amount=amount,
            date=date_between(rng, START, AS_OF), department=dept,
            vendor_name=f"Vendor_{rng.randint(1, 50)}",
            payment_method=rng.choice(["Card", "Bank Transfer", "Invoice"]),
            # Some large IT expenses are non-deductible (eval scenario)
            tax_deductible=not (dept == "IT" and amount > 5000 and rng.random() < 0.3),
            approval_status=rng.choices(["Approved", "Pending", "Rejected"], weights=[85, 10, 5])[0],
            description=f"{category} expense for {dept}",
        ))

    # Operating budget: variance = allocated - actual (negative = overspend)
    t["operating_budget"] = []
    budget_id = 0
    for year in [2024, 2025, 2026]:
        for q in range(1, 5):
            quarter_end = add_months(date(year, 3 * q, 1), 1) - timedelta(days=1)
            for dept in DEPARTMENTS:
                budget_id += 1
                alloc = round(rng.uniform(50_000, 200_000), 2)
                factor = rng.choice([0.9, 1.0, 1.05, 1.2]) + rng.uniform(-0.02, 0.02)
                actual = round(alloc * factor, 2)
                t["operating_budget"].append(dict(
                    budget_id=budget_id, year=year, quarter=f"Q{q}", department=dept,
                    allocated_budget=alloc, actual_spend=actual,
                    variance=round(alloc - actual, 2), approved_by="CFO",
                    last_updated=min(quarter_end, AS_OF),
                    notes=f"Budget for {dept} {year} Q{q}",
                ))

    # Marketing campaigns
    t["marketing"] = []
    for i in range(1, 101):
        spend_amt = round(rng.uniform(1000, 5000), 2)
        conversions = rng.randint(10, 300)
        if rng.random() < 0.05:  # "best campaign" outliers
            spend_amt, conversions = 2000.0, 1000
        clicks = conversions * rng.randint(10, 30)
        t["marketing"].append(dict(
            campaign_id=i, name=f"Campaign_{i:03d}", channel=rng.choice(CHANNELS),
            spend=spend_amt, clicks=clicks, conversions=conversions,
            date=date_between(rng, START, AS_OF),
            impressions=clicks * rng.randint(10, 50),
            roi=round(conversions * 100 / spend_amt, 2),  # revenue proxy: $100/conversion
            region_id=rng.randint(1, len(REGIONS)),
        ))

    # Competitor metrics: 3 competitors x 3 years
    t["competitor_metrics"] = []
    comp_id = 0
    for name in ["Comp_A", "Comp_B", "Comp_C"]:
        for year in [2024, 2025, 2026]:
            comp_id += 1
            t["competitor_metrics"].append(dict(
                comp_id=comp_id, competitor_name=name, product_name="Standard Plan",
                market_price=rng.choice([89.99, 110.00, 129.99]),
                market_share=round(rng.uniform(5, 20), 2),
                rating=round(rng.uniform(3.5, 4.8), 2), year=year,
                tech_score=round(rng.uniform(6.0, 9.5), 2), region="Global",
                ad_spend_estimate=round(rng.uniform(20_000, 120_000), 2),
            ))

    return t


# --- load into Postgres ---------------------------------------------------

def write(tables: dict[str, list[dict]]) -> None:
    engine = create_engine(config.DATABASE_URL)
    with engine.begin() as conn:  # one transaction: all or nothing
        for stmt in DDL.split(";"):
            if stmt.strip():
                conn.exec_driver_sql(stmt)
        for name, rows in tables.items():
            cols = list(rows[0])
            sql = (f"INSERT INTO {name} ({', '.join(cols)}) "
                   f"VALUES ({', '.join(f'%({c})s' for c in cols)})")
            conn.exec_driver_sql(sql, rows)
            print(f"  {name:22} {len(rows):>5} rows")


def seed() -> None:
    print(f"Seeding (seed={SEED}, snapshot={AS_OF})...")
    write(generate())
    print("Done.")


if __name__ == "__main__":
    seed()
