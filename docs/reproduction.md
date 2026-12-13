# Reproducing the lab

## Minimal local run

To get a checkout, run

```sh
git clone https://github.com/JanNeoV/pbi-osi-converter-lab.git
cd pbi-osi-converter-lab
```

From the repository root, the [README command](../README.md#2-run-the-example) obtains any missing dependencies using uv. The [standalone script](../labs/semantic_interop/scripts/check_semantic_transfer.py) declares Python 3.12 and three packages in its header. To prepare once while online and then run offline, use

```sh
uv sync --script labs/semantic_interop/scripts/check_semantic_transfer.py
uv run --offline --script labs/semantic_interop/scripts/check_semantic_transfer.py
```

If Python 3.12 already has DuckDB 1.5.6, PyYAML 6.0.3 and SQLGlot 30.23.0 installed, `python labs/semantic_interop/scripts/check_semantic_transfer.py` runs the same check. Both commands print the baseline and second-order results. Exit code 0 means the expected matches **and** the expected failures occurred. Open `.tmp/semantic-transfer/report.md` for the first discrepancy in each path. The adjacent `report.json` contains inputs, expressions before and after repair, reference rows, observed values and control differences. Use `--output DIRECTORY` to retain another run separately.

| Part of the local run | Work performed |
|---|---|
| Inputs | Load the raw CSVs into DuckDB. Read the saved dbt manifests and the official MetricFlow → Ossie → Databricks outputs for the baseline, refund and elementary rules. The recorded adapter outputs are the starting point for the replay. No official adapter runs in this command. |
| Unmodified expressions | Bind table names, then attempt the original exported expressions for baseline and refunds. Record DuckDB's identifier errors. The simpler orders-only export separately returns €460 under its relaxed all-status rule. |
| Repaired expressions | Rebuild Databricks and Snowflake candidates locally and compare their expressions in DuckDB against independent raw-table SQL. Each scenario checks six metrics across ten result rows (overall, channel, month, month/channel and an empty cohort). The five scenarios cover baseline, second order, refund rule, excluded session and observation cutoff. |
| Controls | Evaluate the handwritten starter view and its translated counterpart on both order fixtures. Run the deliberate wrong-numerator mutation, plus eligibility and cutoff mutations. The report's `17 paths` count comprises ten repaired checks, three unmodified checks and four handwritten checks. |
| Native engines | The local evaluator runs expressions over regular DuckDB relations. The setup and query SQL files it writes are candidate warehouse artifacts. Desktop results and the October Databricks SQL result come from separate historical runs. [Evidence by route](evidence.md) |

## Publication figures

| Figure | Vector | High-resolution PNG |
|---|---|---|
| Channel weights and overall session conversion | [SVG](figures/channel-rates.svg) | [2160 × 2215](figures/channel-rates.png) |
| The second paid order | [SVG](figures/second-order.svg) | [2160 × 2425](figures/second-order.png) |

After the minimal command has written its default report, regenerate both formats with

```sh
uv run --script scripts/draw_figures.py
```

The [figure script](../scripts/draw_figures.py) checks the fresh reference rows against the sealed summary, recomputes both aggregations and checks the plotted order-based rates against the two executed controls. It uses bundled fonts, a fixed SVG identifier seed and timestamp-free output. Figure dependencies are installed separately from the example.

## Full Windows lab

Use this setup for fresh Power BI metadata conversions, the full tests and the optional official export replay. From the repository root, use Git, PowerShell, Python 3.12 and uv 0.12.17. Allow dependency downloads. The second setup script builds the Microsoft Tabular Object Model (TOM) helper using an installed .NET SDK or a private copy of the pinned .NET 8 SDK.

```powershell
python -m pip install uv==0.12.17
python labs/semantic_interop/scripts/setup.py
$py = '.tmp/semantic-lab-venv/Scripts/python.exe'
& $py labs/semantic_interop/scripts/setup_native.py
```

Verify the release hashes and the historical October and November Desktop captures. The October verifier also reruns reference SQL in DuckDB.

```powershell
& $py scripts/verify_evidence.py
& $py labs/semantic_interop/showcase/runtime-evidence-20261020/verify.py
& $py labs/semantic_interop/scripts/verify_native_runtime.py labs/semantic_interop/results/native-roundtrip-runtime-v1
```

For fresh local work, the first check below serializes the native Power BI project using TOM, runs both pinned Power BI → Ossie → Power BI adapter legs, compares definitions, and injects four SQL faults. It repeats the round trip and compares artifact hashes. HTML reports are under `.tmp/native-check/`. Only Desktop executes the corresponding DAX. The next two commands exercise the handwritten views and the archived-export repairs in DuckDB. The default test suite skips the official Java replay until its pinned JAR is supplied.

```powershell
& $py labs/semantic_interop/scripts/check_native_roundtrip.py
& $py labs/semantic_interop/scripts/check_semantic_views.py
& $py labs/semantic_interop/scripts/check_semantic_transfer.py
& $py -m pytest -q labs/semantic_interop/tests
```

The historical three-route quickstart belongs to the earlier research repository and has its own setup. It covers the two MetricFlow-origin routes and the separately authored core Power BI round trip. The selector has a separate exercise. [Original quickstart at the tested revision](https://github.com/JanNeoV/pbi-osi-converter/blob/461b415b945cd6cf23e4025a788b96a015bc8454/labs/semantic_interop/showcase/QUICKSTART.md)

## Fresh November Desktop procedure

1. Copy the complete [native fixture](../labs/semantic_interop/fixtures/native_roundtrip) to two new scratch directories. Use one as the source. In the other, omit the semantic model's `definition/` tree and place the [returned BIM](../labs/semantic_interop/results/native-roundtrip-v2/returned.model.bim) beside `definition.pbism` as `model.bim`. Keep the supplied report shell, including its version file.
2. Record SHA-256 hashes of the model inputs. Open each scratch project's `BusinessRoundtrip.pbip` separately in Power BI Desktop on Windows with PBIP/PBIR support enabled. Refresh the model and capture the outcome before querying. The historical Desktop version was 2.159.883.0.
3. Execute both queries in [validate.dax](../labs/semantic_interop/fixtures/native_roundtrip/validate.dax). For the recorded capture format, use Windows PowerShell with the Store edition of Desktop. Run [query_native_runtime.ps1](../labs/semantic_interop/scripts/query_native_runtime.ps1) with `-Project` set to the absolute path of the open PBIP and `-Output` set to a new file. The helper also records the counts and live measure definitions. Preserve failures and any report or model intervention.
4. Compare the observed rows with the [fixture contract](../labs/semantic_interop/fixtures/native_roundtrip/contract.json), including both BLANKs. Rehash the submitted files and compare with their pre-run hashes. Store fresh exports separately from the historical package.

## Optional official warehouse export replay

The normal transfer check starts from three archived MetricFlow manifests and their adapter outputs. To also regenerate them, build the upstream Java 21 adapter with Maven 3.9.11, using the pinned source and the upstream build instructions. The historical shaded JAR has SHA-256 `09af8c0868cd56eac6a2de0e07dd59c1288506d4dd5779c9db2d3fbcec1e490f`. Supply this verified JAR to the existing test. [Pinned build instructions](https://github.com/apache/ossie/blob/53418ba8a4b8a20951334fdb9d9638aa34b514e3/converters/databricks/java/README.md)

Set `SEMANTIC_TRANSFER_JAVA` to the Java 21 executable and `SEMANTIC_TRANSFER_JAR` to the JAR. From the repository root run `.tmp/semantic-lab-venv/Scripts/python.exe -m pytest -q labs/semantic_interop/tests/test_transfer_official.py`. The test checks the JAR digest, rebuilds dbt inputs, invokes the Ossie adapters and checks the resulting expressions. Its same-path cancelled-order edit yields EUR 410. No warehouse credentials are required.
