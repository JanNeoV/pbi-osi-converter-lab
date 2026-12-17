"""Verify the stored one-fact experiment with Python only. Does not execute DAX."""

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE.parents[1] / "data"
M, S = "paid_revenue_marketing", "paid_revenue_sales"


def require(condition, label):
    if not condition:
        raise ValueError(label)


def read_csv(name):
    with (DATA / name).open(encoding="utf-8-sig", newline="") as src:
        return list(csv.DictReader(src))


def fixture():
    visits = read_csv("sessions.csv")
    sessions = {s["session_id"]: s for s in visits}
    require(len(visits) == len(sessions), "Duplicate session key")
    eligible = {
        i: s
        for i, s in sessions.items()
        if s["is_eligible"] == "true"
        and "2026-01-01" <= s["session_date"] < "2026-03-01"
    }
    orders = []
    for o in read_csv("orders.csv"):
        key = o["session_id"]
        if (
            o["order_status"] != "paid"
            or key not in eligible
            or o["order_date"] >= "2026-03-01"
        ):
            continue
        s = eligible[key]
        orders.append(
            {
                "order_id": int(o["order_id"]),
                "session_id": int(key),
                "amount_eur": f"{int(o['amount_eur'])}.00",
                "sales_channel": s["sales_channel"],
                "session_date": s["session_date"],
                "order_date": o["order_date"],
            }
        )
    require(
        len(eligible) == 10 and len({o["session_id"] for o in orders}) == 4,
        "Visit denominator",
    )
    require(len(orders) == len({o["order_id"] for o in orders}) == 4, "Order grain")
    return sorted(orders, key=lambda row: row["order_id"])


def expected(orders, changed):
    amounts = defaultdict(int)
    ids = defaultdict(list)
    for o in orders:
        for metric, date in [
            (M, "session_date"),
            (S, "session_date" if changed else "order_date"),
        ]:
            for channel in ["All", o["sales_channel"]]:
                key = (metric, o[date][:7], channel)
                amounts[key] += int(o["amount_eur"].split(".")[0])
                ids[key].append(o["order_id"])
    detail = [
        {
            "metric": m.split("_")[-1],
            "period": p,
            "channel": c,
            "revenue": f"{v}.00",
            "ids": ids[m, p, c],
        }
        for (m, p, c), v in sorted(amounts.items())
    ]
    queries = {k: [] for k in (M, S, "months", "channels", "total")}
    for p, c in sorted({(p, c) for m, p, c in amounts}):
        day = {"metric_time__month": p + "-01 00:00:00"}
        values = {m: f"{amounts[m, p, c]}.00" for m in (M, S)}
        if c == "All":
            queries["months"].append({**day, **values})
            for m in (M, S):
                queries[m].append({**day, m: values[m]})
        else:
            queries["channels"].append({**day, "order__sales_channel": c, **values})
    queries["total"] = [
        {
            m: f"{sum(v for (name, p, c), v in amounts.items() if name == m and c == 'All')}.00"
            for m in (M, S)
        }
    ]
    return queries, detail


def lines(expr):
    return "\n".join(expr) if isinstance(expr, list) else expr


def dax(model):
    return {
        measure["name"]: lines(measure["expression"])
        for table in model["tables"]
        for measure in table.get("measures", [])
    }


