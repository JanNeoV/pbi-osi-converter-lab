"""Exercise the public entry point, emitted SQL and private CSV workflow."""
import csv
from dataclasses import replace
from decimal import Decimal
import json

import duckdb
import pytest
import sqlglot
import yaml

from semantic_lab.transfer import ARCHIVE, Archive, candidate, provision, targets
from semantic_lab import transfer_checks
from semantic_lab.transfer_checks import OVERALL, main
from semantic_lab.conversion_demo import METRICS, load_data
from semantic_lab.view_checks import calculate, check, read_export, reference
from semantic_lab.view_sql import GRAIN_DIMS, HEADER, ORIGIN, digest, fixture_sql, select_sql


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    out = tmp_path_factory.mktemp("transfer")
    assert main(["--output", str(out)]) == 0
    return out, json.loads((out / "report.json").read_text())


def test_independent_business_results(demo):
    _, report = demo
    assert report["ok"] and not report["unexpected_failures"]
    assert len(report["paths"]) == 17
    for lane in report["paths"]:
        assert lane["native_execution"] == "NOT_EXECUTED"
        if lane["path"] != "repaired":
            continue
        assert lane["comparison"]["matched"] == lane["checked"] == 60 and lane["skipped"] == 0
        rows = {(r["grain"], r["session_month"], r["sales_channel"]): r for r in lane["values"]}
        def row(*key):
            return [rows[key][m] for m in METRICS]
        extra = lane["variant"] == "extra"
        refunds = lane["variant"] == "refunds"
        assert row(*OVERALL) == [10, 4, .4, "420.00" if extra else "440.00" if refunds else "390.00",
                                 5 if extra else 4, 84 if extra else 110 if refunds else 97.5]
        assert row("channel", "all", "Direct")[:4] == [6, 3, .5, "330.00" if extra else "300.00"]
        assert row("channel", "all", "Indirect")[:4] == [4, 1, .25, "140.00" if refunds else "90.00"]
        assert row("month", "2026-01-01", "all")[3] == ("300.00" if extra else "270.00")
        assert row("month_channel", "2026-02-01", "Indirect") == [
            2, 0, 0, "50.00" if refunds else None, 0, None]
        assert row("empty", "all", "all") == [0, 0, None, None, 0, None]
        changes = {c["metric"] for c in lane["changes"] if c["status"] == "INPUT_RULE_CHANGE"}
        assert changes == ({"paid_revenue", "paid_revenue_base", "average_paid_order_value"} if refunds else set())

    for fault in report["negative_controls"]:
        diffs = fault["differences"]
        if fault["scenario"] == "base":
            assert not diffs
        elif fault["scenario"] == "extra":
            assert len(diffs) == 8
            assert [(e["expected"], e["observed"]) for e in diffs
                    if e["metric"] == "conversion_rate" and e["key"][0] == "overall"] == [(.4, .5)]
        else:
            amount = "461.00" if fault["scenario"] == "excluded" else "427.00"
            assert [(e["expected"], e["observed"]) for e in diffs
                    if e["metric"] == "paid_revenue" and e["key"][0] == "overall"] == [("390.00", amount)]


