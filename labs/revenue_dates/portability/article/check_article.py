# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["duckdb==1.5.6", "PyYAML==6.0.3"]
# ///
"""Check the article evidence without Git, the adapters, dbt or Power BI."""

import argparse
import hashlib
import json
import struct
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import duckdb

sys.dont_write_bytecode = True
import selector
import visits
from selector import HERE, PORT, base, lab
from verify import check, metrics, read

import check as historical
import compare

ARCHIVE = PORT / "captures"


def check_archive():
    # The second run is represented by compare.py's saved comparison, not another tree.
    summary = read(PORT / "recheck.json")
    files = compare.snapshot(ARCHIVE, lab.NEW)
    digest = hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()
    check(
        summary["base"] == lab.NEW
        and summary["recheck"] == base.RECHECK
        and summary["file_count"] == len(files) == 41
        and not summary["mismatches"]
        and summary["sha256_of_sorted_file_hashes"] == digest,
        "Archived comparison",
    )
    archive = read(ARCHIVE / "results.json")
    check(archive["core"] == lab.CORE, "Historical core")
    historical.switch(ARCHIVE, archive["switch"], historical.reference())
    return archive


def dax(measure):
    expr = measure["expression"]
    return "\n".join(expr) if isinstance(expr, list) else expr


def check_mode(folder, mode, run, old):
    enabled = mode == "translation_on"
    check(run["translate_dax"] is enabled, mode)
    source = metrics(selector.source_model())
    saved = selector.expressions(base.read(folder / "from-power-bi.yml"))
    earlier = selector.expressions(base.read(ARCHIVE / mode / "from-power-bi.yml"))
    returned = metrics(read(folder / "model.bim"))
    check(
        source.keys() == saved.keys() == earlier.keys() == returned.keys() and len(source) == 8,
        "Measure inventory",
    )
    for name, measure in source.items():
        entry = {"dialect": "DAX", "expression": dax(measure)}
        expected = {"nonportable_dialects": [entry]}
        if enabled and name == "threshold":
            check("sql" in saved[name], "59423f4 requires threshold SQL in expression.sql")
            sql = saved[name]["sql"]
            check(
                earlier[name]
                == {
                    "nonportable_dialects": [
                        {"dialect": "OSSIE_SQL_2026", "expression": sql},
                        entry,
                    ]
                },
                "Archive must have the same SQL in the old slot",
            )
            expected["sql"] = sql
        else:
            check(earlier[name] == expected, f"Archived DAX for {name}")
        check(saved[name] == expected, f"Stored expression for {name}")
        check(dax(returned[name]) == dax(measure), f"Returned DAX for {name}")
    check(returned["Selected KPI"] == source["Selected KPI"], "Selector formatting")
    for name in ("model.bim", "metricflow.json"):
        check((folder / name).read_bytes() == (ARCHIVE / mode / name).read_bytes(), name)
    manifest = read(folder / "metricflow.json")
    mf = run["metricflow"]
    check(
        manifest["metrics"] == mf["metrics"] == [] and mf == old["metricflow"],
        "Unexpected MetricFlow result",
    )
    check(
        {i["element"] for i in mf["issues"] if i["type"] == "UNSUPPORTED_METRIC_EXPRESSION"}
        == set(source),
        "Unsupported metric diagnostics",
    )
    check(
        run["import_warnings"] == old["warnings"] and run["export_warnings"] == [],
        "Microsoft diagnostics",
    )


def check_sql(folder, report):
    with duckdb.connect() as db:
        db.execute("attach ':memory:' as benchmark; use benchmark")
        lab.load_raw(db)
        visits.views(db)
        check(db.execute("select count(*) from raw_orders").fetchone() == (6,), "Baseline")
        on = folder / "translation_on"
        fragment = selector.expressions(base.read(on / "from-power-bi.yml"))["threshold"]["sql"]
        query = base.read(on / "threshold.sql")
        check(query == selector.threshold_query(fragment), "Generated CASE and order date")
        rows = json.loads(lab.encode(base.rows(db.execute(query))))
        check(rows == report["translation_on"]["duckdb_threshold"], "Threshold replay")
        check(
            [(r["period"], r["paid_orders"], r["eur"], r["hit"]) for r in rows]
            == [("January", 2, "190.00", 0), ("February", 2, "200.00", 1), ("Empty", 0, None, 0)],
            "Threshold inputs and hits",
        )

        manual = report["manual"]
        historical.separate(manual)
        for name in manual["metricflow"]:
            file = folder / "separate_metrics" / (name + ".sql")
            query = base.read(file)
            check(query == base.read(ARCHIVE / "separate_metrics" / file.name), file.name)
            result = json.loads(lab.encode(base.rows(db.execute(query))))
            check(sorted(result, key=str) == sorted(manual["metricflow"][name], key=str), file.name)
            if file.stem == "total":
                db.execute("create temp view metric_values as " + query)
        flags = base.rows(db.execute(base.read(PORT / "selection.sql")))
        check(flags == manual["explicit_selection_duckdb"], "Explicit selection replay")
        check(
            [(r["selected_value"], r["unit"]) for r in flags]
            == [(0.4, "ratio"), (390, "EUR"), (0.4, "ratio"), (0.4, "ratio")],
            "Selection",
        )


