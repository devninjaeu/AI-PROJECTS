# AI Projects: agents, SAP and data integration

Working reference projects for connecting AI to business systems safely. Each one solves a problem companies really
have, runs on a laptop with made-up data, and comes with tests and measured results.

| Project | The problem it solves | Built with |
|---|---|---|
| [**SAP MCP Server**](sap-mcp-server) | Let AI assistants work with SAP purchasing data, without letting them change anything unapproved | MCP, SAP OData, Python, SQLite |
| [**Supply Chain Control Tower**](sap-supply-chain-control-tower) | Spot late SAP orders before they are late, and decide what to do | Databricks Apps, Lakeflow, MLflow, Genie, Lakebase, FastAPI |
| [**Enterprise Knowledge Search**](enterprise-knowledge-search) | Answer questions from company documents, showing each person only what they may read | Postgres, pgvector, RAG, Claude, FastAPI |

![The Supply Chain Control Tower](sap-supply-chain-control-tower/docs/screenshot.png)

## What they have in common

- **People stay in control.** AI can suggest. A person approves.
- **Permissions are enforced by the system**, in the database or the server, never by asking a model to behave.
- **Results are measured**, including the ones that are not flattering.
- **Limits are written down.** Each README says what was tested, and what to check before production.

These are reference implementations with invented data and company names. They are not client work, and are not
affiliated with SAP, Databricks or Anthropic.

## Run one

Each project is independent and has its own quick start. The fastest to try needs only
[uv](https://docs.astral.sh/uv/):

```bash
git clone https://github.com/devninjaeu/AI-PROJECTS.git
cd AI-PROJECTS/sap-supply-chain-control-tower
uv run --extra local control-tower     # then open http://localhost:8001
```

## Work with me

I am available for contract work on AI agents, SAP and data integration. Reach me through my
[GitHub profile](https://github.com/devninjaeu).

## Licence

[MIT](LICENSE). Use the code freely, including commercially.
