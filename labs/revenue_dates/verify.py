"""Offline regression checks for the two revenue metrics. Python 3.10+ standard library."""

import argparse
import csv
import json
import sqlite3
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
M = "paid_revenue_marketing"
S = "paid_revenue_sales"
DAX = {M: "SUM('orders'[by_visit])", S: "SUM('orders'[by_order])"}
BLANKS = {M: "BLANK()", S: "BLANK()"}
OLD = "6ebc5e5612467dac405985f44ea078b39c891bee"
NEW = "4a09b32d8176eefc0c19fdb59201ffcf9f204bf6"
CORE = "42f87adcb25d1d45417c55c31ff4f464035860f3"


def check(ok, message):
    if not ok:
        raise ValueError(message)


def read(path):
    return json.loads(path.read_bytes())


def metrics(bim):
    return {m["name"]: m for t in bim["model"]["tables"] for m in t.get("measures", [])}


def reference():
    with sqlite3.connect(":memory:") as db:
        db.execute("""CREATE TABLE raw_sessions(session_id INTEGER PRIMARY KEY, session_date TEXT,
                    sales_channel TEXT, is_eligible INTEGER, exclusion_reason TEXT)""")
        db.execute("""CREATE TABLE raw_orders(order_id INTEGER PRIMARY KEY, session_id INTEGER,
                    order_date TEXT, amount_eur INTEGER, order_status TEXT)""")
        for table in ["sessions", "orders"]:
            with (HERE / f"data/{table}.csv").open(encoding="utf-8-sig", newline="") as src:
                rows = csv.reader(src)
                next(rows)
                for row in rows:
                    if table == "sessions":
                        row[3] = {"true": 1, "false": 0}[row[3]]
                    db.execute(f"INSERT INTO raw_{table} VALUES (?,?,?,?,?)", row)
        raw = db.execute((HERE / "reference.sql").read_text(encoding="utf-8")).fetchall()
        check(
            raw
            == [
                ("2026-01", "Direct", 180, 100),
                ("2026-01", "Indirect", 90, 90),
                ("2026-02", "Direct", 120, 200),
            ],
            "Raw SQL vs hand-calculated amounts",
        )
        late = db.execute("""SELECT order_id, amount_eur FROM raw_orders JOIN raw_sessions USING(session_id)
            WHERE is_eligible AND order_status='paid' AND substr(session_date,1,7)<>substr(order_date,1,7)""")
        check(late.fetchall() == [(2, 80)], "Only one paid order should cross the month boundary")
        return raw


def check_rows(result, raw, same_date=False):
    channels = [
        (
            row["metric_time__month"][:7],
            row["session__sales_channel"],
            Decimal(row[M]),
            Decimal(row[S]),
        )
        for row in result["channels"]
    ]
    expected = [(month, channel, x, x if same_date else y) for month, channel, x, y in raw]
    check(sorted(channels) == expected, "Month by channel")
    for pos, kpi in enumerate((M, S), start=2):
        for mode in ("months", kpi + "_months"):
            rows = [(row["metric_time__month"][:7], Decimal(row[kpi])) for row in result[mode]]
            check(
                sorted(rows)
                == [
                    (m, sum(r[pos] for r in expected if r[0] == m)) for m in ("2026-01", "2026-02")
                ],
                f"{kpi} by month",
            )
        check(len(result["total"]) == 1 and Decimal(result["total"][0][kpi]) == 390, "Overall")


def check_switch(folder, summary, december):
    original = metrics(read(HERE / "selector/source.bim"))["Selected KPI"]
    returned = metrics(read(folder / "returned.bim"))["Selected KPI"]

    def expression(x):
        return "\n".join(x) if isinstance(x, list) else x

    check(
        expression(returned["expression"]) == expression(original["expression"]), "SWITCH changed"
    )
    for key in ("formatString", "formatStringDefinition"):
        check(returned[key] == original[key], key)
    check(summary["power_bi_runtime"] == "NOT_EXECUTED", "Static DAX result")
    manifest = read(folder / "metricflow.json")
    attempt = read(folder / "query-attempt.json")
    check("time spine" in attempt["queries"]["initialization_error"].lower(), "Selector query")
    if december:
        check(
            not manifest["metrics"]
            and any(
                i == {"element": "Selected KPI", "type": "UNSUPPORTED_METRIC_EXPRESSION"}
                for i in attempt["issues"]
            ),
            "Selector issue",
        )
    else:
        metric = next(m for m in manifest["metrics"] if m["name"] == "Selected KPI")
        check(
            metric["type"] == "simple"
            and metric["type_params"]["metric_aggregation_params"]["agg"] == "sum"
            and metric["type_params"]["expr"].startswith("SWITCH("),
            "October DAX text in MetricFlow",
        )


