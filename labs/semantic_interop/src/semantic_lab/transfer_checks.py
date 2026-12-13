"""Run the archived transfer against independent raw-table calculations in DuckDB."""
import argparse
import csv
from dataclasses import replace
from hashlib import sha256
import json
from pathlib import Path
import re

import duckdb
import sqlglot
from sqlglot import exp
import yaml

from . import transfer, view_sql
from .conversion_demo import METRICS, load_data, oracle
from .fixtures import ROOT
from .transfer import ARCHIVE, Archive, Blocked, ansi, by_name, candidate, change, provision, require, targets
from .view_checks import calculate, check, context, read_export, reference, run_variant, write
from .view_sql import CUTOFF, DIMS, GRAIN_DIMS, INPUT, ORIGIN, TARGETS, digest, export_sql, fixture_sql

# The oracle's rule is an explicit scenario parameter independent of the candidate compiler.
SCENARIOS = {
    "base": ("baseline", False),
    "extra": ("baseline", False),
    "refunds": ("include-refunded", True),
    "excluded": ("baseline", False),
    "boundary": ("baseline", False),
}
OVERALL = ("overall", "all", "all")


def expected_rows(conn, refunds):
    rows = reference(conn)
    if refunds:
        for grain in GRAIN_DIMS:
            kwargs = {"cohort_filter": "s.session_date" + CUTOFF} if grain == "empty" else {"grain": grain}
            _, _, sql = oracle(conn, "paid_revenue", **kwargs)
            predicate = "o.order_status = 'paid'"
            require(sql.count(predicate) == 1, "Review the independent refund reference")
            sql = sql.replace(predicate, "o.order_status IN ('paid', 'refunded')")
            for *dims, revenue in conn.execute(sql).fetchall():
                row = rows[context(grain, dims)]
                row["paid_revenue"] = revenue
                count = row["paid_order_count"]
                row["average_paid_order_value"] = float(revenue / count) if count and revenue is not None else None
    return rows


def records(rows):
    return [dict(zip(("grain", *DIMS), key), **values) for key, values in sorted(rows.items())]


def path_result(lane, source, variant, target, intervention, method, checked, skipped, first, next_step, **extra):
    return dict(path=lane, input=source, variant=variant, target=target, intervention=intervention,
                verification=method, checked=checked, skipped=skipped, first_discrepancy=first,
                next_step=next_step, native_execution="NOT_EXECUTED", **extra)


def archive_failure(conn, archive, prefix):
    """Apply just the relation bindings, then bind the exact expressions without repairs."""
    joined = (f" FROM {prefix}sessions AS sessions LEFT JOIN {prefix}orders AS orders USING (session_id)")
    stages = {"Ossie": {m["name"]: ansi(m) for m in archive.ossie["metrics"]},
              "Databricks": {m["name"]: m["expr"] for m in archive.target["measures"]}}
    trace = []
    for stage, measures in stages.items():
        require(len(measures) == 9, "Missing archived measures")
        for name, expr_text in measures.items():
            tokens = sorted({c.name for c in sqlglot.parse_one(expr_text).find_all(exp.Column)
                             if "__" in c.name})
            try:
                conn.execute(f"SELECT {expr_text}{joined}")
            except duckdb.BinderException as error:
                require(any(t in str(error) for t in tokens), f"Unexpected binder failure for {name}: {error}")
                trace.append({"stage": stage, "metric": name, "expression": expr_text,
                              "unbound_tokens": tokens, "first_error": str(error).splitlines()[0]})
            else:
                raise ValueError(f"Expected archived binding failure for {stage} {name}")
    return trace


def order_count_fault(view):
    measures = view.measures.copy()
    for name in ("conversion_rate", "converted_sessions"):
        tree = sqlglot.parse_one(measures[name], read=view.target)
        found = [c for c in tree.find_all(exp.Column) if c.name == "orders_session_id"]
        require(len(found) == 1, f"Locate exactly one paid session numerator in {name}")
        found[0].set("this", exp.to_identifier("orders_order_id"))
        measures[name] = tree.sql(view.target)
    return replace(view, measures=measures)


