"""Native discovery regressions and real (never mocked) Microsoft TOM integration."""
import json
import os
from pathlib import Path
import shutil

import pytest

from semantic_lab.fixtures import FIXTURES, ROOT
from semantic_lab.native_input import NativeInputError, load_native, validate_bim, write_tmdl

FIXTURE = FIXTURES / "native_roundtrip"
TOM_READY = (Path(os.environ.get("SEMANTIC_LAB_NATIVE_CACHE", ROOT / ".tmp/native-tom")) / "setup.json").is_file()
tom = pytest.mark.skipif(not TOM_READY, reason="Run python labs/semantic_interop/scripts/setup_native.py for real TOM integration")


def dump(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")


def project(tmp_path):
    shutil.copytree(FIXTURE, tmp_path, dirs_exist_ok=True)
    return tmp_path / "BusinessRoundtrip.pbip"


def test_bim_compatibility_preserves_unknown_metadata(tmp_path):
    # JSON ingestion is intentionally lossless and does not claim TOM validation.
    document = {"name": "x", "model": {"tables": [], "future_property": {"keep": True}}}
    source = tmp_path / "model.bim"
    dump(source, document)
    result = load_native(source)
    assert result.model == document
    assert result.provenance["serializer"]["schema_validation"] == "NOT_EVALUATED"
    assert json.loads(result.write_bim(tmp_path / "output/model.bim").read_text()) == document


@pytest.mark.parametrize("model", [
    {"tables": "bad"}, {"tables": [None]}, {"tables": [{"name": []}]},
    {"tables": [{"name": ""}]}, {"tables": [{"name": "Sales"}, {"name": "sales"}]},
    {"tables": [{"name": "Sales", "columns": {}}]},
    {"tables": [{"name": "Sales", "measures": ["bad"]}]},
    {"tables": [{"name": "Sales", "measures": [{"name": "Total"}, {"name": "Total"}]}]},
    {"tables": [{"name": "Sales", "partitions": [{"name": "Sales", "source": []}]}]},
    {"relationships": "bad"}, {"relationships": [{"name": None}]},
])
def test_malformed_bim_collections_fail_before_conversion(tmp_path, model):
    source = tmp_path / "model.bim"
    dump(source, {"name": "Invalid", "model": model})
    with pytest.raises(NativeInputError, match="INVALID_BIM"):
        load_native(source)


@pytest.mark.parametrize("name,content,code", [
    ("bad.bim", "[]", "INVALID_JSON"),
    ("bad.bim", "{", "INVALID_JSON"),
    ("bad.bim", '{"report":{}}', "INVALID_BIM"),
    ("report.pbix", "binary", "UNSUPPORTED_INPUT"),
])
def test_invalid_input(tmp_path, name, content, code):
    path = tmp_path / name
    path.write_text(content)
    with pytest.raises(NativeInputError, match=code):
        load_native(path)


def test_missing_path(tmp_path):
    with pytest.raises(NativeInputError, match="INPUT_NOT_FOUND"):
        load_native(tmp_path / "missing")


def test_ambiguous_project_root(tmp_path):
    dump(tmp_path / "one.pbip", {})
    dump(tmp_path / "two.pbip", {})
    with pytest.raises(NativeInputError, match="AMBIGUOUS_PROJECT"):
        load_native(tmp_path)


def test_ambiguous_models(tmp_path):
    (tmp_path / "one.SemanticModel").mkdir()
    (tmp_path / "two.SemanticModel").mkdir()
    with pytest.raises(NativeInputError, match="AMBIGUOUS_MODEL"):
        load_native(tmp_path)


def test_dual_representation(tmp_path):
    (tmp_path / "definition").mkdir()
    dump(tmp_path / "model.bim", {"model": {}})
    with pytest.raises(NativeInputError, match="AMBIGUOUS_FORMAT"):
        load_native(tmp_path)


def test_direct_definition_folder_cannot_hide_second_representation(tmp_path):
    (tmp_path / "model.tmdl").write_text("model Model\n")
    dump(tmp_path / "model.bim", {"model": {}})
    with pytest.raises(NativeInputError, match="AMBIGUOUS_FORMAT"):
        load_native(tmp_path)


@pytest.mark.parametrize("file,version", [("BusinessRoundtrip.pbip", "99.0"),
    ("BusinessRoundtrip.Report/definition.pbir", "99.0"),
    ("BusinessRoundtrip.SemanticModel/definition.pbism", "99.0"),
    ("BusinessRoundtrip.SemanticModel/definition.pbism", "1.0")])
def test_unsupported_versions(tmp_path, file, version):
    pbip = project(tmp_path)
    changed = tmp_path / file
    payload = json.loads(changed.read_text())
    payload["version"] = version
    dump(changed, payload)
    with pytest.raises(NativeInputError, match="UNSUPPORTED_VERSION"):
        load_native(pbip)


def test_remote_model_no_sibling_fallback(tmp_path):
    pbip = project(tmp_path)
    dump(tmp_path / "BusinessRoundtrip.Report/definition.pbir",
         {"version": "4.0", "datasetReference": {"byConnection": {"connectionString": "remote"}}})
    with pytest.raises(NativeInputError, match="REMOTE_MODEL"):
        load_native(pbip)


def test_two_report_artifacts_do_not_pick_first(tmp_path):
    pbip = project(tmp_path)
    second = tmp_path / "Second.SemanticModel"
    second.mkdir()
    dump(tmp_path / "Second.Report/definition.pbir", {"version": "4.0", "datasetReference": {"byPath": {"path": "../Second.SemanticModel"}}})
    payload = json.loads(pbip.read_text())
    payload["artifacts"].append({"report": {"path": "Second.Report"}})
    dump(pbip, payload)
    with pytest.raises(NativeInputError, match="AMBIGUOUS_MODEL"):
        load_native(pbip)


def test_unknown_project_field(tmp_path):
    pbip = project(tmp_path)
    payload = json.loads(pbip.read_text())
    payload["future_binding"] = "other"
    dump(pbip, payload)
    with pytest.raises(NativeInputError, match="UNSUPPORTED_PROJECT_FIELD"):
        load_native(pbip)


def test_unknown_definition_file(tmp_path):
    pbip = project(tmp_path)
    (tmp_path / "BusinessRoundtrip.SemanticModel/definition/unknown.semantic").write_text("future metadata")
    with pytest.raises(NativeInputError, match="UNSUPPORTED_DEFINITION_FILE"):
        load_native(pbip)


def test_missing_serializer_is_actionable(tmp_path, monkeypatch):
    monkeypatch.setenv("SEMANTIC_LAB_NATIVE_CACHE", str(tmp_path / "missing"))
    with pytest.raises(NativeInputError, match="setup_native.py"):
        load_native(FIXTURE)


@tom
@pytest.mark.parametrize("suffix", ["", "BusinessRoundtrip.pbip", "BusinessRoundtrip.SemanticModel", "BusinessRoundtrip.SemanticModel/definition"])
def test_real_tom_ingests_supported_paths(suffix):
    result = load_native(FIXTURE / suffix)
    assert result.provenance["format"] == "TMDL"
    assert result.provenance["manual_bim_preprocessing"] is False
    assert result.provenance["serializer"]["package_version"] == "19.118.3"
    assert {t["name"] for t in result.model["model"]["tables"]} == {"Sessions", "Orders", "Sales Channel", "Date"}
    measures = {m["name"]: m for t in result.model["model"]["tables"] for m in t.get("measures", [])}
    assert "USERELATIONSHIP" in str(measures["Paid Revenue By Order Date"]["expression"])
    assert any(not r.get("isActive", True) for r in result.model["model"]["relationships"])
    assert validate_bim(result.model)["valid"]


@tom
def test_real_tom_output_roundtrip_and_provenance(tmp_path):
    original = load_native(FIXTURE)
    definition = tmp_path / "Generated.SemanticModel/definition"
    assert write_tmdl(original.model, definition)["valid"]
    reconstructed = load_native(definition)
    assert reconstructed.model == original.model
    assert load_native(FIXTURE).provenance == original.provenance


@tom
def test_real_tom_unknown_construct_rejected(tmp_path):
    pbip = project(tmp_path)
    table = tmp_path / "BusinessRoundtrip.SemanticModel/definition/tables/Orders.tmdl"
    table.write_text(table.read_text() + "\n\tfutureUnknownProperty: must_not_disappear\n")
    with pytest.raises(NativeInputError, match="INVALID_METADATA"):
        load_native(pbip)


@tom
def test_real_tom_unresolved_semantic_relationship_rejected(tmp_path):
    pbip = project(tmp_path)
    model = tmp_path / "BusinessRoundtrip.SemanticModel/definition/relationships.tmdl"
    model.write_text(model.read_text().replace("toColumn: Sessions.session_id", "toColumn: MissingTable.session_id"))
    with pytest.raises(NativeInputError, match="INVALID_METADATA"):
        load_native(pbip)


@tom
def test_official_tom_ordering_hints_are_explicitly_outside_semantic_objects(tmp_path):
    pbip = project(tmp_path)
    model = tmp_path / "BusinessRoundtrip.SemanticModel/definition/model.tmdl"
    model.write_text(model.read_text() + "\nref table MissingTable\n")
    result = load_native(pbip)
    assert "MissingTable" not in {t["name"] for t in result.model["model"]["tables"]}
    assert any(d["code"] == "TMDL_ORDERING_REFERENCES" and d["status"] == "NOT_EVALUATED" for d in result.diagnostics)


def test_cyclic_project_reference_is_actionable(tmp_path):
    pbip = project(tmp_path)
    dump(tmp_path / "BusinessRoundtrip.Report/definition.pbir", {"version": "4.0", "datasetReference": {"byPath": {"path": ".."}}})
    with pytest.raises(NativeInputError, match="CYCLIC_REFERENCE"):
        load_native(pbip)


@pytest.mark.parametrize("version", [None, [], {}, 4.2])
def test_invalid_version_type_is_actionable(tmp_path, version):
    pbip = project(tmp_path)
    payload = json.loads(pbip.read_text())
    payload["version"] = version
    dump(pbip, payload)
    with pytest.raises(NativeInputError, match="UNSUPPORTED_VERSION"):
        load_native(pbip)


@tom
def test_entire_tmdl_folder_is_consumed_including_arbitrary_document_names(tmp_path):
    pbip = project(tmp_path)
    extra = tmp_path / "BusinessRoundtrip.SemanticModel/definition/custom/extra.tmdl"
    extra.parent.mkdir()
    extra.write_text("table 'Extra Table'\n\tcolumn 'Gross Value'\n\t\tdataType: int64\n\t\tsourceColumn: value\n")
    result = load_native(pbip)
    assert "Extra Table" in {t["name"] for t in result.model["model"]["tables"]}
    assert any(record["path"].endswith("custom/extra.tmdl") for record in result.provenance["files"])


@tom
def test_quoted_names_multiline_dax_and_cultures_survive_official_serializer(tmp_path):
    document = {"name": "Quoted", "compatibilityLevel": 1601, "model": {
        "culture": "en-US", "tables": [{"name": "O'Brien Sales", "columns": [{
            "name": "Gross Value", "dataType": "decimal", "sourceColumn": "Value"}],
            "measures": [{"name": "Gross / Sales", "expression": [
                'VAR label = "a  b"', "RETURN SUM('O''Brien Sales'[Gross Value])"],
                "description": "Two lines\nretained"}]}], "cultures": [{"name": "de-DE"}]}}
    definition = tmp_path / "definition"
    write_tmdl(document, definition)
    loaded = load_native(definition)
    table = loaded.model["model"]["tables"][0]
    assert table["name"] == "O'Brien Sales"
    measure = table["measures"][0]
    expression = measure["expression"]
    expression = "\n".join(expression) if isinstance(expression, list) else expression
    assert expression == 'VAR label = "a  b"\nRETURN SUM(\'O\'\'Brien Sales\'[Gross Value])'
    assert measure["description"] in ("Two lines\nretained", ["Two lines", "retained"])
    assert loaded.model["model"]["cultures"] == [{"name": "de-DE"}]
    assert any(r["path"].endswith("cultures/de-DE.tmdl") for r in loaded.provenance["files"])


@tom
@pytest.mark.parametrize("field,code", [("artifact_sha256", "SERIALIZER_INTEGRITY"), ("source_sha256", "SERIALIZER_STALE")])
def test_serializer_dependencies_and_source_are_bound_to_setup(tmp_path, monkeypatch, field, code):
    cache = Path(os.environ.get("SEMANTIC_LAB_NATIVE_CACHE", ROOT / ".tmp/native-tom"))
    config = json.loads((cache / "setup.json").read_text())
    relative = "Microsoft.AnalysisServices.Tabular.dll" if field == "artifact_sha256" else "Program.cs"
    config[field] = {relative: "0" * 64}
    dump(tmp_path / "setup.json", config)
    monkeypatch.setenv("SEMANTIC_LAB_NATIVE_CACHE", str(tmp_path))
    with pytest.raises(NativeInputError, match=code):
        load_native(FIXTURE)


@tom
def test_real_tom_unknown_bim_property_rejected():
    with pytest.raises(NativeInputError, match="INVALID_METADATA"):
        validate_bim({"name": "Invalid", "compatibilityLevel": 1601, "model": {"futureUnknownProperty": True}})
