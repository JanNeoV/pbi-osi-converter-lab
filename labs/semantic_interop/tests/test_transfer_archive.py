"""Identify the first broken representation using the actual converter artifacts."""
import json

import duckdb
import pytest
import sqlglot
from sqlglot import exp
import yaml

from semantic_lab.conversion_demo import load_data
from semantic_lab.fixtures import LAB

ARCHIVE = LAB / "results/task05-minimal/metricflow"
TOKENS = {"session__is_eligible", "order__order_status"}


@pytest.mark.parametrize("variant", ["baseline", "include-refunded"])
def test_first_unbound_representation(variant):
    folder = ARCHIVE / variant
    source = yaml.safe_load((folder / "source-models/metrics.yml").read_text())
    manifest = json.loads((folder / "dbt.semantic_manifest.json").read_text())
    execution = json.loads((folder / "source/execution.json").read_text())
    ossie = yaml.safe_load((folder / "output.ossie.yml").read_text())
    target = yaml.safe_load((folder / "output.metric-view.yml").read_text())
    assert all(c["equal"] for c in execution["comparisons"].values())
    for token in TOKENS:
        entity, dimension = token.split("__")
        assert any(f"Dimension('{token}')" in m.get("filter", "") for m in source["metrics"])
        assert any(any(e["name"] == entity and e["type"] == "primary" for e in m["entities"])
                   and any(d["name"] == dimension for d in m["dimensions"])
                   for m in manifest["semantic_models"])

    with duckdb.connect() as conn:
        load_data(conn)
        for table in ("sessions", "orders"):
            sql = (folder / f"source-models/{table}.sql").read_text()
            conn.execute(f"CREATE VIEW {table} AS {sql}")
        joined = " FROM sessions LEFT JOIN orders USING (session_id)"
        for token in TOKENS:
            with pytest.raises(duckdb.BinderException, match=token):
                conn.execute(f"SELECT {token}" + joined)
        upstream = {m["name"]: m["expression"]["dialects"][0]["expression"]
                    for m in ossie["metrics"]}
        assert len(upstream) == len(target["measures"]) == 9
        for metric in target["measures"]:
            expected = {"session__is_eligible"} if metric["name"] == "eligible_sessions" else TOKENS
            for sql in (upstream[metric["name"]], metric["expr"]):
                columns = {c.name for c in sqlglot.parse_one(sql).find_all(exp.Column)}
                assert columns & TOKENS == expected
                with pytest.raises(duckdb.BinderException, match="session__is_eligible"):
                    conn.execute(f"SELECT {sql}" + joined)
