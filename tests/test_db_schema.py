"""db/init.sql against the real db service. Each test runs in a transaction that is rolled back."""

import os

import pytest

pytestmark = pytest.mark.docker

psycopg = pytest.importorskip("psycopg")


@pytest.fixture
def conn():
    with psycopg.connect(os.environ.get("LENS_DB_URL", "postgresql://legacylens@db:5432/legacylens"),
                         connect_timeout=30) as c:
        yield c
        c.rollback()


def vec(*head: float) -> str:
    return "[" + ",".join(str(x) for x in (list(head) + [0.0] * (768 - len(head)))) + "]"


def insert(conn, name: str, embedding: str, kind: str = "java_method") -> int:
    return conn.execute(
        "INSERT INTO chunks (kind, name, path, start_line, end_line, commit, text, embedding)"
        " VALUES (%s, %s, 'p', 1, 2, 'c0', 't', %s::vector) RETURNING id", (kind, name, embedding)).fetchone()[0]


def test_vector_search_by_cosine_distance(conn):
    near = insert(conn, "A.near", vec(1.0, 0.1))
    insert(conn, "A.far", vec(0.0, 1.0))
    rows = conn.execute("SELECT id, embedding <=> %s::vector AS d FROM chunks WHERE commit = 'c0' ORDER BY d",
                        (vec(1.0, 0.0),)).fetchall()
    assert rows[0][0] == near and rows[0][1] < rows[1][1]


def test_embeddings_have_768_dimensions(conn):
    with pytest.raises(psycopg.errors.DataException):
        insert(conn, "A.short", "[1,2,3]")


def test_kinds_are_the_spec_kinds(conn):
    with pytest.raises(psycopg.errors.CheckViolation):
        insert(conn, "A.x", vec(1.0), kind="paragraph")


def test_indexes_exist(conn):
    names = {r[0] for r in conn.execute("SELECT indexname FROM pg_indexes WHERE tablename = 'chunks'")}
    assert {"chunks_embedding_hnsw", "chunks_kind_name"} <= names
    method = conn.execute("SELECT indexdef FROM pg_indexes WHERE indexname = 'chunks_embedding_hnsw'").fetchone()[0]
    assert "hnsw" in method and "vector_cosine_ops" in method


def test_index_state_is_keyed_by_commit(conn):
    conn.execute("INSERT INTO index_state (commit, chunks) VALUES ('c0', 3)")
    with pytest.raises(psycopg.errors.UniqueViolation):
        conn.execute("INSERT INTO index_state (commit, chunks) VALUES ('c0', 4)")
