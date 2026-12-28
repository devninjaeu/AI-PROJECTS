# SAP Supply Chain Control Tower

A Databricks App that tells planners which SAP purchase orders are likely to arrive late, why, and what to do about
it. A person approves or rejects each suggestion, and every decision is recorded.

![The app showing open orders by value at risk](docs/screenshot.png)

```mermaid
flowchart LR
    SAP[(SAP tables<br/>EKKO EKPO EKET EKBE)] --> RAW[Raw Delta tables]
    RAW --> LDP[Lakeflow pipeline<br/>SQL + quality checks]
    LDP --> ML[Training job<br/>MLflow]
    LDP --> UC[(Unity Catalog)]
    ML -->|risk + reasons| UC
    U[Planner] --> APP[Databricks App<br/>FastAPI]
    APP -->|as the signed-in user| UC
    APP -->|as the signed-in user| G[Genie]
    APP --> LB[(Lakebase<br/>decisions)]
```

## Try it on your laptop

You need [uv](https://docs.astral.sh/uv/) and Python 3.11 or later. No Databricks account is needed.

```bash
cd sap-supply-chain-control-tower
uv run --extra local control-tower     # then open http://localhost:8001
```

This generates 2,600 made-up orders in the shape of SAP tables, runs the same SQL and model as the Databricks version
on DuckDB, and opens the app.

## Measured results

The model trains on older orders and is tested on newer ones it has never seen:

| | Result on 613 test orders |
|---|---|
| AUC, this model | 0.79 |
| AUC, using only the supplier's past late rate | 0.69 |
| Late orders among all test orders | 41% |
| Late orders among the riskiest tenth | 80% |

**This is synthetic data with a pattern built into it.** The numbers show that the method works, not how well it would
predict your deliveries. Real SAP data will give different results.

## Design decisions

- **No learning from the future.** Supplier history only counts orders whose due date had passed when the new order was
  placed. Skipping this is the usual reason such models look great in a demo and fail in use.
- **SAP details are handled:** price units (`PEINH`), reversed goods receipts (movement 102), partial deliveries and
  deleted items. Each has a test.
- **A simple model, on purpose.** Logistic regression lets the app show the real reasons for each score.
- **Rules decide, a language model may only explain.** The recommendation comes from tested rules. The optional model
  rewrites the explanation, and if it fails the app uses a template.
- **Planners only see their own data.** Queries and Genie run with the signed-in user's token, so Unity Catalog
  permissions apply. Without a token the app refuses the request.
- **One set of SQL.** The files in `src/control_tower/sql` run in the pipeline and in the demo. A test runs them on both
  Spark and DuckDB and compares the results.

## Deploy to Databricks

> **Status:** the deployment files are validated against the official Databricks schema, and the Databricks code is
> tested with stand-ins. It has **not yet been run in a real workspace**, so expect to adjust some settings.

You need the [Databricks CLI](https://docs.databricks.com/dev-tools/cli/), a Unity Catalog catalog, a SQL warehouse, a
Lakebase project, and user authorization turned on for Databricks Apps.

1. Create `.databricks/bundle/dev/variable-overrides.json`, which git ignores:

   ```json
   {
     "catalog": "main",
     "warehouse_id": "...",
     "postgres_branch": "projects/<project>/branches/<branch>",
     "postgres_database": "projects/<project>/branches/<branch>/databases/<database-id>"
   }
   ```

2. Deploy, load the data, and start the app:

   ```bash
   databricks auth login --host https://<your-workspace>
   databricks bundle validate
   databricks bundle deploy
   databricks bundle run refresh
   databricks bundle run control_tower
   ```

3. Give planners `USE CATALOG`, `USE SCHEMA` and `SELECT` on the schema, and `CAN USE` on the warehouse.

Optional extras, each switched on by a variable:

| Variable | What it adds |
|---|---|
| `genie_space_id` | Free-form questions. Create a Genie space on `order_features`, `order_risk` and `supplier_options`, and share it with planners |
| `explain_endpoint` | Better-written explanations from a chat model serving endpoint |
| `contract_index` | Contract search with an AI Search index on `contract_clauses` (key `clause_id`, text column `text`, synced columns `supplier` and `section`). Give the app's service principal `SELECT` on it. Worthwhile once suppliers have long contracts |

Running this costs money for compute, Lakebase, and any optional endpoint. Remove it with `databricks bundle destroy`.

## Using real SAP data

Replace the `load_demo_data` task with your own ingestion. It has to fill `raw_ekko`, `raw_ekpo`, `raw_eket`,
`raw_ekbe`, `raw_lfa1`, `raw_mard` and `contract_clauses` with the columns listed in `src/control_tower/demo_data.py`.
Customers with SAP Business Data Cloud can share data with Databricks through its
[connector](https://docs.databricks.com/aws/en/delta-sharing/sap-bdc) and map it to these tables.

Current limits: one currency, no unit conversion, and an order with several schedule lines is judged by its last date.
Decisions are recorded in the app and **not written back to SAP**.

## Tests

```bash
uv run --all-extras pytest
uv run --all-extras --group spark pytest tests/test_spark.py   # needs Java 17 or later
```
