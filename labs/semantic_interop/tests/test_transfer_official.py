"""Opt-in reproduction using the frozen lab environment and verified official Java adapter."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import duckdb
import pytest

from semantic_lab.fixtures import LAB
from semantic_lab.transfer import ARCHIVE, Archive, candidate, provision, targets
from semantic_lab.view_checks import calculate
from semantic_lab.conversion_demo import load_data
from semantic_lab.view_sql import fixture_sql


@pytest.mark.skipif(not os.environ.get("SEMANTIC_TRANSFER_JAR"), reason="Requires pinned Java adapter")
def test_official_export_and_same_path_business_rule(tmp_path):
    jar = Path(os.environ["SEMANTIC_TRANSFER_JAR"])
    assert hashlib.sha256(jar.read_bytes()).hexdigest() == "09af8c0868cd56eac6a2de0e07dd59c1288506d4dd5779c9db2d3fbcec1e490f"
    java = os.environ.get("SEMANTIC_TRANSFER_JAVA", "java")
    env = dict(os.environ, DBT_SEND_ANONYMOUS_USAGE_STATS="false", DO_NOT_TRACK="1")
    folder = tmp_path / "fixed"
    helper = LAB / "showcase/metricflow_task05.py"

    def run(*cmd):
        subprocess.run(cmd, env=env, check=True, cwd=tmp_path)
    run(sys.executable, helper, "init", "--work", folder)
    project = folder / "dbt"
    baseline = ARCHIVE / "baseline"
    shutil.copytree(baseline / "source-models", folder / "source-models")
    for rule, expected in (("baseline", 390), ("include-refunded", 440), ("cancelled", 410), ("elementary", 460)):
        # Exactly the same input and output names on every pass, including the third unseen rule.
        folder_name = "include-refunded" if rule == "cancelled" else rule
        model = (ARCHIVE / folder_name / "source-models/metrics.yml").read_text()
        if rule == "cancelled":
            model = model.replace("refunded", "cancelled")
        (project / "models/metrics.yml").write_text(model, encoding="utf-8")
        (folder / "source-models/metrics.yml").write_text(model, encoding="utf-8")
        run(sys.executable, "-m", "dbt.cli.main", "build", "--no-partial-parse",
            "--project-dir", project, "--profiles-dir", project)
        manifest = folder / "dbt.semantic_manifest.json"
        shutil.copyfile(project / "target/semantic_manifest.json", manifest)
        ossie, metric_view = folder / "output.ossie.yml", folder / "output.metric-view.yml"
        run(sys.executable, "-m", "ossie_dbt.cli", "msi-to-ossie", "-i", manifest,
            "-o", ossie, "--model-name", "conversion_demo")
        root = "orders" if rule == "elementary" else "sessions"
        run(java, "-jar", jar, "export", ossie, "-o", metric_view, "--source", root)
        snapshot = tmp_path / "snapshots" / rule
        snapshot.mkdir(parents=True)
        for generated in (manifest, ossie, metric_view):
            shutil.copyfile(generated, snapshot / generated.name)
        if rule != "cancelled":
            for generated in (ossie, metric_view):
                # Generated YAML can have different platform line endings.
                historical = ARCHIVE / rule / generated.name
                assert generated.read_text() == historical.read_text()
                print(rule, generated.name, "byte-identical:", generated.read_bytes() == historical.read_bytes())
            run(sys.executable, helper, "execute", "--work", folder, "--label", rule,
                *(["--include-refunded"] if rule == "include-refunded" else []),
                *(["--elementary"] if rule == "elementary" else []))
            comparisons = json.loads((folder / rule / "execution.json").read_text())["comparisons"]
            assert len(comparisons) == (1 if rule == "elementary" else 4)
            assert all(c["equal"] for c in comparisons.values())
            if rule == "elementary":
                assert float(comparisons["paid_revenue__overall"]["observed"]["rows"][0][0]) == expected
                continue
        archive = Archive.read(folder)
        with duckdb.connect() as conn:
            load_data(conn)
            conn.execute("ATTACH ':memory:' AS demo")
            conn.execute("CREATE SCHEMA demo.lab")
            prefix = "demo.lab.transfer_"
            conn.execute(fixture_sql(conn, prefix + "raw_"))
            schemas, _, _ = provision(conn, archive, prefix)
            spec, _ = candidate(archive, schemas, prefix)
            for view in targets(spec, prefix):
                values = calculate(conn, view)["overall", "all", "all"]
                assert values["paid_revenue"] == expected
                assert values["average_paid_order_value"] == expected / 4
                assert values["conversion_rate"] == .4
                assert (rule == "cancelled") == ("'cancelled'" in view.measures["paid_revenue"])
