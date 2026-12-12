"""Bounded oracle tests; these do not run a DAX engine."""
import copy
import json
import shutil

import pytest

from semantic_lab.business_roundtrip import NATIVE_FIXTURE, evaluate_business_scenarios, fixture_identity


def reviewed_bim():
    """Construct exact reviewed definitions to isolate the business evidence layer."""
    contract = json.loads((NATIVE_FIXTURE / "contract.json").read_text(encoding="utf-8"))
    tables = []
    for name, expression in contract["partition_expressions"].items():
        tables.append({"name": name, "columns": [{"name": cn, "sourceColumn": cn, "dataType": dt} for cn, dt in contract["columns"][name].items()],
                       "partitions": [{"name": name, "mode": "import", "source": {"type": "m", "expression": expression}}],
                       "measures": [{"name": mn, "expression": ex} for mn, ex in contract["measures"].items()] if name == "Sessions" else []})
    return {"model": {"tables": tables, "relationships": contract["relationships"]}}


def test_reviewed_numbers_and_deliberate_unsafe_cases(tmp_path):
    source = reviewed_bim()
    report = evaluate_business_scenarios(source, {}, source, tmp_path)
    assert report["status"] == "ORACLE_AND_MUTATION_CHECKS_PASS"
    assert report["summary"] == {"scenario_count": 4, "detected_unsafe_mutations": 4, "source_target_DAX_comparisons_executed": 0}
    rows = {r["id"]: r for r in report["scenarios"]}
    assert rows["conversion_rate"]["oracle"]["actual"] == 0.4
    assert rows["conversion_rate"]["unsafe_mutation"]["actual"] == 0.375
    assert rows["revenue"]["oracle"]["actual"] == 390
    assert rows["revenue"]["unsafe_mutation"]["actual"] == 1890
    assert rows["revenue"]["reviewed_definition_change"]["actual"] == 440
    assert rows["date_role"]["oracle"]["actual"] == 190
    assert rows["date_role"]["unsafe_mutation"]["actual"] == 270
    assert rows["filter_context"]["oracle"]["actual"] == pytest.approx(300 / 390)
    assert rows["filter_context"]["unsafe_mutation"]["actual"] == 1
    assert all(r["acceptance"] == "REQUIRES_RUNTIME_VALIDATION" for r in rows.values())
    assert all(r["actual_target_DAX_result"] is None and not r["safe_to_accept"] for r in rows.values())
    assert all(c["actual"] is None for c in report["controls"])
    assert (tmp_path / "business.json").is_file()
    assert len(list(tmp_path.glob("*.sql"))) == 11


@pytest.mark.parametrize("mutation", ["measure", "partition", "relationship", "datatype", "roles", "source_column", "duplicate_table", "duplicate_column", "duplicate_measure", "measure_home"])
def test_unknown_or_modified_source_never_receives_fixture_numbers(mutation):
    source = reviewed_bim()
    if mutation == "measure":
        source["model"]["tables"][0]["measures"][0]["expression"] = "42"
    elif mutation == "partition":
        source["model"]["tables"][0]["partitions"][0]["source"]["expression"] += " changed"
    elif mutation == "relationship":
        source["model"]["relationships"][0]["crossFilteringBehavior"] = "bothDirections"
    elif mutation == "datatype":
        source["model"]["tables"][0]["columns"][0]["dataType"] = "string"
    elif mutation == "roles":
        source["model"]["roles"] = [{"name": "Restricted"}]
    elif mutation == "source_column":
        source["model"]["tables"][0]["columns"][0]["sourceColumn"] = "different"
    elif mutation == "duplicate_table":
        source["model"]["tables"].append(copy.deepcopy(source["model"]["tables"][0]))
    elif mutation == "duplicate_column":
        source["model"]["tables"][0]["columns"].append(copy.deepcopy(source["model"]["tables"][0]["columns"][0]))
    elif mutation == "duplicate_measure":
        source["model"]["tables"][0]["measures"].append(copy.deepcopy(source["model"]["tables"][0]["measures"][0]))
    else:
        source["model"]["tables"][1]["measures"].append(source["model"]["tables"][0]["measures"].pop())
    report = evaluate_business_scenarios(source, {}, source)
    assert report["status"] == "NOT_APPLICABLE"
    assert report["scenarios"] == []
    assert report["safe_to_accept"] is False


def test_target_tampering_is_attached_to_actual_conversion_evidence():
    source = reviewed_bim()
    target = copy.deepcopy(source)
    measure = next(m for t in target["model"]["tables"] for m in t["measures"] if m["name"] == "Paid Revenue Share")
    measure["expression"] = "DIVIDE([Paid Revenue], [Paid Revenue])"
    ossie = {"metrics": [{"name": "Paid Revenue Share", "expression": {"dialects": [{"dialect": "DAX", "expression": measure["expression"]}]}}]}
    report = evaluate_business_scenarios(source, ossie, target)
    context = next(r for r in report["scenarios"] if r["id"] == "filter_context")
    assert context["acceptance"] == "REJECT_STATIC_DIFFERENCES"
    assert context["semantic_differences"][0]["category"] == "CHANGED"
    assert context["intermediate_ossie"]["Paid Revenue Share"] == ossie["metrics"][0]
    assert context["target_definition"]["Paid Revenue Share"]["expression"] == measure["expression"]
    assert context["actual_target_DAX_result"] is None


