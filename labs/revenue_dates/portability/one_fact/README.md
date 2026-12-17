# One order fact with two date roles

Can the Microsoft export distinguish a change of aggregation date when there is only one order table? The [view](orders.sql) puts both dates, the session ID and the visit channel on each eligible paid order. It retains four of the [six orders](../../data/orders.csv) in this fixed January and February 2026 cohort. The [MetricFlow definitions](metrics.yml) start with a visit date default and an order date override for Sales.

## Results

| Input to the December adapters | January Marketing | January Sales | February Marketing | February Sales | Each total |
|---|---:|---:|---:|---:|---:|
| Sales uses order date | €270 | €190 | €120 | €200 | €390 |
| Sales uses visit date | €270 | €270 | €120 | €120 | €390 |

These are MetricFlow queries executed in DuckDB. See the [SQL](captures/original/source_sql), [changed SQL](captures/changed/source_sql) and [full results](captures/results.json).

1. The [original Ossie file](captures/original/from-dbt.yml) records the Sales override under `DBT`. The [second file](captures/changed/from-dbt.yml) has no override. The [original Power BI export](captures/original/export.bim) and [second export](captures/changed/export.bim) are byte-identical. Both sums use aliases of `amount_eur`. The input supplied one dataset and no separate channel or calendar dimensions. The evidence of lost information is the identical output for different date rules.
2. On returning directly from Ossie to MetricFlow, five queries matched. The test reuses the dbt views, including the time spine. On returning via the exported Power BI file, the [restored manifest](captures/original/via-power-bi.json) had neither metric and no time spine. The two unsupported metric expressions and the missing calendar registration are separate findings.
3. A [manually specified reference](captures/original/reference.bim) has three tables, existing DAX and three relationships. Date filters visit date by default. Sales uses `USERELATIONSHIP` for order date. The independent Sales Channel filter applies to both. The [SQL check](reference.sql) tests the two date joins and order IDs by month and channel. For January and Direct, Marketing counts orders 1 and 2 (€180) and Sales counts only order 1 (€100).
4. When this reference starts in Power BI, [Ossie](captures/original/from-power-bi.yml) stores two active relationships in its relationships section. The warning about skipping the inactive relationship concerns that section. The `POWER_BI` extension stores the inactive one under `excludedRelationships`. The [returned model](captures/original/returned.bim) has all three relationships and both original DAX formulae after normalising line representation.

Power BI Desktop and the DAX engine were not run for this experiment. Generated files have placeholder connections. The separate reference embeds the small fixture in Power Query. The calendar covers the 59 days of the experiment. No deployment, refresh, automatic synchronisation or row-level security was tested.

## Reproduce

From the repository root, run the offline check with Python 3.10 or later.

```sh
P=labs/revenue_dates/portability/one_fact
python3 "$P/check.py"
```

To rebuild with Python 3.12, Git and uv, use a fresh directory. The [script](run.py) pins the main Python dependencies. The [adapter revision](https://github.com/apache/ossie-converters/tree/4a09b32d8176eefc0c19fdb59201ffcf9f204bf6) pins the [core submodule](https://github.com/apache/ossie/tree/42f87adcb25d1d45417c55c31ff4f464035860f3).

```sh
P=labs/revenue_dates/portability/one_fact
TEMP_ROOT=$(mktemp -d)
A="$TEMP_ROOT/adapters"
git clone https://github.com/apache/ossie-converters.git "$A"
git -C "$A" checkout --detach 4a09b32d8176eefc0c19fdb59201ffcf9f204bf6
git -C "$A" submodule update --init ossie
uv run --script "$P/run.py" --converters "$A" --output "$TEMP_ROOT/rebuilt"
python3 "$P/check.py" --captures "$TEMP_ROOT/rebuilt"
diff -qr "$P/captures" "$TEMP_ROOT/rebuilt"
```

For the filtered metrics and the October comparison see the [original experiment](../../README.md). For independent date selections, see [Microsoft’s guidance on active and inactive relationships](https://learn.microsoft.com/en-us/power-bi/guidance/relationships-active-inactive) and [Kimball’s discussion of dimension roles](https://www.kimballgroup.com/data-warehouse-business-intelligence-resources/kimball-techniques/dimensional-modeling-techniques/role-playing-dimension/).
