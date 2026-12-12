"""Native Power BI evaluation within the existing interoperability laboratory."""
from __future__ import annotations

import argparse
from collections import Counter
import contextlib
import hashlib
import html
import importlib.metadata
import io
import json
import logging
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import warnings

from .fixtures import LAB, ROOT
from .integrations import write_json
from .roundtrip_compare import compare_models, semantic_coverage


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def provenance(output):
    def git(*args):
        done = subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
        return done.stdout.strip() if done.returncode == 0 else None
    packages = {}
    for name in ("apache-ossie", "apache-ossie-microsoft", "duckdb", "semantic-interoperability-lab"):
        dist = importlib.metadata.distribution(name)
        direct = json.loads(dist.read_text("direct_url.json") or "{}")
        packages[name] = {"version": dist.version, "vcs": direct.get("vcs_info")}
    import ossie_microsoft
    converter = Path(ossie_microsoft.__file__).parent
    return {"schema_version": 1, "source_commit": git("rev-parse", "HEAD"),
            "source_dirty": bool(git("status", "--porcelain")),
            "environment": {"system": platform.system(), "machine": platform.machine(), "python": platform.python_version()},
            "packages": packages,
            "converter_source_sha256": {p.relative_to(converter).as_posix(): sha(p) for p in sorted(converter.rglob("*.py"))},
            "implementation_sha256": {p.relative_to(ROOT).as_posix(): sha(p) for base in (LAB / "src/semantic_lab", LAB / "tools", LAB / "scripts")
                                      for p in sorted(base.rglob("*")) if p.is_file() and p.suffix in {".py", ".cs", ".csproj", ".json"}
                                      and not any(s in p.parts for s in ("bin", "obj", "__pycache__"))},
            "benchmark_input_sha256": {p.relative_to(ROOT).as_posix(): sha(p) for p in sorted((LAB / "fixtures/native_roundtrip").rglob("*"))
                                       if p.is_file()},
            "artifact_sha256": {p.relative_to(output).as_posix(): sha(p) for p in sorted(output.rglob("*"))
                                if p.is_file() and p.name != "manifest.json"}}


