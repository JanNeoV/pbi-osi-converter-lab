# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#     "dbt-core==1.12.6", "dbt-duckdb==1.11.0", "dbt-metricflow==0.15.0",
#     "metricflow==0.213.0", "pydantic==2.14.4", "duckdb==1.5.6", "sqlglot==30.23.0", "PyYAML==6.0.3",
# ]
# ///
"""Run the single-order-fact experiment. Power BI conversion is file-only."""

import argparse
import logging
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import duckdb
import yaml

HERE = Path(__file__).resolve().parent
LAB = HERE.parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(LAB))
import reproduce as lab

MARKETING = "SUM('Orders'[amount_eur])"
SALES = """CALCULATE(
    SUM('Orders'[amount_eur]),
    USERELATIONSHIP(
        'Orders'[order_date],
        'Date'[date_day]
    )
)"""


def save(path, value):
    lab.write(path, lab.encode(value))


def build(project, changed):
    from metricflow_semantics.model.dbt_manifest_parser import (
        parse_manifest_from_dbt_generated_manifest,
    )

    models = project / "models"
    models.mkdir(parents=True)
    shutil.copyfile(LAB / "project/dbt_project.yml", project / "dbt_project.yml")
    shutil.copyfile(LAB / "project/models/time_spine.sql", models / "time_spine.sql")
    shutil.copyfile(HERE / "orders.sql", models / "orders.sql")
    spec = (HERE / "metrics.yml").read_text(encoding="utf-8")
    if changed:
        lab.check(spec.count("agg_time_dimension: order_date") == 1, "Unexpected input")
        spec = spec.replace(
            "agg_time_dimension: order_date", "agg_time_dimension: session_date"
        )
    lab.write(models / "metrics.yml", spec)
    db = project / "benchmark.duckdb"
    profile = yaml.safe_load((LAB / "project/profile.template.yml").read_bytes())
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
    proc = subprocess.run(cmd, cwd=project, capture_output=True, text=True, check=False)
    lab.check(proc.returncode == 0, proc.stdout + proc.stderr)
    doc = (project / "target/semantic_manifest.json").read_text(encoding="utf-8")
    return db, parse_manifest_from_dbt_generated_manifest(doc)


def rows(result):
    fields = [c[0] for c in result.description]
    return [dict(zip(fields, r, strict=True)) for r in result.fetchall()]


def model_table(name, columns, key, expression):
    fields = []
    for field, kind in columns.items():
        attr = {"name": field, "dataType": kind, "sourceColumn": field}
        if field == key:
            attr["isKey"] = True
        if kind == "dateTime":
            attr["formatString"] = "yyyy-mm-dd"
        fields.append(attr)
    return {
        "name": name,
        "columns": fields,
        "partitions": [
            {
                "name": name,
                "mode": "import",
                "source": {"type": "m", "expression": expression},
            }
        ],
    }


def hand_authored(records, channels):
    # Small in-memory reference. Power Query literals are only for these fixed test rows.
    def literal(x):
        if isinstance(x, str):
            return '"' + x.replace('"', '""') + '"'
        if hasattr(x, "year"):
            return f"#date({x.year}, {x.month}, {x.day})"
        return str(x)

    values = ",\n".join(
        "{" + ", ".join(map(literal, r.values())) + "}" for r in records
    )
    orders = model_table(
        "Orders",
        {
            "order_id": "int64",
            "session_id": "int64",
            "session_date": "dateTime",
            "order_date": "dateTime",
            "sales_channel": "string",
            "amount_eur": "decimal",
        },
        "order_id",
        "#table(type table [order_id=Int64.Type, session_id=Int64.Type, session_date=date, "
        "order_date=date, sales_channel=text, amount_eur=Currency.Type], {\n"
        + values
        + "\n})",
    )
    orders["measures"] = [
        {"name": n, "expression": e}
        for n, e in zip(lab.NAMES, (MARKETING, SALES), strict=True)
    ]
    dates = model_table(
        "Date",
        {"date_day": "dateTime"},
        "date_day",
        "Table.FromColumns({List.Dates(#date(2026,1,1),59,#duration(1,0,0,0))}, type table [date_day=date])",
    )
    channel = model_table(
        "Sales Channel",
        {"sales_channel": "string"},
        "sales_channel",
        "#table(type table [sales_channel=text], {"
        + ", ".join("{" + literal(c) + "}" for c in channels)
        + "})",
    )
    links = []
    for field, dimension, key, active in (
        ("session_date", "Date", "date_day", True),
        ("order_date", "Date", "date_day", False),
        ("sales_channel", "Sales Channel", "sales_channel", True),
    ):
        links.append(
            {
                "name": "orders_" + field,
                "fromTable": "Orders",
                "fromColumn": field,
                "toTable": dimension,
                "toColumn": key,
                "fromCardinality": "many",
                "toCardinality": "one",
                "crossFilteringBehavior": "oneDirection",
                "isActive": active,
            }
        )
    return {
        "name": "OrderDateRoles",
        "compatibilityLevel": 1600,
        "model": {
            "culture": "en-US",
            "defaultPowerBIDataSourceVersion": "powerBI_V3",
            "tables": [orders, dates, channel],
            "relationships": links,
        },
    }


