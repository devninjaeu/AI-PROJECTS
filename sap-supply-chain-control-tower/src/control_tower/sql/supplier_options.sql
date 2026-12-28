-- Who has delivered each material, how reliably, how fast and at what price.
SELECT
    material,
    supplier,
    max(supplier_name) AS supplier_name,
    count(*) AS past_lines,
    (sum(is_late) + 2.0) / (count(*) + 10.0) AS late_rate,
    avg(datediff(delivered_date, order_date)) AS average_days,
    avg(unit_price) AS average_price
FROM order_features
WHERE is_late IS NOT NULL AND delivered_date IS NOT NULL
GROUP BY material, supplier
HAVING count(*) >= 3