def render_html(report):
    """One self-contained, escaped, offline report generated from the JSON evidence."""
    esc = lambda value: html.escape(str(value))
    code = lambda value: "<pre>" + esc(json.dumps(value, indent=2, ensure_ascii=False, sort_keys=True)) + "</pre>"
    comparison = report.get("comparison", {})
    levels = [("1 · Model objects", comparison.get("level_1", "NOT_EVALUATED")),
              ("2 · Static definitions", comparison.get("level_2", "NOT_EVALUATED")),
              ("3 · Power BI business queries", "NOT_EXECUTED")]
    cards = "".join(f"<div class='card'><h3>{esc(label)}</h3><strong>{esc(status)}</strong></div>" for label, status in levels)
    paths = "".join(f"<tr><td>{esc(p['direction'])}</td><td>{esc(p['status'])}</td><td>{esc(p.get('error', ''))}</td></tr>" for p in report["conversion"])
    measure_rows = "".join(f"<tr><th>{esc(m['name'])}</th><td>{esc(m['classification'])}</td><td>{code(m['source'])}</td><td>{code(m['target'])}</td></tr>"
                           for m in report.get("coverage", {}).get("measures", []))
    changes = [row for row in comparison.get("rows", []) if row["classification"] not in {"PRESERVED", "NORMALIZED_EQUIVALENT"}]
    change_rows = "".join(f"<tr><td>{esc(r['path'])}</td><td>{esc(r['classification'])}</td><td>{code(r['source'])}</td><td>{code(r['target'])}</td></tr>" for r in changes)
    business = report.get("business", {})
    return f"""<!doctype html>
<html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Power BI roundtrip evidence</title><style>
body{{font:16px/1.55 system-ui,sans-serif;background:#f5f5f0;color:#172c35;margin:0}}main{{max-width:1200px;margin:auto;padding:32px}}
h1{{font-size:2.3rem;line-height:1.15}}h2{{margin-top:2.3em}}.cards{{display:flex;gap:16px;flex-wrap:wrap}}.card{{flex:1;min-width:220px;background:white;padding:16px;border-top:5px solid #b27318}}
.notice{{padding:18px;background:#fff1d8;border-left:5px solid #b27318}}table{{width:100%;border-collapse:collapse;background:white}}th,td{{padding:12px;text-align:left;vertical-align:top;border:1px solid #cdd4d5}}
pre{{white-space:pre-wrap;overflow-wrap:anywhere;font-size:.85rem;max-height:400px;overflow:auto}}a{{color:#075f85}}.scroll{{overflow-x:auto}}summary{{cursor:pointer;font-weight:600}}code{{overflow-wrap:anywhere}}
</style><main><p>SEMANTIC INTEROPERABILITY LAB · NATIVE POWER BI</p>
<h1>Did the model survive—and can we trust the numbers?</h1>
<p class="notice"><strong>{esc(report['decision'])}</strong><br>Conversion completion is not business acceptance. This run does not execute Power BI DAX. DuckDB oracle and deliberate mutation values are separately labelled.</p>
<div class="cards">{cards}</div>
<h2>Conversion overview</h2><p>Native project → Microsoft TOM → pinned Apache Ossie → returned Power BI model. Manual BIM preparation: zero.</p>
<table><tr><th>Stage</th><th>Execution</th><th>Diagnostic</th></tr>{paths}</table>
<h2>Business impact</h2><p>Compare the reviewed business answers with deliberately unsafe alternatives. These mutations are teaching probes, not observed converter outputs.</p>{_business_html(business)}
<h2>Original and reconstructed measures</h2><div class="scroll"><table><tr><th>Measure</th><th>Static status</th><th>Original</th><th>Returned</th></tr>{measure_rows}</table></div>
<h2>Metadata changes requiring review</h2><p>{len(changes)} compared properties or objects changed or disappeared. Text differences require review; they do not prove different DAX results.</p>
<div class="scroll"><table><tr><th>Path</th><th>Classification</th><th>Original</th><th>Returned</th></tr>{change_rows}</table></div>
<h2>Support and execution boundaries</h2>{code(report.get('diagnostics', []))}
<details><summary>Coverage, unsupported portability and unevaluated semantics</summary>{code(report.get('coverage', {}))}</details>
<details><summary>Complete business evidence</summary>{code(business)}</details>
<h2>Evidence and reproduction</h2><ul>{''.join(f'<li><a href="{esc(p)}">{esc(p)}</a></li>' for p in report['evidence'])}</ul>
<p>From the repository root, after setup:</p><pre>{esc(report['reproduction'])}</pre>
<p>Historical captures are separate. A prior six-value Desktop result does not establish execution of this fixture.</p>
</main></html>"""


def _business_html(business):
    esc = lambda x: html.escape(str(x))
    scenarios = business.get("scenarios", [])
    if isinstance(scenarios, dict):
        scenarios = list(scenarios.values())
    rows = []
    for scenario in scenarios:
        values = (scenario["business_question"],
                  f"{scenario['expected_numerical_result']} {scenario['unit']}",
                  f"SQL reference: {scenario['oracle']['actual']}; injected unsafe SQL: {scenario['unsafe_mutation']['actual']}",
                  scenario["acceptance"])
        rows.append("<tr>" + "".join("<td>" + esc(value) + "</td>" for value in values) + "</tr>")
    if not rows:
        return "<p>" + esc(business.get("reason", "Business benchmark not applicable to this model.")) + "</p>"
    return "<table><tr><th>Business question</th><th>Reviewed expectation</th><th>Executed oracle / mutation</th><th>Safe to accept?</th></tr>" + "".join(rows) + "</table>"


