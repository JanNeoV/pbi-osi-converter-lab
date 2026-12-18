# Five paid orders, ten visits

Visit conversion is the share of eligible visits with at least one paid order. Both variants put the same €30 order in the Direct channel on 21 January. Daily totals by order date and channel lose the visit ID, so they cannot distinguish a repeat purchase in A from a first purchase in B. Only B converts a fifth visit.

| Scenario | Eligible visits | Paid orders | Paid revenue | Converted visits | Conversion | Orders per visit |
|---|---:|---:|---:|---:|---:|---:|
| Baseline | 10 | 4 | €390 | 4 | 40% | 0.4 |
| A · Visit 1 buys again | 10 | 5 | €420 | 4 | 40% | 0.5 |
| B · Visit 3 buys for the first time | 10 | 5 | €420 | 5 | 50% | 0.5 |

[Visit flags](results/visits.csv) · [Rates and controls](results/rates.csv) · [Day and channel](results/daily.csv) · [Converter results](ossie/results.json) · [Reproduce](#reproduce)

## What changes when the order moves?

[DuckDB](visits.py) loads the [12 visits](../../data/sessions.csv) and [six orders](../../data/orders.csv) into three independent databases. The [visit cohort](../../project/models/sessions.sql) covers January and February 2026. A bot and an internal visit are ineligible. The [paid orders view](../../paid_orders.sql) keeps paid orders dated before 1 March from eligible visits. The supplied `session_id` links each order to a visit.

The [extra order](results/added_orders.csv) has ID 7, date 21 January 2026, amount €30 and status `paid`. The test compares every field in both copies. Only order 7's `session_id` changes. The [6 January example](../../../semantic_interop/fixtures/conversion_demo/data/additional_order.csv) is a separate experiment.

The [visit outcome view](../session_outcomes.sql) left joins distinct successful visit IDs. An [independent query](visits.sql) checks for a paid order with `EXISTS`. Both start with every eligible visit. The following two calculations are deliberate test controls. Neither error was observed in the converter output.

* **Losing the denominator.** The paid view alone shows visits 1, 2, 4 and 7 in the baseline. All four converted, so `wrong_visible_rate` gives 100%. The six visits with no paid order have disappeared. This control is calculated for the overall row only.
* **Counting purchases.** The count ratio `orders_per_visit` divides paid orders by eligible visits. Conversion counts each successful visit once. The figures agree by coincidence in all seven baseline rows below. Both calculations assign orders to the **visit month**, including the €80 ordered on 1 February after the 6 January visit. In A, reporting 0.5 orders per visit as 50% conversion overstates the rate by ten percentage points.

| Baseline by visit month | Converted / eligible | Paid orders / eligible | Numerical match |
|---|---:|---:|---:|
| Overall | 4/10 | 4/10 | 40% |
| January | 3/5 | 3/5 | 60% |
| February | 1/5 | 1/5 | 20% |
| January · Direct | 2/3 | 2/3 | 66⅔% |
| January · Indirect | 1/2 | 1/2 | 50% |
| February · Direct | 1/3 | 1/3 | 33⅓% |
| February · Indirect | 0/2 | 0/2 | 0% |

### Can a daily report distinguish A from B?

The [daily comparison](results/daily.csv) counts visits on the visit date and takes the channel from the visit. With `orders_by=order_date`, it counts orders and revenue on the order date. A full outer join preserves groups present on either side. **All 11 occupied day and channel combinations match.** On 21 January, Direct has no visits and one €30 order. Indirect has one visit and no paid orders.

With `orders_by=session_date`, all ten groups still contain the same visits. Two Direct groups now differ. On 5 January, A has two orders worth €130 and B has one worth €100. On 20 January, A has none and B has one worth €30.

## What the converters returned

This experiment uses the original six orders throughout. The [runner](selector.py) adds the [three probes](../switch.json) to a fresh copy of the [selector](../../selector/source.bim) for each translation setting. It verifies both Git revisions, the submodule link, clean working trees and the imported Python packages' source paths. [Versions, input hashes, warnings and query results](ossie/results.json) accompany the files.

| Converters | Core | Evidence | Threshold with translation enabled |
|---|---|---|---|
| [4a09b32](https://github.com/apache/ossie-converters/tree/4a09b32d8176eefc0c19fdb59201ffcf9f204bf6) | [42f87ad](https://github.com/apache/ossie/tree/42f87adcb25d1d45417c55c31ff4f464035860f3) | [Archived YAML](../captures/translation_on/from-power-bi.yml) | `OSSIE_SQL_2026` in `nonportable_dialects` |
| [d8d703a](https://github.com/apache/ossie-converters/tree/d8d703a355535103dd0c48d8e458ef28d92b9ca0) | 42f87ad | [Archived comparison](../recheck.json) | Same as 4a09b32 |
| [59423f4](https://github.com/apache/ossie-converters/tree/59423f4b4996a7eda316721d0d3ccd2e032fb81d) | [aaa49bc](https://github.com/apache/ossie/tree/aaa49bc0b9aeef121d537ec2d83dcc623db1a49b) | [Fresh YAML](ossie/translation_on/from-power-bi.yml) | Same `CASE` in `expression.sql` |

The [comparison script](../compare.py) covers 41 files and excludes only the revision from the canonical results JSON. The offline check recomputes its digest from the retained first run. The second run survives as a comparison record. Neither older adapter was rerun here.

A separate source check found that [a2829a1](https://github.com/apache/ossie-converters/commit/a2829a1170419c87c9537cdd4f9818a4045cb0ad) follows `59423f4` directly and points to the same core. We did not run the converters at that revision.

### Three separate checks at 59423f4

1. **Expression storage.** [Translation off](ossie/translation_off/from-power-bi.yml) preserves DAX alone for all eight measures. [Translation on](ossie/translation_on/from-power-bi.yml) also supplies SQL for `SWITCH(TRUE(), SUM(Orders[amount_eur]) >= 200, 1, 0)`. The direct match against 190 contains no `SELECTEDVALUE`. That match, `SELECTEDVALUE` alone and the original `Selected KPI` each retain DAX only. The [upstream change](https://github.com/apache/ossie-converters/commit/a94596d9cb781982a703653e147dc1af58a6fcb5) explains the new SQL location.
2. **Power BI files.** Both returned models ([off](ossie/translation_off/model.bim), [on](ossie/translation_on/model.bim)) retain all eight DAX formulae after normalising line representation. The selector still has both format properties. `power_bi_runtime = NOT_EXECUTED`. The [earlier Desktop queries](../../../semantic_interop/showcase/runtime-evidence-20261020/selector-experimental.json) used repaired models after the original format conflict. The file conversions did not exercise interactive slicers or render cards. Neither 21 January variant was run in Desktop as part of this experiment.
3. **MetricFlow inventory.** Both manifests ([off](ossie/translation_off/metricflow.json), [on](ossie/translation_on/metricflow.json)) contain zero metrics. The dbt adapter reports `UNSUPPORTED_METRIC_EXPRESSION` for all eight, including the translated threshold. Microsoft also warns about Boolean comparisons in Eligible Sessions, Converted Sessions and Paid Revenue, an untranslated dependency in Conversion Rate, value matching in both relevant switches and filter context in the isolated selection. Several limitations contribute to this result.

The [executed SQL](ossie/translation_on/threshold.sql) inserts the actual generated `CASE` into three DuckDB queries. The [view](../../paid_orders.sql) supplies the paid filter. The threshold itself simply sums the rows it receives. By **order month**, January (€190) returns 0, February (€200) returns 1 and an empty set returns 0. The SQL result tests these three inputs only.

### Manual selection control

This control uses no converter output. The [hand-written dbt project](../split-metrics.yml) defines the two business metrics and supporting counts separately. MetricFlow produced [five queries](ossie/separate_metrics). The [total](ossie/separate_metrics/total.sql) covers both visit months and all channels, with four qualifying paid orders across ten eligible visits. The [hand-written selection SQL](../selection.sql) takes two explicit flags after aggregation. Revenue alone returns €390. Rate alone, both and neither return 0.4. The chosen default is conversion rate.

With no explicit choice, both KPI names remain available in the unfiltered selector. Choosing both also leaves two possible values. Only one distinct value in the effective filter context selects a specific KPI. The two flags model just these four cases, without other report filters or a visual.

## Figures for the article

**07 · Missing visits** — [PNG](../figures/shop/07-missing-visits.png) · [SVG](../figures/shop/07-missing-visits.svg)

*Caption* — Six visits disappear from the paid orders view, turning 40% into an apparent 100%.

*Alt text* — Visits 1, 2, 4 and 7 have paid orders. Six dashed gaps in the top row line up with visits 3, 5, 6, 8, 9 and 10 below. Four of four visible visits convert, or four of ten eligible visits.

**08 · Fifth order** — [PNG](../figures/shop/08-fifth-order.png) · [SVG](../figures/shop/08-fifth-order.svg)

*Caption* — The same €30 order leaves conversion at 40% in A and lifts it to 50% in B.

*Alt text* — Both scenarios show ten visits, five paid orders and €420. The 21 January order is visit 1’s second purchase in A and visit 3’s first in B. Four visits convert in A and five in B.

## Reproduce

Run from the repository root with Git and uv. All data are synthetic. Both experiment runners write to fresh directories.

### Offline check

The [offline verifier](check_article.py) needs Python 3.12 or 3.13, DuckDB and PyYAML. Run `uv run --script labs/revenue_dates/portability/article/check_article.py` once to cache them. Subsequent checks need no network, external source tree, dbt installation or browser.

```sh
P=labs/revenue_dates/portability
uv run --offline --python '>=3.12,<3.14' python labs/revenue_dates/verify.py
uv run --offline --python '>=3.12,<3.14' python "$P/check.py"
uv run --offline --script "$P/article/check_article.py"
```

This recomputes the CSVs, checks the SVG labels and PNG sizes, verifies the archives and new files, then replays the saved SQL in DuckDB.

### Rebuild the visit experiment independently

```sh
D=labs/revenue_dates/portability/article
OUT=$(mktemp -d)
uv run --script "$D/visits.py" --output "$OUT/results"
diff -qr "$D/results" "$OUT/results"
```

### Rebuild the selector and manual control

The runner uses [the original dependency pins](../rebuild.py). The archived revision and SQL checks remain in [check.py](../check.py).

```sh
P=labs/revenue_dates/portability
D="$P/article"
OUT=$(mktemp -d)
A="$OUT/adapters"
git clone https://github.com/apache/ossie-converters.git "$A"
git -C "$A" checkout --detach 59423f4b4996a7eda316721d0d3ccd2e032fb81d
git -C "$A" submodule update --init ossie
uv run --python 3.12.16 --with-requirements "$P/rebuild.py" "$D/selector.py" \
  --converters "$A" --output "$OUT/ossie"
uv run --script "$D/check_article.py" --ossie "$OUT/ossie"
diff -qr "$D/ossie" "$OUT/ossie"
```

### Redraw only the two article figures

The [shop generator](../figures/shop.py) reads the checked CSVs in this directory. The following commands redraw only 07 and 08. Inter is loaded from a temporary file for Chromium. The SVGs reference the font by name. The PNGs are 1,920 pixels wide. Both formats were checked at 700 and 375 pixels.

```sh
P=labs/revenue_dates/portability
OUT=$(mktemp -d)
curl -fsSL 'https://raw.githubusercontent.com/google/fonts/f8656d9819bfc7754f09a597410c58825a5efcfc/ofl/inter/Inter%5Bopsz,wght%5D.ttf' -o "$OUT/Inter.ttf"
uv run --python 3.12.16 --with playwright==1.65.2 playwright install --only-shell chromium
INTER_FONT="$OUT/Inter.ttf" uv run --python 3.12.16 --with playwright==1.65.2 \
  python -B "$P/figures/shop.py" --article
uv run --script "$P/article/check_article.py"
```
