"""Generate the six shop diagrams from the lab captures and the Desktop control."""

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
original, changed = DEC["runs"]["upstream"], DEC["runs"]["same_date"]
baseline = DEC["runs"]["pair"]
desktop = LAB.parent / "semantic_interop"
schema = desktop / "fixtures/native_roundtrip/BusinessRoundtrip.SemanticModel/definition"
execution = desktop / "results/native-roundtrip-runtime-v1/comparison.json"
native = json.loads(execution.read_bytes())
assert native["passed"] and native["business_values_per_model"] == 20
assert native["execution"] == "ACTUAL_POWER_BI_DAX"
assert native["checks"]["live_measure_definitions_identical"]
assert len(original["direct"]["queries"]) == 5
assert original["direct"]["time_spines"] == 1
assert original["via_power_bi"]["time_spines"] == 0
assert baseline["direct"]["time_spines"] == 1 and not baseline["direct"]["metrics"]
for run in (old, DEC):
    assert list(run["runs"]["pair"]["power_bi"].values()) == ["BLANK()"] * 2
assert DEC["model.bim_same_after_date_change"]
assert not DEC["from-dbt.yml_same_after_date_change"]
docs = LAB / "captures/december"
for name, equal in (("from-dbt.yml", False), ("model.bim", True)):
    one = (docs / "upstream" / name).read_bytes()
    two = (docs / "same_date" / name).read_bytes()
    assert (one == two) == equal
for run in (baseline, original):
    assert len(run["power_bi_relationships"]) == 1
    join = run["power_bi_relationships"][0]
    assert (join["fromTable"], join["toTable"]) == ("orders", "sessions")
    assert run["power_bi_runtime"] == "NOT_EXECUTED"


def data(name):
    with (LAB / "data" / name).open(encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


sessions = {r["session_id"]: r for r in data("sessions.csv")}
orders = [{**r, **sessions[r["session_id"]]} for r in data("orders.csv")]
assert len(orders) == 6 and all(o["is_eligible"] == "true" for o in orders)
paid = [o for o in orders if o["order_status"] == "paid"]
assert sum(int(o["amount_eur"]) for o in paid) == 390
assert [o["order_id"] for o in paid if o["order_date"][:7] != o["session_date"][:7]] == ["2"]


def month_label(value):
    dt = date.fromisoformat(value)
    assert dt.year == 2026 and dt.month in (1, 2)
    return f"{dt.day} " + ("Jan" if dt.month == 1 else "Feb")


def overview(page):
    begin(266, "Where I’d define paid revenue")
    rect(17, 61, 350, 58, ink)
    center(192, 84, "dbt project", 17.5, white)
    center(192, 105, "One rule for which orders count", 14.5, white, False)
    path("M192 119V133 M71 133H313", green)
    for x, name, use in (
        (71, "Power BI", "Reports"),
        (192, "Data science", "Forecasts"),
        (313, "AI agents", "Answers"),
    ):
        down(x, 133, 16, green)
        rect(x - 54, 154, 108, 60, mint if x == 71 else white)
        center(x, 177, name, 14.2, green if x == 71 else ink, True, 103)
        center(x, 198, use, 13.9, muted, False)
    center(192, 244, "I tested the export to Power BI.", 14.7, green)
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
        (60, "MetricFlow manifest", "Two filtered metrics in a dbt project", white, ink),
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
    relations = (schema / "relationships.tmdl").read_text()
    for name, fact, dim, on in (
        ("sessions_channel", "Sessions.sales_channel", "'Sales Channel'.sales_channel", "true"),
        ("orders_session", "Orders.session_id", "Sessions.session_id", "true"),
        ("date_sessions", "Sessions.session_date", "'Date'.date", "true"),
        ("date_orders", "Orders.order_date", "'Date'.date", "false"),
    ):
        part = relations.split("relationship " + name)[1].split("relationship ")[0]
        for field in (
            "fromColumn: " + fact,
            "toColumn: " + dim,
            "isActive: " + on,
            "fromCardinality: many",
            "toCardinality: one",
        ):
            assert field in part, field
    begin(477, "How January filters an order")
    txt(17, 68, "Separate Power BI model · filter direction", 14.1, muted)
    for x, title, subtitle in ((17, "Date", "date"), (199, "Sales Channel", "sales_channel")):
        rect(x, 84, 168, 56, ink)
        center(x + 84, 107, title, 15.6, white)
        center(x + 84, 127, subtitle, 13.3, white, False)
    rect(120, 185, 247, 66, white)
    center(243, 207, "Sessions · one row per visit", 14.9, ink)
    center(243, 230, "session_date   /   sales_channel", 13.6, muted, False)
    rect(17, 300, 350, 62, white)
    center(192, 321, "Orders · one row per order", 15.6, ink)
    center(192, 344, "order_date   ·   amount_eur   ·   session_id", 14, muted, False)
    down(152, 141, 41, green)
    down(310, 141, 41, muted)
    down(270, 252, 45, muted)
    path("M56 141V297", ochre, "5 4")
    path("M51 291L56 297L61 291", ochre)
    for x, y, c in ((152, 141, green), (310, 141, muted), (270, 252, muted), (56, 141, ochre)):
        right(x - 7, y + 14, "1", 13.8, c)
        right(x - 7, 296 if x in (56, 270) else 184, "*", 17.5, c)
    right(250, 280, "session_id", 14.2, muted)
    txt(68, 274, "order_date", 13.5, ochre, True)
    path("M17 379H367", rule)
    path("M18 399H42", green)
    txt(52, 404, "Marketing   ·   by visit date", 14.1, green, True)
    right(364, 404, money(g.marketing[0]), 16.4, green)
    path("M18 426H42", ochre, "5 4")
    txt(52, 431, "Sales   ·   by order date", 14.1, ochre, True)
    right(364, 431, money(g.sales[0]), 16.4, ochre)
    txt(17, 459, "1 to * means one to many.", 13.8, muted)
    finish(page, "04-calendar-paths")


def shift(page):
    begin(383, "Sales by month in MetricFlow")
    rect(17, 61, 14, 14, gold, 2)
    txt(40, 73, "Order 2", 14.2, ink)
    rect(135, 61, 14, 14, green, 2)
    txt(158, 73, "Other paid orders", 14.2, ink)
    for i, (name, run) in enumerate((("Order date", original), ("Visit date", changed))):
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
    txt(17, 69, "December · prefiltered orders", 14.5, muted, True)
    for idx, (y, start) in enumerate(((101, "MetricFlow"), (248, "MetricFlow"), (421, "Power BI"))):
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
            path(f"M{p} {y + 10}C{p + 21} {y - 23} {q - 21} {y - 23} {q} {y + 10}m-7 -2 7 2 1 -7")
            path(f"M{q} {y + 28}C{q - 21} {y + 61} {p + 21} {y + 61} {p} {y + 28}m7 2 -7 -2 -1 7")
    center(192, 180, "2 metrics and the calendar · 5 queries matched", 14.4, green)
    center(192, 350, "0 metrics · no registered calendar", 15.3, ochre)
    path("M17 366H367", rule)
    txt(17, 391, "Earlier Desktop test · existing DAX", 14.5, muted, True)
    center(192, 504, "20 of 20 checks passed in each model", 14.8, green)
    finish(page, "06-round-trips")


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_BIN"))
        page = browser.new_page(device_scale_factor=5)
        for diagram in (overview, rows, conversion, model, shift, loop):
            diagram(page)
        browser.close()
