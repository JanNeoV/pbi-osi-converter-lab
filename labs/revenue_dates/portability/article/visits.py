# /// script
# requires-python = ">=3.12,<3.14"
# dependencies = ["duckdb==1.5.6"]
# ///
"""Run the fifth-order experiment in three independent in-memory databases."""

import argparse
import csv
import io
import sys
from pathlib import Path

import duckdb

HERE = Path(__file__).resolve().parent
PORT = HERE.parent
LAB = PORT.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(LAB))
from verify import check


def load(db, extra_visit=None):
    for name in ("sessions", "orders"):
        db.execute(
            f"create table raw_{name} as select * from read_csv(?)", [str(LAB / f"data/{name}.csv")]
        )
    if extra_visit is not None:
        db.execute(
            "insert into raw_orders values (7, ?, date '2026-01-21', 30, 'paid')", [extra_visit]
        )
    views(db)


def views(db):
    outcomes = (PORT / "session_outcomes.sql").read_text()
    for name, path in (("sessions", "project/models/sessions.sql"), ("orders", "paid_orders.sql")):
        db.execute(f"create view {name} as " + (LAB / path).read_text())
        outcomes = outcomes.replace("{{ ref('" + name + "') }}", name)
    db.execute("create view session_outcomes as " + outcomes)


def rows(db, sql):
    cur = db.execute(sql)
    names = [c[0] for c in cur.description]
    return [dict(zip(names, row, strict=True)) for row in cur.fetchall()]


def calculate():
    inputs = {}
    tables = {"added_orders": [], "visits": [], "rates": [], "daily": []}
    for case, extra in (("baseline", None), ("A", 1), ("B", 3)):
        with duckdb.connect() as db:
            load(db, extra)
            db.execute((HERE / "visits.sql").read_text())
            orders = rows(db, "select * from raw_orders order by order_id")
            inputs[case] = (rows(db, "select * from raw_sessions order by session_id"), orders)
            for name, query in [
                ("visits", "select * from flags order by session_id"),
                (
                    "rates",
                    "select * from rates order by visit_month nulls first, sales_channel nulls first",
                ),
            ]:
                tables[name].extend(dict(scenario=case, **r) for r in rows(db, query))
            if extra is not None:
                tables["added_orders"].append(dict(scenario=case, **orders[-1]))
                for clock in ("order_date", "session_date"):
                    query = f"select * from daily({clock == 'session_date'}) order by 1, 2"
                    tables["daily"].extend(
                        dict(scenario=case, orders_by=clock, **r) for r in rows(db, query)
                    )
    check_inputs(inputs)
    check_results(tables)
    return tables


def check_inputs(inputs):
    sessions, orders = inputs["baseline"]
    check(len(sessions) == 12 and len(orders) == 6, "Original fixture")
    check(
        sorted(s["exclusion_reason"] for s in sessions if not s["is_eligible"])
        == ["bot", "internal"],
        "Excluded visits",
    )
    for case, visit in (("A", 1), ("B", 3)):
        copied, changed = inputs[case]
        check(copied == sessions and changed[:-1] == orders, f"{case} changed original rows")
        check(
            tuple(map(str, changed[-1].values())) == ("7", str(visit), "2026-01-21", "30", "paid"),
            f"{case} extra order",
        )
    differences = [
        (a["order_id"], k)
        for a, b in zip(inputs["A"][1], inputs["B"][1], strict=True)
        for k in a.keys() | b.keys()
        if a.get(k) != b.get(k)
    ]
    check(differences == [(7, "session_id")], f"Unexpected changes {differences}")


def check_results(tables):
    expected = {"baseline": (4, 390, 4), "A": (5, 420, 4), "B": (5, 420, 5)}
    for case, (orders, euros, successes) in expected.items():
        flags = [v for v in tables["visits"] if v["scenario"] == case]
        check(len(flags) == len({v["session_id"] for v in flags}) == 10, "Visit grain")
        check(
            all(
                v["did_convert"] == v["did_convert_exists"] == int(v["paid_orders"] > 0)
                for v in flags
            ),
            "Visit flags disagree",
        )
        rates = {
            (r["visit_month"], r["sales_channel"]): r
            for r in tables["rates"]
            if r["scenario"] == case
        }
        total = rates[None, None]
        check(
            (
                total["visits"],
                total["paid_orders"],
                total["eur"],
                total["converted"],
                total["rate_join"],
                total["wrong_visible_rate"],
                total["orders_per_visit"],
            )
            == (10, orders, euros, successes, successes / 10, 1, orders / 10),
            case,
        )
        check(
            len(rates) == 7
            and all(
                r["visits"] == r["visits_exists"]
                and r["rate_join"] == r["rate_exists"]
                and r["converted"] == r["visible"]
                for r in rates.values()
            ),
            "Two independent rates",
        )
        if case == "baseline":
            jan, feb = "2026-01", "2026-02"
            expected_rates = {
                (None, None): 0.4,
                (jan, None): 0.6,
                (feb, None): 0.2,
                (jan, "Direct"): 2 / 3,
                (jan, "Indirect"): 0.5,
                (feb, "Direct"): 1 / 3,
                (feb, "Indirect"): 0,
            }
            for k, rate in expected_rates.items():
                r = rates[k]
                check(rate == r["rate_join"] == r["orders_per_visit"], f"Coincidence {k}")
    for clock in ("order_date", "session_date"):
        a, b = [
            {
                (str(r["day_key"]), r["sales_channel"]): (r["visits"], r["paid_orders"], r["eur"])
                for r in tables["daily"]
                if r["orders_by"] == clock and r["scenario"] == case
            }
            for case in ("A", "B")
        ]
        check(a.keys() == b.keys(), "Missing day or channel")
        for daily in (a, b):
            check(tuple(map(sum, zip(*daily.values()))) == (10, 5, 420), "Daily totals")
        if clock == "order_date":
            check(
                a == b and len(a) == 11 and a["2026-01-21", "Direct"] == (0, 1, 30),
                "Order-day comparison",
            )
        else:
            check(
                len(a) == 10
                and {k: (a[k], b[k]) for k in a if a[k] != b[k]}
                == {
                    ("2026-01-05", "Direct"): ((1, 2, 130), (1, 1, 100)),
                    ("2026-01-20", "Direct"): ((1, 0, 0), (1, 1, 30)),
                },
                "Visit-day comparison",
            )


def files(tables):
    for name, records in tables.items():
        buf = io.StringIO()
        writer = csv.DictWriter(buf, fieldnames=records[0], lineterminator="\n")
        writer.writeheader()
        writer.writerows(records)
        yield name + ".csv", buf.getvalue().encode()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output", type=Path, help="Write to a new directory instead of checking the saved CSVs"
    )
    out = parser.parse_args().output
    if out:
        out.mkdir(parents=True, exist_ok=False)
    for name, data in files(calculate()):
        if out:
            (out / name).write_bytes(data)
        else:
            check(data == (HERE / "results" / name).read_bytes(), name)
    print("PASS | Visit flags, seven baseline ratios, both rates and both daily comparisons")