def evaluate(path, output=None):
    from .native_input import load_native, NativeInputError
    if output is None:
        scratch = ROOT / ".tmp/native-roundtrip"
        scratch.mkdir(parents=True, exist_ok=True)
        output = Path(tempfile.mkdtemp(prefix="run-", dir=scratch))
    else:
        output = Path(output).resolve()
        output.mkdir(parents=True, exist_ok=False)
    input_path = Path(path).resolve()
    try:
        replay_input = input_path.relative_to(ROOT).as_posix()
    except ValueError:
        replay_input = "PATH_TO_INPUT/" + input_path.name
    replay_argv = ["python", "labs/semantic_interop/scripts/run_native_roundtrip.py", replay_input, "--check"]
    import shlex
    replay = subprocess.list2cmdline(replay_argv) if os.name == "nt" else shlex.join(replay_argv)
    report = {"schema_version": 1, "experiment": "native-powerbi-roundtrip", "conversion": [], "diagnostics": [],
              "decision": "REVIEW_REQUIRED", "powerbi_runtime": "NOT_EXECUTED", "historical_results_included": False,
              "reproduction": replay, "reproduction_argv": replay_argv,
              "evidence": ["report.json", "manifest.json"]}
    source = target = document = None
    try:
        native = load_native(path)
        source = native.model
        report["ingestion"] = native.provenance
        report["diagnostics"].extend(native.diagnostics)
        write_json(output / "source.model.bim", source)
        report["evidence"].append("source.model.bim")
        report["conversion"].append({"direction": "Native input → TMSL", "status": "EXECUTED"})
    except (NativeInputError, OSError, ValueError) as exc:
        report["conversion"].append({"direction": "Native input → TMSL", "status": "FAILED", "error": str(exc)})
        report["decision"] = "INPUT_REJECTED"
    if source is not None:
        from ossie import OssieDocument
        from ossie_microsoft import convert_semantic_model_to_ossie, convert_ossie_to_semantic_model
        import yaml
        log, std = io.StringIO(), io.StringIO()
        handler = logging.StreamHandler(log)
        logger = logging.getLogger("ossie_microsoft")
        logger.addHandler(handler)
        try:
            for direction in ("Power BI → Ossie", "Ossie → Power BI"):
                caught = []
                try:
                    with warnings.catch_warnings(record=True) as caught, contextlib.redirect_stdout(std), contextlib.redirect_stderr(std):
                        warnings.simplefilter("always")
                        if direction == "Power BI → Ossie":
                            encoded = convert_semantic_model_to_ossie(source)
                            (output / "intermediate.ossie.yml").write_text(encoded, encoding="utf-8")
                            report["evidence"].append("intermediate.ossie.yml")
                            document = OssieDocument.model_validate(yaml.safe_load(encoded)).model_dump(mode="json", exclude_none=True)
                        else:
                            target = convert_ossie_to_semantic_model(encoded)
                            write_json(output / "returned.model.bim", target)
                            report["evidence"].append("returned.model.bim")
                    report["conversion"].append({"direction": direction, "status": "EXECUTED"})
                except Exception as exc:
                    report["conversion"].append({"direction": direction, "status": "FAILED", "error": str(exc)})
                    break
                finally:
                    report["diagnostics"].extend({"classification": "UNSUPPORTED", "stage": direction,
                                                  "category": w.category.__name__, "message": str(w.message)} for w in caught)
        finally:
            logger.removeHandler(handler)
            (output / "converter.log").write_text(log.getvalue() + std.getvalue(), encoding="utf-8")
            report["evidence"].append("converter.log")
        if target is not None:
            report["comparison"] = compare_models(source, target)
            from .native_input import validate_bim, write_tmdl
            report["tom_validation"] = {}
            for name, model in (("source", source), ("returned", target)):
                try:
                    report["tom_validation"][name] = validate_bim(model)
                except Exception as exc:
                    report["tom_validation"][name] = {"status": "NOT_EXECUTED", "reason": str(exc)}
            try:
                report["returned_tmdl"] = write_tmdl(target, output / "Returned.SemanticModel/definition")
                write_json(output / "Returned.SemanticModel/definition.pbism", {"version": "4.2", "settings": {}})
            except Exception as exc:
                report["returned_tmdl"] = {"status": "FAILED", "reason": str(exc)}
        report["coverage"] = semantic_coverage(source, target, document)
        from .business_roundtrip import evaluate_business_scenarios
        report["business"] = evaluate_business_scenarios(source, document, target, output)
        report["evidence"].append("business.json")
        if report.get("returned_tmdl", {}).get("valid") is True:
            shutil.copytree(LAB / "fixtures/native_roundtrip/BusinessRoundtrip.Report", output / "Returned.Report")
            write_json(output / "Returned.Report/definition.pbir", {
                "version": "4.0", "datasetReference": {"byPath": {"path": "../Returned.SemanticModel"}}})
            write_json(output / "Returned.pbip", {"version": "1.0", "artifacts": [{"report": {"path": "Returned.Report"}}]})
            report["evidence"].append("Returned.pbip")
            report["diagnostics"].append({"code": "AUTHORED_EMPTY_REPORT_SHELL", "status": "NOT_EVALUATED",
                "message": "Returned.pbip has a new empty report shell for opening the returned semantic model. Original report visuals are not converted."})
    completed = target is not None and (output / "returned.model.bim").is_file() and len(report["conversion"]) == 3 and all(
        p["status"] == "EXECUTED" for p in report["conversion"])
    report["checks"] = {
        "input_loaded": source is not None,
        "both_conversion_legs_completed": completed,
        "no_static_changes": bool(report.get("comparison", {}).get("normalized_document_equal")),
        "runtime_claims_bounded": report["powerbi_runtime"] == "NOT_EXECUTED",
        "business_controls_passed": report.get("business", {}).get("status") in {"ORACLE_AND_MUTATION_CHECKS_PASS", "NOT_APPLICABLE"},
        "tom_structurally_valid": all(report.get("tom_validation", {}).get(n, {}).get("valid") is True for n in ("source", "returned")),
        "returned_tmdl_written": report.get("returned_tmdl", {}).get("valid") is True,
    }
    report["harness_passed"] = all(report["checks"].values())
    report["business_acceptance"] = "NOT_ESTABLISHED"
    if source is not None and not completed:
        report["decision"] = "CONVERSION_FAILED"
    write_json(output / "report.json", report)
    (output / "report.html").write_text(render_html(report), encoding="utf-8")
    write_json(output / "manifest.json", provenance(output))
    return output, report


