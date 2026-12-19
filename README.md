# Semantic Interoperability Lab

**Does a converted semantic model still answer the same business question?**

A semantic model defines how to calculate measures such as the share of shopping sessions that lead to a sale. This lab tests repaired Snowflake and Databricks expressions in DuckDB. Their native warehouse results remain unverified.

- **6 January** · [Run the original ten-session example](#2-run-the-example) to see why a [repeat purchase](labs/semantic_interop/fixtures/conversion_demo/data/additional_order.csv) raises revenue but leaves conversion at 40%.
- **21 January** · [Compare two ways to assign the fifth paid order](labs/revenue_dates/portability/article/README.md). Revenue reaches €420 in both cases. Conversion is 40% in A and 50% in B.
- **Date comparison** · [Two revenue metrics, two dates](labs/revenue_dates) traces an €80 order through the October and December dbt and Power BI adapters. The visit was in January and the order in February.

## 1. Understand the problem

Ten eligible shopping sessions. Four lead to a paid order. What happens when one of those four sessions places a second order for €30?

| Overall result | Baseline | Second order |
|---|---:|---:|
| Eligible sessions | 10 | 10 |
| Converted sessions | 4 | 4 |
| Paid orders | 4 | 5 |
| Paid revenue | €390 | €420 |
| Correct session conversion | 40% | 40% |
| Order-based calculation (deliberately wrong) | 40% | 50% |

A session converts once it has a paid order. Counting orders gives the right answer by coincidence on the baseline. The fifth order exposes the mistake. A different shortcut, averaging Direct (3/6) and Indirect (1/4) equally, gives 37.5%. Pooling the sessions gives 4/10. Both shortcuts illustrate calculation errors. The 50% overall result comes from a control the lab deliberately introduced. [Channel diagram](docs/figures/channel-rates.svg) · [Second-order diagram](docs/figures/second-order.svg)

### Which visit gets the fifth paid order?

In the [21 January experiment](labs/revenue_dates/portability/article/README.md), the €30 order is either visit 1’s second purchase (A) or visit 3’s first (B). Both visits came through the Direct channel. Grouping visits by visit date and purchases by order date drops the visit ID. [All 11 daily channel groups](labs/revenue_dates/portability/article/results/daily.csv) have identical totals. [Compare the visit flags](labs/revenue_dates/portability/article/results/visits.csv) or reproduce both cases from the repository root with uv.

```sh
uv run --script labs/revenue_dates/portability/article/visits.py
```

The [full evidence check](labs/revenue_dates/portability/article/README.md#offline-check) also verifies the figures and the separate converter experiment, which uses the original six orders.

## 2. Run the example

From the repository root with [uv](https://docs.astral.sh/uv/getting-started/installation/) installed, run

```sh
uv run --script labs/semantic_interop/scripts/check_semantic_transfer.py
```

On first use, uv obtains Python 3.12 if needed and installs three pinned packages. Subsequent runs can use `uv run --offline --script labs/semantic_interop/scripts/check_semantic_transfer.py`. The experiment runs in DuckDB on your machine, without credentials, Desktop or .NET.

The terminal prints the two columns above. A passing run ends with `PASS | 17 paths` and the path to the detailed report. DuckDB runs independent SQL on the fixture, evaluates repaired Databricks and Snowflake expressions, and executes the deliberate order-count control. The script starts from saved converter outputs. The official adapters, Desktop DAX queries and native warehouse queries are separate experiments. [What each check executes](docs/reproduction.md)

## 3. Inspect the evidence

- Trace a number from the [input CSVs](labs/semantic_interop/fixtures/conversion_demo/data) through the [session conversion SQL](labs/semantic_interop/fixtures/conversion_demo/oracle/conversion_rate.sql) to the [recorded reference values and controls](evidence/transfer/summary.json).
- Follow the actual converter outcomes, including the returned MetricFlow model that failed to initialise and the unchanged Power BI core model that matched six DAX values. [Evidence by route](docs/evidence.md)
- For fresh adapter runs, historical capture verification and publication-size PNGs, see the [reproduction guide](docs/reproduction.md).

[Apache License 2.0](LICENSE) · [Third-party notices](THIRD_PARTY_NOTICES.md)
