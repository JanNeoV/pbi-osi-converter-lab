"""A narrow bridge from the trusted conversion_demo metric view to Snowflake SQL."""
from dataclasses import dataclass
from hashlib import sha256
import re

import sqlglot
from sqlglot import exp
import yaml

from .conversion_demo import FIXTURE, METRICS

INPUT = FIXTURE / "targets/databricks/metric_view.yaml"
ORIGIN = "demo.semantic_interop"
DIMS = ("session_month", "sales_channel")
GRAIN_DIMS = {"overall": (), "channel": ("sales_channel",), "month": ("session_month",),
              "month_channel": DIMS, "empty": ()}
TARGETS = ("databricks", "snowflake")
VARIANTS = ("base", "extra")
HEADER = ("case_id", "grain", *DIMS, *METRICS)
CUTOFF = " < DATE '2020-01-01'"


def digest(text):
    return sha256(text.encode("utf-8")).hexdigest()


def literal(value):
    if value is None:
        return "NULL"
    return "'" + str(value).replace("'", "''") + "'"


def fixture_sql(conn, prefix):
    """Use the same typed synthetic rows in both SQL editors, with no stages or files."""
    statements = []
    for name in ("sessions", "orders"):
        cursor = conn.execute(f"SELECT * FROM raw_{name} ORDER BY 1")
        cols = [(c[0], str(c[1]).replace("VARCHAR", "STRING")) for c in cursor.description]
        casts = ",\n  ".join(f"CAST(v.{key} AS {typ}) AS {key}" for key, typ in cols)
        rows = ",\n  ".join("(" + ", ".join(map(literal, row)) + ")" for row in cursor.fetchall())
        if not rows:
            typed_nulls = ", ".join(f"CAST(NULL AS {typ}) AS {key}" for key, typ in cols)
            statements.append(f"CREATE VIEW {prefix}{name} AS SELECT {typed_nulls} WHERE FALSE;")
            continue
        names = ", ".join(key for key, _ in cols)
        statements.append(f"CREATE VIEW {prefix}{name} AS\nSELECT\n  {casts}\n"
                          f"FROM (VALUES\n  {rows}\n) AS v({names});")
    return "\n\n".join(statements)


def fields(spec, section, expected):
    items = spec[section]
    if len(items) != len(expected) or {i["name"] for i in items} != set(expected):
        raise ValueError(f"Unexpected {section} inventory")
    if any(set(i) - {"name", "expr", "comment"} for i in items):
        raise ValueError(f"Unmapped metadata in {section}")
    return {i["name"]: i["expr"] for i in items}


def snow_sql(expr):
    return expr.sql(dialect="snowflake", unsupported_level=sqlglot.ErrorLevel.RAISE)


def translate(text, columns, *, extra_nodes=()):
    """Keep FILTER inside the aggregate. SQLGlot emits IFF and preserves DISTINCT."""
    expr = sqlglot.parse_one(text, read="databricks")
    allowed = (exp.Column, exp.Identifier, exp.Literal, exp.Boolean, exp.EQ, exp.Div,
               exp.Distinct, exp.Count, exp.Sum, exp.Filter, exp.Where, exp.Cast,
               exp.DataType, exp.TimestampTrunc, exp.Var, exp.Paren, exp.Nullif) + extra_nodes
    for part in expr.walk():
        if not isinstance(part, allowed):
            raise ValueError(f"Unsupported expression node {part.key}")
        if isinstance(part, exp.Column):
            if part.table or part.name not in columns:
                raise ValueError(f"Unbound column {part}")
            part.set("table", exp.to_identifier("activity"))
    return snow_sql(expr)


@dataclass(frozen=True)
class Definition:
    target: str
    name: str
    source: str
    dimensions: dict
    measures: dict
    ddl: str


