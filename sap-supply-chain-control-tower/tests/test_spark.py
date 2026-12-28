"""The same SQL on Spark, the engine Databricks uses. Needs Java 17+: uv run --group spark pytest tests/test_spark.py"""

import pandas as pd
import pytest

pytest.importorskip("pyspark")

from control_tower import queries  # noqa: E402
from control_tower.demo_data import generate  # noqa: E402
from control_tower.local import build_database, to_duckdb  # noqa: E402
from control_tower.risk import score, train  # noqa: E402
from control_tower.transforms import TABLES, select_for  # noqa: E402


@pytest.fixture(scope="module")
def spark():
    from pyspark.sql import SparkSession

    session = (
        SparkSession.builder.master("local[2]")
        .config("spark.sql.shuffle.partitions", "2")
        .config("spark.ui.enabled", "false")
        .config("spark.sql.session.timeZone", "UTC")
        .getOrCreate()
    )
    yield session
    session.stop()


def test_spark_and_duckdb_agree(spark):
    frames = generate(orders=600)
    db = build_database(frames)
    for name, frame in frames.items():
        spark.createDataFrame(frame).createOrReplaceTempView(name)
    keys = {
        "order_lines": ["order_line"],
        "order_features": ["order_line"],
        "plant_stock": ["material", "plant"],
        "supplier_options": ["material", "supplier"],
    }
    for table in TABLES:
        result = spark.sql(select_for(table)).cache()
        result.createOrReplaceTempView(table)
        left = result.toPandas().sort_values(keys[table]).reset_index(drop=True)
        right = db.execute(f"SELECT * FROM {table}").df().sort_values(keys[table]).reset_index(drop=True)
        assert list(left.columns) == list(right.columns) and len(left) == len(right) > 0
        for column in left.columns:
            if pd.api.types.is_numeric_dtype(right[column]):
                assert left[column].astype(float).to_numpy() == pytest.approx(
                    right[column].astype(float).to_numpy(), nan_ok=True, rel=1e-5
                ), column
            else:
                assert left[column].astype(str).replace("None", "NaT").tolist() == [
                    v.removesuffix(" 00:00:00") for v in right[column].astype(str)
                ], column

    # Training and scoring work on what Spark returns, and the app's own queries run.
    orders = spark.table("order_features").toPandas()
    scores = score(train(orders).model, orders)
    spark.createDataFrame(scores).createOrReplaceTempView("order_risk")
    db.register("order_risk", scores)
    line = spark.sql(queries.ORDER_LIST).toPandas()["order_line"][0]
    assert spark.sql(queries.ORDER, {"order_line": line}).count() == 1
    assert spark.sql(queries.SUMMARY).collect()[0]["open_lines"] == db.execute(to_duckdb(queries.SUMMARY)).fetchone()[0]
