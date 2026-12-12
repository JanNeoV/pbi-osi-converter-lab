"""Exhaustive metadata comparison, deliberately not a DAX equivalence prover."""
from __future__ import annotations

from collections import Counter
import json
import re


CLASSIFICATIONS = {"PRESERVED", "NORMALIZED_EQUIVALENT", "CHANGED", "LOST",
                   "UNSUPPORTED", "NOT_EVALUATED", "UNKNOWN"}
_ABSENT = object()
NAMED_COLLECTIONS = {"tables", "columns", "measures", "relationships", "partitions", "expressions",
                     "annotations", "roles", "perspectives", "cultures", "hierarchies", "dataSources"}


def json_equal(left, right):
    # Python considers True == 1; those are different JSON metadata values.
    return json.dumps(left, sort_keys=True, ensure_ascii=True) == json.dumps(right, sort_keys=True, ensure_ascii=True)


def normalized(value, key=""):
    # TMSL permits a multiline expression as either one string or an array of lines.
    # Do not remove DAX whitespace/comments, change case, or reorder arbitrary arrays.
    if key == "expression" and isinstance(value, list) and all(isinstance(x, str) for x in value):
        return "\n".join(value)
    if isinstance(value, dict):
        return {k: normalized(v, k) for k, v in value.items()}
    if isinstance(value, list):
        result = [normalized(x) for x in value]
        if key in NAMED_COLLECTIONS and result and all(isinstance(x, dict) and isinstance(x.get("name"), str) for x in result):
            names = [x["name"] for x in result]
            if len(names) == len(set(names)):
                return sorted(result, key=lambda x: x["name"])
        return result
    return value


def inventory(document):
    model = document.get("model", {})
    tables = model.get("tables", [])
    return {
        "tables": sorted(t["name"] for t in tables),
        "columns": sorted(f"{t['name']}[{c['name']}]" for t in tables for c in t.get("columns", [])),
        "measures": sorted(f"{t['name']}[{m['name']}]" for t in tables for m in t.get("measures", [])),
        "relationships": sorted(r["name"] for r in model.get("relationships", [])),
        "calculated_columns": sorted(f"{t['name']}[{c['name']}]" for t in tables for c in t.get("columns", [])
                                     if c.get("type") == "calculated" or "expression" in c),
        "calculated_tables": sorted(t["name"] for t in tables if any(
            p.get("source", {}).get("type") == "calculated" for p in t.get("partitions", []))),
    }


def measures(document):
    return {f"{t['name']}[{m['name']}]": m for t in document.get("model", {}).get("tables", [])
            for m in t.get("measures", [])}


