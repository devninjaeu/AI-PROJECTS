"""Human approval, deliberately outside the MCP server so that the assistant cannot reach it."""

import argparse
import asyncio
import getpass
import sys

from .config import Settings
from .odata import SapClient, SapError
from .purchasing import Purchasing
from .state import State


async def _run(args: argparse.Namespace) -> int:
    settings = Settings()
    state = State(settings.state_db)
    if args.command == "list":
        for p in state.pending():
            print(
                f"{p['id']}  PO {p['purchase_order']}/{p['item']}/{p['schedule_line']}  "
                f"{p['current_date_value']} -> {p['new_date_value']}\n    {p['reason']}"
            )
        if not state.pending():
            print("No pending proposals.")
        return 0
    if args.command == "audit":
        for e in reversed(state.audit_entries()):
            print(
                f"{e['at'][:19]}  {e['actor']:<12} {e['action']:<30} {e['outcome']:<6} {e['arguments']} {e['detail']}"
            )
        return 0
    sap = SapClient(settings)
    try:
        purchasing = Purchasing(sap, state, settings)
        actor = getpass.getuser()
        if args.command == "approve":
            result = await purchasing.approve(args.proposal_id, actor)
        else:
            result = purchasing.reject(args.proposal_id, actor)
        print(f"{result.proposal_id}: {result.status}")
        return 0
    except SapError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    finally:
        await sap.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Review changes proposed by an AI assistant")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="show pending proposals")
    commands.add_parser("audit", help="show the latest audit entries")
    for name in ("approve", "reject"):
        commands.add_parser(name).add_argument("proposal_id")
    raise SystemExit(asyncio.run(_run(parser.parse_args())))
