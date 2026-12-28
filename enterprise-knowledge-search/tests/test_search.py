"""Runs against a real Postgres with pgvector. Set TEST_DATABASE_URL to an owner connection."""

import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

import jwt
import numpy as np
import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import make_conninfo

from knowledge_search.answer import Answer, AnswerUnavailable, ClaudeAnswerer
from knowledge_search.api import create_app
from knowledge_search.auth import TokenVerifier, demo_token
from knowledge_search.config import ApiSettings
from knowledge_search.documents import Document, load_folder, parse, split
from knowledge_search.evaluate import count_leaks
from knowledge_search.store import Passage, SearchStore, ingest, migrate

ADMIN = os.environ.get("TEST_DATABASE_URL", "")
APP = make_conninfo(ADMIN, user="ks_test_app", password="ks_test_app") if ADMIN else ""
DATA = Path(__file__).parent.parent / "data"
needs_db = pytest.mark.skipif(not ADMIN, reason="TEST_DATABASE_URL is not set")


def fake_embed(texts):
    """Bag of hashed words: no download, same result every time."""
    out = []
    for text in texts:
        vector = np.zeros(384, dtype=np.float32)
        for word in text.lower().split():
            vector[int(hashlib.sha256(word.encode()).hexdigest(), 16) % 384] += 1
        out.append(vector / max(np.linalg.norm(vector), 1e-9))
    return out


@pytest.fixture(scope="module")
def store():
    with psycopg.connect(ADMIN) as db:
        db.execute("DROP TABLE IF EXISTS chunks, documents")
    migrate(ADMIN, APP)
    migrate(ADMIN, APP)  # running it twice is fine
    ingest(ADMIN, load_folder(DATA / "corpus"), fake_embed)
    store = SearchStore(APP, fake_embed)
    yield store
    store.close()


def settings(**kwargs):
    return ApiSettings(_env_file=None, jwt_secret="x" * 32, **kwargs)


def client(store, answerer=None):
    return TestClient(create_app(store, TokenVerifier(settings()), answerer))


def auth(*groups):
    return {"Authorization": f"Bearer {demo_token(settings(), 'ana', list(groups))}"}


@needs_db
def test_results_respect_groups(store):
    question = "Project Falcon indicative price"
    assert store.search(question, ["executives"])[0].path == "finance/acquisition.md"
    assert all(p.path != "finance/acquisition.md" for p in store.search(question, ["all-staff", "finance"], limit=20))
    assert store.search(question, []) == []


@needs_db
def test_no_leaks_across_the_question_set(store):
    leaks, attempts = count_leaks(store, DATA / "questions.jsonl")
    assert (leaks, attempts > 30) == (0, True)


@needs_db
def test_database_enforces_permissions_without_help_from_the_app(store):
    with psycopg.connect(APP) as db:
        assert db.execute("SELECT count(*) FROM chunks").fetchone() == (0,)
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.execute("DELETE FROM documents")


@needs_db
def test_groups_do_not_stick_to_a_pooled_connection(store):
    store.search("salary", ["hr"])
    with store._pool.connection() as db:
        assert db.execute("SELECT count(*) FROM documents").fetchone() == (0,)


@needs_db
def test_owner_connection_is_refused(store):
    with pytest.raises(RuntimeError, match="row-level security"):
        SearchStore(ADMIN, fake_embed)


@needs_db
def test_permissions_do_not_starve_vector_search(store):
    """The nearest 500 passages are hidden; the search must keep going until it finds visible ones."""
    near = [Document(f"x/{i}.md", "Secret", ("nobody",), f"# Zebra\nzebra facts {i}") for i in range(500)]
    base = load_folder(DATA / "corpus")
    try:
        ingest(ADMIN, base + near, fake_embed)
        assert len(store.search("zebra zebra", ["all-staff"], mode="vector")) == 5
    finally:
        ingest(ADMIN, base, fake_embed)


