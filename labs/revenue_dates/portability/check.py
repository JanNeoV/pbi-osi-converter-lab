"""Offline cross-checks. Use Python 3.10+ and the standard library only."""

import argparse
import hashlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAB = HERE.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(LAB))
from verify import CORE, NEW, M, S, check, check_rows, metrics, read, reference

RECHECK = "d8d703a355535103dd0c48d8e458ef28d92b9ca0"


def check_missing_spine(mf):
    check(mf["time_spines"] == 0 and set(mf["metrics"]) == {M, S}, "Names vs calendar")
    check(
        "time spine" in mf["queries"]["initialization_error"].lower(),
        "Expected initialization failure",
    )
    check(
        {
            (i["type"], i["element"])
            for i in mf["issues"]
            if i["type"] == "AGG_TIME_DIMENSION_LOSS"
        }
        == {("AGG_TIME_DIMENSION_LOSS", k) for k in (M, S)},
        "Missing date diagnostics",
    )


def check_target(directory, report):
    path = directory / "model.bim"
    model = read(path)
    check(report["power_bi_runtime"] == "NOT_EXECUTED", "No Desktop")
    check(
        report["sha256"] == hashlib.sha256(path.read_bytes()).hexdigest(), "File hash"
    )
    check(
        report["expressions"]
        == {k: m["expression"] for k, m in metrics(model).items()},
        "BIM measures",
    )
    check(
        report["relationships"] == model["model"]["relationships"], "BIM relationships"
    )
    return model


def direct(folder, summary, raw):
    outputs = set()
    for name in ("core", "visit_default", "order_override"):
        dest = folder / name
        run = summary[name]
        outputs.add((dest / "model.bim").read_bytes())
        mf = run["metricflow"]
        manifest = read(dest / "metricflow.json")
        check(
            [m["name"] for m in manifest["metrics"]] == mf["metrics"],
            "Manifest inventory",
        )
        check(
            len(manifest["project_configuration"]["time_spines"]) == mf["time_spines"],
            "Manifest time spine",
        )
        check_target(dest, run["power_bi"])
        check(
            run["power_bi"]["expressions"]
            == {m: "SUM('orders'[amount_eur])" for m in [M, S]},
            "Same amount",
        )
        if name == "core":
            check_missing_spine(mf)
        else:
            check(
                not mf["issues"] and mf["time_spines"] == 1,
                "Expected complete manifest",
            )
            check_rows(mf["queries"], raw, same_date=name == "visit_default")
    check(len(outputs) == 1, "All three Microsoft outputs must be identical")


def two_facts(folder, report, raw):
    model = check_target(folder / "two_facts", report["power_bi"])
    expected = set()
    for i, (table, k, day) in enumerate(
        [("by_visit", M, "session_date"), ("by_order", S, "order_date")], 2
    ):
        expected.update(
            [
                (table, day, "time_spine", "date_day"),
                (table, "session_id", "sessions", "session_id"),
            ]
        )
        check(
            metrics(model)[k]["expression"] == f"SUM('{table}'[amount_eur])",
            "Distinct DAX sources",
        )
        actual = [
            (r["period"], r["sales_channel"], float(r["revenue"]))
            for r in report["duckdb_by_month_channel"][table]
        ]
        check(
            sorted(actual) == [(r[0], r[1], r[i]) for r in raw], "SQL paths vs SQLite"
        )
    rels = model["model"]["relationships"]
    check(
        len(rels) == 4
        and {
            (r["fromTable"], r["fromColumn"], r["toTable"], r["toColumn"]) for r in rels
        }
        == expected,
        "Unexpected date or visit relationship",
    )
    check_missing_spine(report["metricflow"])


def edit(folder, report):
    changed = read(LAB / "captures/december/upstream/model.bim")
    m = metrics(changed)[S]
    check(
        m["expression"] == report["before"] == "SUM('orders'[by_order])",
        "Wrong original DAX",
    )
    m["expression"] = "MAX('orders'[by_order])"
    check(
        changed == read(folder / "edited/model.bim")
        and report["after"] == m["expression"],
        "More than one edit",
    )
    for mode in ["default", "translate"]:
        text = (folder / f"edited/{mode}.yml").read_text(encoding="utf-8")
        check(
            m["expression"] in text
            and ("MAX(orders.by_order)" in text) == (mode == "translate"),
            "SQL alternative",
        )
        mf = report[mode]["metricflow"]
        check(
            mf["metrics"] == []
            and mf["time_spines"] == 0
            and read(folder / f"edited/{mode}.json")["metrics"] == [],
            "Unexpected write-back",
        )
    check(report["power_bi_runtime"] == "NOT_EXECUTED", "No Desktop")