def check(root):
    data = json.loads((root / "results.json").read_bytes())
    require(data["power_bi_runtime"] == "NOT_EXECUTED", "Runtime scope")
    orders = fixture()
    baseline, detail = expected(orders, False)
    orig = data["original"]
    first = root / "original"
    for variant, expected_sales in [("original", "190.00"), ("changed", "270.00")]:
        result = data[variant]
        folder = root / variant
        queries, _ = expected(orders, variant == "changed")
        require(result["source"] == queries, variant + " vs CSVs")
        require(
            queries["months"][0][S] == expected_sales
            and queries["months"][0][M] == "270.00",
            variant + " January",
        )
        require(queries["total"] == [{M: "390.00", S: "390.00"}], variant + " totals")
        power = json.loads((folder / "export.bim").read_bytes())["model"]
        require(
            not power.get("relationships") and len(power["tables"]) == 1,
            "Unexpected export",
        )
        fields = {c["name"]: c["sourceColumn"] for c in power["tables"][0]["columns"]}
        require(
            fields["by_order"] == fields["by_visit"] == "amount_eur", "Column sources"
        )
        require(
            result["exported_dax"]
            == dax(power)
            == {M: "SUM('orders'[by_visit])", S: "SUM('orders'[by_order])"},
            "Generated DAX",
        )
        yml = (folder / "from-dbt.yml").read_text(encoding="utf-8")
        require(
            ("agg_time_dimension: order_date" in yml) == (variant == "original"),
            "Sales override",
        )
    for f, same in [("export.bim", True), ("from-dbt.yml", False)]:
        equal = (first / f).read_bytes() == (root / "changed" / f).read_bytes()
        require(equal == same == data[f + "_identical"], "Compare " + f)
    direct = orig["direct"]
    require(
        direct["time_spines"] == 1
        and direct["queries"] == baseline
        and sorted(direct["metrics"]) == [M, S],
        "Direct return",
    )
    via = orig["via_power_bi"]
    require(
        not via["metrics"]
        and via["time_spines"] == 0
        and "time spine" in via["queries"]["initialization_error"],
        "Power BI detour",
    )
    ref = orig["manual_reference"]
    require(
        ref["orders"] == orders and ref["date_and_channel_checks"] == detail,
        "SQL date and channel checks",
    )
    for file in ("reference.bim", "returned.bim"):
        model = json.loads((first / file).read_bytes())["model"]
        require(
            {t["name"] for t in model["tables"]} == {"Orders", "Sales Channel", "Date"},
            file + " tables",
        )
        require(
            dax(model) == {m: lines(e) for m, e in ref["restored_dax"].items()}
            and set(dax(model)) == {M, S},
            file + " DAX",
        )
        require(
            dax(model)[M] == "SUM('Orders'[amount_eur])"
            and "".join(dax(model)[S].split())
            == "CALCULATE(SUM('Orders'[amount_eur]),USERELATIONSHIP('Orders'[order_date],'Date'[date_day]))",
            file + " date choice",
        )
        links = model["relationships"]
        require(
            len(links) == 3
            and all(
                r["fromTable"] == "Orders"
                and r["fromCardinality"] == "many"
                and r["toCardinality"] == "one"
                and r["crossFilteringBehavior"] == "oneDirection"
                for r in links
            ),
            file + " cardinality",
        )
        require(
            {
                r["fromColumn"]: (r["toTable"], r["toColumn"], r["isActive"])
                for r in links
            }
            == {
                "session_date": ("Date", "date_day", True),
                "order_date": ("Date", "date_day", False),
                "sales_channel": ("Sales Channel", "sales_channel", True),
            },
            file + " date roles",
        )
    doc = (first / "from-power-bi.yml").read_text(encoding="utf-8")
    main = doc.split("\nrelationships:\n", 1)[1].split("\nmetrics:\n", 1)[0]
    extra = doc.split("excludedRelationships:", 1)[1]
    require(
        main.count("- name: ") == ref["portable_relationship_count"] == 2
        and "orders_order_date" not in main
        and "orders_order_date" in extra
        and "isActive: false" in extra
        and "USERELATIONSHIP(" in doc,
        "Power BI extension",
    )
    print(
        "PASS. Four paid orders from ten eligible visits. Both sets of five source queries match the CSVs."
    )
    print(
        "Sales in January changed from EUR 190 to EUR 270. Same export bytes. Five direct queries matched."
    )
    print(
        "Via Power BI, no metrics or time spine. Separate model preserved three relationships and both formulae."
    )
    print("SQL and model files checked. No Power BI runtime or DAX execution.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--captures", type=Path, default=HERE / "captures")
    check(parser.parse_args().captures)
