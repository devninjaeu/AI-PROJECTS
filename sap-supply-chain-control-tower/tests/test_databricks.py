"""The Databricks code against stand-ins. This checks our logic, not a real workspace."""

from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import MagicMock

import pytest
import yaml
from fastapi.testclient import TestClient

from control_tower import databricks
from control_tower.api import create_app
from control_tower.backend import User

ROOT = Path(__file__).parent.parent
USER = User("ana@example.com", "user-token")


@pytest.fixture
def cloud(monkeypatch):
    for name, value in {
        "DATABRICKS_WAREHOUSE_ID": "w1",
        "CATALOG": "main",
        "SCHEMA": "tower",
        "GENIE_SPACE_ID": "g1",
        "CONTRACT_INDEX": "main.tower.idx",
        "EXPLAIN_ENDPOINT": "chat",
    }.items():
        monkeypatch.setenv(name, value)
    connect, workspace = MagicMock(), MagicMock()
    monkeypatch.setattr(databricks, "Config", lambda: NS(host="https://example.cloud"))
    monkeypatch.setattr(databricks, "WorkspaceClient", workspace)
    monkeypatch.setattr(databricks.dbsql, "connect", connect)
    return NS(backend=databricks.DatabricksBackend(), connect=connect, workspace=workspace)


def test_queries_run_as_the_signed_in_user(cloud):
    cloud.backend.query("SELECT 1", USER, {"a": 1})
    arguments = cloud.connect.call_args.kwargs
    assert (arguments["access_token"], arguments["server_hostname"]) == ("user-token", "example.cloud")
    assert (arguments["catalog"], arguments["schema"]) == ("main", "tower")


def test_no_user_token_means_no_access(cloud):
    client = TestClient(create_app(cloud.backend))
    assert client.get("/api/overview").status_code == 401
    assert client.get("/api/overview", headers={"X-Forwarded-Email": "ana@example.com"}).status_code == 401
    cloud.connect.assert_not_called()


def test_genie_runs_as_the_user_and_returns_rows(cloud):
    genie = cloud.workspace.return_value.genie
    genie.start_conversation_and_wait.return_value = NS(
        conversation_id="c",
        message_id="m",
        attachments=[NS(attachment_id="a", text=None, query=NS(query="SELECT 1", description="One"))],
    )
    genie.get_message_attachment_query_result.return_value = NS(
        statement_response=NS(manifest=NS(schema=NS(columns=[NS(name="n")])), result=NS(data_array=[["1"]]))
    )
    answer = cloud.backend.ask("How many?", USER)
    assert (answer.text, answer.sql, answer.rows) == ("One", "SELECT 1", [{"n": "1"}])
    assert cloud.workspace.call_args.kwargs["token"] == "user-token"


def test_contract_search_is_limited_to_the_supplier(cloud):
    index = cloud.workspace.return_value.vector_search_indexes
    index.query_index.return_value = NS(result=NS(data_array=[["Late delivery", "text", 0.9]]))
    assert cloud.backend.clauses("S1", USER)[0].section == "Late delivery"
    assert index.query_index.call_args.kwargs["filters_json"] == '{"supplier": "S1"}'


def test_bundle_matches_the_code():
    app = yaml.safe_load((ROOT / "resources/app.yml").read_text())["resources"]["apps"]["control_tower"]
    resources = {r["name"] for r in app["resources"]}
    assert {e["value_from"] for e in app["config"]["env"] if "value_from" in e} <= resources
    used = set(
        __import__("re").findall(
            r'environ(?:\.get\(|\[)"(\w+)"',
            "".join((ROOT / "src/control_tower" / f).read_text() for f in ("api.py", "databricks.py")),
        )
    )
    assert used - {"DATABRICKS_APP_PORT"} <= {e["name"] for e in app["config"]["env"]}
