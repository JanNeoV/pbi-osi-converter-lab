"""Generate the shop diagrams from the lab captures and the single-fact model."""

import argparse
import csv
import json
import os
from datetime import date
from pathlib import Path

import render as g
from playwright.sync_api import sync_playwright
from render import (
    DEC,
    LAB,
    begin,
    center,
    chip,
    down,
    finish,
    gold,
    green,
    grey,
    ink,
    mint,
    money,
    muted,
    ochre,
    path,
    rect,
    right,
    rule,
    sand,
    txt,
    white,
)

g.OUT = Path(__file__).resolve().parent / "shop"
g.OUT.mkdir(exist_ok=True)
old = json.loads((LAB / "captures/october/results.json").read_bytes())
star_dir = LAB / "portability/one_fact/captures"
star = json.loads((star_dir / "results.json").read_bytes())
original, changed = star["original"], star["changed"]
manual = original["manual_reference"]
assert star["power_bi_runtime"] == "NOT_EXECUTED"
assert len(original["direct"]["queries"]) == 5
assert original["direct"]["queries"] == original["source"]
assert original["direct"]["time_spines"] == 1
assert original["via_power_bi"]["time_spines"] == 0
assert not original["via_power_bi"]["metrics"]
for run in (old, DEC):
    assert list(run["runs"]["pair"]["power_bi"].values()) == ["BLANK()"] * 2
assert star["export.bim_identical"] and not star["from-dbt.yml_identical"]
for name, equal in (("from-dbt.yml", False), ("export.bim", True)):
    one = (star_dir / "original" / name).read_bytes()
    two = (star_dir / "changed" / name).read_bytes()
    assert (one == two) == equal

reference = json.loads((star_dir / "original/reference.bim").read_bytes())["model"]
returned = json.loads((star_dir / "original/returned.bim").read_bytes())["model"]


def dax(model):
    result = {}
    for table in model["tables"]:
        for m in table.get("measures", []):
            e = m["expression"]
            result[m["name"]] = "\n".join(e) if isinstance(e, list) else e
    return result


assert len(dax(reference)) == 2 and dax(reference) == dax(returned)
assert "USERELATIONSHIP" in dax(returned)["paid_revenue_sales"]
assert manual["portable_relationship_count"] == 2


def links(model):
    return {
        r["fromColumn"]: (r["toTable"], r["toColumn"], r["isActive"])
        for r in model["relationships"]
    }


assert (
    links(reference)
    == links(returned)
    == {
        "order_date": ("Date", "date_day", False),
        "session_date": ("Date", "date_day", True),
        "sales_channel": ("Sales Channel", "sales_channel", True),
    }
)


