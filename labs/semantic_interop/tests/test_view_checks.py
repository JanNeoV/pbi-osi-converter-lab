"""Synthetic cross-dialect tests. No platform SDK, network, or vendor execution."""
import csv
from decimal import Decimal
import json

import duckdb
import pytest
import sqlglot

from semantic_lab.conversion_demo import METRICS, load_data
from semantic_lab.fixtures import LAB
from semantic_lab.view_checks import check, main, read_export, reference
from semantic_lab.view_sql import (
    GRAIN_DIMS, HEADER, INPUT, ORIGIN, VARIANTS, definitions, digest, export_sql,
    fixture_sql, select_sql, translate,
)


@pytest.fixture(scope="module")
def result(tmp_path_factory):
    directory = tmp_path_factory.mktemp("views")
    assert main(["--output", str(directory)]) == 0
    return directory, json.loads((directory / "offline.json").read_text())


def test_independent_results_and_order_grain_trap(result):
    _, report = result
    assert report["ok"]
    for variant, revenue, orders, avg in (("base", "390.00", 4, 97.5), ("extra", "420.00", 5, 84.0)):
        rows = report[variant]["reference"]
        assert len(rows) == 10
        overall = next(row for row in rows if row["grain"] == "overall")
        assert [overall[m] for m in METRICS] == [10, 4, 0.4, revenue, orders, avg]
        empty = next(row for row in rows if row["grain"] == "empty")
        assert [empty[m] for m in METRICS] == [0, 0, None, None, 0, None]
        zero = next(row for row in rows if row["session_month"] == "2026-02-01"
                    and row["sales_channel"] == "Indirect")
        assert [zero[m] for m in METRICS] == [2, 0, 0, None, 0, None]
        for target in ("databricks", "snowflake"):
            view = report[variant]["views"][target]
            assert view["native_execution"] == "NOT_EXECUTED" and "export" not in view
            assert view["duckdb"] == {"ok": True, "matched": 60, "expected": 60, "differences": []}
            errors = view["injected_order_count"]
            if variant == "base":
                assert errors == []
            else:
                assert len(errors) == 8
                assert {e["metric"] for e in errors} == {"converted_sessions", "conversion_rate"}
                assert {e["key"][0] for e in errors} == {"overall", "month", "channel", "month_channel"}
                assert [(e["expected"], e["observed"]) for e in errors
                        if e["metric"] == "conversion_rate" and e["key"][0] == "overall"] == [(0.4, 0.5)]


@pytest.mark.parametrize("variant", VARIANTS)
def test_native_output_and_csv_projection(result, variant, tmp_path):
    directory, report = result
    with duckdb.connect() as conn:
        load_data(conn, edge=variant == "extra")
        expected = reference(conn)
        conn.execute("ATTACH ':memory:' AS demo")
        conn.execute(f"CREATE SCHEMA {ORIGIN}")
        conn.execute(fixture_sql(conn, ORIGIN + ".check_" + variant + "_"))
        conn.execute("CREATE MACRO IFF(c, a, b) AS CASE WHEN c THEN a ELSE b END")
        for view in definitions(INPUT.read_text(), ORIGIN, variant):
            name = f"{view.target}-{variant}"
            setup = (directory / f"{name}-setup.sql").read_text()
            query = (directory / f"{name}-query.sql").read_text()
            status = report[variant]["views"][view.target]
            assert status["setup_sha256"] == digest(setup)
            assert status["query_sha256"] == digest(query)
            assert "OR REPLACE" not in setup and "DROP " not in setup
            assert view.ddl in setup
            if view.target == "snowflake":
                assert "CREATE SEMANTIC VIEW" in setup and "FILTER (" not in setup
                assert "COUNT(DISTINCT IFF(" in setup and "SEMANTIC_VIEW(" in query
            else:
                assert "WITH METRICS LANGUAGE YAML" in setup and "MEASURE(" in query
            assert sqlglot.parse_one(query, read=view.target).key == "union"
            assert query == export_sql(view, status["case_id"])
            # Exercise the actual CSV projection around the portable calculation.
            for grain in GRAIN_DIMS:
                native = f"(\n{select_sql(view, grain)}\n)"
                assert query.count(native) == 1
                query = query.replace(native, "(" + select_sql(view, grain, local=True) + ")")
            query = query.replace("TO_CHAR(session_month, 'YYYY-MM-DD')", "strftime(session_month, '%Y-%m-%d')")
            query = query.replace("date_format(session_month, 'yyyy-MM-dd')", "strftime(session_month, '%Y-%m-%d')")
            cursor = conn.execute(query)
            assert tuple(c[0] for c in cursor.description) == HEADER
            file = tmp_path / f"{name}.csv"
            with file.open("w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow([c.upper() for c in HEADER])
                writer.writerows(reversed(cursor.fetchall()))
            assert check(expected, read_export(file, status["case_id"]))["ok"]
            with pytest.raises(ValueError, match="Wrong target"):
                read_export(file, "wrong")


@pytest.mark.parametrize("name", ["baseline", "include-refunded"])
def test_historical_ossie_capture_cannot_silently_become_the_control(name):
    path = LAB / "results/task05-minimal/metricflow" / name / "output.metric-view.yml"
    text = path.read_text(encoding="utf-8")
    assert "session__is_eligible" in text and "order__order_status" in text
    with pytest.raises(ValueError, match="Separate joins"):
        definitions(text, ORIGIN, "base")


def test_reject_unsupported_syntax_and_unbound_identifiers():
    with pytest.raises(ValueError, match="Unsupported"):
        translate("SUM(amount_eur) OVER ()", ["amount_eur"])
    with pytest.raises(ValueError, match="Unbound"):
        translate("COUNT(session__is_eligible)", ["is_eligible"])
    with pytest.raises(ValueError, match="plain identifiers"):
        definitions(INPUT.read_text(), "test.x; DELETE", "base")


def test_partial_or_malformed_exports_fail(tmp_path, result):
    _, report = result
    tag = report["base"]["views"]["databricks"]["case_id"]
    file = tmp_path / "example.csv"
    header = ",".join(HEADER) + "\n"
    line = f"{tag},overall,all,all,10,4,0.4,390,4,97.5\n"
    for data in (header + line * 2, header + line.replace("390", ""),
                 header + line.replace("390", "NaN"), header + line.replace(",97.5", ""),
                 header.replace("paid_revenue", "conversion_rate") + line):
        file.write_text(data)
        with pytest.raises(ValueError):
            read_export(file, tag)
    file.write_text(header + line)
    assert main(["--output", str(tmp_path), "--csv", "databricks", "base", str(file)]) == 1
    partial = json.loads((tmp_path / "databricks-base-export.json").read_text())
    assert not partial["ok"]
    assert len(partial["base"]["views"]["databricks"]["export"]["differences"]) == 9


def test_exact_revenue_distinct_null_and_unrounded_rate():
    with duckdb.connect() as conn:
        load_data(conn)
        expected = reference(conn)
    actual = {k: v.copy() for k, v in expected.items()}
    actual["overall", "all", "all"]["paid_revenue"] += Decimal("0.00001")
    actual["empty", "all", "all"]["paid_revenue"] = 0
    actual["month_channel", "2026-02-01", "Direct"]["conversion_rate"] = Decimal("0.33")
    result = check(expected, actual)
    assert not result["ok"] and result["matched"] == 57
