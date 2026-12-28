"""What the app needs from its platform. There is a local version and a Databricks version."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from pydantic import BaseModel

from .recommend import Clause

Rows = list[dict[str, Any]]


@dataclass(frozen=True)
class User:
    email: str
    token: str | None = None


class Answer(BaseModel):
    text: str
    sql: str | None = None
    rows: Rows = []


class Decision(BaseModel):
    order_line: str
    decision: str
    action: str
    comment: str
    risk: float | None
    decided_by: str
    decided_at: datetime


class Backend(Protocol):
    name: str
    signs_in_users: bool  # False only for the local demo, which has no sign-in
    write: Callable[[str], str] | None

    def query(self, sql: str, user: User, params: dict[str, Any] | None = None) -> Rows: ...
    def ask(self, question: str, user: User) -> Answer: ...
    def clauses(self, supplier: str, user: User) -> list[Clause]: ...
    def save_decision(self, decision: Decision) -> None: ...
    def decisions(self, order_line: str) -> list[Decision]: ...


def now() -> datetime:
    return datetime.now(UTC)
