import json


def write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n", encoding="utf-8")


def compile_queries(manifest, sql_client, directory, conn, cases):
    from metricflow.engine.metricflow_engine import MetricFlowEngine, MetricFlowQueryRequest
    from metricflow_semantics.model.semantic_manifest_lookup import SemanticManifestLookup

    directory.mkdir(parents=True, exist_ok=True)
    results = {}
    try:
        engine = MetricFlowEngine(semantic_manifest_lookup=SemanticManifestLookup(manifest),
                                  sql_client=sql_client, consistent_id_enumeration=True)
    except Exception as exc:
        return {c.id: {"error": str(exc), "phase": "compiler_initialization"} for c in cases}
    for case in cases:
        try:
            query = MetricFlowQueryRequest.create(metric_names=[case.metric], group_by_names=list(case.groups),
                                                  where_constraints=list(case.where))
            explanation = engine.explain(query)
            statement = explanation.sql_statement
            sql = statement.sql
            (directory / f"{case.id}.sql").write_text(sql + "\n", encoding="utf-8")
            # Query filters are literals in these fixtures. Fail explicitly if upstream introduces bindings.
            bindings = statement.bind_parameter_set
            if bindings.param_dict:
                raise ValueError("Unimplemented parameter binding: " + repr(bindings.param_dict))
            cursor = conn.execute(sql)
            columns = [c[0] for c in cursor.description]
            results[case.id] = {"columns": columns, "rows": cursor.fetchall(), "sql": sql}
        except Exception as exc:
            results[case.id] = {"error": str(exc), "phase": "compile_or_execute"}
    return results
