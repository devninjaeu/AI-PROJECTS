"""Lakeflow pipeline: one materialized view per SQL file in src/control_tower/sql."""

from pyspark import pipelines as dp
from pyspark.sql import SparkSession

from control_tower.transforms import TABLES, select_for

spark = SparkSession.getActiveSession()

# A failed check stops the update instead of feeding bad data to the model.
CHECKS = {
    "order_lines": {
        "has a due date": "due_date IS NOT NULL",
        "positive quantity": "quantity > 0",
        "due after ordered": "due_date >= order_date",
    }
}


def define(table: str) -> None:
    @dp.materialized_view(name=table)
    @dp.expect_all_or_fail(CHECKS.get(table, {}))
    def view():
        return spark.sql(select_for(table))


for name in TABLES:
    define(name)
