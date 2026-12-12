"""Bounded repairs must survive renaming and refuse conflicting metadata."""
from dataclasses import replace

import duckdb
import pytest
import sqlglot
from sqlglot import exp

from semantic_lab.conversion_demo import load_data
from semantic_lab.transfer import ARCHIVE, Archive, Bindings, Blocked, candidate, provision, targets
from semantic_lab.view_checks import calculate, check, reference
from semantic_lab.view_sql import fixture_sql

PREFIX = "demo.lab.transfer_"


@pytest.fixture
def prepared():
    archive = Archive.read(ARCHIVE / "baseline")
    with duckdb.connect() as conn:
        load_data(conn)
        conn.execute("ATTACH ':memory:' AS demo")
        conn.execute("CREATE SCHEMA demo.lab")
        conn.execute(fixture_sql(conn, PREFIX + "raw_"))
        schema, _, _ = provision(conn, archive, PREFIX)
        yield conn, archive, schema


def test_repaired_expressions(prepared):
    conn, archive, schema = prepared
    spec, audit = candidate(archive, schema, PREFIX)
    assert len(spec["measures"]) == 9
    for view in targets(spec, PREFIX):
        assert check(reference(conn), calculate(conn, view))["matched"] == 60
        assert "COALESCE" in view.measures["converted_sessions"]
        assert "NULLIF" in view.measures["conversion_rate"]
    assert all(r["source"] and r["justification"] for r in audit)


def test_literal_comment_and_qualified_references(prepared):
    _, archive, schema = prepared
    bindings = Bindings(archive, schema)
    sql = "orders.order_status /* order__order_status */ = 'session__is_eligible'"
    result = bindings.rewrite(sql, sql)
    assert result == "orders_order_status /* order__order_status */ = 'session__is_eligible'"
    assert bindings.resolve(exp.column("is_eligible", table="sessions")) == ("sessions", "is_eligible")
    with pytest.raises(ValueError, match="Choose one"):
        bindings.resolve(exp.column("session_id"))


@pytest.mark.parametrize("damage", ["unknown", "collision", "unsupported"])
def test_blocks_dependencies(prepared, damage):
    _, archive, schema = prepared
    target = next(m for m in archive.target["measures"] if m["name"] == "paid_revenue_base")
    ossie = next(m for m in archive.ossie["metrics"] if m["name"] == target["name"])
    upstream = ossie["expression"]["dialects"][0]
    if damage == "collision":
        schema["sessions"].add("order__order_status")
    else:
        for record, key in [(upstream, "expression"), (target, "expr")]:
            record[key] = (record[key].replace("order__order_status", "unknown_field")
                           if damage == "unknown" else f"ABS({record[key]})")
    with pytest.raises(Blocked) as error:
        candidate(archive, schema, PREFIX)
    assert {"paid_revenue_base", "paid_revenue", "average_paid_order_value"} <= set(error.value.affected)


@pytest.mark.parametrize("damage", ["swap", "wrong_key", "cardinality", "false_origin"])
def test_conflicting_relation_evidence(prepared, damage):
    _, archive, schema = prepared
    join = archive.target["joins"][0]
    if damage == "swap":
        join["source"], archive.target["source"] = archive.target["source"], join["source"]
    elif damage == "cardinality":
        join["cardinality"] = "many_to_one"
    elif damage == "false_origin":
        archive.ossie["datasets"][0]["source"] = join["source"]
    else:
        join["using"] = ["order_id"]
    with pytest.raises(ValueError):
        candidate(archive, schema, PREFIX)


def test_renamed_entity_and_field(prepared):
    _, archive, schema = prepared
    model = next(m for m in archive.manifest["semantic_models"] if m["name"] == "orders")
    model["entities"][0]["name"] = "purchase"
    field = next(d for d in model["dimensions"] if d["name"] == "order_status")
    field.update(name="state", expr="order_status")
    dataset = next(d for d in archive.ossie["datasets"] if d["name"] == "orders")
    for item in dataset["fields"]:
        item["name"] = {"order": "purchase", "order_status": "state"}.get(item["name"], item["name"])
    bindings = Bindings(archive, schema)
    assert bindings.resolve(exp.column("purchase__state")) == ("orders", "order_status")
    with pytest.raises(ValueError):
        bindings.resolve(exp.column("order__order_status"))
    # Update the semantic names throughout the artifacts, leaving physical names intact.
    for metric in archive.manifest["metrics"]:
        for predicate in (metric.get("filter") or {}).get("where_filters", []):
            predicate["where_sql_template"] = predicate["where_sql_template"].replace("order__order_status", "purchase__state")
    for metric in archive.ossie["metrics"]:
        dialect = metric["expression"]["dialects"][0]
        dialect["expression"] = dialect["expression"].replace("order__order_status", "purchase__state")
    for metric in archive.target["measures"]:
        metric["expr"] = metric["expr"].replace("order__order_status", "purchase__state")
    spec, _ = candidate(archive, schema, PREFIX)
    conn = prepared[0]
    for view in targets(spec, PREFIX):
        assert check(reference(conn), calculate(conn, view))["matched"] == 60


