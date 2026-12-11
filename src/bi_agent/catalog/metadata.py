"""Merges introspected schema with schema_docs.yaml into compact prompt context.

The database gives structure (types, keys, real values, ranges); the YAML gives
meaning (descriptions, units, pitfalls, metric formulas). check() reports where
the two disagree, so stale docs are caught before they mislead the agent.

    from sqlalchemy import create_engine
    from bi_agent import config
    from bi_agent.catalog.metadata import catalog_context

    print(catalog_context(create_engine(config.DATABASE_URL)))
"""

from pathlib import Path

import yaml
from sqlalchemy import Engine

from bi_agent.catalog.schema import Column, Table, introspect
from bi_agent.config import PROJECT_ROOT

DOCS_PATH = PROJECT_ROOT / "schema_docs.yaml"


def load_docs(path: Path = DOCS_PATH) -> dict:
    return yaml.safe_load(path.read_text(encoding="utf-8"))


def _column_line(col: Column, table: Table, doc: str | None) -> str:
    parts = [f"  {col.name} {col.type}"]
    if col.name in table.primary_key:
        parts.append("PK")
    for fk in table.foreign_keys:
        if col.name in fk.columns:
            ref = fk.ref_columns[fk.columns.index(col.name)]
            parts.append(f"FK -> {fk.ref_table}.{ref}")
    if not col.nullable and col.name not in table.primary_key:
        parts.append("NOT NULL")
    if col.values is not None:
        if not (doc and all(f"'{v}'" in doc for v in col.values)):  # skip if the doc lists them
            parts.append("values: " + ", ".join(repr(v) for v in col.values))
    elif col.min is not None:
        parts.append(f"range: {col.min} .. {col.max}")
    line = " ".join(parts)
    return f"{line} -- {doc}" if doc else line


def build_context(tables: dict[str, Table], docs: dict) -> str:
    """Render the schema plus its docs as plain text for the LLM prompt."""
    db = docs.get("database", {})
    out = [f"Database: {db.get('dialect', 'postgresql')}, snapshot date {db.get('snapshot_date')}."]
    out += [f"- {n}" for n in db.get("notes", [])]

    table_docs = docs.get("tables", {})
    for name, table in tables.items():
        tdoc = table_docs.get(name, {})
        out.append("")
        header = f"TABLE {name} ({table.row_count} rows)"
        out.append(f"{header}: {tdoc['description']}" if tdoc.get("description") else header)
        if tdoc.get("grain"):
            out.append(f"Grain: {tdoc['grain']}")
        col_docs = tdoc.get("columns", {})
        out += [_column_line(c, table, col_docs.get(c.name)) for c in table.columns]

    if docs.get("metrics"):
        out += ["", "METRICS (not stored; compute with these formulas):"]
        out += [f"- {k}: {v}" for k, v in docs["metrics"].items()]
    if docs.get("relationships"):
        out += ["", "JOINS WITHOUT A FOREIGN KEY:"]
        out += [f"- {r}" for r in docs["relationships"]]
    return "\n".join(out)


def check(tables: dict[str, Table], docs: dict) -> list[str]:
    """List disagreements between the database and the docs. Empty means in sync."""
    problems = []
    table_docs = docs.get("tables", {})
    for name in table_docs.keys() - tables.keys():
        problems.append(f"docs describe table {name}, which is not in the database")
    for name in tables.keys() - table_docs.keys():
        problems.append(f"table {name} has no docs")
    for name in tables.keys() & table_docs.keys():
        col_docs = table_docs[name].get("columns", {})
        cols = {c.name: c for c in tables[name].columns}
        for c in col_docs.keys() - cols.keys():
            problems.append(f"docs describe column {name}.{c}, which is not in the database")
        # When the docs list allowed values ("One of 'A', 'B'"), every real value must be among them.
        for cname, doc in col_docs.items():
            col = cols.get(cname)
            if col and col.values and "One of" in doc:
                for v in col.values:
                    if f"'{v}'" not in doc:
                        problems.append(f"{name}.{cname} has value {v!r}, not listed in the docs")
    return problems


def catalog_context(engine: Engine, docs_path: Path = DOCS_PATH) -> str:
    """Introspect the database and return the prompt context in one call."""
    return build_context(introspect(engine), load_docs(docs_path))
