import argparse
from pathlib import Path

from .auth import demo_token
from .config import Settings
from .documents import load_folder
from .embed import load_embedder
from .evaluate import count_leaks, evaluate
from .store import SearchStore, ingest, migrate


def main() -> None:
    parser = argparse.ArgumentParser(prog="knowledge-search")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("migrate", help="create the schema and the restricted role")
    commands.add_parser("ingest", help="make the index match a folder").add_argument("folder", type=Path)
    token = commands.add_parser("token", help="create a demo access token")
    token.add_argument("user")
    token.add_argument("groups", nargs="+")
    commands.add_parser("evaluate", help="measure retrieval quality").add_argument("questions", type=Path)
    serve = commands.add_parser("serve", help="run the API")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    settings = Settings()

    if args.command == "migrate":
        migrate(settings.admin_url, settings.app_url)
        print("Schema is ready.")
    elif args.command == "ingest":
        documents = load_folder(args.folder)
        if not documents:
            # An empty folder is more likely a wrong path than a wish to delete everything.
            parser.error(f"no .md files in {args.folder}")
        result = ingest(settings.admin_url, documents, load_embedder(settings))
        print(f"{result.changed} changed, {result.unchanged} unchanged, {result.removed} removed")
    elif args.command == "token":
        print(demo_token(settings, args.user, args.groups))
    elif args.command == "evaluate":
        store = SearchStore(settings.app_url, load_embedder(settings))
        print(f"{'mode':<10}{'hit@1':>8}{'hit@3':>8}{'MRR':>8}")
        for mode, m in evaluate(store, args.questions).items():
            print(f"{mode:<10}{m['hit@1']:>8.2f}{m['hit@3']:>8.2f}{m['MRR']:>8.2f}")
        leaks, attempts = count_leaks(store, args.questions)
        print(f"\nPermission leaks: {leaks} in {attempts} attempts")
        store.close()
        raise SystemExit(1 if leaks else 0)
    else:
        import uvicorn

        uvicorn.run("knowledge_search.api:build", factory=True, host=args.host, port=args.port)
