# Paid revenue by visit date and order date

A small regression test for the dbt and Microsoft adapters of Apache Ossie. The two metrics live in **one dbt project**. MetricFlow compiles them in the same query. DuckDB runs the generated SQL. Power BI outputs are inspected as files.

| Question | January | February | Total |
|---|---:|---:|---:|
| How much did visits in that month generate? | €270 | €120 | €390 |
| How much did customers order in that month? | €190 | €200 | €390 |

[Order 2](data/orders.csv) is the only qualifying order that crosses months. Its €80 belongs to the [6 January visit](data/sessions.csv) and the 1 February order. Both definitions use paid orders from eligible visits. Bot and internal sessions are excluded. The cohort covers January and February 2026, with a 1 March cutoff. This fixture does not test prior-period visits, late payments or partial refunds.

[Project definition](project/models/metrics.yml) · [Independent SQL](reference.sql) · [Compiled joint query](captures/december/pair/source_sql/months.sql) · [October results](captures/october/results.json) · [December results](captures/december/results.json) · [Figures](figures)

[Additional controls](portability) start from a hand-written Ossie model, compare two calendar paths, edit a generated DAX measure and test SWITCH against a pair of separately queried metrics.

## Quick check

Run from the repository root with Python 3.10 or later. No additional packages or accounts are needed.

```sh
python labs/revenue_dates/verify.py
```

The check recomputes the reference amounts in SQLite from the two raw CSVs, compares saved results across months and channels, checks returned metric inventories and inspects generated formulae, relationships and the controlled date change. It never deploys a model. To regenerate the evidence, use the commands below.

## Results by route

Every route passes through Ossie. The table distinguishes a DAX expression in a file from a successful query.

| Input and destination | October revision | December revision |
|---|---|---|
| Two metrics with filters → Power BI | [Two annotated blanks](captures/october/pair/model.bim), no relationship | [Two annotated blanks](captures/december/pair/model.bim), visit–order relationship restored |
| Same metrics → MetricFlow | [Two names, no calendar](captures/october/pair/direct.json). Initialization stopped. | [Calendar restored](captures/december/pair/direct.json). Both expressions unsupported, both metrics omitted. |
| One unfiltered amount → Power BI | [One DAX sum](captures/october/plain/model.bim) | [One DAX sum](captures/december/plain/model.bim) |
| One unfiltered amount → MetricFlow | No calendar | [All amounts](captures/december/plain/direct_sql/months.sql) matched. €460 includes cancelled and refunded orders. |
| Prefiltered rows → Power BI | [Blank measures](captures/october/upstream/model.bim). The physical amount column resolved to two fields. | [Two DAX sums](captures/december/upstream/model.bim). Both read the same physical column. No date-specific filter paths. |
| Prefiltered rows → MetricFlow | No calendar | [Both metrics](captures/december/upstream/direct.json) matched the source by month, month with channel, and overall. |
| dbt → Power BI file → MetricFlow | No calendar | [No calendar or metrics](captures/december/upstream/via-power-bi.json) after the extra hop. Optional DAX translation also failed to restore them. |
| Power BI selector → Power BI file | [DAX retained](captures/october/selector/returned.bim) | [DAX retained](captures/december/selector/returned.bim), including both conflicting format properties |
| Power BI selector → MetricFlow | [DAX copied into a simple sum](captures/october/selector/metricflow.json). No calendar. | [Selector omitted](captures/december/selector/query-attempt.json), including with [optional translation](captures/december/translated/query-attempt.json). No calendar. |

The Power BI model files use placeholder Direct Lake identifiers. Their execution status is `NOT_EXECUTED`. No Desktop, connector, live warehouse or visual was exercised here. The [earlier Desktop comparison](../semantic_interop/results/native-roundtrip-runtime-v1/comparison.json) used a separately authored model. The [historical selector evidence](../semantic_interop/showcase/runtime-evidence-20261020/selector-experimental.json) distinguishes original load failures from repaired copies.

## How to read the four runs

