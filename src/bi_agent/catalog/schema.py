"""DB introspection via SQLAlchemy: tables, columns, types, keys, sample values.

Reads what the database itself knows. Business meaning lives in schema_docs.yaml;
catalog/metadata.py merges the two.

    from sqlalchemy import create_engine
    from bi_agent import config
    from bi_agent.catalog.schema import introspect

    tables = introspect(create_engine(config.DATABASE_URL))
    tables["sales"].columns[0]   # Column(name='sale_id', type='INTEGER', ...)
"""

from dataclasses import dataclass, field

from sqlalchemy import (
    Date,
    DateTime,
    Engine,
    Integer,
    MetaData,
    Numeric,
    String,
    func,
    select,
)

MAX_DISTINCT = 10  # list a text column's values only if it has at most this many


@dataclass
class ForeignKey:
    columns: list[str]
    ref_table: str
    ref_columns: list[str]


@dataclass
class Column:
    name: str
    type: str
    nullable: bool
    values: list | None = None  # all distinct values, for low-cardinality text columns
    min: object = None          # for numeric and date columns
    max: object = None


@dataclass
class Table:
    name: str
    columns: list[Column]
    primary_key: list[str]
    foreign_keys: list[ForeignKey] = field(default_factory=list)
    row_count: int = 0


def introspect(engine: Engine, schema: str | None = None) -> dict[str, Table]:
    """Return every table in the schema, keyed by table name."""
    meta = MetaData()
    meta.reflect(bind=engine, schema=schema)
    tables = {}
    with engine.connect() as conn:
        for t in meta.sorted_tables:
            columns = []
            for c in t.columns:
                col = Column(c.name, str(c.type), c.nullable)
                if isinstance(c.type, String):
                    vals = conn.execute(
                        select(c).distinct().where(c.is_not(None)).order_by(c).limit(MAX_DISTINCT + 1)
                    ).scalars().all()
                    if len(vals) <= MAX_DISTINCT:
                        col.values = list(vals)
                elif isinstance(c.type, (Integer, Numeric, Date, DateTime)) and not (c.primary_key or c.foreign_keys):
                    col.min, col.max = conn.execute(select(func.min(c), func.max(c))).one()
                columns.append(col)
            tables[t.name] = Table(
                name=t.name,
                columns=columns,
                primary_key=[c.name for c in t.primary_key.columns],
                foreign_keys=[
                    ForeignKey([e.parent.name for e in fk.elements], fk.referred_table.name,
                               [e.column.name for e in fk.elements])
                    for fk in t.foreign_key_constraints
                ],
                row_count=conn.execute(select(func.count()).select_from(t)).scalar(),
            )
    return tables