def verify(folder, raw):
    december = folder.name == "december"
    data = read(folder / "results.json")
    check(data["adapter_revision"] == (NEW if december else OLD), "Adapter pin")
    check(data["core_revision"] == (CORE if december else OLD), "Core pin")
    runs = data["runs"]
    check(set(runs) == {"pair", "upstream", "same_date", "plain"}, "Missing variant")
    check(runs["pair"]["source"] == runs["upstream"]["source"], "The rewrite changed source values")
    for variant, run in runs.items():
        dest = folder / variant
        if variant != "plain":
            check_rows(run["source"], raw, variant == "same_date")
        else:
            check(Decimal(run["source"]["total"][0]["all_order_amount"]) == 460, "All amounts")
        model = read(dest / "model.bim")
        tables = {t["name"]: t for t in model["model"]["tables"]}
        check(set(tables) == {"orders", "sessions"}, "Generated tables")
        expressions = {k: m["expression"] for k, m in metrics(model).items()}
        expected = DAX if december and variant in {"upstream", "same_date"} else BLANKS
        if variant == "plain":
            expected = {"all_order_amount": DAX[S]}
        check(expressions == run["power_bi"] == expected, "Unexpected DAX")
        if variant == "pair":
            for m in metrics(model).values():
                sql = next(a["value"] for a in m["annotations"] if a["name"] == "OssieExpression")
                check(
                    "SUM(CASE" in sql and "is_eligible" in sql and "'paid'" in sql, "SQL annotation"
                )
        if variant != "plain":
            columns = {c["name"]: c["sourceColumn"] for c in tables["orders"]["columns"]}
            check(columns["by_visit"] == columns["by_order"] == "amount_eur", "Amount mapping")
        rel = model["model"].get("relationships", [])
        check(len(rel) == int(december), "Relationship count")
        if december:
            check(
                rel[0]["fromTable"] == "orders"
                and rel[0]["toTable"] == "sessions"
                and rel[0]["fromColumn"] == rel[0]["toColumn"] == "session",
                "Orders to sessions",
            )
        check(run["power_bi_runtime"] == "NOT_EXECUTED", "Power BI execution boundary")
        direct = run["direct"]
        manifest = read(dest / "direct.json")
        check([m["name"] for m in manifest["metrics"]] == direct["metrics"], "Return inventory")
        check(len(manifest["project_configuration"]["time_spines"]) == int(december), "Calendar")
        if not december:
            check(
                "time spine" in direct["queries"]["initialization_error"].lower(), "October failure"
            )
        elif variant == "pair":
            check(
                not direct["metrics"]
                and {
                    i["element"]
                    for i in direct["issues"]
                    if i["type"] == "UNSUPPORTED_METRIC_EXPRESSION"
                }
                == {M, S},
                "Unsupported metrics",
            )
            check("error" in direct["queries"]["months"], "Missing metric resolution")
        else:
            check(run["source"] == direct["queries"], "Changed values on direct return")
            if variant != "plain":
                check_rows(direct["queries"], raw, variant == "same_date")
        for via in [run["via_power_bi"], run["via_translated"]]:
            if via is not None:
                check(
                    "time spine" in via["queries"]["initialization_error"].lower(), "Via Power BI"
                )
                if december:
                    check(not via["metrics"], "Missing metrics expected after Power BI")

    def pair(file):
        return [(folder / v / file).read_bytes() for v in ("upstream", "same_date")]

    a, b = [v.decode().splitlines() for v in pair("metrics.yml")]
    check(
        [(x.strip(), y.strip()) for x, y in zip(a, b, strict=True) if x != y]
        == [("agg_time_dimension: order_date", "agg_time_dimension: session_date")],
        "Input change",
    )
    for file, same in [("model.bim", True), ("from-dbt.yml", not december)]:
        a, b = pair(file)
        check((a == b) == same == data[file + "_same_after_date_change"], file)
    check_switch(folder / "selector", data["selector"], december)
    if december:
        check_switch(folder / "translated", data["translated"], True)
        check(
            any("Selected KPI" in w and "SWITCH" in w for w in data["translated"]["warnings_in"]),
            "Missing optional-translation diagnostic",
        )
    print(
        folder.name.title(),
        "| main pair: two BLANKs | prefiltered pair:",
        runs["upstream"]["power_bi"],
    )
    print("  Sales date changed | January 190 -> 270 | Power BI file unchanged")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--captures", type=Path, default=HERE / "captures")
    args = parser.parse_args()
    raw = reference()
    for version in ("october", "december"):
        verify(args.captures / version, raw)
    print("PASS | SQLite reference and saved captures. No Desktop or warehouse execution.")
