"""Render the five diagrams using the checked captures. See README.md for browser setup."""

import json
import os
from html import escape
from pathlib import Path

from playwright.sync_api import sync_playwright

pub = Path(__file__).resolve().parent
captures = pub.parent / "captures"
W = 360
ink = "#12343a"
sub = "#435d62"
bg = "#f8f7f1"
line = "#bdcfca"
teal = "#00685e"
amber = "#f9bc56"
lt = "#d9eee8"
sl = "#e8eeeb"
white = "#ffffff"
tan = "#ffe7c0"
brown = "#874008"


def reset(h, title):
    global cells, height
    height = h
    cells = [f'<rect width="360" height="{h}" fill="{bg}"/>']
    text(16, 28, title, 19.5, ink, True, width=329, space=-0.58)
    rule(41)


def text(x, y, s, size=13, c=ink, bold=False, anchor="start", mono=False, width=None, space=-0.16):
    font = "DM Mono,monospace" if mono else "Inter,Arial,sans-serif"
    w = (
        width
        if width
        else 360 - x - 14
        if anchor == "start"
        else x - 14
        if anchor == "end"
        else min(2 * (x - 13), 2 * (347 - x))
    )
    cells.append(
        f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-family="{font}" font-size="{size}" fill="{c}" font-weight="{700 if bold else 400}" letter-spacing="{space}" data-w="{w}">{escape(str(s))}</text>'
    )


def rect(x, y, w, h, fill, r=4):
    cells.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{r}" fill="{fill}"/>')


def rule(y, x=16, end=344):
    cells.append(f'<path d="M{x} {y}H{end}" stroke="{line}" stroke-width="1"/>')


def arrow(x1, y1, x2, y2, c=sub):
    a = 1 if y1 == y2 else 0
    cells.append(
        f'<path d="M{x1} {y1}L{x2} {y2} M{x2 - 4} {y2 - 4}L{x2} {y2}L{x2 - 4 if a else x2 + 4} {y2 + 4 if a else y2 - 4}" fill="none" stroke="{c}" stroke-width="1.45" stroke-linecap="round" stroke-linejoin="round"/>'
    )


def box(x, y, w, s, fill=sl, c=ink, h=27, size=13, bold=True):
    rect(x, y, w, h, fill)
    text(x + w / 2, y + h / 2 + size * 0.36, s, size, c, bold, "middle", False, w - 5)


def route(y, labels, first=sl, last=lt):
    box(16, y, 81, labels[0], first, ink)
    arrow(103, y + 13.5, 121, y + 13.5)
    box(128, y, 94, labels[1], white, ink, bold=False)
    arrow(229, y + 13.5, 247, y + 13.5)
    box(254, y, 90, labels[2], last, teal)


def send(n):
    svg = (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="360" height="{height}" viewBox="0 0 360 {height}">'
        + "".join(cells)
        + "</svg>"
    )
    html = (
        '<!doctype html><meta charset="utf-8"><style>body{margin:0}svg{display:block}</style>' + svg
    )
    page.set_viewport_size({"width": 360, "height": height})
    page.set_content(html)
    page.evaluate("document.fonts.ready")
    out = page.locator("text").evaluate_all(
        """els=>els.map(e=>{let b=e.getBBox();return [e.textContent,b.x,b.y,b.x+b.width,b.y+b.height,b.width-Number(e.dataset.w)]})"""
    )
    for s, x, y, r, b, excess in out:
        if x < 12 or r > 348 or y < 2 or b > height or excess > 0.5:
            raise ValueError((n, s, [round(v, 1) for v in [x, y, r, b, excess]]))
    page.screenshot(path=str(pub / (n + ".png")), animations="disabled")
    (pub / (n + ".svg")).write_text(svg, encoding="utf-8")


october, december = [
    json.loads((captures / k / "results.json").read_bytes()) for k in ("october", "december")
]
runs = december["runs"]


def amounts(variant, name):
    return [int(float(r["paid_revenue_" + name])) for r in runs[variant]["source"]["months"]]


