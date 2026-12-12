"""Bounded business evidence for a native fixture; never a Power BI/DAX engine.

DuckDB executes independently authored SQL and explicitly injected unsafe SQL.
Definitions from the actual conversion are attached without interpreting DAX.
Numbers apply only after the source's data partitions and definitions match the
reviewed fixture contract. No source/target runtime equivalence is inferred.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import math
from pathlib import Path
import re

import duckdb

from .fixtures import FIXTURES
from .integrations import write_json

NATIVE_FIXTURE = FIXTURES / "native_roundtrip"


def _expression(value):
    return "\n".join(value) if isinstance(value, list) else value or ""


def _tokens(value):
    # A bounded fixture identity check, not a DAX/M parser. Preserve complete
    # identifiers and operators: SUM and invalid S U M must never compare equal.
    # String contents, quoted identifiers, and bracketed names remain significant.
    return re.findall(r'"(?:""|[^"])*"|\'(?:\'\'|[^\'])*\'|\[(?:\]\]|[^\]])*\]'
                      r'|[A-Za-z_][A-Za-z_0-9]*|[0-9]+(?:\.[0-9]+)?'
                      r'|<=|>=|<>|==|&&|\|\||=>|\.\.|\S', _expression(value))


def _measures(bim):
    return {m["name"]: m for t in (bim or {}).get("model", {}).get("tables", [])
            for m in t.get("measures", [])}


def _relationships(bim):
    defaults = {"fromCardinality": "many", "toCardinality": "one",
                "crossFilteringBehavior": "oneDirection", "isActive": True}
    keys = (*defaults, "name", "fromTable", "fromColumn", "toTable", "toColumn")
    return sorted(({k: r.get(k, defaults.get(k)) for k in keys}
                   for r in (bim or {}).get("model", {}).get("relationships", [])),
                  key=lambda r: r["name"])


def fixture_identity(bim: dict | None) -> dict:
    """Conservative binding to this fixture, not a general semantic comparator."""
    contract = json.loads((NATIVE_FIXTURE / "contract.json").read_text(encoding="utf-8"))
    model = (bim or {}).get("model", {})
    tables = {t["name"]: t for t in model.get("tables", [])}
    measures = _measures(bim)
    problems = []
    if len(tables) != len(model.get("tables", [])):
        problems.append("duplicate table names")
    measure_entries = [(t["name"], m["name"]) for t in model.get("tables", []) for m in t.get("measures", [])]
    if len(measures) != len(measure_entries):
        problems.append("duplicate measure names")
    if any(table != "Sessions" for table, _ in measure_entries):
        problems.append("measure home table differs")
    if set(tables) != set(contract["partition_expressions"]):
        problems.append("table inventory differs")
    if set(measures) != set(contract["measures"]):
        problems.append("measure inventory differs")
    for name, expression in contract["measures"].items():
        if _tokens(measures.get(name, {}).get("expression")) != _tokens(expression):
            problems.append(f"measure differs: {name}")
    for name, expression in contract["partition_expressions"].items():
        table = tables.get(name, {})
        partitions = table.get("partitions", [])
        if len(partitions) != 1 or partitions[0].get("source", {}).get("type") != "m" or \
                partitions[0].get("mode", "import") != "import" or \
                _tokens(partitions[0].get("source", {}).get("expression")) != _tokens(expression):
            problems.append(f"embedded data partition differs: {name}")
        columns = {c["name"]: c.get("dataType") for c in table.get("columns", [])}
        if len(columns) != len(table.get("columns", [])):
            problems.append(f"duplicate column names: {name}")
        if columns != contract["columns"][name] or any(c.get("expression") or c.get("sourceColumn") != c["name"]
                                                     for c in table.get("columns", [])):
            problems.append(f"columns differ: {name}")
        if table.get("calculationGroup"):
            problems.append(f"unexpected calculation group: {name}")
    if _relationships(bim) != sorted(contract["relationships"], key=lambda r: r["name"]):
        problems.append("relationship definitions differ")
    if model.get("roles") or model.get("expressions"):
        problems.append("unexpected roles or named expressions")
    fixture_integrity_valid = True
    for name, expected_hash in contract["data_sha256"].items():
        path = NATIVE_FIXTURE / "data" / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != expected_hash:
            problems.append(f"oracle CSV hash differs: {name}")
            fixture_integrity_valid = False
    return {"status": "MATCH" if not problems else "NOT_APPLICABLE", "problems": problems,
            "fixture_integrity_valid": fixture_integrity_valid,
            "scope": "Exact token definitions, typed columns, relationship defaults, embedded M data and fixed CSV hashes; no runtime claim."}


def _load_data(conn):
    schemas = {
        "sessions": {"session_id": "INTEGER", "session_date": "DATE", "sales_channel": "VARCHAR",
                     "is_eligible": "BOOLEAN", "exclusion_reason": "VARCHAR"},
        "orders": {"order_id": "INTEGER", "session_id": "INTEGER", "order_date": "DATE",
                   "amount_eur": "DECIMAL(18,2)", "order_status": "VARCHAR"},
    }
    for name, schema in schemas.items():
        conn.execute(f"CREATE TABLE raw_{name} AS SELECT * FROM read_csv(?, columns=?, header=true, nullstr='')",
                     [str(NATIVE_FIXTURE / "data" / f"{name}.csv"), schema])


def _scalar(conn, sql):
    value = conn.execute(sql).fetchone()[0]
    return None if value is None else float(value)


def _equal(left, right):
    return left is right if left is None or right is None else math.isclose(left, right, rel_tol=1e-12, abs_tol=1e-12)


def _specifications():
    cohort = "s.is_eligible AND s.session_date >= DATE '2026-01-01' AND s.session_date < DATE '2026-03-01'"
    paid = "o.order_status = 'paid' AND o.order_date < DATE '2026-03-01'"
    revenue = f"SELECT SUM(o.amount_eur) FROM raw_sessions s JOIN raw_orders o ON s.session_id = o.session_id WHERE {cohort} AND {paid}"
    conversion = (FIXTURES / "conversion_demo/oracle/conversion_rate.sql").read_text(encoding="utf-8")
    conversion_all = conversion.format(dimensions="", cohort_filter="", group_by="")
    channel = conversion.format(dimensions="s.sales_channel,", cohort_filter="", group_by="GROUP BY s.sales_channel")
    return [
        {"id": "conversion_rate", "question": "What fraction of eligible January-February sessions converted?",
         "measures": ["Conversion Rate", "Converted Sessions", "Eligible Sessions"],
         "oracle_sql": conversion_all, "expected_key": "conversion_rate", "unit": "ratio",
         "mutation_sql": f"SELECT AVG(conversion_rate) FROM ({channel}) channel_rates",
         "mutation_expected_key": "conversion_average_of_channel_rates",
         "mutation": "Unweighted average of channel rates replaces ratio of aggregate counts.",
         "review": "Keep distinct converted sessions / eligible sessions; verify channel subtotals and grand total."},
        {"id": "revenue", "question": "How much paid revenue belongs to eligible sessions, and what changes if refunds qualify?",
         "measures": ["Paid Revenue", "Revenue Including Refunds"],
         "oracle_sql": revenue, "expected_key": "paid_revenue", "unit": "EUR",
         "mutation_sql": revenue.replace("s.is_eligible AND ", ""),
         "mutation_expected_key": "revenue_without_eligibility",
         "mutation": "Eligibility predicate dropped; bot/internal orders now count.",
         "definition_change_sql": revenue.replace("o.order_status = 'paid'", "o.order_status IN ('paid', 'refunded')"),
         "definition_change_expected_key": "revenue_including_refunds",
         "review": "Review eligibility, paid/refunded policy, cutoff and whole-order snapshot assumption; EUR 440 is a new definition, not a repair."},
        {"id": "date_role", "question": "How much eligible paid revenue was ordered in January rather than attributed to January sessions?",
         "measures": ["Paid Revenue By Order Date", "Paid Revenue"],
         "oracle_sql": revenue + " AND o.order_date >= DATE '2026-01-01' AND o.order_date < DATE '2026-02-01'",
         "expected_key": "january_order_revenue", "unit": "EUR",
         "mutation_sql": revenue + " AND s.session_date < DATE '2026-02-01'",
         "mutation_expected_key": "january_session_revenue",
         "mutation": "Inactive order-date relationship is ignored; active session-date role is used instead.",
         "review": "Preserve inactive Date-to-Orders relationship and both USERELATIONSHIP and CROSSFILTER in the measure; validate date slicing in DAX."},
        {"id": "filter_context", "question": "What share of eligible paid revenue comes from Direct while retaining other report filters?",
         "measures": ["Paid Revenue Share", "Paid Revenue"],
         "oracle_sql": f"SELECT ({revenue} AND s.sales_channel = 'Direct') / NULLIF(({revenue}), 0)",
         "expected_key": "direct_revenue_share", "unit": "ratio",
         "mutation_sql": f"SELECT ({revenue} AND s.sales_channel = 'Direct') / NULLIF(({revenue} AND s.sales_channel = 'Direct'), 0)",
         "mutation_expected_key": "share_without_removefilters",
         "mutation": "REMOVEFILTERS is dropped so the denominator retains the Direct filter.",
         "review": "Remove only the Sales Channel dimension filter in the denominator; validate same-date and channel selections in Power BI."},
    ]


def evaluate_business_scenarios(source_bim: dict | None, ossie_document: dict | None,
                                target_bim: dict | None, output: Path | None = None) -> dict:
    """Return JSON-safe evidence; optionally retain SQL and the complete result."""
    identity = fixture_identity(source_bim)
    report = {"schema_version": 1, "fixture": "native_roundtrip/business-v1", "source_identity": identity,
              "execution_engine": "DuckDB", "engine_version": importlib.metadata.version("duckdb"),
              "source_DAX_execution": "NOT_EXECUTED", "target_DAX_execution": "NOT_EXECUTED",
              "numerical_equivalence": "NOT_EXECUTED", "safe_to_accept": False,
              "scope": "Independent SQL oracle and deliberately unsafe SQL; neither is execution of converted DAX.",
              "limitations": {"converter_defect": "NOT_ESTABLISHED_BY_SQL_MUTATIONS",
                              "interoperability": "DAX dialect and POWER_BI extensions require a compatible target; SQL reference does not translate them.",
                              "test_harness": "Bounded fixture identity and independent SQL; no general DAX or M evaluator.",
                              "execution_environment": "Power BI source/target refresh and DAX query execution NOT_EXECUTED."},
              "input_sha256": {"native_roundtrip/" + p.relative_to(NATIVE_FIXTURE).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
                               for p in sorted([NATIVE_FIXTURE / "contract.json", NATIVE_FIXTURE / "validate.dax",
                                                *list((NATIVE_FIXTURE / "data").glob("*.csv"))])},
              "scenarios": [], "controls": []}
    reference_sql = FIXTURES / "conversion_demo/oracle/conversion_rate.sql"
    report["input_sha256"]["conversion_demo/oracle/conversion_rate.sql"] = hashlib.sha256(reference_sql.read_bytes()).hexdigest()
    if identity["status"] != "MATCH":
        report["status"] = "NOT_APPLICABLE" if identity["fixture_integrity_valid"] else "FIXTURE_INTEGRITY_FAILED"
        report["reason"] = ("Source is not the reviewed fixture. Its business numbers must not be inferred from canned data."
                            if identity["fixture_integrity_valid"] else
                            "Bundled oracle data is missing or changed. Restore reviewed fixture bytes before evaluation.")
        if output:
            Path(output).mkdir(parents=True, exist_ok=True)
            write_json(Path(output) / "business.json", report)
        return report
    contract = json.loads((NATIVE_FIXTURE / "contract.json").read_text(encoding="utf-8"))
    expected = contract["expected"]
    source_measures, target_measures = _measures(source_bim), _measures(target_bim)
    ossie_metrics = {m["name"]: m for m in (ossie_document or {}).get("metrics", [])}
    target_identity = fixture_identity(target_bim) if target_bim is not None else {"status": "NOT_AVAILABLE", "problems": ["No converted target"]}
    report["target_identity"] = target_identity
    with duckdb.connect() as conn:
        _load_data(conn)
        for spec in _specifications():
            actual = _scalar(conn, spec["oracle_sql"])
            mutation = _scalar(conn, spec["mutation_sql"])
            differences = []
            for name in spec["measures"]:
                if name not in target_measures:
                    differences.append({"object": name, "category": "LOST", "detail": "Measure absent in reconstructed target."})
                elif _tokens(source_measures[name].get("expression")) != _tokens(target_measures[name].get("expression")):
                    differences.append({"object": name, "category": "CHANGED", "detail": "Expression tokens differ; runtime meaning requires review."})
            if _relationships(source_bim) != _relationships(target_bim):
                differences.append({"object": "relationships", "category": "CHANGED", "detail": "Relationship endpoints or semantics differ."})
            row = {"id": spec["id"], "business_question": spec["question"], "unit": spec["unit"],
                   "source_definition": {n: source_measures[n] for n in spec["measures"]},
                   "intermediate_ossie": {n: ossie_metrics.get(n) for n in spec["measures"]},
                   "target_definition": {n: target_measures.get(n) for n in spec["measures"]},
                   "source_relationships": _relationships(source_bim), "target_relationships": _relationships(target_bim),
                   "structural_differences": [d for d in differences if d["category"] == "LOST"],
                   "semantic_differences": differences,
                   "target_fixture_binding": target_identity,
                   "expected_numerical_result": expected[spec["expected_key"]],
                   "oracle": {"execution": "EXECUTED", "origin": "INDEPENDENT_SQL_REFERENCE", "actual": actual,
                              "matches_reviewed_expected": _equal(actual, expected[spec["expected_key"]]), "sql": spec["oracle_sql"]},
                   "actual_source_DAX_result": None, "actual_target_DAX_result": None,
                   "source_DAX_execution": "NOT_EXECUTED", "target_DAX_execution": "NOT_EXECUTED",
                   "safe_to_accept": False,
                   "acceptance": "REJECT_STATIC_DIFFERENCES" if differences or target_identity["status"] != "MATCH" else "REQUIRES_RUNTIME_VALIDATION",
                   "human_review_or_repair": spec["review"],
                   "unsafe_mutation": {"origin": "DELIBERATELY_INJECTED_SQL_NOT_CONVERTER_OUTPUT", "execution": "EXECUTED",
                                       "change": spec["mutation"], "actual": mutation,
                                       "expected_unsafe_result": expected[spec["mutation_expected_key"]],
                                       "matches_reviewed_unsafe_expected": _equal(mutation, expected[spec["mutation_expected_key"]]),
                                       "detected": not _equal(mutation, actual), "safe_to_accept": False, "sql": spec["mutation_sql"]}}
            if "definition_change_sql" in spec:
                changed = _scalar(conn, spec["definition_change_sql"])
                row["reviewed_definition_change"] = {"origin": "EXPLICIT_ALTERNATIVE_BUSINESS_POLICY", "execution": "EXECUTED",
                                                     "expected": expected[spec["definition_change_expected_key"]], "actual": changed,
                                                     "matches_reviewed_expected": _equal(changed, expected[spec["definition_change_expected_key"]]),
                                                     "sql": spec["definition_change_sql"]}
            report["scenarios"].append(row)
        for cid, sql, key in [
            ("empty_conversion", _specifications()[0]["oracle_sql"].replace("WHERE s.is_eligible", "WHERE s.session_date < DATE '2020-01-01' AND s.is_eligible"), "empty_conversion"),
            ("refunded_context", _specifications()[1]["oracle_sql"] + " AND o.order_status = 'refunded'", "refunded_context_paid_revenue"),
        ]:
            actual = _scalar(conn, sql)
            report["controls"].append({"id": cid, "execution": "EXECUTED", "origin": "INDEPENDENT_SQL_REFERENCE",
                                       "expected": expected[key], "actual": actual, "sql": sql,
                                       "matches_reviewed_expected": _equal(actual, expected[key])})
    passed = all(r["oracle"]["matches_reviewed_expected"] and r["unsafe_mutation"]["detected"] and
                 r["unsafe_mutation"]["matches_reviewed_unsafe_expected"] and
                 r.get("reviewed_definition_change", {}).get("matches_reviewed_expected", True) for r in report["scenarios"])
    passed = passed and all(c["matches_reviewed_expected"] for c in report["controls"])
    report["status"] = "ORACLE_AND_MUTATION_CHECKS_PASS" if passed else "ORACLE_OR_MUTATION_CHECK_FAILED"
    report["summary"] = {"scenario_count": len(report["scenarios"]), "detected_unsafe_mutations": sum(r["unsafe_mutation"]["detected"] for r in report["scenarios"]), "source_target_DAX_comparisons_executed": 0}
    if output:
        output = Path(output)
        output.mkdir(parents=True, exist_ok=True)
        for row in report["scenarios"]:
            for kind in ("oracle", "unsafe_mutation", "reviewed_definition_change"):
                if kind in row:
                    (output / f"{row['id']}.{kind}.sql").write_text(row[kind]["sql"] + "\n", encoding="utf-8")
        for control in report["controls"]:
            (output / f"{control['id']}.control.sql").write_text(control["sql"] + "\n", encoding="utf-8")
        write_json(output / "business.json", report)
    return report
