# pbi-osi-converter

Does a converted semantic model still answer the same business question? This lab follows a measure from its source definition through Apache Ossie to its returned or translated model. It compares definitions and dependencies, checks values against independently written SQL, and records the first point where a result can no longer be established.

The fixture has ten eligible sessions and four converted sessions. A second paid order for an existing buyer raises paid revenue from EUR 390 to EUR 420. Conversion should stay at 4/10. Counting orders in the numerator gives the right answer on the baseline and the wrong answer, 5/10, on the second fixture. [Repair results](evidence/transfer/summary.json)

## What ran

| Experiment | Observation | Evidence |
|---|---|---|
| MetricFlow source and unchanged returns | The source matched SQL in DuckDB. The MetricFlow return lost time-spine configuration, entities and aggregation defaults. Headline queries stopped at initialization. The Power BI export substituted nine annotated `BLANK()` measures and could not open against its placeholder Direct Lake source. Those measures have no observed DAX value. | [Historical conversion matrix](https://github.com/JanNeoV/pbi-osi-converter/blob/461b415b945cd6cf23e4025a788b96a015bc8454/labs/semantic_interop/showcase/RESULTS.md) |
| Power BI Desktop, 20–21 October | Source and unchanged core return each matched six DAX values across overall, Direct and Indirect contexts. Both original selector models failed to load. After removing the conflicting static format, three disposable variants passed 36 selection contexts in total. The repaired native changed-default variant failed to refresh. | [Core comparison](labs/semantic_interop/showcase/runtime-evidence-20261020/comparison.json) · [Selector captures](labs/semantic_interop/showcase/runtime-evidence-20261020/selector-experimental.json) |
| Databricks, 29 October | The generated view with namespace bindings failed at CREATE with SQLSTATE `42K0E` on a multi-source aggregation. The unchanged lane had no authorized source binding and its CREATE was never submitted. A separately authored control returned all six expected values. | [Engine error](evidence/databricks-2026-10-29/bound-create.json) · [Overall](evidence/databricks-2026-10-29/control-overall.csv) · [Channels](evidence/databricks-2026-10-29/control-channel.csv) |
| Power BI Desktop, 1 November | On a different PBIP/TMDL fixture, the source and unchanged returned BIM each matched 20 business values, including two BLANKs. Static comparison retained four tables, 13 columns, nine measures and four relationships. The authored report shell required a version file before load. The submitted model bytes stayed unchanged. | [DAX comparison](labs/semantic_interop/results/native-roundtrip-runtime-v1/comparison.json) · [Model hashes and intervention](labs/semantic_interop/results/native-roundtrip-runtime-v1/model-custody.json) · [Portable comparison](labs/semantic_interop/results/native-roundtrip-v2/summary.json) |
| Subsequent warehouse repairs, local DuckDB | The archived export left entity-qualified identifiers unbound. The repair resolves the identifiers from the dbt manifest, provisions the typed relations, preserves distinct-session grain through a left join, and guards the ratio. Both repaired expression sets matched 60 reference values in each of five scenarios. The second-order mutation exposed eight differences per target. Native Databricks and Snowflake status for these repairs is **NOT_EXECUTED**. | [Archived baseline](labs/semantic_interop/results/task05-minimal/metricflow/baseline) · [Repair code](labs/semantic_interop/src/semantic_lab/transfer.py) · [Results](evidence/transfer/summary.json) |

The portable Power BI run serializes a native model with Microsoft TOM, invokes both pinned Ossie conversion legs and compares model properties, DAX, relationships, filter direction, formats and embedded M. Four deliberate SQL mutations test the reference checks. Desktop ran the DAX queries in the two historical captures. The fixture leaves arbitrary DAX translation, calculated tables and columns, row security, rendered visuals and general cross-platform equivalence unverified.

## Reproduce on Windows

From the repository root, use Python 3.12, Git, PowerShell and uv 0.12.17. Setup installs the locked Python packages and builds the TOM helper. It uses an installed .NET SDK or obtains the pinned .NET 8 SDK. Allow dependency downloads during setup.

```powershell
python -m pip install uv==0.12.17
python labs/semantic_interop/scripts/setup.py
$py = '.tmp/semantic-lab-venv/Scripts/python.exe'
& $py labs/semantic_interop/scripts/setup_native.py
```

Run these checks after setup. The first three verify stored files and historical Desktop observations. The fourth runs two fresh metadata conversions and SQL controls, checks deterministic artifact hashes, and leaves each HTML report under `.tmp/native-check/`. The next two execute the view controls and transfer repairs in DuckDB. Inspect `.tmp/semantic-transfer/report.md` for the first discrepancy and `report.json` for each expression change.

```powershell
& $py scripts/verify_evidence.py
& $py labs/semantic_interop/showcase/runtime-evidence-20261020/verify.py
& $py labs/semantic_interop/scripts/verify_native_runtime.py labs/semantic_interop/results/native-roundtrip-runtime-v1
& $py labs/semantic_interop/scripts/check_native_roundtrip.py
& $py labs/semantic_interop/scripts/check_semantic_views.py
& $py labs/semantic_interop/scripts/check_semantic_transfer.py
& $py -m pytest -q labs/semantic_interop/tests
```

The default test run skips one optional historical Java export replay unless its pinned JAR is supplied. The replay runs dbt, MetricFlow and the official adapters locally. Instructions for that replay and a fresh Windows Desktop capture are in [Reproduction details](docs/reproduction.md). Project code and authored fixtures are available under the [Apache License 2.0](LICENSE). [Third-party notices](THIRD_PARTY_NOTICES.md)
