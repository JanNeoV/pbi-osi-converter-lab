"""Install the offline TOM helper; network is used only during this explicit setup.

Downloads a private, SHA-512 verified .NET SDK if no SDK is available. No admin
rights or Power BI Desktop required. Existing global installations are unchanged.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tarfile
import urllib.request
import zipfile

SDK_VERSION = "8.0.427"
LAB = Path(__file__).resolve().parents[1]
ROOT = LAB.parents[1]


def setup(cache: Path, dotnet: str | None = None):
    cache = cache.resolve()
    cache.mkdir(parents=True, exist_ok=True)
    dotnet = dotnet or shutil.which("dotnet")
    acquisition = {"sdk_version": SDK_VERSION, "source": "existing SDK"}
    if not dotnet:
        system = {"Windows": "win", "Darwin": "osx", "Linux": "linux"}.get(platform.system())
        arch = {"AMD64": "x64", "x86_64": "x64", "arm64": "arm64", "aarch64": "arm64"}.get(platform.machine())
        if not system or not arch:
            raise SystemExit("Install the .NET 8 SDK for your platform, then rerun with --dotnet PATH.")
        suffix = ".zip" if system == "win" else ".tar.gz"
        runtime = cache / "dotnet"
        executable = runtime / ("dotnet.exe" if system == "win" else "dotnet")
        if not executable.exists():
            metadata_url = "https://builds.dotnet.microsoft.com/dotnet/release-metadata/8.0/releases.json"
            with urllib.request.urlopen(metadata_url, timeout=60) as response:
                releases = json.load(response)
            sdk = next(sdk for release in releases["releases"] for sdk in release["sdks"]
                       if sdk["version"] == SDK_VERSION)
            asset = next(f for f in sdk["files"] if f["rid"] == f"{system}-{arch}" and f["name"].endswith(suffix))
            archive = cache / ("sdk" + suffix)
            print(f"Downloading .NET SDK {SDK_VERSION} ({system}-{arch})", flush=True)
            urllib.request.urlretrieve(asset["url"], archive)
            if hashlib.sha512(archive.read_bytes()).hexdigest() != asset["hash"].lower():
                raise SystemExit("SDK SHA-512 mismatch; refusing to extract.")
            runtime.mkdir(exist_ok=True)
            if suffix == ".zip":
                with zipfile.ZipFile(archive) as bundle:
                    bundle.extractall(runtime)
            else:
                with tarfile.open(archive) as bundle:
                    bundle.extractall(runtime, filter="data")
            archive.unlink()
            acquisition = {"sdk_version": SDK_VERSION, "url": asset["url"], "sha512": asset["hash"]}
        dotnet = str(executable)
    dotnet = str(Path(dotnet).resolve())
    project = LAB / "src/semantic_lab/tom_helper/SemanticLab.Tom.csproj"
    output = cache / "helper"
    env = dict(os.environ, DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1",
               DOTNET_SKIP_FIRST_TIME_EXPERIENCE="1")
    subprocess.run([dotnet, "publish", str(project), "-c", "Release", "-o", str(output),
                    "--nologo", "-p:RestoreLockedMode=true",
                    f"-p:BaseIntermediateOutputPath={cache / 'obj'}{os.sep}",
                    f"-p:BaseOutputPath={cache / 'bin'}{os.sep}"], check=True, env=env)
    manifest = {
        "command": [dotnet, str(output / "SemanticLab.Tom.dll")],
        "sdk_version": subprocess.check_output([dotnet, "--version"], text=True).strip(),
        "package": "Microsoft.AnalysisServices", "package_version": "19.118.3",
        "acquisition": acquisition,
        "helper_sha256": hashlib.sha256((output / "SemanticLab.Tom.dll").read_bytes()).hexdigest(),
        "artifact_sha256": {p.relative_to(output).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                            for p in sorted(output.rglob("*")) if p.is_file()},
        "source_sha256": {p.name: hashlib.sha256(p.read_bytes()).hexdigest()
                          for p in sorted(project.parent.iterdir()) if p.is_file() and p.suffix in {".cs", ".csproj", ".json"}},
    }
    (cache / "setup.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    print(f"Native ingestion ready: {cache / 'setup.json'}")
    return manifest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / ".tmp/native-tom")
    parser.add_argument("--dotnet", help="Existing .NET 8+ SDK dotnet executable")
    args = parser.parse_args()
    setup(args.cache, args.dotnet)
