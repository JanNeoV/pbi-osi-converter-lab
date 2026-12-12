"""Recalculate the synthetic views offline and compare optional private CSV exports."""
import argparse
import csv
from decimal import Decimal
import json
from pathlib import Path
import re

import duckdb
import sqlglot

from .compare import difference
from .conversion_demo import METRICS, load_data, oracle
from .fixtures import ROOT
from .view_sql import (
    CUTOFF, DIMS, GRAIN_DIMS, HEADER, INPUT, ORIGIN, TARGETS, VARIANTS,
    definitions, digest, export_sql, fixture_sql, select_sql,
)


def context(grain, values):
    dims = dict(zip(GRAIN_DIMS[grain], values, strict=True))
    return (grain, *(str(dims.get(d, "all")) for d in DIMS))


def reference(conn):
    rows = {}
    for grain in GRAIN_DIMS:
        filters = {"cohort_filter": "s.session_date" + CUTOFF} if grain == "empty" else {"grain": grain}
        for metric in METRICS:
            for *dims, value in oracle(conn, metric, **filters)[1]:
                key = context(grain, dims)
                rows.setdefault(key, {})[metric] = value
    return rows


def calculate(conn, view):
    rows = {}
    for grain, dims in GRAIN_DIMS.items():
        cursor = conn.execute(select_sql(view, grain, local=True))
        if tuple(c[0] for c in cursor.description) != (*dims, *METRICS):
            raise ValueError(f"Unexpected columns for {grain}")
        for row in cursor.fetchall():
            key = context(grain, row[:len(dims)])
            if key in rows:
                raise ValueError(f"Repeated local key {key}")
            rows[key] = dict(zip(METRICS, row[len(dims):], strict=True))
    return rows


def read_export(path, case_id):
    """Distinguish a missing value from an explicit database NULL."""
    rows = {}
    with path.open(encoding="utf-8-sig", newline="") as file:
        reader = csv.reader(file, strict=True)
        header = [item.lower() for item in next(reader, [])]
        if sorted(header) != sorted(HEADER):
            raise ValueError("CSV column set mismatch")
        for line, row in enumerate(reader, 2):
            record = dict(zip(header, row, strict=True))
            if record["case_id"] != case_id:
                raise ValueError(f"Wrong target, variant, namespace or SQL revision at line {line}")
            key = tuple(record[d] for d in ("grain", *DIMS))
            if key in rows:
                raise ValueError(f"Duplicate CSV key at line {line}")
            rows[key] = {}
            for metric in METRICS:
                v = record[metric]
                if v == "__NULL__":
                    value = None
                elif re.fullmatch(r"[+-]?[0-9]+(?:\.[0-9]+)?(?:[Ee][+-]?[0-9]{1,3})?", v):
                    value = Decimal(v)
                else:
                    raise ValueError(f"Missing or invalid {metric} at line {line}")
                rows[key][metric] = value
    return rows


def check(expected, observed):
    errors = []
    matched = 0
    for key in sorted(expected.keys() | observed.keys()):
        if key not in expected or key not in observed:
            errors.append({"key": key, "error": "extra" if key in observed else "missing"})
            continue
        for metric in METRICS:
            a, b = expected[key][metric], observed[key][metric]
            if difference(a, b)[0]:
                matched += 1
            else:
                errors.append({"key": key, "metric": metric, "expected": a, "observed": b})
    return {"ok": not errors, "matched": matched, "expected": len(expected) * len(METRICS),
            "differences": errors}


def write(path, text):
    path.write_text(text, encoding="utf-8", newline="\n")


def order_count_fault(text):
    """Deliberately corrupt only the two paid-session numerators in memory."""
    paid = "COUNT(DISTINCT session_id) FILTER"
    if text.count(paid) != 2:
        raise ValueError("Revisit the order-count fault after changing the fixture")
    return text.replace(paid, "COUNT(DISTINCT order_id) FILTER")


