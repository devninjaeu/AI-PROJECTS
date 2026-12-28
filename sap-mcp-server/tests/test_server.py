"""End to end: a real MCP client, the real server and OData client, and the mock SAP Gateway."""

import asyncio
import sqlite3
from datetime import UTC, date, datetime, timedelta

import httpx
import pytest
from mcp import Client

from sap_mcp.config import Settings
from sap_mcp.mock_sap import create_app
from sap_mcp.odata import ConcurrentChangeError, SapClient, SapError, format_date, literal, parse_date
from sap_mcp.purchasing import Purchasing
from sap_mcp.server import build_server
from sap_mcp.state import State

LINE = {"purchase_order": "4500000101", "item": "10", "schedule_line": "1"}
NEW_DATE = datetime.now(UTC).date() + timedelta(days=40)


class World:
    def __init__(self, tmp_path, **settings):
        self.settings = Settings(_env_file=None, state_db=tmp_path / "s.db", **{"enable_proposals": True, **settings})
        self.app = create_app()
        self.state = State(self.settings.state_db)
        sap = SapClient(self.settings, httpx.ASGITransport(self.app))
        self.purchasing = Purchasing(sap, self.state, self.settings)
        self.server = build_server(self.purchasing)

    def call(self, tool, **arguments):
        async def go():
            async with Client(self.server) as client:
                return await client.call_tool(tool, arguments)

        return asyncio.run(go())

    def ok(self, tool, **arguments):
        result = self.call(tool, **arguments)
        assert not result.is_error, result.content
        content = result.structured_content
        return content["result"] if set(content) == {"result"} else content

    def tools(self):
        async def go():
            async with Client(self.server) as client:
                return {t.name for t in (await client.list_tools()).tools}

        return asyncio.run(go())

    def propose(self):
        return self.ok(
            "propose_delivery_date_change",
            **LINE,
            new_delivery_date=str(NEW_DATE),
            reason="Supplier confirmed a capacity shortage",
        )["proposal_id"]

    def sap_date(self):
        return parse_date(self.app.state.data["lines"][0]["ScheduleLineDeliveryDate"])


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def test_search_returns_only_allowed_company_codes(world):
    orders = world.ok("search_purchase_orders")
    assert [o["purchase_order"] for o in orders] == ["4500000103", "4500000102", "4500000101"]


def test_search_filters(world):
    assert len(world.ok("search_purchase_orders", supplier="1000010")) == 2
    recent = str(datetime.now(UTC).date() - timedelta(days=5))
    assert len(world.ok("search_purchase_orders", ordered_after=recent)) == 1


def test_out_of_scope_order_looks_missing(world):
    hidden = world.call("get_purchase_order", purchase_order="4500000900")
    missing = world.call("get_purchase_order", purchase_order="4599999999")
    assert hidden.is_error and missing.is_error
    assert hidden.content[0].text == missing.content[0].text


def test_empty_scope_means_no_data(tmp_path):
    assert World(tmp_path, allowed_company_codes="").ok("search_purchase_orders") == []


def test_order_supplier_and_stock(world):
    order = world.ok("get_purchase_order", purchase_order="4500000101")
    assert [i["material"] for i in order["items"]] == ["PUMP-100", "SEAL-200"]
    assert world.ok("get_supplier", supplier="1000030")["purchasing_blocked"] is True
    assert [s["plant"] for s in world.ok("get_material_stock", material="PUMP-100")] == ["1010", "1020"]


def test_stock_is_limited_to_allowed_plants(world):
    assert world.ok("get_material_stock", material="CHIP-900") == []
    assert world.ok("get_material_stock", material="CHIP-900", plant="2020") == []


def test_identifiers_with_odata_syntax_are_refused(world):
    assert world.call("get_supplier", supplier="1' or '1' eq '1").is_error
    assert literal("a' or 'b") == "'a'' or ''b'"


def test_write_tool_is_absent_by_default(tmp_path):
    names = World(tmp_path, enable_proposals=False).tools()
    assert "propose_delivery_date_change" not in names


def test_no_tool_can_approve(world):
    assert not any("approve" in name for name in world.tools())


def test_proposal_changes_sap_only_after_approval(world):
    before = world.sap_date()
    proposal = world.propose()
    assert world.sap_date() == before
    asyncio.run(world.purchasing.approve(proposal, "alice"))
    assert world.sap_date() == NEW_DATE
    assert world.ok("get_proposal", proposal_id=proposal)["status"] == "executed"
    with pytest.raises(SapError, match="not pending"):
        asyncio.run(world.purchasing.approve(proposal, "bob"))


def test_approval_fails_if_sap_changed_meanwhile(world):
    proposal = world.propose()
    line = world.app.state.data["lines"][0]
    line["ScheduleLineDeliveryDate"], line["_version"] = format_date(date(2030, 1, 1)), 2
    with pytest.raises(ConcurrentChangeError):
        asyncio.run(world.purchasing.approve(proposal, "alice"))
    assert world.sap_date() == date(2030, 1, 1)
    assert world.state.proposal(proposal)["status"] == "failed"


def test_rejected_and_expired_proposals_cannot_run(world, tmp_path):
    rejected = world.propose()
    world.purchasing.reject(rejected, "alice")
    other = tmp_path / "expired"
    other.mkdir()
    expired_world = World(other, proposal_ttl_hours=0)
    expired = expired_world.propose()
    assert expired_world.state.proposal(expired)["status"] == "expired"
    for w, p in ((world, rejected), (expired_world, expired)):
        with pytest.raises(SapError, match="not pending"):
            asyncio.run(w.purchasing.approve(p, "alice"))


def test_bad_proposals_are_refused(world):
    for new in (str(date(2020, 1, 1)), str(world.sap_date())):
        result = world.call("propose_delivery_date_change", **LINE, new_delivery_date=new, reason="long enough reason")
        assert result.is_error
    assert world.state.pending() == []


def test_every_call_is_audited_and_the_log_is_append_only(world):
    world.ok("get_supplier", supplier="1000010")
    world.call("get_supplier", supplier="999")
    assert [e["outcome"] for e in world.state.audit_entries()] == ["error", "ok"]
    with pytest.raises(sqlite3.IntegrityError):
        sqlite3.connect(world.settings.state_db).execute("DELETE FROM audit")


def test_wrong_password_gives_a_clean_error(tmp_path):
    result = World(tmp_path, password="wrong").call("get_supplier", supplier="1000010")
    assert result.is_error and "refused access" in result.content[0].text
