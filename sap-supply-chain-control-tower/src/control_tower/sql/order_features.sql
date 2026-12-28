-- Model inputs. Everything here was already known on the day the order was placed, so the model
-- cannot learn from the future: supplier history only counts lines that were due before that day.
WITH outcomes AS (
    SELECT
        *,
        -- A line's outcome is known once its due date has passed. NULL means "not known yet".
        CASE
            WHEN due_date >= current_date() THEN NULL
            WHEN delivered_date IS NULL OR delivered_date > due_date THEN 1
            ELSE 0
        END AS is_late
    FROM order_lines
), history AS (
    SELECT
        o.order_line,
        count(p.order_line) AS supplier_past_lines,
        coalesce(sum(p.is_late), 0) AS supplier_past_late,
        avg(CASE WHEN p.material = o.material THEN p.quantity END) AS usual_quantity
    FROM outcomes o
    LEFT JOIN outcomes p ON p.supplier = o.supplier AND p.due_date < o.order_date
    GROUP BY o.order_line
)
SELECT
    o.*,
    datediff(o.due_date, o.order_date) AS lead_time_days,
    h.supplier_past_lines,
    -- Smoothed towards 20 percent, so one bad delivery does not brand a new supplier.
    (h.supplier_past_late + 2.0) / (h.supplier_past_lines + 10.0) AS supplier_late_rate,
    o.quantity / coalesce(h.usual_quantity, o.quantity) AS relative_quantity
FROM outcomes o
JOIN history h ON h.order_line = o.order_line