def run_variant(variant, namespace, output, csv_input=None):
    text = INPUT.read_text(encoding="utf-8")
    views = definitions(text, namespace, variant)
    faults = definitions(order_count_fault(text), namespace, variant)
    with duckdb.connect() as conn:
        load_data(conn, edge=variant == "extra")
        expected = reference(conn)
        fixture = fixture_sql(conn, f"{namespace}.check_{variant}_")
        # Only the checked-in fixture is read from disk. All SQL below runs in memory.
        conn.execute(f"ATTACH ':memory:' AS {namespace.split('.')[0]}")
        conn.execute("SET enable_external_access = false")
        conn.execute(f"CREATE SCHEMA {namespace}")
        conn.execute(fixture)
        conn.execute("CREATE MACRO IFF(c, a, b) AS CASE WHEN c THEN a ELSE b END")
        result = {"reference": [dict(zip(("grain", *DIMS), key), **expected[key])
                                for key in sorted(expected)], "views": {}}
        for view, fault in zip(views, faults, strict=True):
            name = f"{view.target}-{variant}"
            setup = ("-- Synthetic lab only. Review in a fresh schema. Stop on any error.\n"
                     f"-- {name}, {len(METRICS)} metrics. Native execution pending.\n"
                     f"{fixture}\n\n{view.ddl}\n")
            template = export_sql(view, "CASE_TAG")
            tag = f"{name}-{digest(setup + template)[:16]}"
            query = export_sql(view, tag)
            status = {"case_id": tag, "native_execution": "NOT_EXECUTED",
                      "setup_sha256": digest(setup), "query_sha256": digest(query),
                      "duckdb": check(expected, calculate(conn, view))}
            result["views"][view.target] = status
            negative = check(expected, calculate(conn, fault))
            status["injected_order_count"] = negative["differences"]
            if not csv_input:
                write(output / f"{name}-setup.sql", setup)
                write(output / f"{name}-query.sql", query)
            if csv_input and csv_input[:2] == (view.target, variant):
                file = Path(csv_input[2])
                export = check(expected, read_export(file, tag))
                export["provenance"] = "USER_SUPPLIED_CSV"
                status["export"] = export
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--namespace", default=ORIGIN, help="catalog.schema or database.schema")
    parser.add_argument("--output", type=Path, default=ROOT / ".tmp/semantic-views")
    parser.add_argument("--csv", nargs=3, metavar=("TARGET", "VARIANT", "FILE"),
                        help="compare one databricks/snowflake base/extra result export")
    args = parser.parse_args(argv)
    csv_input = tuple(args.csv or ())
    if csv_input and (csv_input[0] not in TARGETS or csv_input[1] not in VARIANTS):
        parser.error(f"Choose one of {TARGETS} and one of {VARIANTS}")
    args.output.mkdir(parents=True, exist_ok=True)
    name = "offline" if not csv_input else "-".join(csv_input[:2]) + "-export"
    report = {"input": INPUT.name, "input_sha256": digest(INPUT.read_text(encoding="utf-8")),
              "origin": "MANUALLY_AUTHORED_DATABRICKS_TO_GENERATED_SNOWFLAKE",
              "duckdb": duckdb.__version__, "sqlglot": sqlglot.__version__, "ok": False}
    path = args.output / f"{name}.json"
    try:
        ok = True
        for variant in VARIANTS:
            result = run_variant(variant, args.namespace, args.output, csv_input)
            report[variant] = result
            for target, status in result["views"].items():
                errors = status["injected_order_count"]
                ok &= len(errors) == (0 if variant == "base" else 8)
                for kind in ("duckdb", "export"):
                    if kind in status:
                        check_result = status[kind]
                        ok &= check_result["ok"]
                        print(f"{target:10} {variant:5} {kind:7} {check_result['matched']}/"
                              f"{check_result['expected']} matched, "
                              f"{len(check_result['differences'])} differences")
                print(f"  Injected paid-order numerator: {len(errors)} differences")
        report["ok"] = ok
    except (ValueError, OSError, csv.Error, duckdb.Error, sqlglot.errors.SqlglotError) as error:
        report["error"] = str(error)
        print(f"Check failed: {error}")
    write(path, json.dumps(report, indent=2, default=str) + "\n")
    print(f"Native execution: NOT_EXECUTED. Report: {path}")
    return 0 if report["ok"] else 1
