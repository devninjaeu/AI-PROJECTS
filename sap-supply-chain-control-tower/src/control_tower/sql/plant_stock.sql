-- Unrestricted stock per material and plant (MARD).
SELECT MATNR AS material, WERKS AS plant, CAST(sum(LABST) AS DOUBLE) AS stock
FROM raw_mard
GROUP BY MATNR, WERKS
