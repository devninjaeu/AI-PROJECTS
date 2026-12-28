"""Postgres: schema, loading, and permission-aware hybrid search."""

from collections.abc import Sequence
from dataclasses import dataclass
from importlib.resources import files
from typing import Literal

import psycopg
from pgvector.psycopg import register_vector
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import class_row
from psycopg_pool import ConnectionPool

from .documents import Document, split
from .embed import Embedder

Mode = Literal["hybrid", "vector", "keyword"]


@dataclass(frozen=True)
class Passage:
    chunk_id: int
    path: str
    title: str
    heading: str
    body: str
    score: float


@dataclass(frozen=True)
class IngestResult:
    changed: int
    unchanged: int
    removed: int


def migrate(admin_url: str, app_url: str) -> None:
    """Create the schema, and the restricted role named in the app URL."""
    app = conninfo_to_dict(app_url)
    role = sql.Identifier(str(app["user"]))
    with psycopg.connect(admin_url) as db:
        db.execute(files(__package__).joinpath("schema.sql").read_text())
        if not db.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (app["user"],)).fetchone():
            db.execute(sql.SQL("CREATE ROLE {} LOGIN").format(role))
        if app.get("password"):
            db.execute(sql.SQL("ALTER ROLE {} PASSWORD {}").format(role, sql.Literal(app["password"])))
        db.execute(sql.SQL("GRANT SELECT ON documents, chunks TO {}").format(role))


def ingest(admin_url: str, documents: Sequence[Document], embed: Embedder) -> IngestResult:
    """Make the index match `documents` exactly, in one transaction. Unchanged files are not embedded again."""
    changed = 0
    with psycopg.connect(admin_url) as db:
        register_vector(db)
        known = dict(db.execute("SELECT path, content_hash FROM documents").fetchall())
        gone = sorted(known.keys() - {d.path for d in documents})
        db.execute("DELETE FROM documents WHERE path = ANY(%s)", (gone,))
        for document in documents:
            if known.get(document.path) == document.hash:
                continue
            changed += 1
            db.execute("DELETE FROM documents WHERE path = %s", (document.path,))
            row = db.execute(
                "INSERT INTO documents (path, title, allowed_groups, content_hash)"
                " VALUES (%s, %s, %s, %s) RETURNING id",
                (document.path, document.title, list(document.groups), document.hash),
            ).fetchone()
            chunks = split(document)
            vectors = embed([f"{c.heading}\n{c.body}" for c in chunks])
            with db.cursor() as cursor:
                cursor.executemany(
                    "INSERT INTO chunks (document_id, heading, body, embedding) VALUES (%s, %s, %s, %s)",
                    [(row[0], c.heading, c.body, v) for c, v in zip(chunks, vectors, strict=True)],
                )
    return IngestResult(changed, len(documents) - changed, len(gone))


# Reciprocal rank fusion: each list votes with 1 / (60 + rank). It needs no tuning between
# cosine distances and keyword scores, which are not on the same scale.
_SEARCH = """
WITH by_vector AS (
    SELECT id, row_number() OVER (ORDER BY distance, id) AS rank FROM (
        SELECT id, embedding <=> %(vector)s AS distance FROM chunks
        WHERE %(use_vector)s ORDER BY distance LIMIT %(pool)s
    ) nearest
), wanted AS (
    -- Match any of the words, not all of them: people type whole questions.
    SELECT replace(plainto_tsquery('english', %(text)s)::text, '&', '|')::tsquery AS query
), by_keyword AS (
    SELECT id, row_number() OVER (ORDER BY score DESC, id) AS rank FROM (
        SELECT id, ts_rank_cd(keywords, query, 1) AS score FROM chunks, wanted
        WHERE %(use_keyword)s AND keywords @@ query ORDER BY score DESC LIMIT %(pool)s
    ) matches
), fused AS (
    SELECT id, sum(1.0 / (60 + rank)) AS score
    FROM (SELECT * FROM by_vector UNION ALL SELECT * FROM by_keyword) votes GROUP BY id
)
SELECT c.id AS chunk_id, d.path, d.title, c.heading, c.body, f.score::float8 AS score
FROM fused f JOIN chunks c USING (id) JOIN documents d ON d.id = c.document_id
ORDER BY f.score DESC, c.id LIMIT %(limit)s
"""


class SearchStore:
    def __init__(self, app_url: str, embed: Embedder):
        self._embed = embed
        self._pool = ConnectionPool(app_url, min_size=1, max_size=10, configure=self._configure, open=True)
        with self._pool.connection() as db:
            if not db.execute("SELECT row_security_active('documents') AND row_security_active('chunks')").fetchone()[
                0
            ]:
                raise RuntimeError("The app role bypasses row-level security. Use the restricted role, not the owner.")

    @staticmethod
    def _configure(db: psycopg.Connection) -> None:
        register_vector(db)
        db.commit()

    def close(self) -> None:
        self._pool.close()

    def ping(self) -> None:
        with self._pool.connection() as db:
            db.execute("SELECT 1")

    def search(self, text: str, groups: Sequence[str], *, limit: int = 5, mode: Mode = "hybrid") -> list[Passage]:
        vector = self._embed([text])[0]
        # `true` limits both settings to this transaction, so a pooled connection cannot carry over someone's groups.
        with self._pool.connection() as db, db.transaction(), db.cursor(row_factory=class_row(Passage)) as cursor:
            cursor.execute(
                "SELECT set_config('app.groups', %s::text[]::text, true),"
                # Keep scanning when permissions filter out the nearest neighbours.
                " set_config('hnsw.iterative_scan', 'strict_order', true)",
                (list(groups),),
            )
            cursor.execute(
                _SEARCH,
                {
                    "vector": vector,
                    "text": text,
                    "limit": limit,
                    "pool": max(40, limit),
                    "use_vector": mode != "keyword",
                    "use_keyword": mode != "vector",
                },
            )
            return cursor.fetchall()
