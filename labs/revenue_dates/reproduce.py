# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#     "dbt-core==1.12.6", "dbt-duckdb==1.11.0", "dbt-metricflow==0.15.0",
#     "metricflow==0.213.0", "pydantic==2.14.4", "duckdb==1.5.6", "sqlglot==30.23.0", "PyYAML==6.0.3",
# ]
# ///
"""Build a dbt project in a temporary directory. Capture conversions without any external data service."""

import argparse
import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import warnings
from importlib.metadata import version
from pathlib import Path

import duckdb
import yaml

HERE = Path(__file__).resolve().parent
OLD = "6ebc5e5612467dac405985f44ea078b39c891bee"
NEW = "4a09b32d8176eefc0c19fdb59201ffcf9f204bf6"
CORE = "42f87adcb25d1d45417c55c31ff4f464035860f3"
NAMES = ["paid_revenue_marketing", "paid_revenue_sales"]
PACKAGES = [
    "dbt-core",
    "dbt-duckdb",
    "dbt-metricflow",
    "metricflow",
    "duckdb",
    "sqlglot",
    "PyYAML",
    "pydantic",
]
os.environ.update(
    DBT_SEND_ANONYMOUS_USAGE_STATS="false",
    DO_NOT_TRACK="1",
    DBT_USE_COLORS="false",
    PYTHONDONTWRITEBYTECODE="1",
)
sys.dont_write_bytecode = True


def check(ok, message):
    if not ok:
        raise RuntimeError(message)


def encode(value):
    return json.dumps(value, indent=2, sort_keys=True, default=str) + "\n"


def write(path, content):
    path.write_bytes(content.encode("utf-8"))


def load_raw(conn):
    schemas = {
        "sessions": {
            "session_id": "INTEGER",
            "session_date": "DATE",
            "sales_channel": "VARCHAR",
            "is_eligible": "BOOLEAN",
            "exclusion_reason": "VARCHAR",
        },
        "orders": {
            "order_id": "INTEGER",
            "session_id": "INTEGER",
            "order_date": "DATE",
            "amount_eur": "DECIMAL(18,2)",
            "order_status": "VARCHAR",
        },
    }
    for name, schema in schemas.items():
        conn.execute(
            f"CREATE TABLE raw_{name} AS SELECT * FROM read_csv(?, columns=?, header=true, nullstr='')",
            [str(HERE / "data" / f"{name}.csv"), schema],
        )


def build(project, variant):
    from metricflow_semantics.model.dbt_manifest_parser import (
        parse_manifest_from_dbt_generated_manifest,
    )

    shutil.copytree(HERE / "project", project)
    profile = yaml.safe_load((project / "profile.template.yml").read_text(encoding="utf-8"))
    db = project / "benchmark.duckdb"
    profile["conversion_demo"]["outputs"]["local"]["path"] = str(db)
    write(project / "profiles.yml", yaml.safe_dump(profile))
    with duckdb.connect(str(db)) as conn:
        load_raw(conn)
    config_path = project / "models/metrics.yml"
    spec = yaml.safe_load(config_path.read_bytes())
    if variant != "pair":
        for m in spec["metrics"]:
            m.pop("filter")
        if variant in {"upstream", "same_date"}:
            if variant == "same_date":
                spec["semantic_models"][1]["measures"][1]["agg_time_dimension"] = "session_date"
            shutil.copyfile(HERE / "paid_orders.sql", project / "models/orders.sql")
        elif variant == "plain":
            spec["metrics"] = [
                {
                    "name": "all_order_amount",
                    "label": "All Order Amounts",
                    "type": "simple",
                    "type_params": {"measure": "by_order"},
                }
            ]
            spec["semantic_models"][1]["measures"].pop(0)
        else:
            raise ValueError(variant)
        write(config_path, yaml.safe_dump(spec, sort_keys=False, width=120))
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
    check(p.returncode == 0, p.stdout + p.stderr)
    file = project / "target/semantic_manifest.json"
    return db, parse_manifest_from_dbt_generated_manifest(file.read_text(encoding="utf-8"))


