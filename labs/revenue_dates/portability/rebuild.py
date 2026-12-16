# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#     "dbt-core==1.12.6", "dbt-duckdb==1.11.0", "dbt-metricflow==0.15.0",
#     "metricflow==0.213.0", "pydantic==2.14.4", "duckdb==1.5.6", "sqlglot==30.23.0", "PyYAML==6.0.3",
# ]
# ///
"""Rebuild the direct Ossie and SWITCH controls with the parent lab's pinned Python environment."""

import argparse
import copy
import hashlib
import json
import logging
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import duckdb
import yaml

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(LAB))
import reproduce as lab

RECHECK = "d8d703a355535103dd0c48d8e458ef28d92b9ca0"


def save(path, data):
    lab.write(path, lab.encode(data))


def read(path):
    return path.read_text(encoding="utf-8")


def rows(result):
    fields = [c[0] for c in result.description]
    return [dict(zip(fields, r, strict=True)) for r in result.fetchall()]


def prepare(temp):
    # The eligibility rule lives in one view. The authored Ossie inputs do not
    # consume a dbt manifest. The same dbt project supplies views for both readers.
    project = temp / "project"
    shutil.copytree(LAB / "project", project)
    shutil.copyfile(HERE / "split-metrics.yml", project / "models/metrics.yml")
    shutil.copyfile(LAB / "paid_orders.sql", project / "models/orders.sql")
    shutil.copyfile(
        HERE / "session_outcomes.sql", project / "models/session_outcomes.sql"
    )
    profile = yaml.safe_load(read(project / "profile.template.yml"))
    db = project / "benchmark.duckdb"
    profile["conversion_demo"]["outputs"]["local"]["path"] = str(db)
    lab.write(project / "profiles.yml", yaml.safe_dump(profile))
    with duckdb.connect(str(db)) as conn:
        lab.load_raw(conn)
    cmd = [
        sys.executable,
        "-m",
        "dbt.cli.main",
        "build",
        "--no-partial-parse",
        "--profiles-dir",
        str(project),
        "--project-dir",
        str(project),
    ]
    p = subprocess.run(cmd, cwd=project, capture_output=True, text=True, check=False)
    lab.check(p.returncode == 0, p.stdout + p.stderr)
    return project, db


def write_bim(text, dest):
    from ossie_microsoft import convert_ossie_to_semantic_model

    output, warnings = lab.capture_warnings(convert_ossie_to_semantic_model, text)
    save(dest / "model.bim", output)
    return output, {
        "power_bi_runtime": "NOT_EXECUTED",
        "warnings": warnings,
        "expressions": {
            name: m["expression"] for name, m in lab.measures(output).items()
        },
        "relationships": output["model"].get("relationships", []),
        "sha256": hashlib.sha256((dest / "model.bim").read_bytes()).hexdigest(),
    }


def direct(out, client, conn):
    doc = yaml.safe_load(read(HERE / "shop.ossie.yml"))
    report = {}
    for variant in ["core", "visit_default", "order_override"]:
        model = copy.deepcopy(doc)
        if variant != "order_override":
            del model["metrics"][1]["nonportable_extensions"]
        if variant == "core":
            for node in [model, *model["datasets"]]:
                del node["nonportable_extensions"]
        dest = out / variant
        dest.mkdir()
        text = yaml.safe_dump(model, sort_keys=False)
        lab.write(dest / "input.yml", text)
        _, power = write_bim(text, dest)
        result = lab.reverse(
            text,
            True,
            dest,
            "metricflow",
            lambda m, sub, d=dest: lab.queries(m, client, conn, d / sub, lab.NAMES),
        )
        report[variant] = {"power_bi": power, "metricflow": result}
    return report


def role_tables(out, client, conn):
    # Query the two paths separately. These are SQL checks of the data model.
    # No DAX runtime or Direct Lake connection is used here.
    text = read(HERE / "two-facts.ossie.yml")
    lab.doc_from(text, True)
    dest = out / "two_facts"
    dest.mkdir()
    bim, power = write_bim(text, dest)
    conn.execute(read(HERE / "two-facts.sql"))
    checks = {}
    for role, name in zip(["by_visit", "by_order"], lab.NAMES, strict=True):
        rels = {
            r["toTable"]: r for r in power["relationships"] if r["fromTable"] == role
        }
        date, session = rels["time_spine"], rels["sessions"]
        lab.check(
            date["fromColumn"]
            == {"by_visit": "session_date", "by_order": "order_date"}[role],
            role,
        )
        lab.check(
            date["toColumn"] == "date_day"
            and session["fromColumn"] == session["toColumn"] == "session_id",
            "Join keys",
        )
        lab.check(
            lab.measures(bim)[name]["expression"] == f"SUM('{role}'[amount_eur])", name
        )
        query = f"""select strftime(c.date_day, '%Y-%m') as period, s.sales_channel,
       sum(f.amount_eur) as revenue
from {role} f
join time_spine c on c.date_day = f.{date["fromColumn"]}
join sessions s on s.session_id = f.session_id
group by 1, 2 order by 1, 2
"""
        lab.write(dest / f"{role}.sql", query)
        checks[role] = rows(conn.execute(query))
    mf = lab.reverse(
        text,
        True,
        dest,
        "metricflow",
        lambda m, sub: lab.queries(m, client, conn, dest / sub, lab.NAMES),
    )
    return {"power_bi": power, "duckdb_by_month_channel": checks, "metricflow": mf}


