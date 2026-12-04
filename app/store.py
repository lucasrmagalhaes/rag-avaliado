"""Armazenamento dos trechos: Postgres com pgvector, ou memória para rodar sem banco.

Os dois seguem o mesmo contrato (`Store`). A busca léxica usa o mesmo BM25 nos
dois; só muda de onde vêm as linhas e quem calcula a similaridade de cosseno.
"""

import logging
import re
import threading
from contextlib import AbstractContextManager
from typing import Any, Protocol

import numpy as np
import psycopg
from pgvector import Vector
from pgvector.psycopg import register_vector
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from app.bm25 import BM25Index
from app.chunking import Chunk, Document
from app.config import Settings
from app.textutil import STOPWORDS, fold
from app.types import Hit, Row

logger = logging.getLogger(__name__)


class Store(Protocol):
    def migrate(self) -> None: ...

    def clear(self) -> None: ...

    def replace_all(self, documents: list[Document], chunks: list[Chunk], vectors: list[list[float]]) -> None: ...

    def count(self) -> int: ...

    def vector_search(self, vector: list[float], k: int) -> list[Hit]: ...

    def lexical_search(self, query: str, k: int) -> list[Hit]: ...

    def close(self) -> None: ...


class LexicalIndex:
    """BM25 sobre um conjunto fixo de linhas. Construído uma vez e reusado entre perguntas."""

    def __init__(self, rows: list[Row], k1: float, b: float):
        self.rows = rows
        self.index = BM25Index.from_texts([row["search_text"] for row in rows], k1=k1, b=b)

    def search(self, query: str, k: int) -> list[Hit]:
        scores = self.index.scores(query)
        order = sorted(range(len(self.rows)), key=lambda position: scores[position], reverse=True)
        return [
            make_hit(self.rows[position], scores[position], {"bm25": scores[position]})
            for position in order[:k]
            if scores[position] > 0
        ]


def make_hit(row: Row, score: float, detail: dict[str, float]) -> Hit:
    return Hit(
        id=row["id"],
        document_id=row["document_id"],
        law=row["law"],
        article=row["article"],
        article_key=row["article_key"],
        title=row["title"],
        source_url=row["source_url"],
        content=row["content"],
        score=float(score),
        detail={key: float(value) for key, value in detail.items()},
    )


def _row_from_chunk(chunk: Chunk) -> Row:
    return Row(
        id=chunk.id,
        document_id=chunk.document_id,
        law=chunk.law,
        article=chunk.article,
        article_key=chunk.article_key,
        title=chunk.title,
        source_url=chunk.source_url,
        content=chunk.content,
        search_text=chunk.search_text,
    )