def definitions(text, namespace, variant):
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]*\.[a-zA-Z][a-zA-Z0-9_]*", namespace):
        raise ValueError("Expected two plain identifiers, e.g. demo.semantic_interop")
    if variant not in VARIANTS:
        raise ValueError("Unknown fixture")
    prefix = f"{namespace}.check_{variant}_"
    name = prefix + "conversion"
    bound = text.replace(ORIGIN + ".", prefix)
    spec = yaml.safe_load(bound)
    if set(spec) != {"version", "comment", "source", "filter", "dimensions", "measures"} \
            or spec["version"] != "1.1":
        raise ValueError("Requires the SQL-source YAML 1.1 fixture. Separate joins are unsupported.")
    dims = fields(spec, "dimensions", DIMS)
    metrics = fields(spec, "measures", METRICS)
    sql = spec["source"].strip()
    query = sqlglot.parse_one(sql, read="databricks")
    tables = sorted(".".join(p.name for p in t.parts) for t in query.find_all(exp.Table))
    if not isinstance(query, exp.Select) or tables != [prefix + "orders", prefix + "sessions"]:
        raise ValueError("Expected only the two bound fixture relations")
    db_source = f"SELECT * FROM (\n{sql}\n) AS activity WHERE {spec['filter']}"
    db_ddl = f"CREATE VIEW {name} WITH METRICS LANGUAGE YAML AS\n$$\n{bound.strip()}\n$$;"
    db = Definition("databricks", name, db_source, dims, metrics, db_ddl)

    def convert(expr):
        return translate(expr, query.named_selects)

    sf_source = f"SELECT * FROM (\n{snow_sql(query)}\n) AS activity WHERE {convert(spec['filter'])}"
    sf_dims = {d: convert(dims[d]) for d in DIMS}
    sf_metrics = {m: convert(metrics[m]) for m in METRICS}
    return db, snowflake_definition(prefix, sf_source, sf_dims, sf_metrics)


def snowflake_definition(prefix, sf_source, sf_dims, sf_metrics):
    name = prefix + "conversion"

    def clause(expressions):
        return ",\n  ".join(f"activity.{key} AS {value}" for key, value in expressions.items())

    sf_ddl = (f"CREATE VIEW {prefix}source AS\n{sf_source};\n\n"
              f"CREATE SEMANTIC VIEW {name}\nTABLES (activity AS {prefix}source)\n"
              f"DIMENSIONS (\n  {clause(sf_dims)}\n)\nMETRICS (\n  {clause(sf_metrics)}\n);")
    return Definition("snowflake", name, sf_source, sf_dims, sf_metrics, sf_ddl)


def select_sql(view, grain, *, local=False):
    """The local path evaluates the emitted expressions, bypassing native metadata."""
    dims = GRAIN_DIMS[grain]
    if local:
        cols = [f"{view.dimensions[d]} AS {d}" for d in dims]
        cols += [f"{view.measures[m]} AS {m}" for m in METRICS]
        source = f"(\n{view.source}\n) AS activity"
        where = f" WHERE {view.dimensions['session_month']}{CUTOFF}" if grain == "empty" else ""
    elif view.target == "snowflake":
        metrics = ", ".join(f"activity.{m} AS {m}" for m in METRICS)
        group = "\n  DIMENSIONS " + ", ".join(f"activity.{d} AS {d}" for d in dims) if dims else ""
        where = f"\n  WHERE activity.session_month{CUTOFF}" if grain == "empty" else ""
        return f"SELECT * FROM SEMANTIC_VIEW(\n  {view.name}\n  METRICS {metrics}{group}{where}\n)"
    else:
        cols = [*dims, *(f"MEASURE({m}) AS {m}" for m in METRICS)]
        source = view.name
        where = f" WHERE session_month{CUTOFF}" if grain == "empty" else ""
    group = " GROUP BY " + ", ".join(dims) if dims else ""
    return "SELECT " + ", ".join(cols) + f"\nFROM {source}{where}{group}"


def export_sql(view, case_id):
    """One CSV per target and variant. Use explicit keys, independent of display order."""
    parts = []
    values = ",\n  ".join(f"COALESCE(CAST({m} AS STRING), '__NULL__') AS {m}" for m in METRICS)
    for grain, dims in GRAIN_DIMS.items():
        month = "'all'"
        if "session_month" in dims:
            month = ("date_format(session_month, 'yyyy-MM-dd')" if view.target == "databricks"
                     else "TO_CHAR(session_month, 'YYYY-MM-DD')")
        channel = "sales_channel" if "sales_channel" in dims else "'all'"
        parts.append(f"SELECT '{case_id}' AS case_id, '{grain}' AS grain,\n"
                     f"  {month} AS session_month, {channel} AS sales_channel,\n"
                     f"  {values}\nFROM (\n{select_sql(view, grain)}\n) AS q")
    return "\nUNION ALL\n".join(parts) + "\nORDER BY grain, session_month, sales_channel;\n"