def switch(out, conn):
    from ossie_microsoft import convert_semantic_model_to_ossie

    model = json.loads(read(LAB / "selector/source.bim"))
    probes = json.loads(read(HERE / "switch.json"))
    sessions = next(t for t in model["model"]["tables"] if t["name"] == "Sessions")
    sessions["measures"].extend({"name": k, "expression": v} for k, v in probes.items())
    result = {}
    for translate in (False, True):
        dest = out / ("translation_on" if translate else "translation_off")
        dest.mkdir()
        text, warnings = lab.capture_warnings(
            convert_semantic_model_to_ossie, model, translate_dax=translate
        )
        lab.write(dest / "from-power-bi.yml", text)
        restored, _ = write_bim(text, dest)
        manifest = lab.reverse(text, True, dest, "metricflow")
        doc = yaml.safe_load(text)
        metrics = {
            m["name"]: m["expression"]
            for node in [doc, *doc["datasets"]]
            for m in node.get("metrics", [])
        }
        expressions = {k: metrics[k] for k in [*probes, "Selected KPI"]}
        result[dest.name] = {
            "warnings": warnings,
            "power_bi_runtime": "NOT_EXECUTED",
            "ossie": expressions,
            "metricflow": manifest,
            "returned_dax": {
                k: lab.measures(restored)[k]["expression"] for k in expressions
            },
        }
        if translate:
            sql = next(
                d["expression"]
                for d in expressions["threshold"]["nonportable_dialects"]
                if d["dialect"] == "OSSIE_SQL_2026"
            )
            # Exercise the generated fragment explicitly, including the empty set.
            # The threshold probe has no embedded paid filter. The caller restricts rows.
            query = f"""select 'January' as period, {sql} as hit from orders where month(order_date) = 1
union all
select 'February', {sql} from orders where month(order_date) = 2
union all
select 'Empty', {sql} from orders where false
"""
            lab.write(dest / "threshold.sql", query)
            result[dest.name]["duckdb_threshold"] = rows(conn.execute(query))
    return result


def split(project, out, client, conn):
    from metricflow_semantics.model.dbt_manifest_parser import (
        parse_manifest_from_dbt_generated_manifest,
    )

    m = parse_manifest_from_dbt_generated_manifest(
        read(project / "target/semantic_manifest.json")
    )
    dest = out / "separate_metrics"
    query = lab.queries(
        m, client, conn, dest, ["paid_revenue_marketing", "conversion_rate"]
    )
    total = read(dest / "total.sql").strip().rstrip(";")
    conn.execute(f"create temp view metric_values as {total}")
    selected = rows(conn.execute(read(HERE / "selection.sql")))
    return {"metricflow": query, "explicit_selection_duckdb": selected}


def edited_measure(out, client, conn):
    from ossie_microsoft import convert_semantic_model_to_ossie

    model = json.loads(read(LAB / "captures/december/upstream/model.bim"))
    name = lab.NAMES[1]
    measure = lab.measures(model)[name]
    before = measure["expression"]
    lab.check(before == "SUM('orders'[by_order])", before)
    measure["expression"] = "MAX('orders'[by_order])"
    dest = out / "edited"
    dest.mkdir()
    save(dest / "model.bim", model)
    result = {
        "before": before,
        "after": measure["expression"],
        "power_bi_runtime": "NOT_EXECUTED",
    }
    for translate, key in [(False, "default"), (True, "translate")]:
        text, warnings = lab.capture_warnings(
            convert_semantic_model_to_ossie, model, translate_dax=translate
        )
        lab.write(dest / f"{key}.yml", text)
        back = lab.reverse(
            text,
            True,
            dest,
            key,
            lambda m, sub: lab.queries(m, client, conn, dest / sub, lab.NAMES),
        )
        result[key] = {"warnings": warnings, "metricflow": back}
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--converters", type=Path, required=True)
    parser.add_argument("--core", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--revision", choices=[lab.NEW, RECHECK], default=lab.NEW)
    args = parser.parse_args()
    core = args.core or args.converters / "ossie"
    for folder, expected in [(core, lab.CORE), (args.converters, args.revision)]:
        if (folder / ".git").exists():
            actual = subprocess.check_output(
                ["git", "-C", str(folder), "rev-parse", "HEAD"], text=True
            ).strip()
            lab.check(actual == expected, f"Use {expected}")
    paths = [
        core / "python/src",
        args.converters / "dbt/src",
        args.converters / "microsoft/src",
    ]
    lab.check(all(p.is_dir() for p in paths), "Missing converter or core sources")
    sys.path[:0] = [str(p.resolve()) for p in paths]
    from dbt_metricflow.cli.cli_configuration import CLIConfiguration

    logging.getLogger("ossie_microsoft").setLevel(logging.ERROR)
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory() as temp:
        project, db = prepare(Path(temp))
        config = CLIConfiguration()
        try:
            config.setup(
                dbt_profiles_path=project,
                dbt_project_path=project,
                configure_file_logging=False,
            )
            with duckdb.connect(str(db)) as conn:
                report = {
                    "revision": args.revision,
                    "core": lab.CORE,
                    "direct": direct(out, config.sql_client, conn),
                    "role_tables": role_tables(out, config.sql_client, conn),
                    "switch": switch(out, conn),
                    "split": split(project, out, config.sql_client, conn),
                    "edit": edited_measure(out, config.sql_client, conn),
                }
                save(out / "results.json", report)
        finally:
            if getattr(config, "dbt_artifacts", None):
                config.dbt_artifacts.adapter.cleanup_connections()
    print("Saved five controls to", out)


if __name__ == "__main__":
    main()
