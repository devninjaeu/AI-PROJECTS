"""A scripted MCP client: what an AI assistant would do, without needing a model."""

import asyncio
import json
from datetime import date, timedelta

from mcp import Client, StdioServerParameters


async def main() -> None:
    async with Client(StdioServerParameters(command="sap-mcp-server")) as client:

        async def call(tool: str, **arguments: object) -> dict:
            result = await client.call_tool(tool, arguments)
            print(f"\n> {tool}({json.dumps(arguments)})")
            if result.is_error:
                raise SystemExit(f"Error: {result.content[0].text}\nIs the mock running? uv run sap-mcp-mock")
            print(json.dumps(result.structured_content, indent=2))
            return result.structured_content

        await call("search_purchase_orders", supplier="1000010")
        await call("get_purchase_order", purchase_order="4500000101")
        await call("get_material_stock", material="PUMP-100")
        if "propose_delivery_date_change" in {t.name for t in (await client.list_tools()).tools}:
            proposal = await call(
                "propose_delivery_date_change",
                purchase_order="4500000101",
                item="10",
                schedule_line="1",
                new_delivery_date=str(date.today() + timedelta(days=45)),
                reason="Supplier reported a shortage; plant 1020 has stock to cover the gap",
            )
            print(f"\nSAP is unchanged. To approve: uv run sap-mcp-approve approve {proposal['proposal_id']}")


asyncio.run(main())
