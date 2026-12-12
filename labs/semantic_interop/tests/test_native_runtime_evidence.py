"""Actual captured DAX evidence is independently checked, including negative probes."""
import importlib.util
import json
from pathlib import Path
import shutil

from semantic_lab.fixtures import LAB


def verifier():
    spec = importlib.util.spec_from_file_location('native_runtime_verifier', LAB / 'scripts/verify_native_runtime.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.verify


def test_retained_actual_dax_evidence_matches_reviewed_values():
    result = verifier()(LAB / 'results/native-roundtrip-runtime-v1')
    assert result['passed']
    assert result['business_values_per_model'] == 20


def test_changed_executed_result_cannot_pass(tmp_path):
    shutil.copytree(LAB / 'results/native-roundtrip-runtime-v1', tmp_path, dirs_exist_ok=True)
    path = tmp_path / 'returned-execution.json'
    payload = json.loads(path.read_text())
    next(q for q in payload['queries'] if q['name'] == 'business_1')['rows'][0]['[Paid Revenue]'] = 1890
    path.write_text(json.dumps(payload))
    result = verifier()(tmp_path)
    assert not result['passed']
    assert not result['checks']['returned_headlines_match']
    assert not result['checks']['source_target_business_rows_identical']