def test_missing_target_cannot_be_accepted():
    report = evaluate_business_scenarios(reviewed_bim(), None, None)
    assert all(r["acceptance"] == "REJECT_STATIC_DIFFERENCES" for r in report["scenarios"])
    assert all(r["structural_differences"] for r in report["scenarios"])
    assert report["target_DAX_execution"] == "NOT_EXECUTED"


def test_identity_ignores_expression_layout_but_not_literal_contents():
    source = reviewed_bim()
    first = source["model"]["tables"][0]["measures"][0]
    first["expression"] = first["expression"].splitlines()
    assert fixture_identity(source)["status"] == "MATCH"
    source["model"]["tables"][0]["partitions"][0]["source"]["expression"] = source["model"]["tables"][0]["partitions"][0]["source"]["expression"].replace('"Direct"', '"Dir ect"')
    assert fixture_identity(source)["status"] == "NOT_APPLICABLE"


def test_identity_does_not_merge_split_identifiers():
    source = reviewed_bim()
    measure = next(m for t in source["model"]["tables"] for m in t["measures"] if m["name"] == "Conversion Rate")
    measure["expression"] = measure["expression"].replace("DIVIDE", "D I V I D E")
    assert fixture_identity(source)["status"] == "NOT_APPLICABLE"


def test_missing_source_receives_no_canned_results():
    report = evaluate_business_scenarios(None, None, None)
    assert report["status"] == "NOT_APPLICABLE"
    assert report["scenarios"] == []


def test_changed_target_data_is_rejected_even_with_identical_measure_text():
    source = reviewed_bim()
    target = copy.deepcopy(source)
    target["model"]["tables"][1]["partitions"][0]["source"]["expression"] += " changed"
    report = evaluate_business_scenarios(source, None, target)
    assert report["target_identity"]["status"] == "NOT_APPLICABLE"
    assert all(row["acceptance"] == "REJECT_STATIC_DIFFERENCES" for row in report["scenarios"])


def test_oracle_execution_is_deterministic_and_report_sql_matches_files(tmp_path):
    source = reviewed_bim()
    one = evaluate_business_scenarios(source, None, source, tmp_path / "one")
    two = evaluate_business_scenarios(source, None, source, tmp_path / "two")
    assert one == two
    for row in one["scenarios"]:
        for kind in ("oracle", "unsafe_mutation", "reviewed_definition_change"):
            if kind in row:
                assert (tmp_path / "one" / f"{row['id']}.{kind}.sql").read_text() == row[kind]["sql"] + "\n"


def test_native_fixture_has_report_assets_required_by_desktop():
    # A real Desktop attempt failed without version.json even though metadata
    # ingestion succeeded. Keep report-shell completeness as a separate gate.
    project = json.loads((NATIVE_FIXTURE / "BusinessRoundtrip.pbip").read_text())
    report_dir = NATIVE_FIXTURE / project["artifacts"][0]["report"]["path"]
    pbir = json.loads((report_dir / "definition.pbir").read_text())
    model_dir = report_dir / pbir["datasetReference"]["byPath"]["path"]
    assert (model_dir / "definition.pbism").is_file()
    version = json.loads((report_dir / "definition/version.json").read_text())
    assert version["version"] == "2.0.0"
    report = json.loads((report_dir / "definition/report.json").read_text())
    assert "themeCollection" in report
    pages = json.loads((report_dir / "definition/pages/pages.json").read_text())
    assert pages["activePageName"] in pages["pageOrder"]
    for page in pages["pageOrder"]:
        definition = json.loads((report_dir / "definition/pages" / page / "page.json").read_text())
        assert definition["name"] == page
        assert {"displayName", "displayOption", "height", "width"} <= definition.keys()


def test_corrupted_oracle_data_is_a_failure_not_an_inapplicable_user_model(tmp_path, monkeypatch):
    import semantic_lab.business_roundtrip as module
    source = reviewed_bim()
    fixture = tmp_path / "fixture"
    shutil.copytree(NATIVE_FIXTURE, fixture)
    (fixture / "data/orders.csv").write_text("changed oracle data")
    monkeypatch.setattr(module, "NATIVE_FIXTURE", fixture)
    report = evaluate_business_scenarios(source, None, source)
    assert report["status"] == "FIXTURE_INTEGRITY_FAILED"
    assert report["source_identity"]["fixture_integrity_valid"] is False
    assert report["scenarios"] == []