class MemoryStore:
    """Corpus em memória, com cosseno exato. Serve para testes, avaliação e demonstração sem Postgres."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self._rows: list[Row] = []
        self._matrix = np.zeros((0, settings.embedding_dim), dtype=np.float32)
        self._lexical: LexicalIndex | None = None

    def migrate(self) -> None:
        return None

    def clear(self) -> None:
        self.replace_all([], [], [])

    def replace_all(self, documents: list[Document], chunks: list[Chunk], vectors: list[list[float]]) -> None:
        if len(chunks) != len(vectors):
            raise ValueError("A quantidade de embeddings difere da quantidade de trechos.")
        self._rows = [_row_from_chunk(chunk) for chunk in chunks]
        self._matrix = np.asarray(vectors, dtype=np.float32).reshape(len(chunks), self.settings.embedding_dim)
        self._lexical = None

    def count(self) -> int:
        return len(self._rows)

    def vector_search(self, vector: list[float], k: int) -> list[Hit]:
        if not self._rows:
            return []
        # Os vetores entram normalizados: o produto interno é o cosseno.
        scores = self._matrix @ np.asarray(vector, dtype=np.float32)
        order = np.argsort(-scores, kind="stable")[:k]
        return [
            make_hit(self._rows[int(position)], float(scores[position]), {"vector": float(scores[position])})
            for position in order
        ]

    def lexical_search(self, query: str, k: int) -> list[Hit]:
        if not self._rows:
            return []
        if self._lexical is None:
            self._lexical = LexicalIndex(self._rows, self.settings.bm25_k1, self.settings.bm25_b)
        return self._lexical.search(query, k)

    def close(self) -> None:
        return None


SCHEMA = """
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS documents (
    id TEXT PRIMARY KEY,
    title TEXT NOT NULL,
    law TEXT NOT NULL,
    source_url TEXT NOT NULL,
    edition TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chunks (
    id TEXT PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    law TEXT NOT NULL,
    article TEXT NOT NULL,
    article_key TEXT NOT NULL,
    title TEXT NOT NULL,
    source_url TEXT NOT NULL,
    content TEXT NOT NULL,
    search_text TEXT NOT NULL,
    embedding vector({dim}) NOT NULL,
    tsv tsvector GENERATED ALWAYS AS (to_tsvector('portuguese', search_text)) STORED
);

CREATE INDEX IF NOT EXISTS chunks_tsv_gin ON chunks USING gin (tsv);
CREATE INDEX IF NOT EXISTS chunks_article_key ON chunks (article_key);
CREATE INDEX IF NOT EXISTS chunks_embedding_hnsw ON chunks USING hnsw (embedding vector_cosine_ops);
"""

ROW_COLUMNS = "id, document_id, law, article, article_key, title, source_url, content, search_text"


class PostgresStore:
    """pgvector (HNSW, cosseno) para o vetor e BM25 para o lado léxico.

    Até `bm25_full_scan_limit` trechos, o BM25 roda sobre o corpus inteiro, que
    fica em memória. Acima disso, o índice GIN (`tsvector` em português) escolhe
    os candidatos no banco e o BM25 só reordena esse conjunto.
    """

    def __init__(self, settings: Settings):
        self.settings = settings
        self._lexical: LexicalIndex | None = None
        self._lexical_version: tuple[int, int] | None = None
        self._version: tuple[int, int] | None = None
        self._pool: ConnectionPool[psycopg.Connection[dict[str, Any]]] | None = None
        self._pool_lock = threading.Lock()

    def connect(self) -> AbstractContextManager[psycopg.Connection[dict[str, Any]]]:
        """Empresta uma conexão do pool. Ao sair do `with`, a transação é confirmada e a conexão volta."""

        if self._pool is None:
            with self._pool_lock:
                if self._pool is None:
                    # O pool abre na primeira consulta, não no construtor: importar a
                    # aplicação ou montar o Runtime não exige banco no ar.
                    pool = ConnectionPool(
                        self.settings.database_url,
                        min_size=1,
                        max_size=self.settings.db_pool_size,
                        timeout=self.settings.db_pool_timeout_seconds,
                        connection_class=psycopg.Connection[dict[str, Any]],
                        # prepare_threshold=None convive com poolers em modo transação (Supabase, PgBouncer).
                        kwargs={"row_factory": dict_row, "prepare_threshold": None, "connect_timeout": 10},
                        configure=self._configure,
                        open=False,
                    )
                    pool.open(wait=False)
                    self._pool = pool
        return self._pool.connection()

    def close(self) -> None:
        with self._pool_lock:
            if self._pool is not None:
                self._pool.close()
                self._pool = None

    @staticmethod
    def _configure(connection: psycopg.Connection[dict[str, Any]]) -> None:
        # register_vector consulta pg_type. A extensão precisa existir e estar
        # confirmada nesta conexão antes dessa consulta, senão um banco recém
        # criado (como o rag_test do CI) quebra com "vector type not found".
        present = connection.execute(
            "SELECT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'vector') AS present"
        ).fetchone()
        if not (present and present["present"]):
            connection.execute("CREATE EXTENSION IF NOT EXISTS vector")
        connection.commit()
        register_vector(connection)
        # O pool exige a conexão ociosa, sem transação aberta, ao fim da configuração.
        connection.commit()

    def migrate(self) -> None:
        statements = [item.strip() for item in SCHEMA.format(dim=int(self.settings.embedding_dim)).split(";")]
        with self.connect() as connection:
            for statement in filter(None, statements):
                connection.execute(statement)

    def clear(self) -> None:
        self.replace_all([], [], [])

    def replace_all(self, documents: list[Document], chunks: list[Chunk], vectors: list[list[float]]) -> None:
        if len(chunks) != len(vectors):
            raise ValueError("A quantidade de embeddings difere da quantidade de trechos.")
        # Uma transação só: quem consulta durante a ingestão vê o corpus antigo ou o novo, nunca a metade.
        with self.connect() as connection, connection.cursor() as cursor:
            cursor.execute("DELETE FROM chunks")
            cursor.execute("DELETE FROM documents")
            cursor.executemany(
                "INSERT INTO documents (id, title, law, source_url, edition) VALUES (%s, %s, %s, %s, %s)",
                [(doc.id, doc.title, doc.law, doc.source_url, doc.edition) for doc in documents],
            )
            cursor.executemany(
                f"INSERT INTO chunks ({ROW_COLUMNS}, embedding) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",  # noqa: S608
                [
                    (
                        chunk.id,
                        chunk.document_id,
                        chunk.law,
                        chunk.article,
                        chunk.article_key,
                        chunk.title,
                        chunk.source_url,
                        chunk.content,
                        chunk.search_text,
                        Vector(vector),
                    )
                    for chunk, vector in zip(chunks, vectors, strict=True)
                ],
            )
        self._lexical = None

    def count(self) -> int:
        # xmin muda a cada ingestão. Junto com a contagem, ele diz se o corpus em
        # memória (usado pelo BM25) ainda é o que está no banco, mesmo quando a
        # ingestão rodou em outro processo.
        with self.connect() as connection:
            row = connection.execute(
                "SELECT COUNT(*) AS total, COALESCE(MAX(xmin::text::bigint), 0) AS version FROM chunks"
            ).fetchone()
        assert row is not None
        self._version = (int(row["total"]), int(row["version"]))
        return self._version[0]

    def vector_search(self, vector: list[float], k: int) -> list[Hit]:
        with self.connect() as connection:
            # O HNSW é aproximado. Com o ef_search padrão (40) ele chegou a errar o
            # vizinho mais próximo neste corpus de 459 trechos; um valor maior custa
            # pouco e deixa o resultado igual ao do cosseno exato na avaliação.
            connection.execute(
                "SELECT set_config('hnsw.ef_search', %s, true)",
                (str(max(self.settings.hnsw_ef_search, k)),),
            )
            rows = connection.execute(
                f"""
                SELECT {ROW_COLUMNS}, 1 - (embedding <=> %s) AS score
                FROM chunks
                ORDER BY embedding <=> %s
                LIMIT %s
                """,  # noqa: S608
                (Vector(vector), Vector(vector), k),
            ).fetchall()
        return [make_hit(_as_row(row), row["score"], {"vector": row["score"]}) for row in rows]

    def lexical_search(self, query: str, k: int) -> list[Hit]:
        if self._version is None:
            self.count()
        assert self._version is not None
        total = self._version[0]
        if total == 0:
            return []
        if total > self.settings.bm25_full_scan_limit:
            candidates = self._fts_rows(query, self.settings.lexical_pool)
            return LexicalIndex(candidates, self.settings.bm25_k1, self.settings.bm25_b).search(query, k)
        if self._lexical is None or self._lexical_version != self._version:
            self._lexical = LexicalIndex(self._all_rows(), self.settings.bm25_k1, self.settings.bm25_b)
            self._lexical_version = self._version
        return self._lexical.search(query, k)

    def _all_rows(self) -> list[Row]:
        with self.connect() as connection:
            rows = connection.execute(f"SELECT {ROW_COLUMNS} FROM chunks ORDER BY id").fetchall()  # noqa: S608
        return [_as_row(row) for row in rows]

    def _fts_rows(self, query: str, limit: int) -> list[Row]:
        tsquery = fts_or_query(query)
        if not tsquery:
            return []
        with self.connect() as connection:
            rows = connection.execute(
                f"""
                SELECT {ROW_COLUMNS}
                FROM chunks
                WHERE tsv @@ to_tsquery('portuguese', %s)
                ORDER BY ts_rank_cd(tsv, to_tsquery('portuguese', %s)) DESC, id
                LIMIT %s
                """,  # noqa: S608
                (tsquery, tsquery, limit),
            ).fetchall()
        return [_as_row(row) for row in rows]


def fts_or_query(query: str) -> str:
    """Monta um tsquery com OU entre as palavras da pergunta.

    `plainto_tsquery` exige todas as palavras no mesmo trecho, e uma pergunta em
    linguagem natural quase nunca passa nesse filtro. As palavras vão com
    acento, para o stemmer do Postgres tratar pergunta e trecho do mesmo jeito.
    """

    words = [word for word in re.findall(r"\w+", query.lower()) if len(word) > 1 and fold(word) not in STOPWORDS]
    return " | ".join(dict.fromkeys(words))


def _as_row(row: dict[str, Any]) -> Row:
    return Row(
        id=row["id"],
        document_id=row["document_id"],
        law=row["law"],
        article=row["article"],
        article_key=row["article_key"],
        title=row["title"],
        source_url=row["source_url"],
        content=row["content"],
        search_text=row["search_text"],
    )


def get_store(settings: Settings) -> Store:
    if settings.store_provider == "memory":
        return MemoryStore(settings)
    return PostgresStore(settings)