def queries(manifest, sql_client, conn, dest, metrics):
    from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest
    from metricflow_semantics.errors.error_classes import (
        InvalidQueryException,
        SemanticManifestConfigurationError,
    )
    from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup

    dest.mkdir()
    try:
        engine = MetricFlowEngine(
            semantic_manifest_lookup=SemanticManifestLookup(manifest),
            sql_client=sql_client,
            consistent_id_enumeration=True,
        )
    except SemanticManifestConfigurationError as exc:
        return {"initialization_error": str(exc)}
    results = {}
    tasks = [(f"{m}_months", [m], ["metric_time__month"]) for m in metrics]
    tasks += [
        ("months", metrics, ["metric_time__month"]),
        ("total", metrics, []),
        ("channels", metrics, ["metric_time__month", "session__sales_channel"]),
    ]
    for name, names, groups in tasks:
        try:
            request = MetricFlowQueryRequest.create(metric_names=names, group_by_names=groups)
            stmt = engine.explain(request).sql_statement
            check(not stmt.bind_parameter_set.param_dict, "Unexpected bindings")
            write(dest / f"{name}.sql", stmt.sql + "\n")
            rows = conn.execute(stmt.sql)
            columns = [c[0] for c in rows.description]
            results[name] = [
                dict(zip(columns, row, strict=True)) for row in sorted(rows.fetchall(), key=str)
            ]
        except InvalidQueryException as exc:
            results[name] = {"error": str(exc)}
    return results


def issues(result):
    return [{"type": i.issue_type.value, "element": i.element_name} for i in result.issues]


def doc_from(text, december):
    if december:
        from ossie import OssieSemanticModel as Document
    else:
        from ossie import OssieDocument as Document
    return Document.model_validate(yaml.safe_load(text))


def measures(bim):
    return {m["name"]: m for t in bim["model"]["tables"] for m in t.get("measures", [])}


def capture_warnings(fn, *args, **kwargs):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        data = fn(*args, **kwargs)
    return data, [str(w.message) for w in caught]


def reverse(text, december, dest, tag, query=None):
    from ossie_dbt import OssieToMSIConverter

    result = OssieToMSIConverter().convert(doc_from(text, december))
    model = result.output
    write(dest / f"{tag}.json", model.json(by_alias=True, exclude_none=True, indent=2) + "\n")
    record = {
        "issues": issues(result),
        "metrics": [m.name for m in model.metrics],
        "time_spines": len(model.project_configuration.time_spines),
    }
    if query is not None:
        record["queries"] = query(model, tag + "_sql")
    return record


def run_one(variant, temp, out, december):
    from dbt_metricflow.cli.cli_configuration import CLIConfiguration
    from ossie_dbt import MSIToOssieConverter
    from ossie_microsoft import convert_ossie_to_semantic_model, convert_semantic_model_to_ossie

    project, dest = temp / variant, out / variant
    dest.mkdir()
    db, manifest = build(project, variant)
    names = ["all_order_amount"] if variant == "plain" else NAMES
    write(dest / "metrics.yml", (project / "models/metrics.yml").read_text(encoding="utf-8"))
    converted = MSIToOssieConverter().convert(manifest, ossie_model_name="conversion_demo")
    text = converted.output.to_ossie_yaml().replace("\r\n", "\n")
    write(dest / "from-dbt.yml", text)
    bim, warn = capture_warnings(convert_ossie_to_semantic_model, text)
    write(dest / "model.bim", encode(bim))
    config = CLIConfiguration()
    try:
        config.setup(
            dbt_profiles_path=project, dbt_project_path=project, configure_file_logging=False
        )
        with duckdb.connect(str(db)) as conn:

            def ask(model, directory):
                return queries(model, config.sql_client, conn, dest / directory, names)

            reference = conn.execute(
                (HERE / "reference.sql").read_text(encoding="utf-8")
            ).fetchall()
            if variant == "pair":
                for directory in ["selector", "translated"] if december else ["selector"]:
                    with_selector = out / directory
                    switch_text = (with_selector / "from-power-bi.yml").read_text(encoding="utf-8")
                    check_result = reverse(
                        switch_text,
                        december,
                        with_selector,
                        "metricflow",
                        lambda model, folder, parent=with_selector: queries(
                            model, config.sql_client, conn, parent / folder, ["Selected KPI"]
                        ),
                    )
                    write(with_selector / "query-attempt.json", encode(check_result))
            original = ask(manifest, "source_sql")
            direct = reverse(text, december, dest, "direct", ask)
            after_pbi, pbi_issues = capture_warnings(convert_semantic_model_to_ossie, bim)
            write(dest / "via-power-bi.yml", after_pbi)
            via = reverse(after_pbi, december, dest, "via-power-bi", ask)
            translated = None
            if december and variant in {"pair", "upstream"}:
                alt, warnings_alt = capture_warnings(
                    convert_semantic_model_to_ossie, bim, translate_dax=True
                )
                write(dest / "via-translated.yml", alt)
                translated = reverse(alt, december, dest, "via-translated", ask)
                translated["import_warnings"] = warnings_alt
    finally:
        if getattr(config, "dbt_artifacts", None):
            config.dbt_artifacts.adapter.cleanup_connections()
    return {
        "raw_reference": reference,
        "source": original,
        "export_issues": issues(converted),
        "via_translated": translated,
        "power_bi": {name: m["expression"] for name, m in measures(bim).items()},
        "power_bi_relationships": bim["model"].get("relationships", []),
        "power_bi_warnings": warn,
        "power_bi_runtime": "NOT_EXECUTED",
        "direct": direct,
        "via_power_bi_warnings": pbi_issues,
        "via_power_bi": via,
    }


