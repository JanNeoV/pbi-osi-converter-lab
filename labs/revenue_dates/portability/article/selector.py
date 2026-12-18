"""Re-run the selector and the separate dbt control with rebuild.py's dependencies."""

import argparse
import hashlib
import importlib
import json
import logging
import subprocess
import sys
import tempfile
from importlib.metadata import version
from pathlib import Path

import duckdb
import yaml

HERE = Path(__file__).resolve().parent
PORT = HERE.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(PORT))
import rebuild as base
from rebuild import lab

REVISION = "59423f4b4996a7eda316721d0d3ccd2e032fb81d"
CORE = "aaa49bc0b9aeef121d537ec2d83dcc623db1a49b"
SOURCES = {"ossie": "ossie/python/src", "ossie_dbt": "dbt/src", "ossie_microsoft": "microsoft/src"}


def git(root, *args):
    return subprocess.check_output(["git", "-C", root, *args], text=True).strip()


def load_adapters(root):
    core = root / "ossie"
    revisions = {}
    for key, path, pin in (("revision", root, REVISION), ("core", core, CORE)):
        revisions[key] = git(path, "rev-parse", "HEAD")
        lab.check(revisions[key] == pin, f"Use {pin} for {key}")
        lab.check(not git(path, "status", "--porcelain", "-uall"), f"Dirty {key}")
    lab.check(git(root, "rev-parse", "HEAD:ossie") == revisions["core"], "Core gitlink")
    sys.path[:0] = [str(root / src) for src in SOURCES.values()]
    origins = {}
    for name, src in SOURCES.items():
        path = Path(importlib.import_module(name).__file__).resolve()
        lab.check(path == root / src / name / "__init__.py", f"Wrong import for {name}")
        origins[name] = path.relative_to(root).as_posix()
    return {
        **revisions,
        "imports": origins,
        "python": sys.version.split()[0],
        "versions": {p: version(p) for p in lab.PACKAGES},
    }


def source_model():
    model = json.loads(base.read(base.LAB / "selector/source.bim"))
    probes = json.loads(base.read(PORT / "switch.json"))
    sessions = next(t for t in model["model"]["tables"] if t["name"] == "Sessions")
    sessions["measures"].extend({"name": k, "expression": v} for k, v in probes.items())
    return model


def expressions(text):
    doc = yaml.safe_load(text)
    return {
        m["name"]: m["expression"]
        for node in [doc, *doc["datasets"]]
        for m in node.get("metrics", [])
    }


def threshold_query(sql):
    return (
        "\nunion all\n".join(
            f"select '{period}' as period, count(*) as paid_orders, sum(amount_eur) as eur,\n"
            f"       {sql} as hit\nfrom orders where {predicate}"
            for period, predicate in [
                ("January", "date_trunc('month', order_date) = date '2026-01-01'"),
                ("February", "date_trunc('month', order_date) = date '2026-02-01'"),
                ("Empty", "false"),
            ]
        )
        + "\n"
    )


def convert(dest, translate, conn):
    from ossie_microsoft import convert_semantic_model_to_ossie

    dest.mkdir()
    text, warnings = lab.capture_warnings(
        convert_semantic_model_to_ossie, source_model(), translate_dax=translate
    )
    lab.write(dest / "from-power-bi.yml", text)
    _, power = base.write_bim(text, dest)
    run = {
        "translate_dax": translate,
        "import_warnings": warnings,
        "export_warnings": power["warnings"],
        "metricflow": lab.reverse(text, True, dest, "metricflow"),
    }
    if translate:
        query = threshold_query(expressions(text)["threshold"]["sql"])
        lab.write(dest / "threshold.sql", query)
        run["duckdb_threshold"] = base.rows(conn.execute(query))
    return run


def inputs():
    paths = [
        "selector/source.bim",
        "data/sessions.csv",
        "data/orders.csv",
        "paid_orders.sql",
        "project/models/sessions.sql",
        "project/models/time_spine.sql",
        "portability/switch.json",
        "portability/split-metrics.yml",
        "portability/session_outcomes.sql",
        "portability/selection.sql",
    ]
    return {p: hashlib.sha256((base.LAB / p).read_bytes()).hexdigest() for p in paths}


def hashes(folder):
    return {
        p.relative_to(folder).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(folder.rglob("*"))
        if p.is_file() and p.name != "results.json"
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--converters", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = load_adapters(args.converters.resolve())
    from dbt_metricflow.cli.cli_configuration import CLIConfiguration

    logging.getLogger("ossie_microsoft").setLevel(logging.ERROR)
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    report["inputs_sha256"] = inputs()
    report["power_bi_runtime"] = "NOT_EXECUTED"
    with tempfile.TemporaryDirectory() as temp:
        project, db = base.prepare(Path(temp))
        config = CLIConfiguration()
        try:
            config.setup(
                dbt_profiles_path=project, dbt_project_path=project, configure_file_logging=False
            )
            with duckdb.connect(str(db)) as conn:
                report["translation_off"] = convert(out / "translation_off", False, conn)
                report["translation_on"] = convert(out / "translation_on", True, conn)
                # A separately authored source project. No converter output feeds these queries.
                report["manual"] = base.split(project, out, config.sql_client, conn)
        finally:
            if getattr(config, "dbt_artifacts", None):
                config.dbt_artifacts.adapter.cleanup_connections()
    report["sha256"] = hashes(out)
    base.save(out / "results.json", report)
    print("Saved the two conversions and manual selection to", out)


if __name__ == "__main__":
    main()