def counterexample(conn, view, expected, scenario, prefix, dbt_sql):
    if scenario in ("base", "extra"):
        fault = order_count_fault(view)
        observed = calculate(conn, fault)
        result = check(expected, observed)
        intended = 8 if scenario == "extra" else 0
        require(len(result["differences"]) == intended and
                observed[OVERALL]["conversion_rate"] == (0.5 if scenario == "extra" else 0.4),
                "Paid-order numerator control did not reproduce the expected failure")
        return {"mutation": "count paid orders in both session numerators",
                "overall_rate": observed[OVERALL]["conversion_rate"], **result}
    if scenario == "excluded":
        # Eligibility is present twice: in the cohort row domain and inside each exported measure.
        # Remove both in the corrupted revenue calculation; either alone still protects the sum.
        tree = sqlglot.parse_one(view.source, read=view.target)
        require(tree.args.get("where") is not None, "Locate cohort predicate in the flattened source")
        tree.set("where", None)
        measure = sqlglot.parse_one(view.measures["paid_revenue"], read=view.target)
        predicates = [p for p in measure.find_all(exp.EQ)
                      if any(c.name == "sessions_is_eligible" for c in p.find_all(exp.Column))]
        require(bool(predicates), "Locate eligibility inside the exported revenue measure")
        for predicate in predicates:
            predicate.replace(exp.true())
        metrics = dict(view.measures, paid_revenue=measure.sql(view.target))
        fault = replace(view, source=tree.sql(view.target), measures=metrics)
        observed = calculate(conn, fault)
        label, delta = "omit eligibility from the cohort and revenue conditions", 71
    elif scenario == "boundary":
        # Transaction-scoped replacement isolates this fault from both targets and the artifact files.
        statements = sqlglot.parse(dbt_sql, read="databricks")
        stmt, = [s for s in statements if s.this.name == prefix.split(".")[-1] + "orders"]
        select = stmt.expression
        require(select.args.get("where") is not None, "Locate the archived order cutoff")
        select.set("where", None)
        conn.execute("BEGIN")
        try:
            conn.execute(f"CREATE OR REPLACE VIEW {prefix}orders AS {select.sql('duckdb')}")
            observed = calculate(conn, view)
        finally:
            conn.execute("ROLLBACK")
        label, delta = "remove the dbt order observation cutoff", 37
    else:
        return None
    result = check(expected, observed)
    require(not result["ok"] and observed[OVERALL]["paid_revenue"] == expected[OVERALL]["paid_revenue"] + delta,
            f"Missing expected revenue error after mutation: {label}")
    return {"mutation": label, **result}


