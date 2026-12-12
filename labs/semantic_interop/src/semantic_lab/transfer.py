"""Fixture-scoped binding of the archived MetricFlow -> Ossie -> Metric View export."""
from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
import re

import sqlglot
from sqlglot import exp
import yaml

from .conversion_demo import FIXTURE, METRICS
from .fixtures import LAB
from .view_sql import Definition, snow_sql, snowflake_definition, translate

ARCHIVE = LAB / "results/task05-minimal/metricflow"
NODES = (exp.Identifier, exp.Column, exp.Boolean, exp.Literal, exp.Case, exp.If, exp.EQ,
         exp.And, exp.In, exp.Count, exp.Distinct, exp.Sum, exp.Coalesce, exp.Add,
         exp.Mul, exp.Div, exp.Paren)


def require(condition, message):
    if not condition:
        raise ValueError(message)


def identifier(name):
    require(isinstance(name, str) and re.fullmatch(r"[a-z][a-z0-9_]*", name),
            f"Expected a plain lowercase identifier, received {name!r}")
    return name


def by_name(items):
    result = {identifier(item["name"]): item for item in items}
    require(len(result) == len(items), "Duplicate field, metric or dataset name")
    return result


def ansi(field):
    dialects = field["expression"]["dialects"]
    require(len(dialects) == 1 and dialects[0]["dialect"] == "ANSI_SQL",
            "Select one supported SQL dialect for this expression")
    return dialects[0]["expression"]


@dataclass
class Archive:
    folder: Path
    manifest: dict
    ossie: dict
    target: dict

    @classmethod
    def read(cls, folder):
        def read(name):
            return (folder / name).read_text(encoding="utf-8")
        return cls(folder, json.loads(read("dbt.semantic_manifest.json")),
                   yaml.safe_load(read("output.ossie.yml")), yaml.safe_load(read("output.metric-view.yml")))


def change(source, metric, before, after, reason, status="APPLIED"):
    return dict(source=source, metric=metric, original=before, revised=after,
                justification=reason, status=status)


def provision(conn, archive, prefix):
    """Use the archived dbt transformations and inspect their actual output columns."""
    schemas, statements, audit = {}, [], []
    for dataset in archive.ossie["datasets"]:
        table = identifier(dataset["name"])
        require(table in ("sessions", "orders") and len(dataset["primary_key"]) == 1,
                "Confirm the fixture grain before provisioning")
        key = identifier(dataset["primary_key"][0])
        repeated = conn.execute(f"SELECT COUNT(*) - COUNT(DISTINCT {key}) FROM {prefix}raw_{table}").fetchone()[0]
        require(repeated == 0, f"Resolve missing or duplicate {table}.{key} before joining")
    orphans = conn.execute(f"SELECT COUNT(*) FROM {prefix}raw_orders o WHERE NOT EXISTS ("
                           f"SELECT 1 FROM {prefix}raw_sessions s WHERE s.session_id = o.session_id)").fetchone()[0]
    require(orphans == 0, "Assign each raw order to one originating session")
    for name in ("sessions", "orders"):
        path = f"source-models/{name}.sql"
        original = (archive.folder / path).read_text(encoding="utf-8")
        query = sqlglot.parse_one(original, read="duckdb")
        reviewed = (FIXTURE / "dbt/models" / f"{name}.sql").read_text(encoding="utf-8")
        require(query == sqlglot.parse_one(reviewed, read="duckdb"),
                f"Review changed dbt transformation {path} before provisioning")
        for table in query.find_all(exp.Table):
            table.set("this", exp.to_identifier(prefix.split(".")[-1] + table.name))
            catalog, schema, _ = prefix.split(".")
            table.set("catalog", exp.to_identifier(catalog))
            table.set("db", exp.to_identifier(schema))
        sql = query.sql("databricks")
        statement = f"CREATE VIEW {prefix}{name} AS\n{sql};"
        conn.execute(statement)
        schemas[name] = {c[0] for c in conn.execute(f"DESCRIBE {prefix}{name}").fetchall()}
        statements.append(statement)
        audit.append(change(path, "*", original, statement, "Provision dbt cohort and observation bounds on typed synthetic inputs."))
    return schemas, "\n\n".join(statements), audit