def switch(folder, runs, raw):
    probes = read(HERE / "switch.json")
    original = metrics(read(LAB / "selector/source.bim"))["Selected KPI"]
    probes["Selected KPI"] = "\n".join(original["expression"])
    for mode, run in runs.items():
        check(run["power_bi_runtime"] == "NOT_EXECUTED", "No Desktop")
        returned = metrics(read(folder / mode / "model.bim"))
        check(
            original == returned["Selected KPI"], "Original selector or format changed"
        )
        check(
            read(folder / mode / "metricflow.json")["metrics"]
            == run["metricflow"]["metrics"]
            == [],
            "Unexpected returned KPI",
        )
        for key, dax in probes.items():
            entry = run["ossie"][key]
            check("sql" not in entry, "Unexpected top-level SQL")
            dialects = {
                item["dialect"]: item["expression"]
                for item in entry["nonportable_dialects"]
            }
            returned_dax = returned[key]["expression"]
            check(returned_dax == run["returned_dax"][key], "Returned DAX")
            if isinstance(returned_dax, list):
                returned_dax = "\n".join(returned_dax)
            check(dialects["DAX"] == dax == returned_dax, "Preserved DAX")
            if key == "threshold" and mode == "translation_on":
                sql = dialects["OSSIE_SQL_2026"]
                check(
                    sql
                    == "CASE WHEN COALESCE(SUM(Orders.amount_eur), 0) >= 200 THEN 1 ELSE 0 END",
                    "Threshold SQL",
                )
                check(
                    (folder / mode / "threshold.sql")
                    .read_text(encoding="utf-8")
                    .count(sql)
                    == 3,
                    "SQL probes",
                )
                expect = {
                    label: int(sum(r[3] for r in raw if r[0] == period) >= 200)
                    for label, period in [
                        ("January", "2026-01"),
                        ("February", "2026-02"),
                        ("Empty", None),
                    ]
                }
                check(
                    {x["period"]: x["hit"] for x in run["duckdb_threshold"]} == expect,
                    "Threshold values",
                )
            else:
                check(set(dialects) == {"DAX"}, "Unexpected translation")


def separate(report):
    import csv
    from fractions import Fraction

    with (LAB / "data/sessions.csv").open(newline="", encoding="utf-8-sig") as f:
        eligible = {
            r["session_id"]: r
            for r in csv.DictReader(f)
            if r["is_eligible"] == "true"
            and "2026-01-01" <= r["session_date"] < "2026-03-01"
        }
    with (LAB / "data/orders.csv").open(newline="", encoding="utf-8-sig") as f:
        orders = [
            r
            for r in csv.DictReader(f)
            if r["order_status"] == "paid" and r["order_date"] < "2026-03-01"
        ]
    for name, n in [("total", 1), ("months", 2), ("channels", 4)]:
        results = report["metricflow"][name]
        seen = set()
        for row in results:
            period = row.get("metric_time__month", "")[:7]
            channel = row.get("session__sales_channel")
            seen.add((period, channel))
            selected = {
                k
                for k, s in eligible.items()
                if s["session_date"].startswith(period)
                and (channel is None or s["sales_channel"] == channel)
            }
            items = [o for o in orders if o["session_id"] in selected]
            rate = Fraction(len({o["session_id"] for o in items}), len(selected))
            amount = sum(int(o["amount_eur"]) for o in items) if items else None
            check(
                float(rate) == row["conversion_rate"],
                "Distinct visits, including unconverted groups",
            )
            check(
                (None if row[M] is None else float(row[M])) == amount, "Visit revenue"
            )
        check(len(seen) == len(results) == n, "All visit groups")
    total = report["metricflow"]["total"][0]
    choices = report["explicit_selection_duckdb"]
    check(
        len({(r["rate_chosen"], r["revenue_chosen"]) for r in choices}) == 4,
        "All choices",
    )
    for row in choices:
        money = row["revenue_chosen"] and not row["rate_chosen"]
        check(
            (row["selected_value"], row["unit"])
            == (
                (float(total[M]), "EUR")
                if money
                else (total["conversion_rate"], "ratio")
            ),
            "Choice or fallback",
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--captures", type=Path, default=HERE / "captures")
    folder = parser.parse_args().captures
    report = read(folder / "results.json")
    check(
        report["revision"] in (NEW, RECHECK) and report["core"] == CORE,
        "Pinned revision",
    )
    raw = reference()
    direct(folder, report["direct"], raw)
    two_facts(folder, report["role_tables"], raw)
    edit(folder, report["edit"])
    switch(folder, report["switch"], raw)
    separate(report["split"])
    print(
        "PASS | Direct Ossie, two facts, edited DAX, SWITCH and separate MetricFlow metrics."
    )
    print(
        "Local reference vs saved artifacts only. No Power BI Desktop or remote warehouse execution."
    )


if __name__ == "__main__":
    main()