def run_case(scenario, namespace, out, csv_input, report):
    archive_name, refunds = SCENARIOS[scenario]
    archive = Archive.read(ARCHIVE / archive_name)
    prefix = f"{namespace}.transfer_{scenario}_"
    with duckdb.connect() as conn:
        load_data(conn, edge=scenario == "extra")
        if scenario == "excluded":
            conn.execute("INSERT INTO raw_orders VALUES (8, 11, DATE '2026-01-09', 71, 'paid')")
        if scenario == "boundary":
            conn.execute("INSERT INTO raw_orders VALUES (8, 3, DATE '2026-03-01', 37, 'paid')")
        expected = expected_rows(conn, refunds)
        require(len(expected) == 10 and all(set(row) == set(METRICS) for row in expected.values()),
                "Independent reference must return ten complete rows")
        conn.execute(f"ATTACH ':memory:' AS {namespace.split('.')[0]}")
        conn.execute("SET enable_external_access = false")
        conn.execute(f"CREATE SCHEMA {namespace}")
        fixture = fixture_sql(conn, prefix + "raw_")
        conn.execute(fixture)
        schemas, dbt_sql, provisioning = provision(conn, archive, prefix)
        if scenario in ("base", "refunds"):
            trace = archive_failure(conn, archive, prefix)
            report["paths"].append(path_result("unmodified", f"{archive_name}/output.metric-view.yml",
                scenario, "Databricks", "Provision archived dbt transformations and bind relation names only.",
                "DuckDB expression binder on the declared join", 0, 60, trace[0]["first_error"],
                "Review the first bare semantic identifier in Ossie.", expected_negative=True, trace=trace))
        spec, audit = candidate(archive, schemas, prefix)
        bindings = archive.target["joins"][0]
        namespace_change = change("output.metric-view.yml / source and joins", "*",
            [archive.target["source"], bindings["source"]], [prefix + "sessions", prefix + "orders"],
            "Bind the provisioned physical relations inside the selected namespace.")
        audit.insert(0, namespace_change)
        if refunds:
            original = by_name(Archive.read(ARCHIVE / "baseline").target["measures"])
            for metric in archive.target["measures"]:
                before = original[metric["name"]]["expr"]
                if before != metric["expr"]:
                    audit.append(change("include-refunded/source-models/metrics.yml via official exports",
                        metric["name"], before, metric["expr"],
                        "Scenario owner includes refunded amounts in revenue alone; paid-order denominator stays fixed.",
                        "INPUT_RULE_CHANGE"))
        report["reference"][scenario] = records(expected)
        if not csv_input:
            write(out / f"{scenario}.metric-view.yml", yaml.safe_dump(spec, sort_keys=False))
        for view in targets(spec, prefix):
            name = f"{view.target}-{scenario}"
            native_dbt = dbt_sql if view.target == "databricks" else ";\n\n".join(
                transfer.snow_sql(stmt) for stmt in sqlglot.parse(dbt_sql, read="databricks")) + ";"
            setup = f"{fixture}\n\n{native_dbt}\n\n{view.ddl}\n"
            template = export_sql(view, "CASE_TAG")
            tag = f"{name}-{digest(report['repair_revision'] + setup + template)[:24]}"
            query = export_sql(view, tag)
            observed = calculate(conn, view)
            comparison = check(expected, observed)
            first = next(iter(comparison["differences"]), None)
            lane = path_result("repaired", f"{archive_name}/output.metric-view.yml", scenario, view.target,
                "Bind unique references, flatten the relationship, apply the cohort and guarded ratios.",
                "DuckDB evaluation of emitted expressions against independent raw SQL",
                len(expected.keys() & observed.keys()) * len(METRICS),
                len(expected.keys() - observed.keys()) * len(METRICS), first,
                "Execute setup and export in an authorized warehouse." if comparison["ok"] else "Investigate the first differing row.",
                case_id=tag, setup_sha256=digest(setup), query_sha256=digest(query),
                values=records(observed), comparison=comparison, changes=[*provisioning, *audit])
            if view.target == "snowflake":
                for section, converted in (("dimensions", view.dimensions), ("measures", view.measures)):
                    for field in spec[section]:
                        lane["changes"].append(change("repaired Databricks YAML", field["name"], field["expr"],
                            converted[field["name"]], "Qualify flattened columns and translate the SQL syntax tree."))
            report["paths"].append(lane)
            require(comparison["ok"] and comparison["matched"] == 60, f"{name}: {first}")
            fault = counterexample(conn, view, expected, scenario, prefix, dbt_sql)
            if fault is not None:
                report["negative_controls"].append(dict(target=view.target, scenario=scenario, **fault))
            if not csv_input:
                write(out / f"{name}-setup.sql", setup)
                write(out / f"{name}-query.sql", query)
            elif tuple(csv_input[:2]) == (view.target, scenario):
                result = check(expected, read_export(Path(csv_input[2]), tag))
                lane["user_supplied_csv"] = result
                require(result["ok"] and result["matched"] == 60, f"CSV comparison failed: {result['differences'][:1]}")


def elementary(report):
    archive = Archive.read(ARCHIVE / "elementary")
    datasets = by_name(archive.ossie["datasets"])
    require(set(datasets) == {"orders"} and "joins" not in archive.target and
            datasets["orders"]["source"] == archive.target["source"] ==
            archive.manifest["semantic_models"][0]["node_relation"]["relation_name"],
            "Confirm the orders-only elementary source")
    measures = by_name(archive.target["measures"])
    require(set(measures) == {"paid_revenue"}, "Review the elementary measure inventory")
    expr_text = measures["paid_revenue"]["expr"]
    with duckdb.connect() as conn:
        load_data(conn)
        sql = (archive.folder / "source-models/orders.sql").read_text()
        conn.execute(f"CREATE VIEW orders AS {sql}")
        observed = conn.execute(f"SELECT {expr_text} FROM orders").fetchone()[0]
        expected = conn.execute("SELECT SUM(amount_eur) FROM raw_orders WHERE order_date < DATE '2026-03-01'").fetchone()[0]
        require(observed == expected == 460, "Elementary relaxed sum changed")
    report["paths"].append(path_result("unmodified", "elementary/output.metric-view.yml", "elementary",
        "Databricks", "Provision orders; relaxed source counts every status.", "DuckDB scalar and raw sum",
        1, 59, None, "Keep this result separate from the eligible-session contract.", revenue=observed))