class Bindings:
    def __init__(self, archive, schemas):
        spec = archive.target
        require(set(spec) == {"version", "source", "joins", "dimensions", "measures"}
                and spec["version"] == "1.1", "Review unsupported Metric View shape")
        models = by_name(archive.manifest["semantic_models"])
        datasets = by_name(archive.ossie["datasets"])
        require(set(models) == set(datasets) == set(schemas) == {"sessions", "orders"},
                "Confirm the two physical dbt models")
        self.schemas = schemas
        self.semantic = defaultdict(set)
        self.dimensions = {}
        entities = {}
        for name, dataset in datasets.items():
            model = models[name]
            physical = model["node_relation"]
            require(dataset["source"] == physical["relation_name"] and physical["alias"] == name
                    and exp.to_table(dataset["source"]).name == name,
                    f"Confirm physical relation for {name}")
            fields = by_name(dataset["fields"])
            primary = [e for e in model["entities"] if e["type"] == "primary"]
            require(len(primary) == 1, f"Choose a primary entity for {name}")
            entity = primary[0]
            key = entity["expr"] or entity["name"]
            require(dataset["primary_key"] == [key] and key in schemas[name]
                    and ansi(fields[entity["name"]]) == key, f"Confirm the primary key of {name}")
            entities[name] = entity
            for dim in model["dimensions"]:
                field = dim["name"]
                column = identifier(dim["expr"] or field)
                require(field in fields and "dimension" in fields[field] and ansi(fields[field]) == column
                        and column in schemas[name], f"Confirm the physical column for {name}.{field}")
                self.semantic[f"{entity['name']}__{field}"].add((name, column))
                self.dimensions[name, field] = column

        joins = spec["joins"]
        relationships = archive.ossie["relationships"]
        require(len(joins) == len(relationships) == 1, "Choose the intended relationship")
        join, rel = joins[0], relationships[0]
        self.root, self.child = rel["to"], rel["from"]
        require((self.root, self.child) == ("sessions", "orders")
                and spec["source"] == datasets[self.root]["source"]
                and set(join) == {"name", "source", "using", "cardinality"}
                and join["name"] == self.child and join["source"] == datasets[self.child]["source"]
                and join["cardinality"] == "one_to_many", "Confirm the session-rooted one-to-many relationship")
        key = datasets[self.root]["primary_key"]
        foreign = [e for e in models[self.child]["entities"] if e["type"] == "foreign"
                   and e["name"] == entities[self.root]["name"]]
        require(key == rel["to_columns"] == rel["from_columns"] == join["using"]
                and len(foreign) == 1 and [foreign[0]["expr"]] == key
                and ansi(by_name(datasets[self.child]["fields"])[foreign[0]["name"]]) == key[0]
                and key[0] in schemas[self.child], "Confirm the foreign key and join columns")
        self.key = identifier(key[0])

    def resolve(self, column, origin=None):
        require(len(column.parts) <= 2, f"Review unsupported qualifier {column}")
        name = column.name
        if column.table:
            choices = {(column.table, name)} if name in self.schemas.get(column.table, ()) else set()
        else:
            choices = set(self.semantic.get(name, ()))
            physical = {(table, name) for table, columns in self.schemas.items() if name in columns}
            if origin and origin.table == self.root and origin.name == name:
                physical &= {(self.root, name)}
            choices |= physical
        require(len(choices) == 1, f"Choose one physical column for {column}; candidates {sorted(choices)}")
        return choices.pop()

    def rewrite(self, text, upstream, ratio=False):
        expr = sqlglot.parse_one(text, read="databricks")
        original = sqlglot.parse_one(upstream, read="databricks")
        cols = list(expr.find_all(exp.Column))
        origins = list(original.find_all(exp.Column))
        require(len(cols) == len(origins), "Reconcile the paired Ossie and Databricks expressions")
        provenance = []
        for col, origin in zip(cols, origins, strict=True):
            if not col.table and origin.table == self.root:
                origin.set("table", None)
                # Retain this evidence only if the two names agree.
                proven = exp.column(origin.name, table=self.root)
            else:
                proven = origin
            require(col == origin, f"Reconcile exported references {col} and {origin}")
            provenance.append(proven)
        require(expr == original, "Reconcile differing converter expressions")
        for node in expr.walk():
            require(isinstance(node, NODES), f"Review unsupported expression node {node.key}")
        for col, origin in zip(cols, provenance, strict=True):
            table, field = self.resolve(col, origin)
            col.set("this", exp.to_identifier(f"{table}_{field}"))
            col.set("table", None)
        divisions = list(expr.find_all(exp.Div))
        require((ratio and divisions == [expr]) or (not ratio and not divisions),
                "Review ratio structure and denominator policy")
        if ratio:
            expr.set("this", exp.cast(expr.this.copy(), "DOUBLE"))
            expr.set("expression", exp.Nullif(this=expr.expression.copy(), expression=exp.Literal.number(0)))
        return expr.sql("databricks")


