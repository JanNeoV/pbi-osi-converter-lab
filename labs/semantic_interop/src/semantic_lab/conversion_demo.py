"""Synthetic fixture and independent raw-table reference queries."""
from .fixtures import FIXTURES

FIXTURE = FIXTURES / "conversion_demo"
METRICS = ("eligible_sessions", "converted_sessions", "conversion_rate", "paid_revenue",
           "paid_order_count", "average_paid_order_value")
GRAINS = ("overall", "channel", "month", "month_channel")


def load_data(conn, edge=False):
    schemas = {
        "sessions": {"session_id": "INTEGER", "session_date": "DATE", "sales_channel": "VARCHAR",
                     "is_eligible": "BOOLEAN", "exclusion_reason": "VARCHAR"},
        "orders": {"order_id": "INTEGER", "session_id": "INTEGER", "order_date": "DATE",
                   "amount_eur": "DECIMAL(18,2)", "order_status": "VARCHAR"},
    }
    for name, schema in schemas.items():
        conn.execute(f"CREATE TABLE raw_{name} AS SELECT * FROM read_csv(?, columns=?, header=true, nullstr='')",
                     [str(FIXTURE / "data" / f"{name}.csv"), schema])
    if edge:
        conn.execute("INSERT INTO raw_orders SELECT * FROM read_csv(?, columns=?, header=true)",
                     [str(FIXTURE / "data/additional_order.csv"), schemas["orders"]])


def oracle(conn, metric, grain="overall", cohort_filter=None):
    if metric not in METRICS or grain not in GRAINS:
        raise ValueError("Unknown maintained metric or grain")
    dimensions = []
    if "month" in grain:
        dimensions.append("CAST(DATE_TRUNC('month', s.session_date) AS DATE) AS session_month")
    if "channel" in grain:
        dimensions.append("s.sales_channel")
    sql = (FIXTURE / "oracle" / f"{metric}.sql").read_text(encoding="utf-8").format(
        dimensions=", ".join(dimensions) + "," if dimensions else "",
        group_by="GROUP BY " + ", ".join(str(i + 1) for i in range(len(dimensions))) if dimensions else "",
        cohort_filter=f"AND ({cohort_filter})" if cohort_filter else "")
    cursor = conn.execute(sql)
    return [c[0] for c in cursor.description], cursor.fetchall(), sql
