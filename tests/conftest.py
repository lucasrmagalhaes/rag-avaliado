"""Configuração comum dos testes.

Nada aqui usa rede ou chave. O embedding é o de hash (determinístico) e o LLM é
o mock. Os testes que dependem do armazenamento rodam duas vezes: em memória e
no Postgres. A versão Postgres é pulada quando TEST_DATABASE_URL não responde.
"""

import os
from collections.abc import Iterator

import psycopg
import pytest
from fastapi.testclient import TestClient

from app.chunking import Chunk, Document
from app.config import Settings
from app.main import app
from app.runtime import Runtime, get_runtime

TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL", "postgresql://rag:rag@127.0.0.1:5432/rag_test")


def make_settings(**overrides: object) -> Settings:
    """Settings isolado do ambiente e do .env de quem roda os testes."""

    base: dict[str, object] = {
        "store_provider": "memory",
        "database_url": TEST_DATABASE_URL,
        "llm_provider": "mock",
        "embedding_provider": "hash",
        "retrieval_mode": "rrf",
        "refusal_min_similarity": 0.0,
        # A margem de tema foi medida com o modelo real; com o embedding de hash ela não significa nada.
        "refusal_by_topic": False,
        "rate_limit_per_minute": 0,
        "api_key": "",
        # Chaves e modelos vazios de propósito: uma GEMINI_API_KEY exportada no
        # terminal de quem roda os testes não pode virar chamada paga.
        "openai_api_key": "",
        "openai_model": "",
        "gemini_api_key": "",
        "gemini_model": "",
        "anthropic_api_key": "",
        "anthropic_model": "",
        "anthropic_max_tokens": 4096,
        "langfuse_public_key": "",
        "langfuse_secret_key": "",
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)  # type: ignore[arg-type]


@pytest.fixture(scope="session")
def postgres_available() -> bool:
    try:
        with psycopg.connect(TEST_DATABASE_URL, connect_timeout=3) as connection:
            connection.execute("SELECT 1")
    except psycopg.Error:
        return False
    return True


@pytest.fixture(params=["memory", "postgres"])
def store_provider(request: pytest.FixtureRequest, postgres_available: bool) -> str:
    if request.param == "postgres" and not postgres_available:
        pytest.skip("Postgres de teste indisponível (defina TEST_DATABASE_URL)")
    return str(request.param)


_created: list[Runtime] = []


@pytest.fixture(autouse=True)
def _close_stores() -> Iterator[None]:
    """Fecha os pools de conexão abertos pelos runtimes do teste."""

    yield
    while _created:
        _created.pop().store.close()


def build_runtime(**overrides: object) -> Runtime:
    runtime = Runtime(make_settings(**overrides))
    _created.append(runtime)
    runtime.store.migrate()
    runtime.store.clear()
    return runtime


@pytest.fixture
def runtime(store_provider: str) -> Runtime:
    """Runtime com armazenamento vazio, nos dois provedores."""

    return build_runtime(store_provider=store_provider)


@pytest.fixture
def client_for() -> Iterator[object]:
    """Devolve uma função que abre um TestClient ligado ao runtime dado."""

    clients: list[TestClient] = []

    def open_client(runtime: Runtime) -> TestClient:
        app.dependency_overrides[get_runtime] = lambda: runtime
        client = TestClient(app)
        client.__enter__()
        clients.append(client)
        return client

    yield open_client
    for client in clients:
        client.__exit__(None, None, None)
    app.dependency_overrides.clear()


def chunk(chunk_id: str, law: str, number: int, text: str) -> Chunk:
    document_id = chunk_id.split("-")[0]
    return Chunk(
        id=chunk_id,
        document_id=document_id,
        law=law,
        article=f"Art. {number}º",
        article_key=f"{document_id}-art-{number}",
        title=f"{law} teste",
        source_url=f"https://example.test/{document_id}",
        content=f"{law}. Art. {number}º.\n{text}",
        search_text=f"{law}. {law} teste. Art. {number}º. {text}",
    )


SAMPLE_DOCUMENTS = [
    Document("lgpd", "LGPD", "LGPD teste", "https://example.test/lgpd", "teste"),
    Document("cdc", "CDC", "CDC teste", "https://example.test/cdc", "teste"),
]
SAMPLE_CHUNKS = [
    chunk("lgpd-art-5-p1", "LGPD", 5, "Dado pessoal zetaunico é informação relacionada a pessoa natural identificada."),
    chunk("lgpd-art-7-p1", "LGPD", 7, "O tratamento de dados pessoais pode ocorrer mediante consentimento do titular."),
    chunk(
        "cdc-art-2-p1",
        "CDC",
        2,
        "Consumidor é toda pessoa física ou jurídica que adquire produto como destinatário final.",
    ),
]


def load_sample(runtime: Runtime) -> None:
    vectors = runtime.embedder.embed_documents([item.search_text for item in SAMPLE_CHUNKS])
    runtime.store.replace_all(SAMPLE_DOCUMENTS, SAMPLE_CHUNKS, vectors)


@pytest.fixture
def loaded(runtime: Runtime) -> Runtime:
    load_sample(runtime)
    return runtime
