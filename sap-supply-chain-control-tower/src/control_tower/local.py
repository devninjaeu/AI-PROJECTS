"""Local demo: the same SQL and model on DuckDB, with made-up data. No Databricks account needed."""

import sqlite3
import threading
from pathlib import Path
from typing import Any

import duckdb
import sqlglot

from .backend import Answer, Decision, Rows, User
from .demo_data import generate
from .queries import CLAUSES, SUGGESTED_QUESTIONS
from .recommend import Clause
from .risk import score, train
from .transforms import TABLES, select_for


def to_duckdb(sql: str) -> str:
    return sqlglot.transpile(sql, read="databricks", write="duckdb")[0]


def build_database(frames: dict[str, Any]) -> duckdb.DuckDBPyConnection:
    db = duckdb.connect()
    for name, frame in frames.items():
        db.register("frame", frame)
        db.execute(f"CREATE TABLE {name} AS SELECT * FROM frame")  # noqa: S608 - our own table names
        db.unregister("frame")
    for table in TABLES:
        db.execute(f"CREATE TABLE {table} AS {to_duckdb(select_for(table))}")
    return db


class LocalBackend:
    name = "local demo"
    signs_in_users = False
    write = None

    def __init__(self, decisions_path: Path | str = "decisions.db"):
        self._db = build_database(generate())
        orders = self._db.execute("SELECT * FROM order_features").df()
        trained = train(orders)
        self.metrics = trained.metrics
        self._db.register("frame", score(trained.model, orders))
        self._db.execute("CREATE TABLE order_risk AS SELECT * FROM frame")  # noqa: S608 - our own table names
        self._lock = threading.Lock()
        self._decisions = sqlite3.connect(decisions_path, check_same_thread=False)
        self._decisions.execute(
            "CREATE TABLE IF NOT EXISTS decisions"
            " (id INTEGER PRIMARY KEY, order_line TEXT NOT NULL, body TEXT NOT NULL)"
        )

    def query(self, sql: str, user: User, params: dict[str, Any] | None = None) -> Rows:
        cursor = self._db.cursor()  # DuckDB connections are not thread-safe; cursors are separate connections
        result = cursor.execute(to_duckdb(sql), params or {})
        names = [column[0] for column in result.description]
        return [dict(zip(names, row, strict=True)) for row in result.fetchall()]

    def ask(self, question: str, user: User) -> Answer:
        sql = SUGGESTED_QUESTIONS.get(question.strip())
        if sql is None:
            return Answer(text="The local demo only answers the suggested questions. On Databricks, Genie answers any.")
        return Answer(
            text=question, sql="\n".join(x.strip() for x in sql.strip().splitlines()), rows=self.query(sql, user)
        )

    def clauses(self, supplier: str, user: User) -> list[Clause]:
        return [Clause(**row) for row in self.query(CLAUSES, user, {"supplier": supplier})]

    def save_decision(self, decision: Decision) -> None:
        with self._lock, self._decisions:
            self._decisions.execute(
                "INSERT INTO decisions (order_line, body) VALUES (?, ?)",
                (decision.order_line, decision.model_dump_json()),
            )

    def decisions(self, order_line: str) -> list[Decision]:
        with self._lock:
            rows = self._decisions.execute(
                "SELECT body FROM decisions WHERE order_line = ? ORDER BY id DESC", (order_line,)
            ).fetchall()
        return [Decision.model_validate_json(row[0]) for row in rows]