def dependents(manifest, failed):
    affected = set(failed)
    for _ in manifest["metrics"]:
        for metric in manifest["metrics"]:
            params = metric["type_params"]
            inputs = [*params["metrics"], params.get("numerator"), params.get("denominator")]
            if any(item and item["name"] in affected for item in inputs):
                affected.add(metric["name"])
    return sorted(affected)


def validate_lineage(archive, metric, source):
    """Check that the upstream business rule is still the rule in the supplied export."""
    params = metric["type_params"]
    kind = metric["type"]
    if kind == "simple":
        measure = params["measure"]["name"]
        origins = [(m["name"], field) for m in archive.manifest["semantic_models"]
                   for field in m["measures"] if field["name"] == measure]
        require(len(origins) == 1, f"Choose the owning model for {measure}")
        table, definition = origins[0]
        dataset = by_name(archive.ossie["datasets"])[table]
        field = by_name(dataset["fields"]).get(measure)
        require(field and ansi(field) == definition["expr"],
                f"Confirm the Ossie field expression for {table}.{measure}")
        column = exp.column(identifier(definition["expr"]), table=table)
        clauses = (metric.get("filter") or {}).get("where_filters", [])
        require(len(clauses) == 1, "Review the simple metric filter")
        # Translate just standalone Dimension calls in this fixture. SQL literals stay opaque.
        template = clauses[0]["where_sql_template"]
        pattern = r"\{\{\s*Dimension\('([a-z][a-z0-9_]+)'\)\s*\}\}"
        parts = re.split(r"('(?:''|[^'])*'|\{\{[^{}]*\}\})", template)
        predicate = "".join(re.sub(pattern, r"\1", p) if p.startswith("{{") else p for p in parts)
        case = exp.Case().when(sqlglot.parse_one(predicate), column)
        agg = definition["agg"]
        require(agg in ("count_distinct", "sum"), f"Review {agg} aggregation for {measure}")
        expected = exp.Count(this=exp.Distinct(expressions=[case])) if agg == "count_distinct" else exp.Sum(this=case)
    elif kind == "ratio":
        numer, denom = (ansi(source[params[k]["name"]]) for k in ("numerator", "denominator"))
        expected = sqlglot.parse_one(f"({numer}) / ({denom})", read="databricks")
    elif kind == "derived":
        deps = {d["name"] for d in params["metrics"]}
        expected = sqlglot.parse_one(params["expr"])
        for col in list(expected.find_all(exp.Column)):
            require(col.name in deps, f"Confirm dependency {col}")
            col.replace(sqlglot.parse_one(ansi(source[col.name])))
    else:
        raise ValueError(f"Review unsupported MetricFlow metric type {kind}")

    def canonical(tree):
        # Compare structure; parentheses are already represented by tree nesting.
        for node in reversed(list(tree.find_all(exp.Paren))):
            node.replace(node.this)
        return tree.sql("databricks", comments=False)
    actual = sqlglot.parse_one(ansi(source[metric["name"]]), read="databricks")
    require(canonical(expected) == canonical(actual), f"Reconcile MetricFlow and exported rule for {metric['name']}")