def selector(out, december, translate=False):
    from ossie_microsoft import convert_ossie_to_semantic_model, convert_semantic_model_to_ossie

    dest = out / ("translated" if translate else "selector")
    dest.mkdir()
    original = json.loads((HERE / "selector/source.bim").read_bytes())
    text, warn = capture_warnings(
        convert_semantic_model_to_ossie, original, **({"translate_dax": True} if translate else {})
    )
    write(dest / "from-power-bi.yml", text)
    restored, warnings_out = capture_warnings(convert_ossie_to_semantic_model, text)
    write(dest / "returned.bim", encode(restored))
    a, b = [measures(doc)["Selected KPI"] for doc in (original, restored)]

    def as_text(x):
        return "\n".join(x) if isinstance(x, list) else x

    return {
        "dax_identical": as_text(a["expression"]) == as_text(b["expression"]),
        "format_identical": a["formatStringDefinition"] == b.get("formatStringDefinition"),
        "fixed_format_kept": a["formatString"] == b.get("formatString"),
        "power_bi_runtime": "NOT_EXECUTED",
        "warnings_in": warn,
        "warnings_out": warnings_out,
        "metricflow": reverse(text, december, dest, "metricflow"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--october", type=Path, help=f"apache/ossie at {OLD}")
    source.add_argument("--december", type=Path, help=f"apache/ossie-converters at {NEW}")
    parser.add_argument("--core", type=Path, help=f"Optional separate December core at {CORE}")
    parser.add_argument("--output", required=True, type=Path, help="Fresh output folder")
    args = parser.parse_args()
    december = args.december is not None
    if december:
        converters = args.december
        core = args.core or converters / "ossie"
        revisions = [(converters, NEW), (core, CORE)]
    else:
        converters, core = args.october / "converters", args.october
        revisions = [(core, OLD)]
    for path, ref in revisions:
        check(path.is_dir(), f"Missing checkout at {path}")
        if (path / ".git").exists():
            head = subprocess.check_output(
                ["git", "-C", str(path), "rev-parse", "HEAD"], text=True
            ).strip()
            check(head == ref, f"Use the documented revision {ref}")
    paths = [core / "python/src", converters / "dbt/src", converters / "microsoft/src"]
    check(all(p.is_dir() for p in paths), "Missing Python source directory. Check the submodule.")
    sys.path[:0] = [str(p.resolve()) for p in paths]
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=False)
    logging.getLogger("ossie_microsoft").setLevel(logging.ERROR)
    report = {
        "versions": {k: version(k) for k in PACKAGES},
        "adapter_revision": NEW if december else OLD,
        "core_revision": CORE if december else OLD,
        "python": sys.version.split()[0],
        "runs": {},
    }
    report["selector"] = selector(output, december)
    if december:
        report["translated"] = selector(output, december, translate=True)
    with tempfile.TemporaryDirectory() as work:
        for variant in ["pair", "plain", "upstream", "same_date"]:
            result = run_one(variant, Path(work), output, december)
            report["runs"][variant] = result
            print(variant, result["power_bi"], result["direct"].get("metrics"))

    for file in ("from-dbt.yml", "model.bim"):
        report[file + "_same_after_date_change"] = (output / "upstream" / file).read_bytes() == (
            output / "same_date" / file
        ).read_bytes()
    write(output / "results.json", encode(report))
    print("Capture complete. Use verify.py to compare inputs and outputs.")


if __name__ == "__main__":
    main()
