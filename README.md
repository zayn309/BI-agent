# BI Agent

Ask business questions in plain English and get an answer, a chart and the SQL
behind it. A LangGraph agent turns the question into a read-only PostgreSQL
query, checks and runs it, and explains the result. Gemini writes the SQL.

Example questions: *"Monthly sales revenue in 2026 by region"*, *"Which marketing
channel had the lowest cost per conversion?"*, and follow-ups such as *"why did it change?"*,
which get a breakdown of the change by every dimension that could explain it.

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
