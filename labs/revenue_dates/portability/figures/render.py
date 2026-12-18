"""Draw the evidence diagrams from the saved controls with Inter and Chromium."""

import base64
import csv
import json
import os
from html import escape
from pathlib import Path

from playwright.sync_api import sync_playwright

OUT = Path(__file__).resolve().parent
LAB = OUT.parents[1]
CURRENT = json.loads((OUT.parent / "captures/results.json").read_bytes())
DEC = json.loads((LAB / "captures/december/results.json").read_bytes())
green, ink, muted, rule = "#00665b", "#112f36", "#405a62", "#bed0cc"
bg, white, mint, sand, gold, ochre = (
    "#f8f8f3",
    "#ffffff",
    "#d6efe6",
    "#ffe9c2",
    "#ffbd58",
    "#85430c",
)
grey = "#e6efee"


def row(file, key):
    with (LAB / "data" / file).open(newline="", encoding="utf-8-sig") as f:
        return next(r for r in csv.DictReader(f) if r[key] == "2")


order = row("orders.csv", "order_id")
visit = row("sessions.csv", "session_id")
assert visit["session_id"] == order["session_id"] == "2"
assert (
    order["amount_eur"] == "80"
    and visit["session_date"] == "2026-01-06"
    and order["order_date"] == "2026-02-01"
)
assert order["order_status"] == "paid" and visit["sales_channel"] == "Direct"
metrics = DEC["runs"]["pair"]["source"]["months"]
marketing, sales = (
    [int(float(r["paid_revenue_" + team])) for r in metrics]
    for team in ("marketing", "sales")
)
shift = marketing[0] - sales[0]
assert (
    marketing == [270, 120]
    and sales == [190, 200]
    and shift == int(order["amount_eur"])
)
assert CURRENT["direct"]["order_override"]["metricflow"]["queries"]["months"] == metrics
assert len(CURRENT["role_tables"]["power_bi"]["relationships"]) == 4
assert CURRENT["edit"]["translate"]["metricflow"]["metrics"] == []
assert CURRENT["switch"]["translation_on"]["duckdb_threshold"][1]["hit"] == 1
assert DEC["runs"]["upstream"]["direct"]["queries"] == DEC["runs"]["upstream"]["source"]
assert not DEC["runs"]["upstream"]["via_power_bi"]["metrics"]


def money(v):
    return "€" + str(v)


def rect(x, y, w, h, fill=white, r=6):
    parts.append(
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}"/>'
    )


def path(d, c=muted, dash=""):
    parts.append(
        f'<path d="{d}" fill="none" stroke="{c}" stroke-width="1.45" stroke-linecap="round" stroke-linejoin="round" stroke-dasharray="{dash or "none"}"/>'
    )


def txt(x, y, s, size=14, c=ink, bold=False, anchor="start", limit=350):
    parts.append(
        f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-family="Inter,Arial,sans-serif" font-size="{size}" letter-spacing="{-0.5 if size > 18 else -0.15}" fill="{c}" font-weight="{700 if bold else 400}" data-max="{limit}">{escape(str(s))}</text>'
    )


def center(x, y, s, size=14, c=ink, bold=True, limit=350):
    txt(x, y, s, size, c, bold, "middle", limit)


def chip(x, y, w, h, s, fill=mint, c=green, size=14, bold=True):
    rect(x, y, w, h, fill, 5)
    center(x + w / 2, y + h / 2 + size * 0.35, s, size, c, bold, w - 8)


def right(x, y, s, size=14, c=ink, bold=True, limit=350):
    txt(x, y, s, size, c, bold, "end", limit)


def down(x, y, h=16, c=muted):
    path(f"M{x} {y}v{h}m-4 -4 4 4 4 -4", c)


def across(x, y, w=24, c=muted):
    path(f"M{x} {y}h{w}m-4 -4 4 4 -4 4", c)


def begin(h, name):
    global parts, height
    height = h
    parts = []
    rect(0, 0, 384, h, bg, 0)
    txt(17, 31, name, 20.5, ink, True)
    path("M17 45H367", rule)