def labels(name):
    group = PORT / "figures/shop"
    svg = ET.parse(group / (name + ".svg")).getroot()
    png = (group / (name + ".png")).read_bytes()
    size = tuple(int(svg.get(key)) * 5 for key in ("width", "height"))
    check(png[:8] == b"\x89PNG\r\n\x1a\n" and struct.unpack(">II", png[16:24]) == size, name)
    return [" ".join(t.text.split()) for t in svg.findall("{*}text")]


def check_figures(tables):
    totals = {r["scenario"]: r for r in tables["rates"] if r["visit_month"] is None}
    baseline = totals["baseline"]
    top = labels("07-missing-visits")
    n = baseline["converted"]
    check(
        f"{baseline['visits'] - n} missing" in top
        and f"{n} of {baseline['visible']} visible visits = {baseline['wrong_visible_rate']:.0%}"
        in top
        and f"{n} of {baseline['visits']} eligible visits = {baseline['rate_join']:.0%}" in top,
        "Visible and eligible visits",
    )
    ids = [r for r in tables["visits"] if r["scenario"] == "baseline"]
    check(
        [s for s in top if s.isdigit()]
        == [str(r["session_id"]) for r in ids if r["did_convert"]]
        + [str(r["session_id"]) for r in ids],
        "Visible and eligible visit IDs",
    )
    lower = labels("08-fifth-order")
    for order in tables["added_orders"]:
        case = order["scenario"]
        r = totals[case]
        check(
            lower.count(f"{r['visits']} visits · {r['paid_orders']} paid orders · €{r['eur']}") == 1
            and lower.count(f"Order {order['order_id']} · €{order['amount_eur']} · 21 Jan") == 1,
            "Shared totals and order",
        )
        start = lower.index(f"{case} · Visit {order['session_id']}")
        column = lower[start : start + r["visits"] + 4]
        check(
            column[1] == {"A": "Second purchase", "B": "First purchase"}[case]
            and column[2:-2]
            == [str(v["session_id"]) for v in tables["visits"] if v["scenario"] == case]
            and column[-2:] == [f"{r['converted']} visits converted", f"{r['rate_join']:.0%}"],
            case,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ossie", type=Path, default=HERE / "ossie")
    parser.add_argument("--results", type=Path, default=HERE / "results")
    args = parser.parse_args()
    tables = visits.calculate()
    for name, data in visits.files(tables):
        check((args.results / name).read_bytes() == data, name)
    check_figures(tables)
    old = check_archive()
    report = read(args.ossie / "results.json")
    check(
        report["revision"] == selector.REVISION
        and report["core"] == selector.CORE
        and report["power_bi_runtime"] == "NOT_EXECUTED",
        "Pinned file experiment",
    )
    check(
        report["python"].startswith("3.12.")
        and set(report["versions"]) == set(lab.PACKAGES)
        and report["versions"]["duckdb"] == duckdb.__version__,
        "Recorded environment",
    )
    check(
        report["imports"] == {k: f"{v}/{k}/__init__.py" for k, v in selector.SOURCES.items()},
        "Adapter imports",
    )
    check(
        report["inputs_sha256"] == selector.inputs()
        and report["sha256"] == selector.hashes(args.ossie),
        "Input or capture changed",
    )
    for mode in ("translation_off", "translation_on"):
        check_mode(args.ossie / mode, mode, report[mode], old["switch"][mode])
    check(report["manual"] == old["split"], "Separate dbt project")
    check_sql(args.ossie, report)
    print(
        "PASS | Visits, figures, archived comparison, SQL location, DAX, BIM, manifests, warnings and SQL replay"
    )


if __name__ == "__main__":
    main()
