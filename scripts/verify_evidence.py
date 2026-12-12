"""Verify release extracts against their file seals and historical model bindings."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LAB = ROOT / "labs/semantic_interop"
RUNTIME = LAB / "results/native-roundtrip-runtime-v1"
FIXTURE = LAB / "fixtures/native_roundtrip"


def verify(path, expected):
    observed = hashlib.sha256(path.read_bytes()).hexdigest()
    if observed != expected:
        raise SystemExit(f"SHA-256 mismatch for {path.relative_to(ROOT)}")


def main():
    files = json.loads((ROOT / "evidence/sha256.json").read_text())
    for path, digest in files.items():
        verify(ROOT / path, digest)
    manifest = json.loads((RUNTIME / "manifest.json").read_text())
    for path, digest in manifest["artifact_sha256"].items():
        verify(RUNTIME / path, digest)
    custody = json.loads((RUNTIME / "model-custody.json").read_text())
    for path, digest in custody["source_input_sha256"].items():
        verify(FIXTURE / "BusinessRoundtrip.SemanticModel" / path, digest)
    verify(LAB / "results/native-roundtrip-v2/returned.model.bim", custody["returned_input_sha256"]["model.bim"])
    verify(FIXTURE / "BusinessRoundtrip.SemanticModel/definition.pbism", custody["returned_input_sha256"]["definition.pbism"])
    for variant in ("source", "returned"):
        capture = json.loads((RUNTIME / f"{variant}-execution.json").read_text(encoding="utf-8-sig"))
        verify(FIXTURE / "validate.dax", capture["query_pack_sha256"])
    print(f"Verified {len(files)} release files and historical model and DAX query hashes.")


if __name__ == "__main__":
    main()