def test_measure_origin_conflict(prepared):
    _, archive, schema = prepared
    orders = next(d for d in archive.ossie["datasets"] if d["name"] == "orders")
    revenue = next(f for f in orders["fields"] if f["name"] == "revenue")
    revenue["expression"]["dialects"][0]["expression"] = "order_id"
    with pytest.raises(Blocked) as error:
        candidate(archive, schema, PREFIX)
    assert error.value.affected == ["average_paid_order_value", "paid_revenue", "paid_revenue_base"]


def test_changed_source_with_stale_exports_blocks_dependents(prepared):
    _, archive, schema = prepared
    revenue = next(m for m in archive.manifest["metrics"] if m["name"] == "paid_revenue_base")
    revenue["filter"]["where_filters"][0]["where_sql_template"] += " AND false"
    with pytest.raises(Blocked) as error:
        candidate(archive, schema, PREFIX)
    assert error.value.affected == ["average_paid_order_value", "paid_revenue", "paid_revenue_base"]


def test_comment_survives_candidate_generation(prepared):
    _, archive, schema = prepared
    for metric in archive.target["measures"]:
        metric["expr"] = metric["expr"].replace("session__is_eligible", "session__is_eligible /* order__order_status */")
    spec, _ = candidate(archive, schema, PREFIX)
    for view in targets(spec, PREFIX):
        assert "/* order__order_status */" in view.measures["paid_revenue"]


@pytest.mark.parametrize("damage", ["duplicate", "orphan"])
def test_shared_bad_input_cannot_be_certified(prepared, damage):
    conn, archive, schema = prepared
    conn.execute(f"CREATE OR REPLACE VIEW {PREFIX}raw_orders AS SELECT * FROM raw_orders")
    if damage == "duplicate":
        conn.execute("INSERT INTO raw_orders SELECT * FROM raw_orders WHERE order_id = 1")
    else:
        conn.execute("INSERT INTO raw_orders VALUES (8, 999, DATE '2026-01-01', 100, 'paid')")
    spec, _ = candidate(archive, schema, PREFIX)
    expected = reference(conn)
    assert expected["overall", "all", "all"]["paid_revenue"] == (490 if damage == "duplicate" else 390)
    for view in targets(spec, PREFIX):
        assert check(expected, calculate(conn, view))["ok"]
    # Independent queries agree on these bad inputs. Test the declared grain separately.
    with pytest.raises(ValueError, match="duplicate|originating session"):
        provision(conn, archive, PREFIX)


def test_refund_without_paid_order_requires_null_denominator(prepared):
    conn, _, schema = prepared
    spec, _ = candidate(Archive.read(ARCHIVE / "include-refunded"), schema, PREFIX)
    key = ("month_channel", "2026-02-01", "Indirect")
    for view in targets(spec, PREFIX):
        row = calculate(conn, view)[key]
        assert row["paid_revenue"] == 50 and row["paid_order_count"] == 0
        assert row["average_paid_order_value"] is None
        # Removing the guard is observable even when revenue itself is non-null.
        tree = sqlglot.parse_one(view.measures["average_paid_order_value"], read=view.target)
        guard, = tree.find_all(exp.Nullif)
        guard.replace(guard.this)
        mutant = replace(view, measures=dict(view.measures, average_paid_order_value=tree.sql(view.target)))
        assert calculate(conn, mutant)[key]["average_paid_order_value"] == float("inf")


def test_coalescing_empty_money_would_change_the_contract(prepared):
    conn, archive, schema = prepared
    spec, _ = candidate(archive, schema, PREFIX)
    for view in targets(spec, PREFIX):
        query = f"SELECT {view.measures['paid_revenue']} FROM ({view.source}) activity WHERE FALSE"
        assert conn.execute(query).fetchone() == (None,)
        assert conn.execute(f"SELECT COALESCE(({query}), 0)").fetchone() == (0,)


def test_same_price_on_distinct_orders_defeats_distinct_sum(prepared):
    conn, archive, schema = prepared
    spec, _ = candidate(archive, schema, PREFIX)
    conn.execute(f"CREATE OR REPLACE VIEW {PREFIX}raw_orders AS SELECT * FROM raw_orders")
    for repeated_amount in (False, True):
        if repeated_amount:
            conn.execute("INSERT INTO raw_orders VALUES (8, 1, DATE '2026-01-08', 100, 'paid')")
        expected = reference(conn)
        for view in targets(spec, PREFIX):
            assert check(expected, calculate(conn, view))["ok"]
            tree = sqlglot.parse_one(view.measures["paid_revenue"], read=view.target)
            total, = tree.find_all(exp.Sum)
            total.set("this", exp.Distinct(expressions=[total.this.copy()]))
            fault = replace(view, measures=dict(view.measures, paid_revenue=tree.sql(view.target)))
            observed = calculate(conn, fault)
            assert observed["overall", "all", "all"]["paid_revenue"] == 390
            assert expected["overall", "all", "all"]["paid_revenue"] == (490 if repeated_amount else 390)
            assert check(expected, observed)["ok"] == (not repeated_amount)
