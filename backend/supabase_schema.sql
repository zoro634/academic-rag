-- ==============================================================================
-- Academic RAG Framework: Supabase PostgreSQL + pgvector Migration Schema
-- ==============================================================================
-- Run this entire script in your Supabase Dashboard:
-- 1. Go to your Supabase Project -> SQL Editor
-- 2. Paste this entire script and click "Run"
-- It is safe to run again after an update: it keeps your data.
-- ==============================================================================

-- 1. Enable the pgvector extension for dense vector similarity search
CREATE EXTENSION IF NOT EXISTS vector;

-- 2. Create the Documents metadata table
CREATE TABLE IF NOT EXISTS documents (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id TEXT NOT NULL,
    filename TEXT NOT NULL,
    file_size BIGINT NOT NULL,
    mime_type TEXT NOT NULL,
    storage_path TEXT NOT NULL,
    total_pages INT NOT NULL DEFAULT 1,
    total_chunks INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Index for session queries
CREATE INDEX IF NOT EXISTS idx_documents_session_id ON documents(session_id);
CREATE INDEX IF NOT EXISTS idx_documents_created_at ON documents(created_at DESC);

-- 3. Create the Document Chunks table with vector(768) embeddings
-- gemini-embedding-2 is asked for 768 numbers per text
CREATE TABLE IF NOT EXISTS document_chunks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    document_id UUID NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    session_id TEXT NOT NULL,
    document_name TEXT NOT NULL,
    page_number INT NOT NULL,
    chunk_index INT NOT NULL,
    content TEXT NOT NULL,
    embedding vector(768),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Indexes for chunk retrieval and deletion cascade
CREATE INDEX IF NOT EXISTS idx_document_chunks_session ON document_chunks(session_id);
CREATE INDEX IF NOT EXISTS idx_document_chunks_doc_id ON document_chunks(document_id);

-- 4. Full-text search column. Postgres fills it in by itself, also for rows that already exist
ALTER TABLE document_chunks ADD COLUMN IF NOT EXISTS content_tsv tsvector
  GENERATED ALWAYS AS (to_tsvector('english', content)) STORED;
CREATE INDEX IF NOT EXISTS idx_document_chunks_tsv ON document_chunks USING gin (content_tsv);

-- 5. Hybrid search: one ranking by meaning, one by words, merged with Reciprocal Rank Fusion.
-- score = 1 / (60 + rank by meaning) + 1 / (60 + rank by words)
CREATE OR REPLACE FUNCTION hybrid_search_chunks (
  query_text text,
  query_embedding vector(768),
  match_threshold float,
  match_count int,
  filter_session_id text,
  filter_document_ids uuid[] DEFAULT NULL
)
RETURNS TABLE (
  id uuid,
  document_id uuid,
  document_name text,
  page_number int,
  content text,
  similarity float
)
LANGUAGE sql STABLE
AS $$
  -- MATERIALIZED: first take the chunks of this session, then compare them exactly. If the vector index
  -- ran first, it could return only chunks of other sessions and nothing would be left after the filter.
  WITH mine AS MATERIALIZED (
    SELECT dc.*, (1 - (dc.embedding <=> query_embedding))::float AS sim
    FROM document_chunks dc
    WHERE dc.session_id = filter_session_id
      AND (filter_document_ids IS NULL OR dc.document_id = ANY (filter_document_ids))
  ),
  q AS (  -- any word may match; asking for all words of a question would find almost nothing
    SELECT string_agg(quote_literal(lexeme), ' | ')::tsquery AS words
    FROM unnest(to_tsvector('english', query_text))
  ),
  by_meaning AS (
    SELECT m.id, row_number() OVER (ORDER BY m.sim DESC, m.id) AS rank
    FROM mine m WHERE m.sim >= match_threshold ORDER BY rank LIMIT 30
  ),
  by_words AS (
    SELECT m.id, row_number() OVER (ORDER BY ts_rank_cd(m.content_tsv, q.words, 1) DESC, m.id) AS rank
    FROM mine m, q WHERE m.content_tsv @@ q.words ORDER BY rank LIMIT 30
  ),
  merged AS (
    SELECT r.id, sum(1.0 / (60 + r.rank)) AS score
    FROM (SELECT * FROM by_meaning UNION ALL SELECT * FROM by_words) r GROUP BY r.id
  )
  SELECT m.id, m.document_id, m.document_name, m.page_number, m.content, m.sim
  FROM merged JOIN mine m ON m.id = merged.id
  ORDER BY merged.score DESC, m.id
  LIMIT match_count;
$$;

-- 6. Only the backend may read these tables. It must use the secret "service_role" key, which skips these checks.
ALTER TABLE documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE document_chunks ENABLE ROW LEVEL SECURITY;

-- 7. Private storage bucket for the uploaded files
INSERT INTO storage.buckets (id, name, public)
VALUES ('academic-documents', 'academic-documents', false)
ON CONFLICT (id) DO NOTHING;