def candidate(archive, schemas, prefix):
    bindings = Bindings(archive, schemas)
    target = archive.target
    source = by_name(archive.ossie["metrics"])
    manifest = by_name(archive.manifest["metrics"])
    measures = by_name(target["measures"])
    require(set(source) == set(manifest) == set(measures) and set(METRICS) <= set(measures),
            "Reconcile the metric inventories")
    audit, repaired, blocked = [], {}, {}
    for name, measure in measures.items():
        try:
            require(set(measure) == {"name", "expr"}, "Review unsupported measure metadata")
            validate_lineage(archive, manifest[name], source)
            ratio = manifest[name]["type"] == "ratio"
            revised = bindings.rewrite(measure["expr"], ansi(source[name]), ratio)
            reason = "Manifest primary entity and dimension, Ossie field expression, physical schema and joined column scope."
            if ratio:
                reason += " Contract zero_denominator=null and MetricFlow floating division require DOUBLE and NULLIF."
            audit.append(change("output.metric-view.yml + output.ossie.yml + dbt.semantic_manifest.json",
                                name, measure["expr"], revised, reason))
            repaired[name] = revised
        except (ValueError, KeyError, sqlglot.errors.SqlglotError) as error:
            blocked[name] = str(error)
            audit.append(change("output.metric-view.yml", name, measure["expr"], None, str(error), "BLOCKED"))
    if blocked:
        raise Blocked(blocked, dependents(archive.manifest, blocked), audit)

    projections = [f"{table}.{identifier(col)} AS {table}_{col}"
                   for table in (bindings.root, bindings.child) for col in sorted(schemas[table])]
    root, child, key = bindings.root, bindings.child, bindings.key
    joined = (f"SELECT {', '.join(projections)} FROM {prefix}{root} AS {root} "
              f"LEFT JOIN {prefix}{child} AS {child} ON {root}.{key} = {child}.{key}")
    audit.append(change("output.metric-view.yml / joins + output.ossie.yml / relationships", "*",
                        [target["source"], target["joins"]], joined,
                        "Keep every cohort session and each matching order in one SQL source."))
    dims = {}
    fields = by_name(by_name(archive.ossie["datasets"])[root]["fields"])
    for name, dim in by_name(target["dimensions"]).items():
        require(set(dim) == {"name", "expr"} and name in fields and dim["expr"] == ansi(fields[name])
                and dim["expr"] in schemas[root], f"Review dimension {name}")
        dims[name] = f"{root}_{dim['expr']}"
        audit.append(change("output.metric-view.yml / dimensions", name, dim["expr"], dims[name],
                            "Preserve the root dimension on the flattened source."))
    require("session_month" not in dims and {"session_date", "sales_channel", "is_eligible"} <= dims.keys(),
            "Choose the session date, channel and eligibility dimensions")
    dims["session_month"] = f"CAST(DATE_TRUNC('MONTH', {dims['session_date']}) AS DATE)"
    contract = json.loads((FIXTURE / "contract.json").read_text())
    require(contract["zero_denominator"] is None, "Choose the zero-denominator policy")
    eligible = manifest["eligible_sessions"]["filter"]["where_filters"][0]["where_sql_template"]
    token = re.fullmatch(r"\{\{\s*Dimension\('([a-z][a-z0-9_]*)'\)\s*\}\} = true", eligible)
    require(token and bindings.resolve(exp.column(token[1])) == (root, "is_eligible"),
            "Confirm the eligible-session population before applying a global filter")
    cohort = dims["is_eligible"]
    audit.append(change("contract.json / dimensions", "session_month", dims["session_date"], dims["session_month"],
                        "Group orders by the originating session month."))
    audit.append(change("contract.json + raw-table oracle WHERE s.is_eligible", "*", None, cohort,
                        "Report groups on the eligible-session population, including sessions without orders."))
    spec = {"version": "1.1", "source": joined, "filter": cohort,
            "dimensions": [dict(name=k, expr=v) for k, v in dims.items()],
            "measures": [dict(name=k, expr=v) for k, v in repaired.items()]}
    return spec, audit


class Blocked(ValueError):
    def __init__(self, decisions, affected, audit):
        self.decisions, self.affected, self.audit = decisions, affected, audit
        super().__init__(f"Blocked metrics {affected}. Decisions required: {decisions}")


def targets(spec, prefix):
    """Both the Snowflake DDL and the local evaluator consume the repaired YAML structure."""
    name = prefix + "conversion"
    dims = {v["name"]: v["expr"] for v in spec["dimensions"]}
    metrics = {v["name"]: v["expr"] for v in spec["measures"]}
    query = sqlglot.parse_one(spec["source"], read="databricks")

    def convert(text):
        return translate(text, query.named_selects, extra_nodes=NODES)

    yaml_text = yaml.safe_dump(spec, sort_keys=False)
    source = f"SELECT * FROM ({spec['source']}) AS activity WHERE {spec['filter']}"
    db = Definition("databricks", name, source, dims, metrics,
                    f"CREATE VIEW {name} WITH METRICS LANGUAGE YAML AS\n$$\n{yaml_text}$$;")
    sf_source = f"SELECT * FROM ({snow_sql(query)}) AS activity WHERE {convert(spec['filter'])}"
    sf_dims = {k: convert(v) for k, v in dims.items()}
    sf_metrics = {k: convert(v) for k, v in metrics.items()}

    return db, snowflake_definition(prefix, sf_source, sf_dims, sf_metrics)
