# Portability checks for Apache Ossie

These controls extend the [two-metric experiment](../README.md). The [inputs](../data), [eligible paid orders](../paid_orders.sql) and [time spine](../project/models/time_spine.sql) are shared. There are four qualifying orders in ten eligible visits. All calls to the Microsoft converter are file conversions. No new Power BI Desktop model was run. No remote service or hosted connector was queried.

[Five paid orders, ten visits](article/README.md) compares two assignments of the same extra order. The [selector run at `59423f4`](article/README.md#what-the-converters-returned) uses the original six orders and stores the translated threshold in `expression.sql`. See the [reproduction commands](article/README.md#reproduce). Sections 1–5 below describe the archived runs at `4a09b32` and `d8d703a`.

## Check the evidence offline

From the repository root with Python 3.10 or later, run both commands.

```sh
python3 labs/revenue_dates/verify.py
python3 labs/revenue_dates/portability/check.py
```

The checks use Python's standard library. The first computes a SQLite reference from raw rows and inspects the earlier captures. The second compares that reference with the [new results](captures/results.json), checks the dimensional joins and DAX, and independently counts converted visits including the group with no paid order. To run the adapters and the query engine again, see the rebuild section below.

## 1. Start with an Ossie model

[shop.ossie.yml](shop.ossie.yml) is hand-written. Its two metrics both read `SUM(orders.amount_eur)`. The upstream views must exist. Their definitions are absent from this model. The adapter receives the following three inputs. Query results are for January 2026.

| Ossie input | Marketing | Sales | Microsoft export |
|---|---:|---:|---|
| [Core fields and relationship](captures/core/input.yml) | No query | No query | [Two sums](captures/core/model.bim) |
| [Add dbt time spine and default visit date](captures/visit_default/input.yml) | €270 | €270 | [Two sums](captures/visit_default/model.bim) |
| [Specify order date for Sales](captures/order_override/input.yml) | €270 | €190 | [Two sums](captures/order_override/model.bim) |

With core fields alone, both dates were marked as time dimensions. The dbt reader reported `TIME_SPINE_LOSS` and two `AGG_TIME_DIMENSION_LOSS` issues. With a default, both metrics used it. The correction in the third input was an explicit dbt extension. Compare the [default query](captures/visit_default/metricflow_sql/months.sql) with the [override query](captures/order_override/metricflow_sql/months.sql). All three serialized Microsoft outputs have identical bytes. Each contains the orders-to-sessions relationship. None contains a calendar relationship.

## 2. Change the data model

[Two views](two-facts.sql) project the same eligible paid orders. Each has one date role. The [new Ossie model](two-facts.ossie.yml) connects both to a shared calendar and sessions. The [generated model](captures/two_facts/model.bim) has four relationships and two DAX sums over different tables.

The script checks the exported endpoints and evaluates the corresponding [visit](captures/two_facts/by_visit.sql) and [order](captures/two_facts/by_order.sql) joins in DuckDB by month and channel. The three groups per metric agree with the reference. This tests the rows and join design only. Direct Lake still has placeholder identifiers. The currency mapping also warns about fixed precision. A future target would need compatible, bound tables. Do not add the two measures or join the two facts together.

The [MetricFlow return](captures/two_facts/metricflow.json) has a dataset named `time_spine` but no time spine configuration. Initialization failed. A physical date table and a MetricFlow time spine registration are separate things.

## 3. Edit a Power BI formula

In a copy of the [prefiltered export](../captures/december/upstream/model.bim), the test changes only the Sales expression from SUM to MAX. The [edited file](captures/edited/model.bim) is a file-level intervention, not an edit made in Desktop. The name stays fixed for comparison.

[Default reimport](captures/edited/default.yml) preserved the new DAX. [Optional translation](captures/edited/translate.yml#L124-L140) also produced `MAX(orders.by_order)` under `nonportable_dialects`. The old annotation still says SUM. The [dbt reader](https://github.com/apache/ossie-converters/blob/4a09b32d8176eefc0c19fdb59201ffcf9f204bf6/dbt/README.md#L177-L196) treats an `OSSIE_SQL_2026` entry in this list as opaque. Neither [default](captures/edited/default.json) nor [optional](captures/edited/translate.json) output restored either metric or the calendar. No source project was modified by these conversions.

## 4. Separate conditional logic from a selection

[Three probes](switch.json) are added to the [archived selector model](../selector/source.bim). See [default output](captures/translation_off/from-power-bi.yml), [optional translation](captures/translation_on/from-power-bi.yml) and [measured results](captures/results.json#L587-L702).

| Input with translation on | Stored forms |
|---|---|
| Threshold using SWITCH with TRUE() | SQL CASE and original DAX |
| SWITCH matching a numeric value | DAX only |
| SELECTEDVALUE alone | DAX only |
| Original SWITCH over a selected KPI | DAX only |

The [threshold SQL](captures/translation_on/threshold.sql) runs on the prefiltered orders view. January falls below €200, February equals €200, and an empty set yields 0. This intentionally tests the expression in controlled row sets. The original source includes other statuses. No DAX runtime comparison was performed. The converter placed the extra SQL under `nonportable_dialects`, outside the [standard expression slot](https://github.com/apache/ossie/blob/42f87adcb25d1d45417c55c31ff4f464035860f3/core-spec/spec.md#L461-L476). The [MetricFlow file](captures/translation_on/metricflow.json) contains no measures usable as metrics.

## 5. Query two ordinary metrics

[Separate definitions](split-metrics.yml) and a [visit outcome view](session_outcomes.sql) give each visit one conversion flag. This is a manual redesign. The [MetricFlow query](captures/separate_metrics/total.sql) returned €390 by visit date and 4/10 = 40%. The [month and channel query](captures/separate_metrics/channels.sql) preserves eligible visits with no paid order. February Indirect has 0% conversion and a null revenue sum.

[Selection SQL](selection.sql) supplies the choice explicitly with two flags. Only revenue alone returns €390. Rate alone, both and neither return 0.4. The unit is a separate column. This reproduces the four numeric totals of the [historical repaired baseline](../../semantic_interop/showcase/runtime-evidence-20261020/selector-experimental.json). It does not evaluate arbitrary report context or render a visual.

## Rebuild

Use Git and uv from the repository root. Start in a new directory for the external sources. No credentials are needed. The Python dependencies are pinned in [rebuild.py](rebuild.py).

```sh
TESTDIR=$(mktemp -d)
P=labs/revenue_dates/portability
A="$TESTDIR/adapters"
git clone https://github.com/apache/ossie-converters.git "$A"
git -C "$A" checkout --detach 4a09b32d8176eefc0c19fdb59201ffcf9f204bf6
git -C "$A" submodule update --init ossie
uv run --script "$P/rebuild.py" --converters "$A" --output "$TESTDIR/first"
python3 "$P/check.py" --captures "$TESTDIR/first"
diff -qr "$P/captures" "$TESTDIR/first"

NEXT=d8d703a355535103dd0c48d8e458ef28d92b9ca0
git -C "$A" checkout --detach "$NEXT"
git -C "$A" submodule update --init ossie
uv run --script "$P/rebuild.py" --converters "$A" --revision "$NEXT" --output "$TESTDIR/second"
python3 "$P/check.py" --captures "$TESTDIR/second"
python3 "$P/compare.py" --first "$TESTDIR/first" --second "$TESTDIR/second"
```

Both revisions point at [the same core](https://github.com/apache/ossie/tree/42f87adcb25d1d45417c55c31ff4f464035860f3). The [recheck](recheck.json) excluded only the adapter revision from the result object. The remaining 40 files are compared byte for byte. Development revisions are pinned because behaviour may change. The [parent run](../README.md) contains the October comparison.

To redraw the [six PNG and SVG diagrams](figures), install Playwright, Chromium and the Inter font in a separate environment and run `python3 labs/revenue_dates/portability/figures/render.py`. Set `CHROMIUM_BIN` to an existing Chromium executable if needed. The renderer checks text bounds and overlaps.

## One fact table and two date roles

The [one-fact experiment](one_fact) repeats the date change on a single paid-order view with a sales channel. It also checks a separate three-table Power BI reference model with two date roles. The [results](one_fact/captures/results.json) separate MetricFlow queries, DuckDB checks and Power BI file comparisons. Run `python3 labs/revenue_dates/portability/one_fact/check.py` for the offline check.

### Shop diagrams

Run `python3 labs/revenue_dates/portability/figures/shop.py` from the full repository with the same graphics dependencies. By default it renders [diagrams 01 to 06](figures/shop) in PNG and SVG. Use [the separate commands for 07 and 08](article/README.md#redraw-only-the-two-article-figures) to illustrate the visit counts and the fifth paid order. The calendar diagram shows the hand-authored [model](one_fact/captures/original/reference.bim). The solid date relationship is active. The Sales measure uses the dashed relationship to order date. Both measures respect the same channel selection.

Follow the upper arrow first in each loop. The first two loops begin with the same prefiltered order view. The last starts from the separate reference with existing DAX. All Power BI results in these diagrams are file comparisons.