def data(name):
    with (LAB / "data" / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


sessions = {r["session_id"]: r for r in data("sessions.csv")}
orders = [{**r, **sessions[r["session_id"]]} for r in data("orders.csv")]
assert len(orders) == 6 and all(o["is_eligible"] == "true" for o in orders)
paid = [o for o in orders if o["order_status"] == "paid"]
assert sum(int(o["amount_eur"]) for o in paid) == 390
assert [
    o["order_id"] for o in paid if o["order_date"][:7] != o["session_date"][:7]
] == ["2"]


def month_label(value):
    dt = date.fromisoformat(value)
    assert dt.year == 2026 and dt.month in (1, 2)
    return f"{dt.day} " + ("Jan" if dt.month == 1 else "Feb")


def overview(page):
    begin(206, "Where I define a KPI")
    chip(17, 61, 350, 45, "dbt project", ink, white, 17)
    path("M192 106V124 M71 124H313", green)
    for x, name in ((71, "Power BI"), (192, "Data Science"), (313, "AI")):
        down(x, 124, 19, green)
        chip(x - 55, 148, 110, 40, name, mint, green, 14.8)
    finish(page, "01-shared-metrics")


def rows(page):
    begin(343, "All six orders · 2026")
    for x, label in ((19, "ID"), (57, "Visit"), (120, "Order"), (193, "Status")):
        txt(x, 70, label, 14, muted, True)
    right(365, 70, "Amount", 14, muted)
    for i, order in enumerate(orders):
        y = 98 + 34 * i
        focus = order["order_id"] == "2"
        if focus:
            rect(12, y - 22, 360, 32, sand, 3)
        color = ochre if focus else (ink if order in paid else muted)
        for x, value in (
            (19, order["order_id"]),
            (57, month_label(order["session_date"])),
            (120, month_label(order["order_date"])),
            (193, order["order_status"]),
        ):
            txt(x, y, value, 14.8, color, focus)
        right(365, y, money(order["amount_eur"]), 15, color, focus)
        path(f"M17 {y + 11}H367", rule)
    txt(18, 314, "Paid orders", 16, green, True)
    right(365, 314, money(sum(int(o["amount_eur"]) for o in paid)), 18, green)
    finish(page, "02-six-orders")


def conversion(page):
    begin(343, "From dbt to a Power BI file")
    for y, title, detail, color, back in (
        (
            60,
            "MetricFlow manifest",
            "Two filtered metrics in a dbt project",
            white,
            ink,
        ),
        (156, "Ossie file", "Two conditional sums written in SQL", ink, mint),
        (252, "Power BI model", "Both DAX formulae return BLANK()", ochre, sand),
    ):
        rect(17, y, 350, 60, back)
        center(192, y + 24, title, 16, color)
        center(192, y + 45, detail, 14.5, color, False)
    for y, label in ((120, "Ossie’s dbt adapter"), (216, "Ossie’s Microsoft adapter")):
        down(49, y + 3, 29, muted)
        txt(71, y + 23, label, 14.3, muted, True)
    finish(page, "03-what-power-bi-received")


def model(page):
    begin(502, "One calendar, two dates")
    sample = next(o for o in manual["orders"] if o["order_id"] == 2)
    assert sample["session_id"] == 2 and float(sample["amount_eur"]) == g.shift
    assert {t["name"] for t in reference["tables"]} == {
        "Orders",
        "Date",
        "Sales Channel",
    }
    assert all(
        r["fromTable"] == "Orders"
        and r["fromCardinality"] == "many"
        and r["toCardinality"] == "one"
        for r in reference["relationships"]
    )
    rect(17, 62, 227, 54, ink)
    center(130.5, 85, "Date", 16.8, white)
    center(130.5, 104, "date_day", 13.8, white, False)
    rect(252, 62, 115, 54, ink)
    center(309.5, 85, "Sales Channel", 14.2, white)
    center(309.5, 104, "sales_channel", 13.5, white, False)
    rect(17, 191, 350, 147, white)
    for x, name, c, use, tone in (
        (73, "session_date", green, "Active", mint),
        (188, "order_date", ochre, "Inactive", sand),
        (309, "sales_channel", muted, "Active", grey),
    ):
        for y, h in ((117, 20), (160, 27)):
            path(f"M{x} {y}v{h}", c, "4 3" if use == "Inactive" else "")
        path(f"M{x - 4} 182l4 5 4 -5", c)
        right(x - 7, 131, "1", 13.6, c)
        right(x - 7, 188, "*", 17.3, c)
        center(x, 153, use, 13.7, c)
        rect(x - 52.5, 197, 105, 50, tone, 4)
        center(x, 215, name, 13.7, c, False, 103)
        value = sample[name] if name == "sales_channel" else month_label(sample[name])
        center(x, 236, value, 15.1, c)
    for x, label in ((73, "order_id"), (188, "session_id"), (309, "amount_eur")):
        center(x, 269, label, 13.7, muted, False)
        value = (
            money(int(float(sample[label]))) if label == "amount_eur" else sample[label]
        )
        center(x, 289, value, 15.1, ink)
    path("M28 302H356", rule)
    center(192, 324, "Orders   ·   one row per paid order", 15.3, ink)
    txt(17, 370, "January 2026", 16, ink, True)
    right(367, 370, "All channels", 14.1, muted, False)
    path("M17 381H367", rule)
    for i, (name, c) in enumerate((("Marketing", green), ("Sales", ochre))):
        q = next(
            q
            for q in manual["date_and_channel_checks"]
            if q["period"] == "2026-01"
            and q["metric"] == name.lower()
            and q["channel"] == "All"
        )
        y = 408 + 35 * i
        txt(17, y, name, 15.2, c, True)
        txt(133, y, "Orders " + ", ".join(map(str, q["ids"])), 14.7, ink)
        right(367, y, money(int(float(q["revenue"]))), 16.7, c)
    path("M17 457H367", rule)
    center(192, 483, "Sales uses the dashed link to order_date.", 14.1, muted, False)
    finish(page, "04-calendar-paths")


def shift(page):
    begin(383, "Sales by month in MetricFlow")
    rect(17, 61, 14, 14, gold, 2)
    txt(40, 73, "Order 2", 14.2, ink)
    rect(135, 61, 14, 14, green, 2)
    txt(158, 73, "Other paid orders", 14.2, ink)
    for i, (name, run) in enumerate(
        (("Order date", original), ("Visit date", changed))
    ):
        y = 110 + i * 113
        months = run["source"]["months"]
        values = [int(float(r["paid_revenue_sales"])) for r in months]
        assert values == (g.sales if i == 0 else g.marketing)
        assert [int(float(r["paid_revenue_marketing"])) for r in months] == g.marketing
        txt(17, y, name, 16, ink, True)
        right(367, y, "Total  " + money(sum(values)), 15.4, ink)
        for j, (month, value) in enumerate(zip(("Jan", "Feb"), values)):
            top = y + 13 + 34 * j
            extra = g.shift if i != j else 0
            width = (value - extra) * 0.9
            txt(17, top + 18, month, 14.4, muted, True)
            rect(58, top, width, 25, green, 2)
            if extra:
                center(58 + width / 2, top + 18, money(value - extra), 14.1, white)
                rect(58 + width, top, extra * 0.9, 25, gold, 2)
                center(58 + width + extra * 0.45, top + 18, money(extra), 14.1, ink)
            right(367, top + 18, money(value), 15.3, ink)
    path("M17 198H367", rule)
    rect(17, 312, 350, 52, ink)
    center(192, 333, "December · two different Ossie files", 13.8, white, False)
    center(192, 353, "The Power BI files were identical.", 14.5, white)
    finish(page, "05-sales-by-month")


def loop(page):
    begin(527, "What came back?")
    txt(17, 69, "December · one row per paid order", 14.5, muted, True)
    for idx, (y, start) in enumerate(
        ((101, "MetricFlow"), (248, "MetricFlow"), (421, "Power BI"))
    ):
        through = idx == 1
        left = 17 if through else 42
        right_x = 275 if through else 243
        chip(left, y, 101, 38, start, ink, white, 14.4)
        chip(
            right_x,
            y,
            92 if through else 99,
            38,
            "Power BI" if through else "Ossie",
            sand if through else grey,
            ochre if through else ink,
            14.4,
        )
        p, q = left + 103, right_x - 2
        if through:
            for direction, height in ((1, -25), (-1, 63)):
                a = y + (8 if direction == 1 else 30)
                b = y + height
                path(f"M{p} {a}Q{p + 8} {b} 160 {b}M231 {b}Q{q - 8} {b} {q} {a}")
                chip(161, b - 14, 69, 28, "Ossie", grey, ink, 14)
            path(f"M{q - 6} {y + 5}L{q} {y + 8}l1 -7")
            path(f"M{p + 7} {y + 33}L{p} {y + 30}l-1 7")
        else:
            path(
                f"M{p} {y + 10}C{p + 21} {y - 23} {q - 21} {y - 23} {q} {y + 10}m-7 -2 7 2 1 -7"
            )
            path(
                f"M{q} {y + 28}C{q - 21} {y + 61} {p + 21} {y + 61} {p} {y + 28}m7 2 -7 -2 -1 7"
            )
    center(192, 180, "2 metrics and the calendar · 5 queries matched", 14.4, green)
    center(192, 350, "0 metrics · no registered calendar", 15.3, ochre)
    path("M17 366H367", rule)
    txt(17, 391, "Separate Power BI model · existing DAX", 14.5, muted, True)
    center(192, 504, "3 relationships and both formulae restored", 14.8, green)
    finish(page, "06-round-trips")


def article_rows(name):
    file = LAB / "portability/article/results" / f"{name}.csv"
    with file.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def total(case):
    return next(
        r
        for r in article_rows("rates")
        if r["scenario"] == case and not r["visit_month"]
    )


def flags(case):
    return [v for v in article_rows("visits") if v["scenario"] == case]


def visit(x, y, size, row, hide=False, focus=False):
    paid = row["did_convert"] == "1"
    if hide and not paid:
        edge = size - 2
        path(f"M{x + 1} {y + 1}h{edge}v{edge}h-{edge}z", ochre, "3 4")
        return
    if focus:
        rect(x - 3, y - 3, size + 6, size + 6, gold, 7)
    chip(
        x,
        y,
        size,
        size,
        row["session_id"],
        green if paid else grey,
        white if paid else muted,
        14.5,
    )


def missing_visits(page):
    baseline = total("baseline")
    visits = flags("baseline")
    converted = baseline["converted"]
    missing = len(visits) - int(converted)
    begin(346, "Which visits count?")
    rect(17, 61, 14, 14, green, 3)
    txt(39, 73, "Paid order", 14.5, ink)
    rect(148, 61, 14, 14, grey, 3)
    txt(170, 73, "No paid order", 14.5, ink)
    for hide, y, heading, count, label, rate in (
        (
            True,
            107,
            "Paid orders view",
            baseline["visible"],
            "visible",
            baseline["wrong_visible_rate"],
        ),
        (
            False,
            235,
            "All eligible visits",
            baseline["visits"],
            "eligible",
            baseline["rate_join"],
        ),
    ):
        txt(17, y, heading, 16, ink, True)
        if hide:
            right(367, y, f"{missing} missing", 14.5, ochre)
        for i, row in enumerate(visits):
            visit(17 + i * 35.5, y + 12, 30, row, hide=hide)
        formula = f"{converted} of {count} {label} visits = {float(rate):.0%}"
        chip(
            17,
            y + 53,
            350,
            42,
            formula,
            sand if hide else mint,
            ochre if hide else green,
            18.5,
        )
    finish(page, "07-missing-visits", inter=os.environ.get("INTER_FONT"))


def fifth_order(page):
    a, b = article_rows("added_orders")
    assert [a["scenario"], b["scenario"]] == ["A", "B"]
    assert {k for k in a if a[k] != b[k]} == {"scenario", "session_id"}
    first, second = total("A"), total("B")
    assert all(first[k] == second[k] for k in ("visits", "paid_orders", "eur"))
    begin(396, "Which visit gets the fifth order?")
    summary = f"{first['visits']} visits   ·   {first['paid_orders']} paid orders   ·   {money(first['eur'])}"
    chip(17, 59, 350, 41, summary, ink, white, 16.3)
    order = f"Order {a['order_id']}   ·   {money(a['amount_eur'])}   ·   {month_label(a['order_date'])}"
    chip(74, 113, 236, 33, order, sand, ochre, 15.6)
    path("M192 147V156M101 156H283", muted)
    for x, extra, result in ((17, a, first), (199, b, second)):
        case, key = extra["scenario"], extra["session_id"]
        visits = flags(case)
        selected = next(v for v in visits if v["session_id"] == key)
        purchase = {"1": "First purchase", "2": "Second purchase"}[
            selected["paid_orders"]
        ]
        mid = x + 84
        down(mid, 156, 12)
        rect(x, 173, 168, 206)
        center(mid, 197, f"{case}  ·  Visit {key}", 17.5, ink)
        center(mid, 218, purchase, 14.8, ochre)
        for i, row in enumerate(visits):
            visit(
                x + 10 + i % 5 * 31,
                232 + i // 5 * 32,
                24,
                row,
                focus=row["session_id"] == key,
            )
        center(mid, 316, f"{result['converted']} visits converted", 14.5, ink)
        center(mid, 361, f"{float(result['rate_join']):.0%}", 40, green)
    finish(page, "08-fifth-order", inter=os.environ.get("INTER_FONT"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--article", action="store_true", help="Render only diagrams 07 and 08"
    )
    args = parser.parse_args()
    diagrams = (
        (missing_visits, fifth_order)
        if args.article
        else (overview, rows, conversion, model, shift, loop)
    )
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_BIN"))
        page = browser.new_page(device_scale_factor=5)
        for diagram in diagrams:
            diagram(page)
        browser.close()