def main(argv=None):
    parser = argparse.ArgumentParser(description="Evaluate a native PBIP/TMDL or BIM model; never equates conversion with business acceptance.")
    parser.add_argument("input", nargs="?", type=Path, default=LAB / "fixtures/native_roundtrip/BusinessRoundtrip.pbip")
    parser.add_argument("--output", type=Path, help="New output folder; existing paths are refused")
    parser.add_argument("--check", action="store_true", help="Fail on ingestion/conversion failure or static metadata changes; does not certify runtime equivalence")
    args = parser.parse_args(argv)
    try:
        output, report = evaluate(args.input, args.output)
    except (FileExistsError, OSError) as exc:
        parser.exit(2, f"Cannot create evidence: {exc}\nChoose a new --output directory.\n")
    print(json.dumps({"output": str(output), "report": str(output / "report.html"),
                      "decision": report["decision"], "checks": report["checks"],
                      "errors": [stage["error"] for stage in report["conversion"] if "error" in stage],
                      "powerbi_runtime": report["powerbi_runtime"], "business_acceptance": report["business_acceptance"]}, indent=2))
    failed = not report["checks"]["both_conversion_legs_completed"]
    return 1 if failed or (args.check and not report["harness_passed"]) else 0


if __name__ == "__main__":
    raise SystemExit(main())
