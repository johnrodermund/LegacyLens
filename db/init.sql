-- Run once by the db container on an empty volume (docker-entrypoint-initdb.d).
CREATE EXTENSION IF NOT EXISTS vector;

-- One row per chunk of the OFBiz corpus at one commit (spec, Chunks and storage).
CREATE TABLE chunks (
    id         bigserial PRIMARY KEY,
    kind       text NOT NULL CHECK (kind IN ('java_method', 'class_header', 'groovy_method',
                                             'entity', 'service', 'minilang_method')),
    name       text NOT NULL,
    path       text NOT NULL,
    start_line int  NOT NULL CHECK (start_line >= 1),
    end_line   int  NOT NULL CHECK (end_line >= start_line),
    commit     text NOT NULL,
    text       text NOT NULL,
    embedding  vector(768)
);

-- Lane 2: vector search by cosine distance.
CREATE INDEX chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
-- Lane 1: exact lookup of entity and service names.
CREATE INDEX chunks_kind_name ON chunks (commit, kind, name);

-- Which commits are fully indexed. Written last by the indexer, so a half-built index is never marked done.
CREATE TABLE index_state (
    commit   text PRIMARY KEY,
    chunks   int NOT NULL,
    built_at timestamptz NOT NULL DEFAULT now()
);
