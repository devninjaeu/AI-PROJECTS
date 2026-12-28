CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS documents (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    path           text   NOT NULL UNIQUE,
    title          text   NOT NULL,
    allowed_groups text[] NOT NULL CHECK (cardinality(allowed_groups) > 0),
    content_hash   text   NOT NULL,
    updated_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS chunks (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id bigint NOT NULL REFERENCES documents ON DELETE CASCADE,
    heading     text   NOT NULL,
    body        text   NOT NULL,
    embedding   vector(384) NOT NULL,
    keywords    tsvector GENERATED ALWAYS AS (
        setweight(to_tsvector('english', heading), 'A') || to_tsvector('english', body)
    ) STORED
);

CREATE INDEX IF NOT EXISTS chunks_document ON chunks (document_id);
CREATE INDEX IF NOT EXISTS chunks_embedding ON chunks USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS chunks_keywords ON chunks USING gin (keywords);

-- The database enforces permissions, so a forgotten WHERE clause cannot leak a document.
-- With no groups set, the condition is NULL and no row is visible.
ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE chunks ENABLE ROW LEVEL SECURITY;

DROP POLICY IF EXISTS documents_by_group ON documents;
CREATE POLICY documents_by_group ON documents FOR SELECT
    USING (allowed_groups && NULLIF(current_setting('app.groups', true), '')::text[]);

DROP POLICY IF EXISTS chunks_by_document ON chunks;
CREATE POLICY chunks_by_document ON chunks FOR SELECT
    USING (EXISTS (SELECT 1 FROM documents d WHERE d.id = document_id));
