"""Verify retained actual DAX rows against independently reviewed fixture values."""
import argparse
import hashlib
import json
import math
from pathlib import Path


def equivalent(a, b):
    if a is None or b is None:
        return a is b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)
    return a == b


def verify(directory):
    directory = Path(directory)
    contract = json.loads((Path(__file__).resolve().parents[1] / 'fixtures/native_roundtrip/contract.json').read_text())
    expected = contract['expected']
    headlines = {'[Conversion Rate]': expected['conversion_rate'], '[Eligible Sessions]': 10,
                 '[Converted Sessions]': 4, '[Paid Revenue]': expected['paid_revenue'],
                 '[Revenue Including Refunds]': expected['revenue_including_refunds'],
                 '[January Session Revenue]': expected['january_session_revenue'],
                 '[January Order Revenue]': expected['january_order_revenue'],
                 '[Direct Revenue Share]': expected['direct_revenue_share'],
                 '[Empty Conversion]': expected['empty_conversion'],
                 '[Refunded Context Paid Revenue]': expected['refunded_context_paid_revenue']}
    channels = {'Direct': [6, 3, .5, 300, 300 / 390], 'Indirect': [4, 1, .25, 90, 90 / 390]}
    checks, observed = {}, {}
    for variant in ('source', 'returned'):
        payload = json.loads((directory / f'{variant}-execution.json').read_text(encoding='utf-8-sig'))
        queries = {q['name']: q for q in payload['queries']}
        checks[f'{variant}_all_queries_executed'] = len(queries) == 4 and all(q['status'] == 'EXECUTED' for q in queries.values())
        checks[f'{variant}_row_counts'] = queries.get('counts', {}).get('rows') == [{'[Sessions]': 12, '[Orders]': 8}]
        rows = queries.get('business_1', {}).get('rows', [])
        checks[f'{variant}_headlines_match'] = len(rows) == 1 and set(rows[0]) == set(headlines) and all(equivalent(rows[0][k], v) for k, v in headlines.items())
        rows2 = queries.get('business_2', {}).get('rows', [])
        columns = ['[Eligible Sessions]', '[Converted Sessions]', '[Conversion Rate]', '[Paid Revenue]', '[Paid Revenue Share]']
        channel_rows = {r['Sales Channel[sales_channel]']: [r[k] for k in columns] for r in rows2}
        checks[f'{variant}_channels_match'] = len(rows2) == 2 and set(channel_rows) == set(channels) and all(
            all(equivalent(a, b) for a, b in zip(channel_rows[k], expected_row)) for k, expected_row in channels.items())
        observed[variant] = {k: q.get('rows') for k, q in queries.items()}
    checks['source_target_business_rows_identical'] = all(observed['source'][k] == observed['returned'][k] for k in ('counts', 'business_1', 'business_2'))
    checks['live_measure_definitions_identical'] = sorted(observed['source']['measures'], key=lambda x: x['Name']) == sorted(observed['returned']['measures'], key=lambda x: x['Name'])
    custody = json.loads((directory / 'model-custody.json').read_text())
    checks['submitted_model_bytes_unchanged'] = custody['all_model_bytes_unchanged'] is True
    return {'schema_version': 1, 'execution': 'ACTUAL_POWER_BI_DAX', 'business_values_per_model': 20,
            'blank_values_per_model': 2, 'checks': checks, 'passed': all(checks.values()),
            'scope': 'This fixture, two business queries, row counts and live measure metadata only; no general DAX/visual/cross-platform claim.'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('capture', type=Path)
    args = parser.parse_args()
    result = verify(args.capture)
    print(json.dumps(result, indent=2))
    raise SystemExit(0 if result['passed'] else 1)
