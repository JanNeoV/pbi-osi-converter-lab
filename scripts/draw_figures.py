# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["matplotlib==3.10.7", "numpy==2.3.4", "pillow==12.3.0"]
# ///
"""Draw the article figures from a fresh transfer check and its sealed reference."""
import csv
import json
from pathlib import Path
from statistics import mean
from xml.sax.saxutils import escape

import matplotlib as mpl
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Circle

ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "docs/figures"
WIDTH = 432
INK, MUTED, PAPER = "#172e35", "#475d62", "#fbfaf6"
TEAL, RUST, RULE = "#006858", "#974521", "#c5ceca"


def canvas(height, section, title):
    fig = Figure(figsize=(WIDTH / 72, height / 72), facecolor=PAPER)
    ax = fig.add_axes((0, 0, 1, 1), xlim=(0, WIDTH), ylim=(height, 0))
    ax.set_axis_off()
    label(ax, 22, 32, section, color=MUTED, bold=True)
    label(ax, 20, 73, title, size=32, serif=True)
    return fig, ax


def label(ax, x, y, value, *, size=17, color=INK, bold=False, serif=False, align="left"):
    family = "DejaVuSerif" if serif else "DejaVuSans"
    filename = family + ("-Bold" if bold else "") + ".ttf"
    font = FontProperties(fname=Path(mpl.get_data_path()) / "fonts/ttf" / filename, size=size)
    ax.text(x, y, value, fontproperties=font, color=color, ha=align, va="baseline")


def line(ax, x1, y1, x2, y2, color=RULE, width=1, style="-"):
    ax.plot([x1, x2], [y1, y2], color=color, lw=width, linestyle=style,
            solid_capstyle="round", zorder=1)


def dot(ax, x, y, filled=True):
    ax.add_patch(Circle((x, y), 7, facecolor=TEAL if filled else PAPER,
                        edgecolor=TEAL if filled else MUTED, lw=1.5, zorder=2))


def save(fig, name, title, description):
    svg = OUTPUT / f"{name}.svg"
    fig.savefig(svg, metadata={"Title": title, "Creator": "Semantic Interoperability Lab", "Date": None})
    # Matplotlib embeds the glyph outlines. Supply a text equivalent in the SVG itself.
    xml = svg.read_text(encoding="utf-8")
    xml = xml.replace("<svg ", '<svg role="img" aria-labelledby="title description" ', 1)
    xml = xml.replace("<title>", '<title id="title">', 1)
    xml = xml.replace("</title>", f'</title>\n <desc id="description">{escape(description)}</desc>', 1)
    svg.write_text("\n".join(line.rstrip() for line in xml.splitlines()) + "\n",
                   encoding="utf-8", newline="\n")
    fig.savefig(OUTPUT / f"{name}.png", dpi=360, metadata={"Title": title, "Description": description})


def channels_figure(channels, overall):
    counts = [row["converted_sessions"] for row in channels]
    sizes = [row["eligible_sessions"] for row in channels]
    rates = [n / d for n, d in zip(counts, sizes, strict=True)]
    assert rates == [row["conversion_rate"] for row in channels]
    pooled = sum(counts) / sum(sizes)
    assert (sum(counts), sum(sizes), pooled) == (
        overall["converted_sessions"], overall["eligible_sessions"], overall["conversion_rate"])
    average = mean(rates)
    title = "How channels add up"
    fig, ax = canvas(443, "CHANNEL CONVERSION", title)
    dot(ax, 29, 107)
    label(ax, 45, 113, "Converted")
    dot(ax, 189, 107, filled=False)
    label(ax, 205, 113, "Other eligible session")
    for i, row in enumerate(channels):
        y = 163 + 54 * i
        label(ax, 22, y, row["sales_channel"], bold=True)
        for j in range(sizes[i]):
            dot(ax, 127 + 21 * j, y - 6, j < counts[i])
        label(ax, 410, y, f"{counts[i]}/{sizes[i]}  =  {rates[i]:.0%}", align="right")
    line(ax, 22, 245, 410, 245)
    label(ax, 22, 280, "Count every eligible session", color=TEAL, bold=True)
    label(ax, 22, 315, f"({counts[0]} + {counts[1]}) / ({sizes[0]} + {sizes[1]})", size=22)
    label(ax, 410, 316, f"{pooled:.0%}", size=31, color=TEAL, serif=True, align="right")
    line(ax, 22, 336, 410, 336)
    label(ax, 22, 371, "Give each channel equal weight", color=RUST, bold=True)
    label(ax, 22, 407, f"({rates[0]:.0%} + {rates[1]:.0%}) / 2", size=22)
    label(ax, 410, 408, f"{average:.1%}", size=31, color=RUST, serif=True, align="right")
    save(fig, "channel-rates", title,
         f"Direct converts {counts[0]} of {sizes[0]} sessions and Indirect {counts[1]} of {sizes[1]}. "
         f"Pooling sessions gives {pooled:.0%}. The unweighted mean of channel rates is {average:.1%}.")


