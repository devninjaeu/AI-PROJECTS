# Enterprise Knowledge Search

Employees ask a question in plain English and get an answer from company documents, with quotes and sources. Each
person only gets results from documents they are allowed to read, and **the database itself enforces that**.

```mermaid
flowchart LR
    MD[Markdown files<br/>with allowed groups] -->|ingest, owner role| PG[(Postgres + pgvector<br/>row-level security)]
    U[Employee] -->|question + signed token| API[FastAPI]
    API -->|restricted role<br/>+ the user's groups| PG
    PG -->|permitted passages| API
    API -->|optional| LLM[Claude, with citations]
    LLM --> API --> U
```

## Quick start

You need Docker, [uv](https://docs.astral.sh/uv/) and Python 3.12 or 3.13.

```bash
cd enterprise-knowledge-search
uv sync
cp .env.example .env
docker compose up -d --wait
uv run knowledge-search migrate
uv run knowledge-search ingest data/corpus   # the first run downloads a 90 MB embedding model
uv run knowledge-search serve
```

In a second terminal, ask the same question as two different people:

```bash
ask() {
  curl -s localhost:8000/ask -H "Authorization: Bearer $1" -H "Content-Type: application/json" \
    -d '{"question": "What is the E4 pay range?", "limit": 2}' | python3 -m json.tool
}
ask "$(uv run knowledge-search token ana all-staff hr)"    # finds the salary bands
ask "$(uv run knowledge-search token ben all-staff)"       # does not
```

Without a model configured you get the matching passages. For written answers with citations, set `KS_ANSWER_MODEL` in
`.env` to a [Claude model ID](https://platform.claude.com/docs/en/about-claude/models/overview) and sign in with
`ant auth login` (or set `ANTHROPIC_API_KEY`; ant CLI:
<https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart>). The passages found for a question are then
sent to the Claude API. API documentation is at <http://localhost:8000/docs>.

## Measured results

Run `uv run knowledge-search evaluate data/questions.jsonl` to reproduce these. The set has 30 questions over 15 made-up
documents, with the `all-MiniLM-L6-v2` embedding model.

| Search mode | Right document first | In the top 3 | MRR |
|---|---|---|---|
| Keyword | 0.60 | 0.87 | 0.72 |
| Vector | 0.97 | 1.00 | 0.98 |
| Hybrid | 0.87 | 1.00 | 0.92 |

**Permission leaks: 0 in 48 attempts** to reach a restricted document as someone outside its groups.

On this small set, vector search alone beats hybrid. Hybrid is still the default because exact codes and part numbers
matter more as a collection grows, but that is an assumption, not something this set proves. Evaluate with your own
questions, then choose with `KS_SEARCH_MODE`.

## Design decisions

- **Permissions are in the database.** The API connects with a role that has row-level security. A forgotten filter in
  the code returns nothing instead of leaking. The API refuses to start if its role can bypass the rules.
- **Groups come only from the signed token**, never from the request, and they are reset after every transaction.
- **Permission filters do not empty the results.** A vector index normally finds the nearest passages first and filters
  afterwards, so a user with few permissions can get nothing. This uses pgvector's iterative scan, and there is a test
  with 500 hidden passages in the way.
- **Documents without groups are refused**, not treated as public.
- **An answer is optional, passages are not.** If the model is down or declines, the user still gets the sources.
- **Embeddings run locally**, so documents are not sent anywhere for indexing.

## Using your own documents

Put Markdown files in a folder, each starting with a title and the groups that may read it:

```markdown
---
title: Travel policy
groups: all-staff
---
# Hotels
...
```

Run `ingest` again after changes. It only processes changed files, and removes documents whose files are gone.

## Before production

- Replace the demo secret with your identity provider: remove `KS_JWT_SECRET` and set `KS_JWT_JWKS_URL`,
  `KS_JWT_ISSUER` and `KS_JWT_AUDIENCE`. The token needs a `groups` claim.
- Change the database passwords, and put the API behind HTTPS with rate limiting.
- Group changes take effect when a user's token is renewed, so keep token lifetimes short.
- PDF and Office files need converting to Markdown first.
- The written-answer step is tested with a stand-in client, not with live model calls.

## Tests

```bash
docker compose exec db createdb -U ks_owner kstest
TEST_DATABASE_URL=postgresql://ks_owner:change-me-owner@localhost:5433/kstest uv run pytest
```

The tests drop and recreate their tables, so always use a separate database. Without `TEST_DATABASE_URL`, the database
tests are skipped.