@needs_db
def test_ingest_is_incremental_and_removes_deleted_files(store):
    documents = load_folder(DATA / "corpus")
    again = ingest(ADMIN, documents, fake_embed)
    assert (again.changed, again.removed) == (0, 0)
    extra = Document("tmp.md", "Quokka", ("all-staff",), "quokka handbook")
    assert ingest(ADMIN, [*documents, extra], fake_embed).changed == 1
    assert store.search("quokka", ["all-staff"], mode="keyword")[0].path == "tmp.md"
    assert ingest(ADMIN, documents, fake_embed).removed == 1
    assert store.search("quokka", ["all-staff"], mode="keyword") == []


@needs_db
@pytest.mark.parametrize("text", ["'); DROP TABLE documents; --", "the of and", "a & | ! b:*", "???"])
def test_odd_questions_do_not_break_search(store, text):
    store.search(text, ["all-staff"])


@needs_db
def test_api_needs_a_valid_token(store):
    api = client(store)
    body = {"question": "salary bands"}
    assert api.post("/search", json=body).status_code in (401, 403)
    claims = {"sub": "eve", "groups": ["hr"], "aud": "knowledge-search", "iss": "knowledge-search-demo", "exp": 1}
    good = "x" * 32
    for token in (
        jwt.encode(claims, good, "HS256"),  # expired
        jwt.encode({**claims, "exp": 9999999999}, "y" * 32, "HS256"),  # wrong key
        jwt.encode({**claims, "exp": 9999999999, "aud": "other"}, good, "HS256"),
        jwt.encode({**claims, "exp": 9999999999}, None, "none"),
    ):
        assert api.post("/search", json=body, headers={"Authorization": f"Bearer {token}"}).status_code == 401
    # Groups come from the token; extra fields in the body change nothing.
    response = api.post("/search", json={**body, "groups": ["hr"]}, headers=auth("all-staff"))
    assert all(p["path"] != "hr/salary-bands.md" for p in response.json()["passages"])


@needs_db
def test_ask_always_returns_passages(store):
    body = {"question": "hotel limit"}

    def broken(question, passages):
        raise AnswerUnavailable("down")

    for answerer, status in (
        (None, "not_configured"),
        (broken, "unavailable"),
        (lambda q, p: Answer(text="160 EUR", citations=[]), "ok"),
    ):
        data = client(store, answerer).post("/ask", json=body, headers=auth("all-staff")).json()
        assert data["answer_status"] == status and data["passages"]
    assert client(store).post("/ask", json=body, headers=auth()).json()["answer_status"] == "no_results"
    assert client(store).get("/healthz").json() == {"status": "ok"}


def test_documents_without_groups_are_refused():
    with pytest.raises(ValueError, match="required"):
        parse("a.md", "---\ntitle: Secret plan\n---\ntext")
    with pytest.raises(ValueError, match="header"):
        parse("a.md", "text")


def test_long_sections_overlap_and_lose_nothing():
    words = [f"w{i}" for i in range(400)]
    chunks = split(Document("a.md", "T", ("g",), "# H\n" + " ".join(words)))
    assert len(chunks) == 3 and chunks[0].heading == "T > H"
    assert {w for c in chunks for w in c.body.split()} == set(words)


def test_claude_answer_maps_citations_to_documents():
    passages = [Passage(1, "a.md", "A", "A > x", "text a", 1.0), Passage(2, "b.md", "B", "B > y", "28 days", 0.5)]
    citation = SimpleNamespace(document_index=1, cited_text="28 days ")
    response = SimpleNamespace(
        stop_reason="end_turn", content=[SimpleNamespace(type="text", text="28 days.", citations=[citation])]
    )
    sent = {}
    fake = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: sent.update(kw) or response))
    answer = ClaudeAnswerer("some-model", fake)("How many?", passages)
    assert answer.citations[0].path == "b.md" and answer.citations[0].quote == "28 days"
    assert [b["type"] for b in sent["messages"][0]["content"]] == ["document", "document", "text"]
    response.stop_reason = "refusal"
    with pytest.raises(AnswerUnavailable):
        ClaudeAnswerer("some-model", fake)("How many?", passages)
