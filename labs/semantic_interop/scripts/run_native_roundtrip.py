"""Use the existing locked lab environment from any ordinary Python shell."""
import os
from pathlib import Path
import subprocess
import sys

if __name__ == "__main__":
    root = Path(__file__).resolve().parents[3]
    environment = root / ".tmp/semantic-lab-venv"
    executable = environment / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if Path(sys.prefix).resolve() != environment.resolve():
        if not executable.is_file():
            raise SystemExit("Install the locked environment first: python labs/semantic_interop/scripts/setup.py")
        raise SystemExit(subprocess.call([str(executable), str(Path(__file__).resolve()), *sys.argv[1:]], cwd=root))
    from semantic_lab.native_roundtrip import main
    raise SystemExit(main())
