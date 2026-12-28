"""The transformations, as plain SELECT statements in Databricks SQL.

The same files run in the Lakeflow pipeline and in the local demo, so the tests cover what gets deployed.
"""

from importlib.resources import files

# In dependency order.
TABLES = ("order_lines", "order_features", "plant_stock", "supplier_options")
RAW_TABLES = ("raw_ekko", "raw_ekpo", "raw_eket", "raw_ekbe", "raw_lfa1", "raw_mard")


def select_for(table: str) -> str:
    return files(__package__).joinpath("sql", f"{table}.sql").read_text(encoding="utf-8")