def orders_figure(rows, controls, order):
    base, extra = rows
    title = "One more paid order"
    fig, ax = canvas(485, "SESSION CONVERSION", title)
    label(ax, 22, 106, f"Session {order['session_id']} spends another €{order['amount_eur']}.")
    line(ax, 22, 128, 410, 128)
    label(ax, 22, 159, "Baseline", bold=True)
    label(ax, 410, 159, "Second order", bold=True, align="right")

    def y(rate):
        return 279 - (rate - base["conversion_rate"]) * 740

    x1, x2 = 48, 318
    start = y(base["conversion_rate"])
    end = y(controls[1])
    line(ax, x1, start, x2, end, RUST, 2.5, "--")
    line(ax, x1, start, x2, start, TEAL, 3)
    dot(ax, x1, start)
    dot(ax, x2, start)
    ax.plot(x2, end, "D", color=RUST, markersize=9)
    label(ax, 22, start - 22, f"{controls[0]:.0%}", bold=True)
    label(ax, 410, end + 6, f"{controls[1]:.0%}", size=23, color=RUST, align="right")
    label(ax, 410, start + 7, f"{extra['conversion_rate']:.0%}", size=23, color=TEAL, align="right")
    label(ax, 104, end - 9, "Counting orders (wrong)", color=RUST)
    label(ax, 125, start + 26, "Session conversion", color=TEAL)
    line(ax, 22, 327, 410, 327)
    label(ax, 22, 360, "Overall", bold=True)
    label(ax, 265, 360, "Baseline", align="right")
    label(ax, 410, 360, "Second order", align="right")
    for i, (metric, key) in enumerate((
        ("Eligible sessions", "eligible_sessions"), ("Converted sessions", "converted_sessions"),
        ("Paid orders", "paid_order_count"), ("Paid revenue", "paid_revenue"),
    )):
        y_row = 388 + i * 25
        label(ax, 22, y_row, metric)
        for x, row in zip((265, 410), rows, strict=True):
            value = f"€{float(row[key]):g}" if key == "paid_revenue" else row[key]
            label(ax, x, y_row, value, align="right")
    save(fig, "second-order", title,
         f"An extra €{order['amount_eur']} order for session {order['session_id']} takes the deliberately "
         f"incorrect order-based control from {controls[0]:.0%} to {controls[1]:.0%}. "
         f"Conversion stays at {extra['converted_sessions']} of {extra['eligible_sessions']} sessions. "
         f"Paid orders rise from {base['paid_order_count']} to {extra['paid_order_count']}, "
         f"and paid revenue rises from €{base['paid_revenue']} to €{extra['paid_revenue']}.")


def main():
    report_file = ROOT / ".tmp/semantic-transfer/report.json"
    if not report_file.exists():
        raise SystemExit("Run the README example first to generate .tmp/semantic-transfer/report.json.")
    report = json.loads(report_file.read_text(encoding="utf-8"))
    sealed = json.loads((ROOT / "evidence/transfer/summary.json").read_text(encoding="utf-8"))
    assert report["ok"] and report["reference"] == sealed["reference"]
    reference = report["reference"]
    scenarios = ("base", "extra")
    rows = [next(r for r in reference[s] if r["grain"] == "overall") for s in scenarios]
    controls = [row["paid_order_count"] / row["eligible_sessions"] for row in rows]
    for scenario, rate in zip(scenarios, controls, strict=True):
        measured = {c["target"]: c["overall_rate"] for c in report["negative_controls"]
                    if c["scenario"] == scenario}
        assert measured == {"databricks": rate, "snowflake": rate}
    with (ROOT / "labs/semantic_interop/fixtures/conversion_demo/data/additional_order.csv").open() as f:
        order, = csv.DictReader(f)
    base, extra = rows
    assert base["converted_sessions"] == extra["converted_sessions"]
    assert base["conversion_rate"] == extra["conversion_rate"] == controls[0]
    assert extra["paid_order_count"] == base["paid_order_count"] + 1
    assert float(extra["paid_revenue"]) - float(base["paid_revenue"]) == float(order["amount_eur"])
    channels = [r for r in reference["base"] if r["grain"] == "channel"]
    assert [r["sales_channel"] for r in channels] == ["Direct", "Indirect"]
    mpl.rcdefaults()
    mpl.rcParams.update({"svg.hashsalt": "semantic-interop", "svg.fonttype": "path"})
    OUTPUT.mkdir(parents=True, exist_ok=True)
    channels_figure(channels, base)
    orders_figure(rows, controls, order)


if __name__ == "__main__":
    main()