def finish(page, name, *, inter=None):
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="384" height="{height}" viewBox="0 0 384 {height}">'
        + "".join(parts)
        + "</svg>"
    )
    page.set_viewport_size({"width": 384, "height": height})
    page.set_content(
        '<!doctype html><meta charset="utf-8"><style>body{margin:0}svg{display:block}</style>'
        + svg
    )
    if inter:
        # Keep the optional variable font local to the PNG render and bounds checks.
        page.evaluate(
            """async data => {
                const font = new FontFace('Inter', 'url(data:font/ttf;base64,' + data + ')',
                                          {weight: '100 900'});
                document.fonts.add(await font.load());
            }""",
            base64.b64encode(Path(inter).read_bytes()).decode(),
        )
    page.evaluate("document.fonts.ready")
    labels = page.locator("text").evaluate_all(
        """els=>els.map(e=>{let b=e.getBoundingClientRect();return [e.textContent,b.x,b.y,b.x+b.width,b.y+b.height,b.width-Number(e.dataset.max)]})"""
    )
    for i, (label, l, t, r, b, extra) in enumerate(labels):
        if l < 11 or r > 373 or b > height - 2 or extra > 0.6:
            raise ValueError((name, label, l, t, r, b, extra))
        for other, ll, tt, rr, bb, _ in labels[:i]:
            if min(r, rr) - max(l, ll) > 1 and min(b, bb) - max(t, tt) > 1:
                raise ValueError((name, label, other, "overlap"))
    page.screenshot(path=str(OUT / (name + ".png")))
    (OUT / (name + ".svg")).write_text(svg, encoding="utf-8")


def routes(page):
    begin(432, "Where does the calculation run?")
    txt(17, 70, "Analyst", 14.2, green, True)
    center(173, 70, "Data scientist", 14.2, green)
    right(367, 70, "Sales manager", 14.2, green)
    for position in (44, 173, 316):
        down(position, 76, 15)
    parts.append('<g transform="translate(0 36)">')
    chip(17, 60, 350, 34, "One set of definitions in dbt", ink, white, 15)
    path("M192 94V105H101 M192 105H283")
    for x in [101, 283]:
        down(x, 105, 14)
    chip(17, 124, 168, 28, "Query the metric", mint, green)
    chip(199, 124, 168, 28, "Copy the model", sand, ochre)
    for x, a, b, c, d, e in [
        (
            17,
            "Power BI connector",
            "asks for a result",
            "MetricFlow",
            "writes warehouse SQL",
            "The report gets rows",
        ),
        (
            199,
            "Ossie’s dbt adapter",
            "reads a manifest",
            "Ossie file",
            "to Microsoft adapter",
            "Power BI gets DAX*",
        ),
    ]:
        rect(x, 160, 168, 117)
        center(x + 84, 181, a, 14, ink, True, 162)
        center(x + 84, 199, b, 13.4, muted, False, 162)
        down(x + 84, 206, 16)
        center(x + 84, 244, c, 14, ink, True, 162)
        center(x + 84, 262, d, 13.3, muted, False, 162)
        down(x + 84, 280, 14)
        chip(x, 299, 168, 29, e, green if x == 17 else ink, white, 13.6)
    txt(17, 353, "*The generated formula can be blank.", 13.8, muted)
    txt(17, 376, "A copy needs a new export when the rule changes.", 13.5, ink, True)
    parts.append("</g>")
    finish(page, "01-query-or-export")


def keys(page):
    begin(352, "Which order belongs to this visit?")
    for x, label, role in [
        (17, "Sessions", "One row per visit"),
        (201, "Orders", "One row per order"),
    ]:
        rect(x, 60, 166, 174)
        rect(x, 60, 166, 35, green if x == 17 else ink)
        txt(x + 11, 83, label, 16, white, True)
        txt(x + 11, 116, role, 13.6, muted, False, limit=152)
        chip(x + 8, 127, 150, 29, "session_id = 2", sand, ochre, 14)
    across(177, 141, 21, ochre)
    txt(28, 181, "6 Jan", 18, green, True)
    txt(28, 202, "Direct channel", 14)
    txt(28, 221, "Eligible visit", 14)
    txt(212, 181, "1 Feb", 18, ink, True)
    txt(212, 202, "Paid order", 14)
    txt(212, 221, "Amount     €80", 14, ink, True)
    txt(17, 260, "One visit can lead to many orders.", 15, ink, True)
    path("M17 274H367", rule)
    txt(17, 298, "December export", 14, green, True)
    txt(17, 319, "Both keys travel as session. The source column", 13.8, muted)
    txt(17, 338, "is session_id. Neither key picks a month.", 13.8, muted)
    finish(page, "02-visit-and-order")


