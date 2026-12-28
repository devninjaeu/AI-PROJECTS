"""Fill the raw tables with made-up data. Swap this for real SAP ingestion."""

import sys

from pyspark.sql import SparkSession

from control_tower.demo_data import generate

catalog, schema = sys.argv[1:3]
spark = SparkSession.builder.getOrCreate()
for name, frame in generate().items():
    table = f"`{catalog}`.`{schema}`.`{name}`"
    (
        spark.createDataFrame(frame)
        .write.mode("overwrite")
        .option("overwriteSchema", "true")
        # An AI Search index over contract_clauses needs the change feed.
        .option("delta.enableChangeDataFeed", "true")
        .saveAsTable(table)
    )
    print(f"{table}: {len(frame)} rows")