def compare_models(source, target):
    """Compare every JSON property, including unknown platform metadata.

    Equal definitions are static preservation evidence only. Changed expression text
    triggers review; it is never classified as a proven computational difference.
    JSON pointer segments are escaped; named arrays use explicit name selectors.
    """
    rows = []

    def add(path, a, b, category, reason):
        rows.append({"path": path or "/", "classification": category,
                     "source_present": a is not _ABSENT, "target_present": b is not _ABSENT,
                     "source": None if a is _ABSENT else a,
                     "target": None if b is _ABSENT else b, "reason": reason})

    def walk(a, b, path="", key=""):
        if b is _ABSENT:
            add(path, a, b, "LOST", "Source metadata absent from returned model; review its business impact.")
        elif a is _ABSENT:
            add(path, a, b, "CHANGED", "Target adds metadata; equivalence has not been established.")
        elif json_equal(a, b):
            # Expand equal containers so unchanged properties remain inspectable.
            if isinstance(a, dict) and a:
                for k in sorted(a):
                    walk(a[k], b[k], path + "/" + k.replace("~", "~0").replace("/", "~1"), k)
            elif isinstance(a, list) and a and key != "expression":
                walk_list(a, b, path, key)
            else:
                add(path, a, b, "PRESERVED", "Exact static metadata equality; runtime semantics not evaluated.")
        elif key == "expression" and json_equal(normalized(a, key), normalized(b, key)):
            add(path, a, b, "NORMALIZED_EQUIVALENT", "Only TMSL string versus line-array representation differs.")
        elif isinstance(a, dict) and isinstance(b, dict):
            for k in sorted(a.keys() | b.keys()):
                walk(a.get(k, _ABSENT), b.get(k, _ABSENT),
                     path + "/" + k.replace("~", "~0").replace("/", "~1"), k)
        elif isinstance(a, list) and isinstance(b, list) and key != "expression":
            walk_list(a, b, path, key)
        else:
            add(path, a, b, "CHANGED", "Definition differs; textual difference alone does not prove different runtime results.")

    def walk_list(a, b, path, key):
        named = lambda xs: all(isinstance(x, dict) and isinstance(x.get("name"), str) for x in xs) and len({x["name"] for x in xs}) == len(xs)
        if key in NAMED_COLLECTIONS and named(a) and named(b):
            left, right = {x["name"]: x for x in a}, {x["name"]: x for x in b}
            for name in sorted(left.keys() | right.keys()):
                escaped = name.replace("~", "~0").replace("/", "~1")
                walk(left.get(name, _ABSENT), right.get(name, _ABSENT), f"{path}/name={escaped}")
        else:
            for i in range(max(len(a), len(b))):
                walk(a[i] if i < len(a) else _ABSENT, b[i] if i < len(b) else _ABSENT, f"{path}/{i}")

    walk(source, target)
    source_objects, target_objects = inventory(source), inventory(target)
    structure = {k: {"source_count": len(v), "target_count": len(target_objects[k]),
                     "missing": sorted(set(v) - set(target_objects[k])),
                     "added": sorted(set(target_objects[k]) - set(v))} for k, v in source_objects.items()}
    count = dict(sorted(Counter(r["classification"] for r in rows).items()))
    changes = sum(count.get(k, 0) for k in ("CHANGED", "LOST"))
    return {"rows": rows, "classification_counts": count, "objects": structure,
            "level_1": "PRESERVED" if all(not v["missing"] and not v["added"] and v["source_count"] == v["target_count"] for v in structure.values()) else "CHANGED",
            "level_2": "DEFINITIONS_PRESERVED" if not changes else "REVIEW_REQUIRED",
            "level_3": "NOT_EXECUTED",
            "normalized_document_equal": json_equal(normalized(source), normalized(target)),
            "scope": "All serialized properties compared; semantic interpretation and DAX dependency resolution are bounded separately."}


def semantic_coverage(source, target, ossie):
    """Explicitly expose areas that exact JSON comparison cannot establish."""
    model = source.get("model", {})
    source_measures, target_measures = measures(source), measures(target or {})
    dependencies = {}
    for qualified, measure in source_measures.items():
        expr = normalized(measure.get("expression", ""), "expression")
        # Candidates only: a DAX engine is needed to disambiguate columns, measure
        # scopes, escaped names, strings and comments. Never used as an oracle.
        candidates = sorted(set(re.findall(r"\[([^\]]+)\]", expr))) if isinstance(expr, str) else []
        dependencies[qualified] = {"reference_candidates": candidates,
                                   "classification": "NOT_EVALUATED", "resolver": "lexical candidates only; not DAX binding"}
    def count_extensions(node):
        if isinstance(node, dict):
            return sum(len(v) if k == "custom_extensions" and isinstance(v, list) else count_extensions(v)
                       for k, v in node.items())
        return sum(map(count_extensions, node)) if isinstance(node, list) else 0
    extension_count = count_extensions(ossie or {})
    return {
        "measure_dependencies": dependencies,
        "dax_runtime": {"classification": "NOT_EVALUATED", "topics": [
            "filter and row context", "aggregation", "BLANK and null handling", "division by zero",
            "distinct-count blank semantics", "date roles and time intelligence", "RLS and calculation groups"]},
        "portability": {"classification": "UNSUPPORTED" if source_measures else "UNKNOWN",
                        "reason": "Retained DAX and Power BI vendor metadata do not provide portable execution semantics.",
                        "vendor_extension_count": extension_count},
        "platform_metadata": {"classification": "UNKNOWN",
                              "reason": "Every serialized field is compared, but arbitrary annotations and extension semantics are not interpreted."},
        "model_configuration_keys": sorted(set(model) - {"tables", "relationships"}),
        "measures": [{"name": n, "source": m, "target": target_measures.get(n),
                      "classification": "LOST" if n not in target_measures else
                      "PRESERVED" if json_equal(m, target_measures[n]) else
                      "NORMALIZED_EQUIVALENT" if json_equal(normalized(m), normalized(target_measures[n])) else "CHANGED"}
                     for n, m in sorted(source_measures.items())],
    }
