"""Static evidence can reject unsafe changes but cannot certify DAX execution."""
from copy import deepcopy
import hashlib
import json

import pytest

from semantic_lab.fixtures import LAB
from semantic_lab.roundtrip_compare import compare_models, normalized, semantic_coverage
from semantic_lab.native_roundtrip import evaluate, render_html, main


def model():
    return {"name": "Probe", "model": {"tables": [{"name": "Sales", "columns": [
        {"name": "Amount", "dataType": "decimal"}], "measures": [
        {"name": "Revenue", "expression": "SUM(Sales[Amount])"}]}],
        "relationships": [{"name": "OrderDate", "isActive": False, "crossFilteringBehavior": "oneDirection"}],
        "futureProperty": {"unknown": "business rule"}}}


def test_whole_model_unknown_metadata_and_relationship_losses_are_visible():
    source, target = model(), model()
    del target["model"]["futureProperty"]
    target["model"]["relationships"][0]["isActive"] = True
    target["model"]["tables"][0]["columns"][0]["dataType"] = "double"
    result = compare_models(source, target)
    assert result["level_1"] == "PRESERVED"
    assert result["level_2"] == "REVIEW_REQUIRED"
    assert result["level_3"] == "NOT_EXECUTED"
    assert {r["path"] for r in result["rows"] if r["classification"] == "LOST"} == {"/model/futureProperty"}
    assert result["classification_counts"]["CHANGED"] == 2


def test_only_legal_representation_normalization_is_equivalent():
    source, target = model(), model()
    source["model"]["tables"][0]["measures"][0]["expression"] = "SUM(\nSales[Amount])"
    target["model"]["tables"][0]["measures"][0]["expression"] = ["SUM(", "Sales[Amount])"]
    result = compare_models(source, target)
    assert result["normalized_document_equal"]
    assert result["classification_counts"]["NORMALIZED_EQUIVALENT"] == 1
    target["model"]["tables"][0]["measures"][0]["expression"] = "SUM( Sales[Amount])"
    assert compare_models(source, target)["level_2"] == "REVIEW_REQUIRED"


def test_qualified_measure_names_and_extra_target_objects():
    source, target = model(), model()
    target["model"]["tables"].append({"name": "Another", "measures": [{"name": "Revenue", "expression": "0"}]})
    result = compare_models(source, target)
    assert result["objects"]["measures"]["added"] == ["Another[Revenue]"]
    assert result["level_1"] == "CHANGED"


def test_unknown_fields_and_dependencies_do_not_imply_runtime_support():
    source = model()
    report = semantic_coverage(source, source, {})
    assert report["platform_metadata"]["classification"] == "UNKNOWN"
    assert report["portability"]["classification"] == "UNSUPPORTED"
    assert report["measure_dependencies"]["Sales[Revenue]"]["classification"] == "NOT_EVALUATED"


def test_unknown_named_array_order_and_json_types_are_not_normalized():
    source, target = model(), model()
    source["model"]["orderedFuture"] = [{"name": "first"}, {"name": "second"}]
    target["model"]["orderedFuture"] = [{"name": "second"}, {"name": "first"}]
    assert not compare_models(source, target)["normalized_document_equal"]
    target = deepcopy(source)
    source["model"]["flag"] = True
    target["model"]["flag"] = 1
    assert not compare_models(source, target)["normalized_document_equal"]
    assert compare_models(source, target)["classification_counts"]["CHANGED"] == 1


def test_duplicate_inventory_counts_cannot_pass_structure():
    source, target = model(), model()
    target["model"]["tables"].append(deepcopy(target["model"]["tables"][0]))
    assert compare_models(source, target)["level_1"] == "CHANGED"


def test_invalid_input_still_produces_reviewable_report(tmp_path):
    output, report = evaluate(tmp_path / "missing.pbip", tmp_path / "evidence")
    assert report["decision"] == "INPUT_REJECTED"
    assert not report["harness_passed"]
    assert (output / "report.html").is_file()
    assert report["powerbi_runtime"] == "NOT_EXECUTED"
    manifest = json.loads((output / "manifest.json").read_text())
    for p, expected in manifest["artifact_sha256"].items():
        assert hashlib.sha256((output / p).read_bytes()).hexdigest() == expected
    with pytest.raises(FileExistsError):
        evaluate(tmp_path / "missing.pbip", output)


def test_cli_invalid_input_prints_actionable_error(tmp_path, capsys):
    assert main([str(tmp_path / "missing.pbip"), "--output", str(tmp_path / "report")]) == 1
    summary = json.loads(capsys.readouterr().out)
    assert "INPUT_NOT_FOUND" in summary["errors"][0]


def test_report_escapes_input_and_never_presents_runtime_success():
    report = {"decision": "REVIEW_REQUIRED", "conversion": [{"direction": "<script>alert(1)</script>", "status": "FAILED"}],
              "evidence": ["report.json"], "reproduction": "python -m semantic_lab evaluate"}
    result = render_html(report)
    assert "<script>" not in result
    assert "&lt;script&gt;" in result
    assert "NOT_EXECUTED" in result
    assert 'href="report.json"' in result


def test_bim_roundtrip_does_not_require_native_serializer(tmp_path, monkeypatch):
    # Official pinned converter path remains usable without .NET; TOM validation
    # can be unavailable without changing conversion or fabricating engine results.
    monkeypatch.setenv("SEMANTIC_LAB_NATIVE_CACHE", str(tmp_path / "missing-serializer"))
    source = tmp_path / "model.bim"
    source.write_text(json.dumps({"name": "Small", "compatibilityLevel": 1601, "model": {
        "tables": [{"name": "T", "columns": [{"name": "x", "dataType": "int64", "sourceColumn": "x"}],
                    "measures": [{"name": "Total", "expression": "SUM(T[x])"}]}]}}))
    output, report = evaluate(source, tmp_path / "output")
    assert report["checks"]["both_conversion_legs_completed"]
    assert report["business"]["status"] == "NOT_APPLICABLE"
    assert report["business_acceptance"] == "NOT_ESTABLISHED"
    assert all(p["status"] == "EXECUTED" for p in report["conversion"])
    saved_report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    assert (output / "report.html").read_text(encoding="utf-8") == render_html(saved_report)


def test_failed_converter_remains_failure_with_input_evidence(tmp_path, monkeypatch):
    import ossie_microsoft
    def fail(_):
        raise RuntimeError("deliberate converter failure")
    monkeypatch.setattr(ossie_microsoft, "convert_semantic_model_to_ossie", fail)
    source = tmp_path / "model.bim"
    source.write_text(json.dumps(model()))
    output, report = evaluate(source, tmp_path / "output")
    assert report["decision"] == "CONVERSION_FAILED"
    assert report["conversion"][-1]["error"] == "deliberate converter failure"
    assert (output / "source.model.bim").exists()
    assert not (output / "returned.model.bim").exists()