@pytest.mark.parametrize("target", ["databricks", "snowflake"])
def test_query_projection_and_revision_binding(demo, target, tmp_path):
    out, report = demo
    scenario = "extra"
    lane = next(p for p in report["paths"] if p["path"] == "repaired"
                and p["target"] == target and p["variant"] == scenario)
    setup = (out / f"{target}-{scenario}-setup.sql").read_text()
    query = (out / f"{target}-{scenario}-query.sql").read_text()
    assert digest(setup) == lane["setup_sha256"] and digest(query) == lane["query_sha256"]
    assert sqlglot.parse_one(query, read=target).key == "union"
    prefix = f"{ORIGIN}.transfer_{scenario}_"
    spec = yaml.safe_load((out / f"{scenario}.metric-view.yml").read_text())
    view = next(v for v in targets(spec, prefix) if v.target == target)
    # Execute the emitted regular source DDL including the target-specific dbt transformations.
    # Only the native semantic object and its accessor are bypassed locally.
    marker = "CREATE SEMANTIC VIEW " if target == "snowflake" else f"CREATE VIEW {view.name} WITH METRICS"
    with duckdb.connect() as conn:
        load_data(conn, edge=True)
        expected = reference(conn)
        conn.execute("ATTACH ':memory:' AS demo")
        conn.execute(f"CREATE SCHEMA {ORIGIN}")
        conn.execute(setup[:setup.index(marker)])
        local = replace(view, source=f"SELECT * FROM {prefix}source") if target == "snowflake" else view
        for grain in GRAIN_DIMS:
            sql = f"(\n{select_sql(view, grain)}\n)"
            assert query.count(sql) == 1
            query = query.replace(sql, f"(\n{select_sql(local, grain, local=True)}\n)")
        query = query.replace("TO_CHAR(session_month, 'YYYY-MM-DD')", "strftime(session_month, '%Y-%m-%d')")
        query = query.replace("date_format(session_month, 'yyyy-MM-dd')", "strftime(session_month, '%Y-%m-%d')")
        cursor = conn.execute(query)
        assert tuple(c[0] for c in cursor.description) == HEADER
        file = tmp_path / "export.csv"
        with file.open("w", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(HEADER)
            writer.writerows(cursor.fetchall())
        assert check(expected, read_export(file, lane["case_id"]))["matched"] == 60
        assert main(["--output", str(tmp_path), "--csv", target, scenario, str(file)]) == 0
        assert main(["--output", str(tmp_path), "--csv", target, "base", str(file)]) == 1
        file.write_text(file.read_text().replace(lane["case_id"], lane["case_id"] + "old"))
        assert main(["--output", str(tmp_path), "--csv", target, scenario, str(file)]) == 1


def test_empty_tables_coalesce_and_missing_groups():
    archive = Archive.read(ARCHIVE / "baseline")
    with duckdb.connect() as conn:
        load_data(conn)
        conn.execute("ATTACH ':memory:' AS demo")
        conn.execute(f"CREATE SCHEMA {ORIGIN}")
        prefix = ORIGIN + ".empty_"
        conn.execute("DELETE FROM raw_orders")
        conn.execute(fixture_sql(conn, prefix + "raw_"))
        schema, _, _ = provision(conn, archive, prefix)
        spec, _ = candidate(archive, schema, prefix)
        for view in targets(spec, prefix):
            observed = calculate(conn, view)
            assert observed[OVERALL] == dict(zip(METRICS, [10, 0, 0, None, 0, None]))
            # COUNT(DISTINCT ...) is already zero on empty input. Preserve the actual COALESCE.
            assert conn.execute(f"SELECT {view.measures['converted_sessions_base']}, "
                                f"{view.measures['converted_sessions']} FROM ({view.source}) activity").fetchone() == (0, 0)
        conn.execute("DELETE FROM raw_sessions")
        prefix = ORIGIN + ".empty_population_"
        conn.execute(fixture_sql(conn, prefix + "raw_"))
        schema, _, _ = provision(conn, archive, prefix)
        spec, _ = candidate(archive, schema, prefix)
        for view in targets(spec, prefix):
            observed = calculate(conn, view)
            assert set(observed) == {OVERALL, ("empty", "all", "all")}
            assert observed[OVERALL] == dict(zip(METRICS, [0, 0, None, None, 0, None]))
            assert check(reference(conn), observed)["ok"]
            broken = {key: values.copy() for key, values in observed.items()}
            broken[OVERALL]["paid_revenue"] = Decimal(0)
            del broken["empty", "all", "all"]
            errors = check(observed, broken)["differences"]
            assert len(errors) == 2 and errors[0]["error"] == "missing" and errors[1]["expected"] is None


def test_missing_required_lane_returns_failure(monkeypatch, tmp_path):
    original = transfer_checks.run_case

    def omit_boundary(scenario, *args):
        if scenario != "boundary":
            return original(scenario, *args)
    monkeypatch.setattr(transfer_checks, "run_case", omit_boundary)
    assert main(["--output", str(tmp_path)]) == 1
    report = json.loads((tmp_path / "report.json").read_text())
    assert ["snowflake", "boundary"] in report["unexpected_failures"][-1]["missing_candidates"]