1. **pair** uses [two sums](project/models/metrics.yml) and a single filter shared via a YAML anchor. Each measure explicitly sets its own aggregation date. The legacy dbt syntax matches the lab. [October](captures/october/pair/from-dbt.yml) emitted the same filtered SQL twice. [December](captures/december/pair/from-dbt.yml) retained the default and override in dbt-specific extensions. The Microsoft adapter warns as it drops those extensions. The only exported relationship connects orders to sessions.
2. **plain** removes the filter and keeps just one measure. This control isolates a supported sum. Its business meaning differs from paid revenue.
3. **upstream** moves the rule into the [orders view](paid_orders.sql). The [two metrics](captures/december/upstream/metrics.yml) now sum prefiltered amounts. The project keeps the same names, dates and source answers. The return uses the original DuckDB views. Recovering a manifest does not rebuild those views or reproduce an entire dbt project.
4. **same_date** changes one setting in the prefiltered pair. Sales now uses visit date too. Labels are deliberately fixed to isolate the change. Sales moves from €190 to €270 in January. Marketing stays at €270. December's Ossie documents differ by four lines. Compare [order date](captures/december/upstream/from-dbt.yml) with [visit date](captures/december/same_date/from-dbt.yml). Within each revision the two Power BI outputs are byte-identical after the same serialization. A developer could still write two date paths by hand.

The date test compares two different inputs within a single adapter revision. It never compares one October file with a December file. A successful direct MetricFlow return on prefiltered data applies only to these test cases.

## Rebuild with the official Python adapters

Use Git and [uv](https://docs.astral.sh/uv/). Start from this repository's root. The following commands place upstream checkouts and results in a new temporary directory. They run with Python 3.12. The first run downloads dependencies. The inputs are synthetic.

```sh
TESTDIR=$(mktemp -d)
git clone https://github.com/apache/ossie.git "$TESTDIR/oct"
git -C "$TESTDIR/oct" checkout --detach 6ebc5e5612467dac405985f44ea078b39c891bee
git clone https://github.com/apache/ossie-converters.git "$TESTDIR/dec"
git -C "$TESTDIR/dec" checkout --detach 4a09b32d8176eefc0c19fdb59201ffcf9f204bf6
git -C "$TESTDIR/dec" submodule update --init ossie

uv run --script labs/revenue_dates/reproduce.py --october "$TESTDIR/oct" --output "$TESTDIR/runs/october"
uv run --script labs/revenue_dates/reproduce.py --december "$TESTDIR/dec" --output "$TESTDIR/runs/december"
python labs/revenue_dates/verify.py --captures "$TESTDIR/runs"
```

The [October adapter](https://github.com/apache/ossie/tree/6ebc5e5612467dac405985f44ea078b39c891bee/converters) and [December adapter](https://github.com/apache/ossie-converters/tree/4a09b32d8176eefc0c19fdb59201ffcf9f204bf6) are pinned development revisions. December uses [this core submodule](https://github.com/apache/ossie/tree/42f87adcb25d1d45417c55c31ff4f464035860f3). Versions, query errors, warnings and per-route results appear in each `results.json`. Every run writes to a new directory. Each adapter revision needs a fresh Python process.

- `source_sql/` holds actual MetricFlow queries against the source. `direct.json` is the returned semantic manifest without a Power BI hop. Successful return queries appear in `direct_sql/`.
- `via-power-bi.yml` is the Microsoft adapter's reimport of `model.bim`. The December `via-translated.yml` files also request DAX translation. The dbt reader [ignores an OSSIE_SQL_2026 entry placed among nonportable dialects](https://github.com/apache/ossie-converters/blob/4a09b32d8176eefc0c19fdb59201ffcf9f204bf6/dbt/src/ossie_dbt/ossie_to_msi.py#L770-L799).
- `selector/` starts from the [archived synthetic model](https://github.com/JanNeoV/pbi-osi-converter/blob/461b415b945cd6cf23e4025a788b96a015bc8454/labs/semantic_interop/showcase/powerbi-task05/baseline.model.bim). `translated/` enables DAX translation. The [December translator](https://github.com/apache/ossie-converters/blob/4a09b32d8176eefc0c19fdb59201ffcf9f204bf6/microsoft/src/ossie_microsoft/_dax_to_sql.py#L1008-L1022) distinguishes matching a selected value from testing conditions with `SWITCH(TRUE(), ...)`.

## Figures and attribution

The [five PNGs and SVGs](figures) include the expected business result, the controlled date comparison and a route summary. To redraw them in a separate Python environment, install Playwright, install its Chromium browser, then run `python labs/revenue_dates/figures/render.py`. Set `CHROMIUM_BIN` for an existing browser. Use Inter for the same text metrics. The renderer checks the available width of each label.

The test harness and synthetic data belong to this lab. The [visits](data/sessions.csv) and [orders](data/orders.csv) are unchanged copies from the [ten-session fixture](../semantic_interop/fixtures/conversion_demo/data). Apache Ossie supplies the adapters. See the [license](../../LICENSE) and [notices](../../THIRD_PARTY_NOTICES.md). Inter is used for rendering only. Its files are not included.
