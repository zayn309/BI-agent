# BI Agent

Ask business questions in plain English and get an answer, a chart and the SQL
behind it. A LangGraph agent turns the question into a read-only PostgreSQL
query, checks and runs it, and explains the result. Gemini writes the SQL.

## Examples

The demo data is generated with business patterns planted in it (a Q4 sales lift, a
churn jump after a mid-2025 price change, a region missing its target, a department
overspending), so there are known right answers to test against. These are the
agent's real answers, copied verbatim (shortened where marked ...): from the eval run of
2026-12-12, and the "why" follow-up from a test conversation the same day.

**How did November and December sales compare with January to October?** *(53 s)*
> November and December sales averaged $135,776.51 per month across 7 total months, which
> was higher than the January to October average of $104,518.80 per month across 40 total
> months. ...

Planted: about +30% per month in Nov–Dec. Graded value 0.299 ✅

**How did the cancel rate for subscriptions started after July 2025 compare with earlier ones?** *(32 s)*
> Subscriptions started after July 2025 had a higher cancel rate of 30.49% compared to
> 15.31% for those started on or before July 31, 2025. ...

Planted: about 2× the cancel rate. Graded value 1.99 ✅

Follow-up, **"it's nearly doubled, why is that?"**, answered with a breakdown:
> The total subscription churn rate increased from 15.31 to 30.49 (+99.2%) for
> subscriptions started after July 2025 compared to those started in July 2025 or
> earlier. This overall increase was concentrated in specific segments:
> - Churn Reason: Price +320.9%, Competitor +63.6%, Service -9.7%, No Usage -18.1%
> - Plan: SaaS Pro +133.2%, SaaS Elite +115.7%, SaaS Basic +92.9%, Enterprise Plan -8.5%
> - Acquisition Channel: LI +162.4%, Referral +140.3%, FB +44.3%, Organic +71.0%
>
> ...

Planted: from 1 July 2025 (when SaaS Pro's price rose from $99.99 to $119.99) the cancel
rate doubles for every plan, and *Price* goes from 25% to 60% of churn reasons. The agent
correctly puts *Price* first, without being told.

The smaller differences between plans (e.g. Enterprise -8.5%) are not planted. They come
from the synthetic data itself: the generator draws every sale and subscription at random,
so groups differ by chance even where the scenario applies the same effect everywhere
(Enterprise is only 10% of subscriptions, so it varies most). The agent reports what the
data contains; the planted patterns are the ones to read as findings.

**Which regions are below their 2026 target?** *(31 s)*
> The South region is below its 2026 target, generating $276,111.53 in actual revenue
> against a target of $324,837.09, resulting in a shortfall of -$48,725.56. ...

**Which department and quarter in 2026 went more than 10% over budget?** *(19 s)*
> In Q2 2026, the Operations department went more than 10% over budget, with an actual
> spend of $397,903.92 against an allocated budget of $318,323.14, resulting in a 25.0%
> overspend. ...

**Which marketing channel had the most conversions per dollar spent?** *(24 s)*
> Email was the marketing channel with the most conversions per dollar spent, achieving
> 0.1185 conversions per dollar with a total of 14,812 conversions and $124,944.72 in spend.

## How it works

![Agent graph](docs/agent_graph.png)

| Step | Kind | What it does |
|---|---|---|
| orchestrator | LLM (fast) | Routes the message (data / history / chat / clarify) and rewrites follow-ups as standalone questions |
| metadata | Python | Builds the schema context from the live database plus `schema_docs.yaml` |
| sql_agent | LLM (strong) | Writes one SELECT; on an error it gets the message back and fixes the query (max 3 tries) |
| guard | Python | `sqlglot` check: one read-only query, known tables only, no risky functions, LIMIT ≤ 1000 |
| execute | Python | Runs it as the read-only `bi_reader` user, with a statement timeout |
| verify | Python | Flags empty, NULL, cut-off or implausible results; for "why" questions, ranks which dimensions changed unevenly |
| interpreter | LLM (fast) | Writes the answer from the result, copying numbers exactly |

"Why" questions use a fixed breakdown shape (`dimension, grp, value_before, value_after`),
so the ranking is computed in Python (`analysis.py`), not judged by the LLM.
Charts are picked by rules from the result's shape (`viz/charts.py`), with a
colourblind-safe palette.

## Setup

Needs Python 3.11+, PostgreSQL and a Gemini API key.

```bash
python -m venv .venv
.venv\Scripts\activate            # Windows; on macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"

cp .env.example .env              # then fill in the passwords and the API key
createdb bi                       # or CREATE DATABASE bi; in psql
python scripts/generate_data.py   # builds the 8 demo tables (deterministic)
python scripts/create_reader_user.py
```

## Run

```bash
streamlit run app/streamlit_app.py      # http://localhost:8501
```

Each question is logged to `logs/agent.log` with per-step timings and the SQL.

## Test

```bash
pytest tests --ignore=tests/test_scenario.py   # 83 tests, ~5 s, no LLM calls
pytest tests/test_scenario.py                  # slow: rebuilds a test database and checks the data
```

## Evaluate

```bash
python scripts/run_evals.py                    # all 14 questions, ~7 min
python scripts/run_evals.py --only q4_lift     # one question
```

Runs the questions in `evals/` through the agent. A judge LLM extracts the value
from each answer without seeing the expected one; Python compares it with the key.
Reports go to `evals/results/`. Last run: **14/14**.

The answer key never reaches the agent: nothing in `evals/`, `data/scenario.yaml`
or the planted-effects report is loaded by `src/`.

## Layout

```
app/streamlit_app.py      chat UI
src/bi_agent/
  agent/                  state, prompts, orchestrator, nodes, graph
  catalog/                schema introspection + docs -> prompt context
  db/                     read-only engine and query executor
  safety/                 SQL guard and result checks
  analysis.py             breakdown facts for "why" questions
  viz/charts.py           chart selection
  service.py              ask() / ask_stream(): the app's entry point
schema_docs.yaml          column descriptions and metric formulas for the LLM
scripts/                  data generator, reader user, evals
evals/                    answer keys (never shown to the agent)
tests/
```
