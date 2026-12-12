"""Execute deterministic native integration and verify report/evidence agreement."""
import hashlib
import json
from pathlib import Path
import tempfile

from semantic_lab.fixtures import ROOT, LAB
from semantic_lab.integrations import write_json
from semantic_lab.native_roundtrip import evaluate, render_html


def main():
    scratch = ROOT / ".tmp/native-check"
    scratch.mkdir(parents=True, exist_ok=True)
    base = Path(tempfile.mkdtemp(prefix="run-", dir=scratch))
    fixture = LAB / "fixtures/native_roundtrip/BusinessRoundtrip.pbip"
    captures = [evaluate(fixture, base / name) for name in ("first", "second")]
    checks = {"harness_passed": all(r["harness_passed"] for _, r in captures),
              "reports_identical": captures[0][1] == captures[1][1],
              "no_business_acceptance_inferred": all(r["business_acceptance"] == "NOT_ESTABLISHED" for _, r in captures),
              "four_unsafe_mutations_detected": all(r["business"]["summary"]["detected_unsafe_mutations"] == 4 for _, r in captures)}
    artifact_sets = []
    for i, (output, report) in enumerate(captures):
        saved_report = json.loads((output / "report.json").read_text(encoding="utf-8"))
        checks[f"html_matches_json_{i}"] = (output / "report.html").read_text(encoding="utf-8") == render_html(saved_report)
        manifest = json.loads((output / "manifest.json").read_text())
        checks[f"hashes_valid_{i}"] = all(hashlib.sha256((output / p).read_bytes()).hexdigest() == expected
                                             for p, expected in manifest["artifact_sha256"].items())
        checks[f"links_exist_{i}"] = all((output / p).is_file() for p in report["evidence"])
        artifact_sets.append(manifest["artifact_sha256"])
    checks["all_artifacts_deterministic"] = artifact_sets[0] == artifact_sets[1]
    result = {"checks": checks, "passed": all(checks.values()), "execution": "EXECUTED",
              "scope": "Offline native integration; DAX runtime NOT_EXECUTED"}
    write_json(base / "validation.json", result)
    print(json.dumps({"output": str(base), **result}, indent=2))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
