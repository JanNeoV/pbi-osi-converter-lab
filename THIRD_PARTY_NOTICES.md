# Third-party notices

JanNeoV maintains this fixture, verification harness and repair implementation. The adapters and engines named below are developed by their respective projects. The dependencies are installed separately. Archives here contain project-authored synthetic models and data, model representations produced by the pinned adapters, and selected observations from those models.

| Component | Use and attribution |
|---|---|
| Apache Ossie | Apache Software Foundation, Apache-2.0. The Python core, dbt and Microsoft adapters are installed at the [pinned Python revision](https://github.com/apache/ossie/tree/6ebc5e5612467dac405985f44ea078b39c891bee). The historical Java exporter used a [separate pinned revision](https://github.com/apache/ossie/tree/53418ba8a4b8a20951334fdb9d9638aa34b514e3/converters/databricks/java). The original artifacts are converter outputs. The subsequent binding and grain repairs are implemented in this project. [Upstream NOTICE](notices/Apache-Ossie-NOTICE.txt) |
| dbt and MetricFlow | dbt-core 1.12.6, dbt-duckdb 1.11.0, dbt-metricflow 0.15.0 and MetricFlow 0.213.0, Apache-2.0. They build the synthetic input models, compile source queries and produce the semantic manifests. [dbt Core](https://github.com/dbt-labs/dbt-core) · [MetricFlow](https://github.com/dbt-labs/metricflow) · [dbt-duckdb](https://github.com/duckdb/dbt-duckdb) |
| DuckDB, SQLGlot and PyYAML | DuckDB 1.5.6 executes the reference and candidate SQL. SQLGlot 30.23.0 parses or translates bounded expressions. PyYAML 6.0.3 reads and writes model documents. Each uses the MIT License. [DuckDB](https://github.com/duckdb/duckdb) · [SQLGlot](https://github.com/tobymao/sqlglot) · [PyYAML](https://github.com/yaml/pyyaml) |
| Microsoft Analysis Services and Power BI | The project-authored TOM helper references Microsoft.AnalysisServices 19.118.3. NuGet obtains it under Microsoft's package terms. The historical DAX results were captured through Desktop's bundled ADOMD.NET client. [Microsoft package and license](https://www.nuget.org/packages/Microsoft.AnalysisServices/19.118.3) |
| Test and build tools | pytest 8.4.2 and setuptools 80.9.0 use the MIT License. uv manages the Python environment. The TOM helper has a separate NuGet lock. [Python lock](labs/semantic_interop/uv.lock) · [NuGet lock](labs/semantic_interop/src/semantic_lab/tom_helper/packages.lock.json) |
| Publication figures | Matplotlib 3.10.7 renders the figures using its bundled DejaVu Sans and DejaVu Serif fonts. The SVGs include DejaVu glyph outlines. [DejaVu font license and notices](notices/DejaVu-LICENSE.txt) |

Project licensing is recorded in [LICENSE](LICENSE). The external packages retain their own licenses and notices.