def summary(report):
    lines = ["# Semantic transfer", "", "Both new native candidates are NOT_EXECUTED.", "",
             "| Path | Scenario | Target | Checked | Skipped | First discrepancy |",
             "|---|---|---|---:|---:|---|"]
    for lane in report["paths"]:
        lines.append("| " + " | ".join(str(lane[k] if lane[k] is not None else "None")
            for k in ("path", "variant", "target", "checked", "skipped", "first_discrepancy")) + " |")
    lines += ["", "## Overall values from the independent raw data", "",
              "| Scenario | Eligible | Converted | Rate | Revenue EUR | Paid orders | Average EUR |",
              "|---|---:|---:|---:|---:|---:|---:|"]
    for scenario, rows in report["reference"].items():
        row = next(r for r in rows if r["grain"] == "overall")
        lines.append("| " + " | ".join([scenario, *(str(row[k]) for k in METRICS)]) + " |")
    lines += ["", "## Inputs and verification", "",
              "Each repaired row starts with the archived Databricks export from the indicated rule. "
              "Base, extra, excluded and boundary use baseline. Refunds uses include-refunded. "
              "The dbt source SQL provisions the input tables. The repair binds both relation names, "
              "flattens the declared join and restores the source ratio policy. "
              "DuckDB evaluates both sets of expressions against separate raw-table reference queries.", "",
              "The unmodified rows use the same physical schemas for binder probes. "
              "The elementary row checks the unfiltered order sum alone. The handwritten rows use the "
              "starter Metric View and its generated Snowflake control. Their SQL lives in handwritten-control/.", "",
              "Next native experiment: run the repaired Databricks base setup, query and export comparison. "
              "The JSON records each input, intervention, dependent expression, status and next step.", "",
              "## Expected mutation outcomes", ""]
    for control in report["negative_controls"]:
        lines.append(f"- {control['target']} / {control['scenario']} / {control['mutation']}: "
                     f"{len(control['differences'])} differences.")
    lines += ["", "## Unexpected failures", "", *[str(e) for e in report["unexpected_failures"]]]
    if not report["unexpected_failures"]:
        lines.append("None.")
    return "\n".join(lines) + "\n"


