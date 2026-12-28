"""Queries the app runs, in Databricks SQL with :named parameters."""

ORDERS = """
SELECT
    f.order_line, f.supplier, f.supplier_name, f.material, f.description, f.plant,
    f.quantity - f.received_quantity AS open_quantity, f.order_value, f.unit_price, f.order_date, f.due_date,
    CASE WHEN f.is_late = 1 THEN 'overdue' ELSE 'open' END AS status,
    CASE WHEN f.is_late = 1 THEN 1.0 ELSE r.risk END AS risk,
    CASE WHEN f.is_late = 1 THEN '["Already past its due date"]' ELSE r.reasons END AS reasons
FROM order_features f
LEFT JOIN order_risk r ON r.order_line = f.order_line
WHERE f.delivered_date IS NULL
"""
# The query is built from constants only; values always go through :parameters.
ORDER_LIST = f"SELECT * FROM ({ORDERS}) o ORDER BY risk * order_value DESC, order_line LIMIT 200"  # noqa: S608
ORDER = f"SELECT * FROM ({ORDERS}) o WHERE order_line = :order_line"  # noqa: S608

SUMMARY = f"""
SELECT
    count(*) AS open_lines,
    count(CASE WHEN status = 'overdue' THEN 1 END) AS overdue_lines,
    count(CASE WHEN status = 'open' AND risk >= 0.5 THEN 1 END) AS high_risk_lines,
    coalesce(sum(risk * order_value), 0) AS value_at_risk
FROM ({ORDERS}) o
"""  # noqa: S608

STOCK = "SELECT plant, stock FROM plant_stock WHERE material = :material AND plant <> :plant ORDER BY stock DESC"

ALTERNATIVES = """
SELECT supplier, supplier_name, past_lines, late_rate, average_days, average_price
FROM supplier_options WHERE material = :material ORDER BY late_rate
"""

CLAUSES = "SELECT section, text FROM contract_clauses WHERE supplier = :supplier"

# Genie answers free-form questions on Databricks. The local demo only knows these.
SUGGESTED_QUESTIONS = {
    "Which suppliers have the most value at risk?": """
        SELECT f.supplier_name, count(*) AS open_lines, round(sum(r.risk * f.order_value)) AS value_at_risk
        FROM order_features f JOIN order_risk r ON r.order_line = f.order_line
        GROUP BY f.supplier_name ORDER BY value_at_risk DESC""",
    "Which suppliers were late most often?": """
        SELECT supplier_name, count(*) AS finished_lines, round(100 * avg(is_late), 1) AS late_percent
        FROM order_features WHERE is_late IS NOT NULL GROUP BY supplier_name ORDER BY late_percent DESC""",
    "Which plants have the most overdue orders?": """
        SELECT plant, count(*) AS overdue_lines, round(sum(order_value)) AS order_value
        FROM order_features WHERE is_late = 1 AND delivered_date IS NULL
        GROUP BY plant ORDER BY overdue_lines DESC""",
}
