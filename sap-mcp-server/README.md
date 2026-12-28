# SAP MCP Server

Lets an AI assistant answer purchasing questions from SAP S/4HANA, such as *"Which open orders do we have with
Nordwerk, and do we have enough pumps in stock until they arrive?"*. It can suggest a delivery date change, but
only a person can approve one.

It runs on your laptop against a mock SAP system with made-up data. No SAP licence is needed.

```mermaid
flowchart LR
    U[User] --> A[AI assistant<br/>MCP client]
    A -->|MCP over stdio| S[SAP MCP server<br/>typed tools, data scope]
    S -->|OData V2| SAP[(SAP S/4HANA<br/>or the mock)]
    S --> DB[(Audit log and<br/>proposals)]
    H[Approver] --> C[sap-mcp-approve]
    C --> DB
    C -->|CSRF token + If-Match| SAP
```

## Quick start

You need [uv](https://docs.astral.sh/uv/) and Python 3.12 or later.

```bash
cd sap-mcp-server
uv sync
cp .env.example .env
uv run sap-mcp-mock          # terminal 1: the mock SAP Gateway on port 8100
uv run python demo.py        # terminal 2: a scripted MCP client, no AI model or key needed
```

To use it from an assistant, add it to your MCP client. For Claude Desktop, put this in
`claude_desktop_config.json`, with the full path to this folder:

```json
{
  "mcpServers": {
    "sap": {
      "command": "uv",
      "args": ["--directory", "/full/path/to/sap-mcp-server", "run", "sap-mcp-server"]
    }
  }
}
```

Then review what the assistant proposed:

```bash
uv run sap-mcp-approve list
uv run sap-mcp-approve approve <proposal-id>
uv run sap-mcp-approve audit
```

## Tools

| Tool | What it does |
|---|---|
| `search_purchase_orders` | Lists orders by supplier or date |
| `get_purchase_order` | One order with items, prices and schedule lines |
| `get_supplier` | Supplier name and whether purchasing is blocked |
| `get_material_stock` | Unrestricted stock by plant and storage location |
| `propose_delivery_date_change` | Records a proposal. Only present if `SAP_ENABLE_PROPOSALS=true` |
| `get_proposal` | Shows whether a proposal was approved |

## Design decisions

- **The model cannot approve its own change.** There is no approval tool. Approval is a separate command, so a
  prompt injection in an SAP text field cannot trigger a write.
- **Data scope lives in code, not in the prompt.** Orders are limited to allowed company codes and stock to allowed
  plants. An order outside the scope looks exactly like one that does not exist.
- **Stale approvals fail safely.** A proposal keeps the ETag it was based on. If someone changes the order in SAP
  first, SAP refuses the update and nothing is overwritten.
- **One proposal runs once.** The approval claims the proposal in a single database update, and a failed write is
  never retried automatically, because a timeout does not prove that SAP did nothing.
- **Every tool call is logged** in a table that database triggers make append-only.

## Connecting a real SAP system

Set the values in `.env`. The technical user needs access to these services:

| Service | Used for |
|---|---|
| `API_PURCHASEORDER_PROCESS_SRV` | Orders and schedule lines |
| `API_BUSINESS_PARTNER` | Suppliers |
| `API_MATERIAL_STOCK_SRV` | Stock |

Check the following before relying on it:

- **It has only been tested against the mock**, which copies the OData V2 envelope, dates, CSRF tokens and ETags.
  Compare the entity and field names with your release in the SAP Business Accelerator Hub. Newer releases also offer
  OData V4 services.
- Sign-in is basic authentication with a technical user. For named users, replace it with OAuth in `odata.py`.
- Supplier master data is not scoped: any supplier number can be looked up.
- Run the approval command as a different operating system user, or on another machine, if the assistant also has
  shell access. Otherwise it could run that command itself. The same applies to the state database file.

## Tests

```bash
uv run pytest
uv run ruff check .
```

The tests use a real MCP client against the real server and the mock gateway.