def calendar(page):
    begin(413, "One January filter, two answers")
    chip(17, 59, 350, 31, "Calendar    ·    January 2026", ink, white, 15)
    path("M192 90V101H101 M192 101H283")
    for x in [101, 283]:
        down(x, 101, 12)
    for i, (title, rows, link, event, outcome) in enumerate(
        [
            (
                "Marketing",
                marketing,
                "Visits → Orders",
                "Visit on 6 Jan",
                "€80 included",
            ),
            ("Sales", sales, "Orders directly", "Order on 1 Feb", "€80 excluded"),
        ]
    ):
        x = 17 + i * 182
        rect(x, 118, 168, 151)
        center(x + 84, 140, title, 15.8, green if i == 0 else ochre, True)
        center(x + 84, 162, link, 14.4, ink, True)
        center(x + 84, 184, event, 13.5, muted, False)
        chip(
            x + 9,
            197,
            150,
            30,
            outcome,
            mint if i == 0 else sand,
            green if i == 0 else ochre,
        )
        center(x + 84, 255, "January    " + money(rows[0]), 16, ink)
        for j, amount in enumerate(rows):
            x0 = x + 42
            txt(x + 2, 306 + j * 34, ("Jan", "Feb")[j], 13.9, muted, True)
            y0 = 289 + j * 34
            core = (amount - (shift if i == j else 0)) * 0.44
            rect(x0, y0, core, 24, green, 3)
            if i == j:
                rect(x0 + core, y0, shift * 0.44, 24, gold, 3)
            center(
                x0 + core / 2,
                y0 + 16.5,
                money(amount - (shift if i == j else 0)),
                12.8,
                white,
            )
            if i == j:
                center(x0 + core + shift * 0.22, y0 + 16.5, money(shift), 12.4, ink)
        center(x + 84, 392, money(sum(rows)) + " total", 16, ink, True)
    path("M17 364H367", rule)
    finish(page, "03-january")


def shape(page):
    begin(390, "Two views of the same orders")
    chip(17, 58, 350, 31, "Calendar dimension    ·    date_day", ink, white, 14.6)
    for x, name, field, team, value in [
        (17, "by_visit", "session_date", "Marketing", marketing[0]),
        (199, "by_order", "order_date", "Sales", sales[0]),
    ]:
        down(x + 84, 90, 19)
        rect(x, 114, 168, 122)
        chip(
            x + 8,
            121,
            152,
            26,
            field,
            mint if x == 17 else sand,
            green if x == 17 else ochre,
        )
        center(x + 84, 169, name, 15.5, ink)
        center(x + 84, 190, "Sum of amount_eur", 13.6, muted, False)
        chip(x + 8, 202, 152, 26, "session_id", grey, ink, 13.5)
        path(f"M{x + 84} 258v-18m-4 4 4 -4 4 4")
        center(x + 84, 316, team + " in January", 13.6, muted, False)
        center(x + 84, 341, money(value), 19.6, ink)
    chip(17, 260, 350, 31, "Sessions    ·    filter by channel", ink, white, 14.6)
    path("M17 354H367", rule)
    center(192, 376, "Monthly amounts checked in DuckDB", 13.6, muted, False)
    finish(page, "04-two-fact-views")


def returns(page):
    begin(377, "What gets back to MetricFlow?")
    txt(17, 69, "December   ·   paid rows filtered in dbt", 14.5, green, True)
    chip(17, 84, 350, 33, "Two metrics from MetricFlow", ink, white, 15)
    down(192, 119, 15)
    chip(17, 139, 350, 32, "Ossie file", grey, ink, 15)
    path("M192 171V182H101 M192 182H283")
    for x in [101, 283]:
        down(x, 182, 14)
    chip(17, 201, 168, 29, "Direct return", mint, green)
    chip(199, 201, 168, 29, "Via Power BI", sand, ochre)
    center(101, 253, "Keep the date rule", 13.7)
    center(101, 274, "and calendar.", 13.7)
    center(283, 253, "Edit SUM to MAX.", 13.7)
    center(283, 274, "Ossie keeps MAX.", 13.7)
    for x in [101, 283]:
        down(x, 282, 15)
    for x, n, foot, c, fill in [
        (17, "2 metrics", "All 5 queries match", green, mint),
        (199, "0 metrics", "Calendar also lost", ochre, sand),
    ]:
        rect(x, 302, 168, 59, fill)
        center(x + 84, 325, n, 17, c, True)
        center(x + 84, 347, foot, 13.8, ink, False)
    finish(page, "05-return-to-metricflow")


def selector(page):
    begin(319, "Who supplies the selection?")
    txt(17, 70, "MetricFlow calculates two values.", 14.6, ink, True)
    for x, metric, val in [(17, "Revenue", "€390"), (199, "Conversion rate", "40%")]:
        rect(x, 84, 168, 67, mint if x == 17 else sand)
        center(x + 84, 106, metric, 14.2, ink)
        center(x + 84, 136, val, 21, green if x == 17 else ochre)
    txt(17, 179, "The report supplies the choice.", 14.6, ink, True)
    for i, (label, val) in enumerate(
        [
            ("Revenue only", "€390"),
            ("Conversion rate only", "40%"),
            ("Both or neither", "40% by default"),
        ]
    ):
        y = 207 + i * 32
        if i:
            path(f"M17 {y - 20}H367", rule)
        txt(17, y, label, 14.1, muted)
        right(367, y, val, 14.3, ink)
    txt(17, 303, "A threshold can use SQL. A click needs an input.", 13.4, green, True)
    finish(page, "06-selector")


if __name__ == "__main__":
    with sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_BIN"))
        page = browser.new_page(device_scale_factor=5)
        for diagram in (routes, keys, calendar, shape, returns, selector):
            diagram(page)
        browser.close()