visit, order = amounts("pair", "marketing"), amounts("pair", "sales")
assert visit == [270, 120] and order == [190, 200] and amounts("same_date", "sales") == visit
assert (
    december["model.bim_same_after_date_change"]
    and not december["from-dbt.yml_same_after_date_change"]
)
assert runs["upstream"]["source"] == runs["upstream"]["direct"]["queries"]
assert not runs["pair"]["direct"]["metrics"]
for evidence in (october, december):
    assert set(evidence["runs"]["pair"]["power_bi"].values()) == {"BLANK()"}
    assert evidence["selector"]["dax_identical"]

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.environ.get("CHROMIUM_BIN"))
    page = browser.new_page(device_scale_factor=5)
    reset(309, "One place to define revenue")
    text(16, 63, "The rule in dbt", 14.5, teal, True)
    text(16, 84, "Sum paid orders from eligible visits.", 14.3, ink)
    box(16, 97, 159, "By visit date", lt, teal, h=32, size=14)
    box(185, 97, 159, "By order date", tan, ink, h=32, size=14)
    cells.append(
        f'<path d="M95 129 V141 H264 V129 M180 141 V153" fill="none" stroke="{sub}" stroke-width="1.25"/>'
    )
    rect(16, 153, 328, 30, teal)
    text(180, 173, "One shared set of definitions", 14.2, white, True, "middle")
    for i, (job, action) in enumerate(
        [
            ("Analyst", "Compares sales channels"),
            ("Data scientist", "Builds a forecast"),
            ("Sales manager", "Filters a Power BI report"),
        ]
    ):
        y = 207 + i * 39
        if i:
            rule(y - 22)
        text(16, y, job, 13.4, ink, True, width=114)
        text(145, y, action, 13.3, sub, width=200)
    send("01-shared-definitions")

    reset(254, "Which month gets the €80?")
    text(16, 62, "6 January", 13.5, teal, True)
    text(91, 62, "Visit", 13.5, sub)
    arrow(126, 58, 176, 58)
    text(190, 62, "1 February", 13.5, teal, True)
    text(344, 62, "Paid order", 13.5, sub, False, "end")
    shift = visit[0] - order[0]
    for i, (label, rows) in enumerate(
        [("Marketing · visit date", visit), ("Sales · order date", order)]
    ):
        y = 76 + i * 87
        rule(y)
        text(16, y + 19, label, 14.4, ink, True)
        text(344, y + 19, "€" + str(sum(rows)) + " total", 13.2, sub, False, "end")
        for j, amount in enumerate(rows):
            cy = y + 28 + 26 * j
            ordinary = amount - (shift if i == j else 0)
            text(16, cy + 15, "Jan" if j == 0 else "Feb", 13.5, sub, True)
            w = 0.81 * ordinary
            box(57, cy, w, "€" + str(ordinary), teal, white, h=21, size=13)
            if i == j:
                box(57 + w, cy, shift * 0.81, "€" + str(shift), amber, ink, h=21, size=13)
            text(344, cy + 15, "€" + str(amount), 14.6, ink, True, "end")
    send("02-eighty-euros")

    reset(286, "Can the file tell the dates apart?")
    text(16, 63, "After filtering the rows in dbt", 14.4, ink, True)
    text(16, 84, "Sales switches from order date to visit date.", 13.1, sub)
    text(16, 111, "January", 12.8, sub, True)
    text(194, 111, "Original", 12.5, sub, True, "middle")
    text(300, 111, "Changed", 12.5, sub, True, "middle")
    rule(120)
    for i, (role, first, last) in enumerate(
        [("Marketing", visit[0], visit[0]), ("Sales", order[0], visit[0])]
    ):
        y = 127 + i * 35
        text(16, y + 19, role, 14.5, ink, True)
        box(148, y, 92, "€" + str(first), tan if i else sl, ink, h=28, size=15)
        box(256, y, 88, "€" + str(last), tan if i else sl, ink, h=28, size=15)
    rule(201)
    text(16, 224, "December export", 14.4, ink, True)
    text(16, 247, "Ossie files", 13.7, sub)
    text(344, 247, "Different date settings", 13.7, teal, True, "end")
    text(16, 270, "Power BI files", 13.7, sub)
    text(344, 270, "Identical bytes", 13.7, brown, True, "end")
    send("03-date-change")

    reset(288, "How January filters orders")
    text(16, 64, "Marketing", 15, ink, True)
    text(344, 64, "By visit date", 13, teal, True, "end")
    route(76, ["January", "Sessions", "Orders"])
    text(16, 127, "6 Jan visit", 13.3, sub)
    box(111, 109, 126, "€80 included", amber, ink, h=25, size=13)
    text(344, 129, "€" + str(visit[0]), 21, ink, True, "end")
    rule(146)
    text(16, 169, "Sales", 15, ink, True)
    text(344, 169, "By order date", 13, teal, True, "end")
    box(16, 181, 81, "January")
    arrow(104, 194.5, 247, 194.5)
    rect(136, 181, 79, 26, bg)
    text(175, 199, "directly", 13, sub, False, "middle")
    box(254, 181, 90, "Orders", lt, teal)
    text(16, 232, "1 Feb order", 13.3, sub)
    box(111, 214, 126, "€80 excluded", sl, ink, h=25, size=13)
    text(344, 234, "€" + str(order[0]), 21, ink, True, "end")
    rule(253)
    text(16, 275, "Visit eligibility and channel still apply to both.", 13.4, sub)
    send("04-january-paths")

    reset(388, "Did both metrics survive?")
    text(16, 64, "December · both revenue metrics", 14.2, ink, True)
    for i, (label, result, why, ok) in enumerate(
        [
            ("dbt to Power BI", "No", "The file contained two BLANK() formulae.", False),
            ("dbt back to MetricFlow", "No", "The reader omitted both filtered metrics.", False),
            (
                "Prefilter, then return to dbt",
                "Yes",
                "MetricFlow matched totals, months and channels.",
                True,
            ),
            (
                "dbt via Power BI back to dbt",
                "No",
                "The return had no calendar or revenue metrics.",
                False,
            ),
        ]
    ):
        y = 87 + 54 * i
        text(16, y, label, 13.1, ink, True, width=254)
        box(292, y - 15, 52, result, lt if ok else tan, teal if ok else brown, h=21, size=12.8)
        text(16, y + 20, why, 12.65, sub)
        rule(y + 31)
    text(16, 306, "Separate Power BI Desktop tests", 14.3, ink, True)
    text(16, 331, "Existing DAX model", 13.4, sub)
    text(344, 331, "20 / 20 in each", 13.4, teal, True, "end")
    text(16, 354, "Baseline selector", 13.4, sub)
    text(344, 354, "Passed after repair", 13.4, brown, True, "end")
    text(16, 376, "The new Power BI exports were checked as files.", 12.5, sub)
    send("05-route-results")
    browser.close()
