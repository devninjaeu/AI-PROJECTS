"""Train the late-delivery model, register it with MLflow, and score the open orders."""

import sys

import mlflow
from mlflow.models import infer_signature
from pyspark.sql import SparkSession

from control_tower.risk import model_inputs, score, train

catalog, schema = sys.argv[1:3]
spark = SparkSession.builder.getOrCreate()
# Fits in memory for hundreds of thousands of order lines. Sample or use Spark ML beyond that.
orders = spark.table(f"`{catalog}`.`{schema}`.order_features").toPandas()

mlflow.set_registry_uri("databricks-uc")
with mlflow.start_run(run_name="late-delivery"):
    trained = train(orders)
    inputs = model_inputs(orders.reset_index(drop=True)).head(100)
    mlflow.log_metrics(trained.metrics)
    print(trained.metrics)
    if trained.metrics["auc"] < 0.6:
        raise SystemExit("The model is barely better than guessing. The previous scores stay in place.")
    mlflow.sklearn.log_model(
        trained.model,
        name="model",
        registered_model_name=f"{catalog}.{schema}.late_delivery",
        signature=infer_signature(inputs, trained.model.predict(inputs)),
    )

scores = score(trained.model, orders)
(
    spark.createDataFrame(scores, "order_line string, risk double, reasons string")
    .write.mode("overwrite")
    .saveAsTable(f"`{catalog}`.`{schema}`.order_risk")
)
print(f"Scored {len(scores)} open order lines")
