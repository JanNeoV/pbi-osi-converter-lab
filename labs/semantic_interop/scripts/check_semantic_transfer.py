# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = ["duckdb==1.5.6", "PyYAML==6.0.3", "sqlglot==30.23.0"]
# ///
"""Run from a checkout with the full lab or just DuckDB, PyYAML and SQLGlot."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from semantic_lab.transfer_checks import main

if __name__ == "__main__":
    raise SystemExit(main())
