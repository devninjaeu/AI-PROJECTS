import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Annotated

import psycopg
from fastapi import Depends, FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg_pool import PoolTimeout
from pydantic import BaseModel, Field

from .answer import Answer, Answerer, AnswerUnavailable, ClaudeAnswerer
from .auth import InvalidToken, TokenVerifier, User
from .config import ApiSettings
from .embed import load_embedder
from .store import Mode, Passage, SearchStore

log = logging.getLogger("knowledge_search")


class Query(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    limit: int = Field(default=5, ge=1, le=20)


class SearchResponse(BaseModel):
    passages: list[Passage]


class AskResponse(SearchResponse):
    answer: Answer | None
    # "ok", "no_results", "not_configured" or "unavailable". Passages are returned in every case.
    answer_status: str


def create_app(store: SearchStore, verify: TokenVerifier, answerer: Answerer | None, mode: Mode = "hybrid") -> FastAPI:
    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        store.close()

    app = FastAPI(title="Enterprise Knowledge Search", lifespan=lifespan)

    def current_user(token: Annotated[HTTPAuthorizationCredentials, Depends(HTTPBearer())]) -> User:
        try:
            return verify(token.credentials)
        except InvalidToken:
            raise HTTPException(401, "Invalid or expired token", {"WWW-Authenticate": "Bearer"}) from None

    CurrentUser = Annotated[User, Depends(current_user)]

    def find(query: Query, user: User) -> list[Passage]:
        passages = store.search(query.question, user.groups, limit=query.limit, mode=mode)
        # Log what was shown to whom, but not the question: questions can be sensitive.
        log.info("search user=%s results=%s", user.sub, [p.path for p in passages])
        return passages

    @app.post("/search")
    def search(query: Query, user: CurrentUser) -> SearchResponse:
        return SearchResponse(passages=find(query, user))

    @app.post("/ask")
    def ask(query: Query, user: CurrentUser) -> AskResponse:
        passages = find(query, user)
        if not passages:
            return AskResponse(passages=[], answer=None, answer_status="no_results")
        if answerer is None:
            return AskResponse(passages=passages, answer=None, answer_status="not_configured")
        try:
            return AskResponse(passages=passages, answer=answerer(query.question, passages), answer_status="ok")
        except AnswerUnavailable as exc:
            log.warning("no answer: %s", exc)
            return AskResponse(passages=passages, answer=None, answer_status="unavailable")

    @app.get("/healthz")
    def health() -> dict[str, str]:
        try:
            store.ping()
        except (psycopg.Error, PoolTimeout):
            raise HTTPException(503, "Database unavailable") from None
        return {"status": "ok"}

    return app


def build() -> FastAPI:
    logging.basicConfig(level=logging.INFO)
    settings = ApiSettings()
    store = SearchStore(settings.app_url, load_embedder(settings))
    answerer = ClaudeAnswerer(settings.answer_model) if settings.answer_model else None
    return create_app(store, TokenVerifier(settings), answerer, settings.search_mode)
