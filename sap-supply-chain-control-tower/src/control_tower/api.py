import json
import os
from importlib.resources import files
from typing import Annotated, Any, Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from . import queries
from .backend import Answer, Backend, Decision, User, now
from .recommend import Recommendation, recommend

OrderLine = Annotated[str, Path(pattern=r"^\d{1,10}-\d{1,5}$")]


class Question(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class NewDecision(BaseModel):
    decision: Literal["approve", "reject"]
    action: Literal["transfer_stock", "second_source", "expedite", "monitor"]
    comment: str = Field(default="", max_length=500)


def create_app(backend: Backend) -> FastAPI:
    app = FastAPI(title="Supply Chain Control Tower")

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Any) -> Response:
        response = await call_next(request)
        if not request.url.path.startswith(("/docs", "/openapi")):
            response.headers["Content-Security-Policy"] = "default-src 'self'"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def current_user(
        x_forwarded_email: Annotated[str | None, Header()] = None,
        x_forwarded_access_token: Annotated[str | None, Header()] = None,
    ) -> User:
        if not backend.signs_in_users:
            return User("local-user")
        # Databricks Apps signs people in and sets these headers; clients cannot reach the app around its proxy.
        if not x_forwarded_email or not x_forwarded_access_token:
            raise HTTPException(401, "Sign-in details are missing. Is user authorization turned on for this app?")
        return User(x_forwarded_email, x_forwarded_access_token)

    CurrentUser = Annotated[User, Depends(current_user)]

    def load(order_line: str, user: User) -> dict[str, Any]:
        rows = backend.query(queries.ORDER, user, {"order_line": order_line})
        if not rows:
            raise HTTPException(404, "No such open order line")
        return rows[0]

    def public(row: dict[str, Any]) -> dict[str, Any]:
        return {**row, "reasons": json.loads(row["reasons"] or "[]")}

    @app.get("/api/overview")
    def overview(user: CurrentUser) -> dict[str, Any]:
        return {
            "platform": backend.name,
            "user": user.email,
            "summary": backend.query(queries.SUMMARY, user)[0],
            "orders": [public(row) for row in backend.query(queries.ORDER_LIST, user)],
            "suggested_questions": list(queries.SUGGESTED_QUESTIONS),
        }

    @app.get("/api/orders/{order_line}")
    def order(order_line: OrderLine, user: CurrentUser) -> dict[str, Any]:
        found = load(order_line, user)
        advice: Recommendation = recommend(
            found,
            backend.query(queries.STOCK, user, {"material": found["material"], "plant": found["plant"]}),
            backend.query(queries.ALTERNATIVES, user, {"material": found["material"]}),
            backend.clauses(found["supplier"], user),
            now().date(),
            backend.write,
        )
        return {"order": public(found), "recommendation": advice, "decisions": backend.decisions(order_line)}

    @app.post("/api/orders/{order_line}/decisions", status_code=201)
    def decide(order_line: OrderLine, body: NewDecision, user: CurrentUser) -> Decision:
        found = load(order_line, user)  # nobody can decide on an order they may not see
        decision = Decision(
            order_line=order_line, risk=found["risk"], decided_by=user.email, decided_at=now(), **body.model_dump()
        )
        backend.save_decision(decision)
        return decision

    @app.post("/api/ask")
    def ask(body: Question, user: CurrentUser) -> Answer:
        return backend.ask(body.question, user)

    app.mount("/", StaticFiles(directory=str(files(__package__).joinpath("static")), html=True))
    return app


def build() -> FastAPI:
    if os.environ.get("CONTROL_TOWER_BACKEND") == "databricks":
        from .databricks import DatabricksBackend

        return create_app(DatabricksBackend())
    from .local import LocalBackend

    return create_app(LocalBackend())


def main() -> None:
    import uvicorn

    # Databricks Apps sets DATABRICKS_APP_PORT. Locally, listen on this machine only.
    port = os.environ.get("DATABRICKS_APP_PORT")
    host = "0.0.0.0" if port else "127.0.0.1"  # noqa: S104
    uvicorn.run("control_tower.api:build", factory=True, host=host, port=int(port or 8001))


if __name__ == "__main__":
    main()