def existing_dax(dest, conn):
    from ossie_microsoft import (
        convert_ossie_to_semantic_model,
        convert_semantic_model_to_ossie,
    )

    data = rows(conn.execute("select * from orders order by order_id"))
    names = [
        c[0]
        for c in conn.execute(
            "select distinct sales_channel from raw_sessions order by sales_channel"
        ).fetchall()
    ]
    reference = hand_authored(data, names)
    save(dest / "reference.bim", reference)
    text, warn = lab.capture_warnings(convert_semantic_model_to_ossie, reference)
    lab.write(dest / "from-power-bi.yml", text)
    restored, back = lab.capture_warnings(convert_ossie_to_semantic_model, text)
    save(dest / "returned.bim", restored)
    return {
        "orders": data,
        "date_and_channel_checks": rows(
            conn.execute((HERE / "reference.sql").read_text(encoding="utf-8"))
        ),
        "warnings_to_ossie": warn,
        "warnings_to_power_bi": back,
        "portable_relationship_count": len(
            yaml.safe_load(text).get("relationships", [])
        ),
        "restored_dax": {k: m["expression"] for k, m in lab.measures(restored).items()},
        "restored_relationships": restored["model"].get("relationships", []),
    }


def query_all(model, client, conn, dest):
    from metricflow.engine.metricflow_engine import (
        MetricFlowEngine,
        MetricFlowQueryRequest,
    )
    from metricflow_semantics.errors.error_classes import (
        InvalidQueryException,
        SemanticManifestConfigurationError,
    )
    from metricflow_semantics.model.semantic_manifest_lookup import (
        SemanticManifestLookup,
    )

    try:
        engine = MetricFlowEngine(
            semantic_manifest_lookup=SemanticManifestLookup(model),
            sql_client=client,
            consistent_id_enumeration=True,
        )
    except SemanticManifestConfigurationError as exc:
        return {"initialization_error": str(exc)}
    tasks = [(n, [n], ["metric_time__month"]) for n in lab.NAMES]
    tasks.extend(
        [
            ("months", lab.NAMES, ["metric_time__month"]),
            ("channels", lab.NAMES, ["metric_time__month", "order__sales_channel"]),
            ("total", lab.NAMES, []),
        ]
    )
    result = {}
    dest.mkdir()
    for tag, names, group in tasks:
        try:
            request = MetricFlowQueryRequest.create(
                metric_names=names, group_by_names=group
            )
            stmt = engine.explain(request).sql_statement
            lab.check(not stmt.bind_parameter_set.param_dict, "Unexpected parameters")
            lab.write(dest / (tag + ".sql"), stmt.sql + "\n")
            result[tag] = sorted(rows(conn.execute(stmt.sql)), key=str)
        except InvalidQueryException as exc:
            result[tag] = {"error": str(exc)}
    return result


def run(project, dest, changed):
    from dbt_metricflow.cli.cli_configuration import CLIConfiguration
    from ossie_dbt import MSIToOssieConverter
    from ossie_microsoft import (
        convert_ossie_to_semantic_model,
        convert_semantic_model_to_ossie,
    )

    db, manifest = build(project, changed)
    exported = MSIToOssieConverter().convert(manifest, ossie_model_name="one_fact")
    text = exported.output.to_ossie_yaml().replace("\r\n", "\n")
    lab.write(dest / "from-dbt.yml", text)
    power, warn = lab.capture_warnings(convert_ossie_to_semantic_model, text)
    save(dest / "export.bim", power)
    result = {
        "dbt_issues": lab.issues(exported),
        "microsoft_warnings": warn,
        "exported_dax": {k: m["expression"] for k, m in lab.measures(power).items()},
        "exported_relationships": power["model"].get("relationships", []),
    }
    config = CLIConfiguration()
    try:
        config.setup(
            dbt_profiles_path=project,
            dbt_project_path=project,
            configure_file_logging=False,
        )
        with duckdb.connect(str(db)) as conn:

            def ask(model, folder):
                return query_all(model, config.sql_client, conn, dest / folder)

            result["source"] = ask(manifest, "source_sql")
            if not changed:
                result["direct"] = lab.reverse(text, True, dest, "direct", ask)
                via, warnings = lab.capture_warnings(
                    convert_semantic_model_to_ossie, power
                )
                lab.write(dest / "via-power-bi.yml", via)
                result["via_warnings"] = warnings
                result["via_power_bi"] = lab.reverse(
                    via, True, dest, "via-power-bi", ask
                )
                result["manual_reference"] = existing_dax(dest, conn)
    finally:
        if getattr(config, "dbt_artifacts", None):
            config.dbt_artifacts.adapter.cleanup_connections()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--converters", required=True, type=Path)
    parser.add_argument("--core", type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    core = args.core or args.converters / "ossie"
    for folder, version in [(core, lab.CORE), (args.converters, lab.NEW)]:
        if (folder / ".git").exists():
            actual = subprocess.check_output(
                ["git", "-C", str(folder), "rev-parse", "HEAD"], text=True
            ).strip()
            lab.check(actual == version, "Check out " + version)
    sources = [
        core / "python/src",
        args.converters / "microsoft/src",
        args.converters / "dbt/src",
    ]
    lab.check(all(p.is_dir() for p in sources), "Missing adapter source")
    sys.path[:0] = [str(p.resolve()) for p in sources]
    logging.getLogger("ossie_microsoft").setLevel(logging.ERROR)
    out = args.output.resolve()
    out.mkdir(parents=True, exist_ok=False)
    data = {
        "adapter_revision": lab.NEW,
        "core_revision": lab.CORE,
        "power_bi_runtime": "NOT_EXECUTED",
    }
    with tempfile.TemporaryDirectory() as temp:
        for name in ("original", "changed"):
            (out / name).mkdir()
            data[name] = run(Path(temp) / name, out / name, name == "changed")
    for f in ("from-dbt.yml", "export.bim"):
        data[f + "_identical"] = (out / "original" / f).read_bytes() == (
            out / "changed" / f
        ).read_bytes()
    save(out / "results.json", data)


if __name__ == "__main__":
    main()
