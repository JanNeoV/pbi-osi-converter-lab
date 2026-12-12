"""Resolve native Power BI projects and load their complete metadata offline.

TMDL parsing belongs to Microsoft's pinned TOM library. This module resolves the
project shell, records provenance, and deliberately leaves semantic conversion to
the existing Ossie integration. No Desktop, credentials, or network at evaluation.
"""
from dataclasses import dataclass, field
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import subprocess
import tempfile
from typing import Any

from .fixtures import ROOT

SETUP_COMMAND = "python labs/semantic_interop/scripts/setup_native.py"
SUPPORTED_VERSIONS = {"pbip": {"1.0"}, "pbir": {"1.0", "4.0"}, "pbism": {"1.0", "4.0", "4.1", "4.2"}}


class NativeInputError(ValueError):
    """Actionable ingestion failure; code is stable for machine-readable reports."""

    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(f"{code}: {message}")


@dataclass
class NativeInput:
    model: dict[str, Any]
    provenance: dict[str, Any]
    diagnostics: list[dict[str, Any]] = field(default_factory=list)

    def write_bim(self, path: str | Path) -> Path:
        destination = Path(path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        destination.write_text(json.dumps(self.model, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        return destination


def _json(path: Path) -> dict:
    try:
        value = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise NativeInputError("INVALID_JSON", f"Cannot read {path.name}: {exc}") from exc
    if not isinstance(value, dict):
        raise NativeInputError("INVALID_JSON", f"{path.name} must contain a JSON object.")
    return value


def _validate_bim_shape(document: dict) -> None:
    """Protect known container contracts without stripping unknown metadata.

    This is deliberately not a substitute for TOM schema validation. BIM input
    stays available without .NET, but malformed collections must fail before the
    converter or comparison framework assumes they contain named objects.
    """
    model = document.get("model")
    if not isinstance(model, dict):
        raise NativeInputError("INVALID_BIM", "Expected a TMSL database object with a model object; XMLA commands and report JSON are not model.bim inputs.")

    def objects(parent: dict, key: str, location: str) -> list[dict]:
        values = parent.get(key, [])
        if not isinstance(values, list):
            raise NativeInputError("INVALID_BIM", f"{location}.{key} must be an array of named objects.")
        names = set()
        for index, item in enumerate(values):
            label = f"{location}.{key}[{index}]"
            if not isinstance(item, dict) or not isinstance(item.get("name"), str) or not item["name"].strip():
                raise NativeInputError("INVALID_BIM", f"{label} must be an object with a nonempty string name.")
            name = item["name"].casefold()
            if name in names:
                raise NativeInputError("INVALID_BIM", f"{location}.{key} contains duplicate name {item['name']!r}. Select distinct semantic identifiers.")
            names.add(name)
        return values

    for table in objects(model, "tables", "model"):
        location = f"model.tables[{table['name']!r}]"
        objects(table, "columns", location)
        objects(table, "measures", location)
        for partition in objects(table, "partitions", location):
            if "source" in partition and not isinstance(partition["source"], dict):
                raise NativeInputError("INVALID_BIM", f"{location}.partitions[{partition['name']!r}].source must be an object.")
    objects(model, "relationships", "model")


def _version(payload: dict, kind: str, path: Path):
    if not isinstance(payload.get("version"), str) or payload["version"] not in SUPPORTED_VERSIONS[kind]:
        raise NativeInputError("UNSUPPORTED_VERSION", f"{path.name} {kind.upper()} version {payload.get('version')!r} is unsupported. "
                               f"Supported: {', '.join(sorted(SUPPORTED_VERSIONS[kind]))}. Update the adapter for newer project formats.")


def _keys(payload: dict, allowed: set[str], path: Path):
    unknown = set(payload) - allowed
    if unknown:
        raise NativeInputError("UNSUPPORTED_PROJECT_FIELD", f"{path.name}: unknown fields {sorted(unknown)}. "
                               "Review the project format before loading; no field was silently ignored.")


def _reference(base: Path, value: Any, label: str) -> Path:
    if not isinstance(value, str) or not value.strip():
        raise NativeInputError("INVALID_REFERENCE", f"{label} must be a nonempty relative path.")
    if Path(value).is_absolute() or PureWindowsPath(value).is_absolute() or ":" in value or "\\" in value:
        raise NativeInputError("INVALID_REFERENCE", f"{label} must use a relative path and forward slashes.")
    target = (base / value).resolve()
    if not target.is_dir():
        raise NativeInputError("MISSING_REFERENCE", f"{label} points to missing directory {value!r}. Restore the referenced local folder.")
    return target


def _pbip(path: Path, files: list[Path]) -> Path:
    payload = _json(path)
    _version(payload, "pbip", path)
    _keys(payload, {"$schema", "version", "artifacts", "settings"}, path)
    artifacts = payload.get("artifacts")
    if not isinstance(artifacts, list) or not artifacts:
        raise NativeInputError("INVALID_PROJECT", "PBIP artifacts must be a nonempty array of report references.")
    files.append(path)
    models = set()
    for artifact in artifacts:
        if not isinstance(artifact, dict) or set(artifact) != {"report"} or not isinstance(artifact["report"], dict):
            raise NativeInputError("UNSUPPORTED_ARTIFACT", "Only PBIP report artifact references are supported.")
        report = artifact["report"]
        _keys(report, {"path"}, path)
        directory = _reference(path.parent, report.get("path"), "artifacts.report.path")
        pbir = directory / "definition.pbir"
        definition = _json(pbir)
        _version(definition, "pbir", pbir)
        _keys(definition, {"$schema", "version", "datasetReference"}, pbir)
        files.append(pbir)
        reference = definition.get("datasetReference")
        if not isinstance(reference, dict):
            raise NativeInputError("INVALID_REFERENCE", "definition.pbir has no datasetReference object.")
        if reference.get("byConnection") is not None:
            raise NativeInputError("REMOTE_MODEL", "This report uses datasetReference.byConnection. Offline ingestion needs the local .SemanticModel folder; remote credentials are not requested.")
        _keys(reference, {"byPath", "byConnection"}, pbir)
        by_path = reference.get("byPath")
        if not isinstance(by_path, dict):
            raise NativeInputError("INVALID_REFERENCE", "definition.pbir needs datasetReference.byPath.path.")
        _keys(by_path, {"path"}, pbir)
        models.add(_reference(directory, by_path.get("path"), "datasetReference.byPath.path"))
    if len(models) != 1:
        raise NativeInputError("AMBIGUOUS_MODEL", "PBIP references multiple semantic models. Supply the intended .SemanticModel directory explicitly.")
    return models.pop()


def _resolve(path: Path, files: list[Path], visited: frozenset[Path] = frozenset()) -> tuple[Path, str]:
    if path in visited:
        raise NativeInputError("CYCLIC_REFERENCE", "Project references lead back to an already visited path. Point definition.pbir at a local .SemanticModel directory.")
    visited = visited | {path}
    if not path.exists():
        raise NativeInputError("INPUT_NOT_FOUND", f"Input does not exist: {path}")
    if path.is_file():
        if path.suffix.lower() == ".bim":
            return path, "TMSL"
        if path.suffix.lower() == ".pbip":
            return _resolve(_pbip(path, files), files, visited)
        raise NativeInputError("UNSUPPORTED_INPUT", "Use a .pbip file, project root, .SemanticModel folder, definition folder, or .bim. PBIX is a binary report and is not supported.")
    pbism = path / "definition.pbism"
    if pbism.is_file():
        metadata = _json(pbism)
        _version(metadata, "pbism", pbism)
        _keys(metadata, {"$schema", "version", "settings"}, pbism)
        files.append(pbism)
    else:
        metadata = {}
    tmdl = path / "definition"
    bim = path / "model.bim"
    if (tmdl.is_dir() or (path / "model.tmdl").is_file()) and bim.exists():
        raise NativeInputError("AMBIGUOUS_FORMAT", "Both definition/ and model.bim exist. Select the intended source explicitly; Power BI requires one representation.")
    if bim.is_file():
        return bim, "TMSL"
    if tmdl.is_dir():
        if metadata.get("version") == "1.0":
            raise NativeInputError("UNSUPPORTED_VERSION", "PBISM 1.0 supports model.bim only. TMDL requires a supported PBISM 4.x version.")
        return tmdl, "TMDL"
    if (path / "model.tmdl").is_file():
        return path, "TMDL"
    if pbism.exists() or path.name.lower().endswith(".semanticmodel"):
        raise NativeInputError("MISSING_MODEL", "SemanticModel folder has neither definition/ nor model.bim. Restore the model metadata.")
    projects = sorted(p for p in path.iterdir() if p.is_file() and p.suffix.lower() == ".pbip")
    if len(projects) > 1:
        raise NativeInputError("AMBIGUOUS_PROJECT", "Project root contains multiple .pbip files. Supply one .pbip path explicitly.")
    if projects:
        return _resolve(projects[0], files, visited)
    models = sorted(p for p in path.iterdir() if p.is_dir() and (p.name.lower().endswith(".semanticmodel") or (p / "definition.pbism").exists()))
    if len(models) > 1:
        raise NativeInputError("AMBIGUOUS_MODEL", "Project root contains multiple semantic models. Supply one .SemanticModel directory explicitly.")
    if models:
        return _resolve(models[0], files, visited)
    raise NativeInputError("MISSING_MODEL", "No local semantic model found. Supply a .pbip, .SemanticModel folder, or model.bim.")


def _helper(operation: str, source: Path, destination: Path | None = None) -> dict:
    cache = Path(os.environ.get("SEMANTIC_LAB_NATIVE_CACHE", ROOT / ".tmp/native-tom"))
    manifest = cache / "setup.json"
    if not manifest.is_file():
        raise NativeInputError("SERIALIZER_UNAVAILABLE", f"Native TMDL needs the offline Microsoft TOM helper. Run `{SETUP_COMMAND}` once (downloads .NET and TOM); then rerun evaluation. For a custom cache set SEMANTIC_LAB_NATIVE_CACHE.")
    config = _json(manifest)
    command = config.get("command")
    if not isinstance(command, list) or len(command) != 2 or not all(isinstance(x, str) and Path(x).is_file() for x in command):
        raise NativeInputError("SERIALIZER_UNAVAILABLE", f"TOM helper installation is incomplete. Rerun `{SETUP_COMMAND}`.")
    actual_hash = hashlib.sha256(Path(command[1]).read_bytes()).hexdigest()
    if actual_hash != config.get("helper_sha256"):
        raise NativeInputError("SERIALIZER_INTEGRITY", f"TOM helper differs from setup manifest. Rerun `{SETUP_COMMAND}`.")
    for relative, expected in config.get("artifact_sha256", {}).items():
        artifact = Path(command[1]).parent / relative
        if not artifact.is_file() or hashlib.sha256(artifact.read_bytes()).hexdigest() != expected:
            raise NativeInputError("SERIALIZER_INTEGRITY", f"TOM dependency {relative} differs from setup manifest. Rerun `{SETUP_COMMAND}`.")
    for relative, expected in config.get("source_sha256", {}).items():
        artifact = Path(__file__).parent / "tom_helper" / relative
        if not artifact.is_file() or hashlib.sha256(artifact.read_bytes()).hexdigest() != expected:
            raise NativeInputError("SERIALIZER_STALE", f"TOM helper source changed since setup. Rerun `{SETUP_COMMAND}`.")
    invocation = [*command, operation, str(source)] + ([str(destination)] if destination else [])
    try:
        result = subprocess.run(invocation, capture_output=True, text=True, encoding="utf-8", timeout=120,
                                env=dict(os.environ, DOTNET_CLI_TELEMETRY_OPTOUT="1", DOTNET_NOLOGO="1"))
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise NativeInputError("SERIALIZER_FAILED", f"TOM helper could not execute: {exc}") from exc
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise NativeInputError("SERIALIZER_FAILED", f"TOM helper did not return JSON: {result.stderr[:2000]}") from exc
    if result.returncode or not payload.get("ok"):
        raise NativeInputError("INVALID_METADATA", f"Microsoft TOM rejected the model ({payload.get('error_type', 'error')}, document={payload.get('document')}, line={payload.get('line')}): {payload.get('error', result.stderr)}. Fix the named metadata or use a reviewed newer TOM version; unsupported constructs are not discarded.")
    payload["serializer"]["helper_sha256"] = actual_hash
    payload["serializer"]["dependency_sha256"] = {
        p.relative_to(Path(command[1]).parent).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(Path(command[1]).parent.rglob("*")) if p.is_file()}
    return payload


def validate_bim(model: dict | str | Path) -> dict:
    """TOM structural validation only; never executes DAX or proves equivalence."""
    with tempfile.TemporaryDirectory(prefix="semantic-lab-tom-") as folder:
        path = Path(folder) / "model.bim"
        document = model if isinstance(model, dict) else _json(Path(model))
        path.write_text(json.dumps(document), encoding="utf-8")
        result = _helper("validate", path)
    return {**result["validation"], "serializer": result["serializer"], "dax_execution": "NOT_EXECUTED"}


def write_tmdl(model: dict, path: str | Path) -> dict:
    """Write a new definition folder via TOM; rejects nonempty destinations."""
    destination = Path(path).resolve()
    if destination.exists() and (not destination.is_dir() or any(destination.iterdir())):
        raise NativeInputError("OUTPUT_EXISTS", "TMDL output must be a new or empty definition directory.")
    with tempfile.TemporaryDirectory(prefix="semantic-lab-tom-") as folder:
        source = Path(folder) / "model.bim"
        source.write_text(json.dumps(model), encoding="utf-8")
        result = _helper("write", source, destination)
    return {**result["validation"], "serializer": result["serializer"], "dax_execution": "NOT_EXECUTED"}


def load_native(path: str | Path) -> NativeInput:
    requested = Path(path).expanduser().resolve()
    consumed: list[Path] = []
    source, kind = _resolve(requested, consumed)
    diagnostics = []
    if kind == "TMSL":
        model = _json(source)
        _validate_bim_shape(model)
        consumed.append(source)
        serializer = {"name": "Python JSON", "schema_validation": "NOT_EVALUATED"}
    else:
        if not (source / "model.tmdl").is_file():
            raise NativeInputError("MISSING_MODEL", "TMDL definition folder is missing model.tmdl.")
        documents = sorted(p for p in source.rglob("*") if p.is_file())
        unknown = [p.relative_to(source).as_posix() for p in documents if p.suffix.lower() != ".tmdl"]
        if unknown:
            raise NativeInputError("UNSUPPORTED_DEFINITION_FILE", f"Unexpected files in definition/: {unknown}. Review or move non-model files explicitly; nothing was silently skipped.")
        consumed.extend(documents)
        result = _helper("read", source)
        model, serializer = result["model"], result["serializer"]
        if not result["validation"]["valid"]:
            raise NativeInputError("INVALID_METADATA", "Microsoft TOM structural validation failed: " + json.dumps(result["validation"]["errors"]))
        diagnostics.append({"code": "TOM_STRUCTURAL_VALIDATION", "status": "PRESERVED" if result["validation"]["valid"] else "CHANGED", **result["validation"], "scope": "Offline TOM structure; DAX and data are NOT_EXECUTED"})
        diagnostics.append({"code": "TMDL_ORDERING_REFERENCES", "status": "NOT_EVALUATED", "message": "TOM treats standalone ref declarations as serialization ordering hints. An ordering reference without an object definition is not a model object and may be omitted; semantic links are validated separately."})
    # Relative labels make provenance portable. Content hashes cover all consumed
    # shell/model definitions, not report visuals, cached data, credentials, or UI state.
    anchor = requested.parent if requested.is_file() else requested
    records = [{"path": Path(os.path.relpath(p, anchor)).as_posix(), "sha256": hashlib.sha256(p.read_bytes()).hexdigest()}
               for p in sorted(set(consumed))]
    digest = hashlib.sha256(json.dumps(records, sort_keys=True).encode()).hexdigest()
    diagnostics.append({"code": "REPORT_AND_RUNTIME_OUT_OF_SCOPE", "status": "NOT_EVALUATED", "message": "Report visuals, cached data, service configuration, and DAX runtime behavior are outside offline metadata ingestion."})
    return NativeInput(model, {"input_name": requested.name, "format": kind, "files": records,
                              "source_sha256": digest, "serializer": serializer, "manual_bim_preprocessing": False}, diagnostics)
