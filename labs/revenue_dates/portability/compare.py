"""Compare the five controls on the two December revisions."""

import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent


def snapshot(folder, revision):
    files = {}
    for path in sorted(folder.rglob("*")):
        if path.is_file():
            payload = path.read_bytes()
            if path.name == "results.json":
                result = json.loads(payload)
                if result.pop("revision") != revision:
                    raise ValueError(f"Unexpected revision in {path}")
                payload = json.dumps(
                    result, sort_keys=True, separators=(",", ":")
                ).encode()
            files[path.relative_to(folder).as_posix()] = hashlib.sha256(
                payload
            ).hexdigest()
    if "results.json" not in files:
        raise ValueError("Missing summary")
    return files


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--second", type=Path, required=True)
    parser.add_argument("--first", type=Path, default=HERE / "captures")
    paths = parser.parse_args()
    base = "4a09b32d8176eefc0c19fdb59201ffcf9f204bf6"
    later = "d8d703a355535103dd0c48d8e458ef28d92b9ca0"
    left, right = snapshot(paths.first, base), snapshot(paths.second, later)
    mismatch = [
        name
        for name in sorted(left.keys() | right.keys())
        if left.get(name) != right.get(name)
    ]
    if mismatch:
        raise ValueError(f"Different artifacts: {mismatch}")
    print(
        json.dumps(
            {
                "base": base,
                "recheck": later,
                "file_count": len(left),
                "comparison": "Exact bytes except results.json, where only revision was excluded before canonical JSON comparison.",
                "mismatches": mismatch,
                "sha256_of_sorted_file_hashes": hashlib.sha256(
                    json.dumps(left, sort_keys=True).encode()
                ).hexdigest(),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
