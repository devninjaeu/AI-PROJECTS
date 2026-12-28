-- One row per purchase order item, from raw SAP tables (EKKO, EKPO, EKET, EKBE, LFA1).
WITH receipts AS (
    SELECT
        EBELN, EBELP,
        -- Movement 101 is a goods receipt, 102 reverses one.
        sum(CASE WHEN BWART = '101' THEN MENGE WHEN BWART = '102' THEN -MENGE ELSE 0 END) AS received_quantity,
        max(CASE WHEN BWART = '101' THEN to_date(BUDAT, 'yyyyMMdd') END) AS last_receipt_date
    FROM raw_ekbe
    WHERE VGABE = '1'
    GROUP BY EBELN, EBELP
), schedule AS (
    SELECT EBELN, EBELP, max(to_date(EINDT, 'yyyyMMdd')) AS due_date
    FROM raw_eket
    GROUP BY EBELN, EBELP
)
SELECT
    concat(i.EBELN, '-', i.EBELP) AS order_line,
    h.LIFNR AS supplier,
    s.NAME1 AS supplier_name,
    i.MATNR AS material,
    i.TXZ01 AS description,
    i.WERKS AS plant,
    CAST(i.MENGE AS DOUBLE) AS quantity,
    -- NETPR is the price per PEINH units, not per single unit.
    CAST(i.MENGE * i.NETPR / i.PEINH AS DOUBLE) AS order_value,
    CAST(i.NETPR / i.PEINH AS DOUBLE) AS unit_price,
    to_date(h.BEDAT, 'yyyyMMdd') AS order_date,
    d.due_date,
    CAST(coalesce(r.received_quantity, 0) AS DOUBLE) AS received_quantity,
    CASE WHEN r.received_quantity >= i.MENGE THEN r.last_receipt_date END AS delivered_date
FROM raw_ekko h
JOIN raw_ekpo i ON i.EBELN = h.EBELN
JOIN schedule d ON d.EBELN = i.EBELN AND d.EBELP = i.EBELP
JOIN raw_lfa1 s ON s.LIFNR = h.LIFNR
LEFT JOIN receipts r ON r.EBELN = i.EBELN AND r.EBELP = i.EBELP
WHERE i.LOEKZ = ''