def print_example(report):
    """Display the raw-table reference and the measured order-count control."""
    scenarios = ("base", "extra")
    rows = [next(r for r in report["reference"][s] if r["grain"] == "overall") for s in scenarios]
    print(f"{'Local DuckDB results':<30}{'Baseline':>10}{'Second order':>15}")
    for label, key, fmt in (
        ("Eligible sessions", "eligible_sessions", "d"),
        ("Converted sessions", "converted_sessions", "d"),
        ("Paid orders", "paid_order_count", "d"),
        ("Paid revenue (EUR)", "paid_revenue", ".2f"),
        ("Session conversion", "conversion_rate", ".0%"),
    ):
        base, extra = (format(row[key], fmt) for row in rows)
        print(f"{label:<30}{base:>10}{extra:>15}")
    controls = {c["scenario"]: c["overall_rate"] for c in report["negative_controls"]
                if c["target"] == "databricks" and c["scenario"] in scenarios}
    print(f"{'Order-based control (wrong)':<30}{controls['base']:>10.0%}{controls['extra']:>15.0%}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--namespace", default=ORIGIN)
    parser.add_argument("--output", type=Path, default=ROOT / ".tmp/semantic-transfer")
    parser.add_argument("--csv", nargs=3, metavar=("TARGET", "SCENARIO", "FILE"))
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[a-zA-Z][a-zA-Z0-9_]*\.[a-zA-Z][a-zA-Z0-9_]*", args.namespace):
        parser.error("Expected plain catalog.schema or database.schema")
    if args.csv and (args.csv[0] not in TARGETS or args.csv[1] not in SCENARIOS):
        parser.error("Unknown CSV target or scenario")
    args.output.mkdir(parents=True, exist_ok=True)
    report = dict(paths=[], reference={}, negative_controls=[], unexpected_failures=[],
                  repair_revision=digest("\n".join(Path(module.__file__).read_text(encoding="utf-8")
                                                  for module in (transfer, view_sql))))
    report["versions"] = {"duckdb": duckdb.__version__, "sqlglot": sqlglot.__version__, "pyyaml": yaml.__version__}
    report["inputs"] = {}
    for folder in ("baseline", "include-refunded", "elementary"):
        files = ("source-models/metrics.yml", "source-models/sessions.sql", "source-models/orders.sql",
                 "dbt.semantic_manifest.json", "output.ossie.yml", "output.metric-view.yml", "source/execution.json")
        try:
            report["inputs"][folder] = {f: sha256((ARCHIVE / folder / f).read_bytes()).hexdigest() for f in files}
        except OSError as error:
            report["unexpected_failures"].append({"input": folder, "error": str(error)})
    for scenario in SCENARIOS:
        try:
            run_case(scenario, args.namespace, args.output, args.csv, report)
        except (ValueError, KeyError, OSError, csv.Error, duckdb.Error, yaml.YAMLError, sqlglot.errors.SqlglotError) as error:
            report["unexpected_failures"].append({"scenario": scenario, "error": str(error)})
            if isinstance(error, Blocked):
                report["unexpected_failures"][-1].update(decisions=error.decisions, affected=error.affected,
                                                         changes=error.audit)
            for target in TARGETS:
                if not any(p["path"] == "repaired" and p["variant"] == scenario and p["target"] == target
                           for p in report["paths"]):
                    affected = error.affected if isinstance(error, Blocked) else list(METRICS)
                    report["paths"].append(path_result("repaired", SCENARIOS[scenario][0], scenario, target,
                        "Candidate verification blocked.", "Input and expression checks", 0, 60, str(error),
                        "Resolve the reported discrepancy and repeat.", affected=affected))
    try:
        elementary(report)
        for variant in ("base", "extra"):
            # Keep control SQL in its own directory, including its separate case identity.
            control = args.output / "handwritten-control"
            control.mkdir(exist_ok=True)
            result = run_variant(variant, args.namespace, control)
            for target, data in result["views"].items():
                comp = data["duckdb"]
                require(comp["matched"] == 60 and comp["ok"], "Handwritten control regression")
                report["paths"].append(path_result("handwritten control", INPUT.name, variant, target,
                    "Use starter SQL-source view.", "Starter raw-table oracle and DuckDB",
                    60, 0, None, "Retain as an independent control.", comparison=comp))
    except (ValueError, OSError, duckdb.Error) as error:
        report["unexpected_failures"].append({"path": "control or elementary", "error": str(error)})
    required = {(target, scenario) for target in TARGETS for scenario in SCENARIOS}
    required_controls = {(t, v) for t in TARGETS for v in ("base", "extra")}
    if {(p["target"], p["variant"]) for p in report["paths"] if p["path"] == "handwritten control"} != required_controls:
        report["unexpected_failures"].append({"error": "Missing handwritten control comparison"})
    if {p["variant"] for p in report["paths"] if p["path"] == "unmodified"} != {"base", "refunds", "elementary"}:
        report["unexpected_failures"].append({"error": "Missing unmodified archive check"})
    complete = {(p["target"], p["variant"]) for p in report["paths"] if p["path"] == "repaired"
                and p["checked"] == 60 and p["skipped"] == 0}
    negatives = {(n["target"], n["scenario"]) for n in report["negative_controls"]}
    if complete != required or negatives != {(t, s) for t, s in required if s != "refunds"}:
        report["unexpected_failures"].append({"error": "Missing required path or mutation",
                                              "missing_candidates": sorted(required - complete)})
    if args.csv and not any("user_supplied_csv" in p for p in report["paths"]):
        report["unexpected_failures"].append({"error": "Required CSV comparison did not complete"})
    report["ok"] = not report["unexpected_failures"]
    name = "report" if not args.csv else "-".join(args.csv[:2]) + "-export"
    write(args.output / f"{name}.json", json.dumps(report, indent=2, default=str) + "\n")
    write(args.output / f"{name}.md", summary(report))
    if report["ok"] and not args.csv:
        print_example(report)
    print(f"{'PASS' if report['ok'] else 'FAIL'} | {len(report['paths'])} paths | {args.output / (name + '.md')}")
    return 0 if report["ok"] else 1
