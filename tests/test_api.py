import json
from time import perf_counter

import httpx
import pytest

from app.graph import REFUSAL_TEXT, compile_graph
from app.llm import LLMResult, get_llm
from app.runtime import Runtime
from app.security import RateLimiter, api_key_matches
from app.tracing import trace_question
from tests.conftest import _created, build_runtime, load_sample, make_settings

QUESTION = {"pergunta": "O que é dado pessoal zetaunico na LGPD?"}


def test_perguntar_returns_answer_and_marks_the_cited_chunk(loaded, client_for):
    client = client_for(loaded)
    response = client.post("/perguntar", json={**QUESTION, "modo": "hybrid"})
    assert response.status_code == 200
    body = response.json()
    assert body["modo"] == "hybrid"
    assert body["recusada"] is False
    assert "zetaunico" in body["resposta"].lower()
    assert body["provedor_llm"] == "mock"
    assert body["fallback_mock"] is False
    first = body["citacoes"][0]
    assert (first["indice"], first["lei"], first["artigo"], first["usada"]) == (1, "LGPD", "Art. 5º", True)
    assert first["fonte"] == "https://example.test/lgpd"
    assert [item["indice"] for item in body["citacoes"]] == list(range(1, len(body["citacoes"]) + 1))
    assert any(not item["usada"] for item in body["citacoes"])


def test_request_log_has_the_metrics_but_not_the_question(loaded, client_for, caplog):
    with caplog.at_level("INFO", logger="rag_avaliado"):
        client_for(loaded).post("/perguntar", json=QUESTION)
    [line] = [record.getMessage() for record in caplog.records if record.getMessage().startswith("pergunta ")]
    assert "modo=rrf recusada=False" in line
    assert "latencia_ms=" in line
    assert "zetaunico" not in line


def test_default_mode_comes_from_settings(loaded, client_for):
    body = client_for(loaded).post("/perguntar", json=QUESTION).json()
    assert body["modo"] == "rrf"


def test_health_modes_page_and_report(loaded, client_for):
    client = client_for(loaded)
    health = client.get("/health").json()
    assert health == {"status": "ok", "armazenamento": loaded.settings.store_provider, "trechos": 3}
    assert client.get("/modos").json() == {
        "modos": ["vector", "lexical", "rrf", "hybrid", "hybrid_rerank"],
        "padrao": "rrf",
    }
    page = client.get("/")
    assert "RAG Avaliado" in page.text
    assert "innerHTML" not in page.text
    assert "datasets" in client.get("/relatorio").json()


@pytest.mark.parametrize(
    "payload",
    [
        {"pergunta": "modo que não existe", "modo": "bm42"},
        {"pergunta": "  a  "},
        {"pergunta": "x" * 2001},
        {},
    ],
)
def test_invalid_input_is_422(loaded, client_for, payload):
    assert client_for(loaded).post("/perguntar", json=payload).status_code == 422


def test_empty_corpus_is_503(runtime, client_for):
    client = client_for(runtime)
    runtime.store.clear()
    response = client.post("/perguntar", json=QUESTION)
    assert response.status_code == 503
    assert "Corpus vazio" in response.json()["detail"]


def test_memory_store_loads_the_corpus_on_startup(client_for):
    runtime = build_runtime(store_provider="memory")
    client = client_for(runtime)
    assert client.get("/health").json()["trechos"] > 200
    body = client.post(
        "/perguntar", json={"pergunta": "Qual é o prazo de arrependimento do CDC?", "modo": "lexical"}
    ).json()
    assert "cdc" in {item["documento"] for item in body["citacoes"]}


def test_database_failure_does_not_leak_connection_details(client_for):
    runtime = build_runtime(store_provider="memory")
    client = client_for(runtime)

    def broken() -> int:
        raise RuntimeError("connection to postgresql://usuario:senha-secreta@host failed")

    runtime.store.count = broken  # type: ignore[method-assign]
    health = client.get("/health")
    answer = client.post("/perguntar", json=QUESTION)
    assert health.status_code == 503
    assert answer.status_code == 503
    assert "senha-secreta" not in health.text + answer.text


def test_provider_failure_is_502_without_details(client_for):
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="erro interno com a chave chave-secreta")

    settings = make_settings(llm_provider="gemini", gemini_api_key="chave-secreta", gemini_model="modelo-g")
    runtime = build_runtime(llm_provider="gemini", gemini_api_key="chave-secreta", gemini_model="modelo-g")
    load_sample(runtime)
    llm, _ = get_llm(settings, httpx.Client(transport=httpx.MockTransport(handler)))
    runtime.graph = compile_graph(runtime.store, runtime.embedder, llm, runtime.settings)
    response = client_for(runtime).post("/perguntar", json=QUESTION)
    assert response.status_code == 502
    assert "chave-secreta" not in response.text
    assert "500" not in response.text


def test_unexpected_failure_is_500_without_details(client_for):
    class Broken:
        provider = "quebrado"

        def generate(self, question, contexts):
            raise RuntimeError("falha com postgresql://usuario:senha-secreta@host/banco")

    runtime = build_runtime()
    load_sample(runtime)
    runtime.graph = compile_graph(runtime.store, runtime.embedder, Broken(), runtime.settings)
    response = client_for(runtime).post("/perguntar", json=QUESTION)
    assert response.status_code == 500
    assert response.json() == {"detail": "Falha interna ao responder."}
    assert "senha-secreta" not in response.text


def test_invented_citation_is_removed_from_the_answer(client_for):
    class Inventor:
        provider = "inventor"

        def generate(self, question, contexts):
            text = "Dado pessoal é informação de pessoa natural [1]. Há também multa [9]."
            return LLMResult(text=text, provider=self.provider, prompt_chars=10, completion_chars=len(text))

    runtime = build_runtime()
    load_sample(runtime)
    runtime.graph = compile_graph(runtime.store, runtime.embedder, Inventor(), runtime.settings)
    body = client_for(runtime).post("/perguntar", json=QUESTION).json()
    assert "[9]" not in body["resposta"]
    assert "[1]" in body["resposta"]
    assert [item["indice"] for item in body["citacoes"] if item["usada"]] == [1]
    assert body["provedor_llm"] == "inventor"


def test_question_far_from_the_corpus_is_refused_without_calling_the_llm(store_provider, client_for):
    class Exploding:
        provider = "nao-deveria-ser-chamado"

        def generate(self, question, contexts):
            raise AssertionError("o LLM foi chamado em uma pergunta recusada")

    runtime = build_runtime(store_provider=store_provider, refusal_min_similarity=0.3)
    load_sample(runtime)
    runtime.graph = compile_graph(runtime.store, runtime.embedder, Exploding(), runtime.settings)
    client = client_for(runtime)
    body = client.post("/perguntar", json={"pergunta": "Receita de bolo de cenoura com chocolate"}).json()
    assert body["recusada"] is True
    assert body["resposta"] == REFUSAL_TEXT
    assert body["citacoes"] == []
    assert body["provedor_llm"] == "nenhum"
    assert body["similaridade_maxima"] < 0.3


def test_question_close_to_the_corpus_is_answered_with_refusal_on(store_provider, client_for):
    runtime = build_runtime(store_provider=store_provider, refusal_min_similarity=0.3)
    load_sample(runtime)
    body = (
        client_for(runtime)
        .post("/perguntar", json={"pergunta": "Dado pessoal zetaunico é informação relacionada a pessoa natural?"})
        .json()
    )
    assert body["recusada"] is False
    assert body["similaridade_maxima"] >= 0.3


def test_api_key_is_required_when_configured(client_for):
    runtime = build_runtime(api_key="segredo-do-teste")
    load_sample(runtime)
    client = client_for(runtime)
    assert client.post("/perguntar", json=QUESTION).status_code == 401
    assert client.post("/perguntar", json=QUESTION, headers={"X-API-Key": "errada"}).status_code == 401
    assert client.post("/perguntar", json=QUESTION, headers={"X-API-Key": "segredo-do-teste"}).status_code == 200
    assert client.get("/health").status_code == 200


def test_rate_limit_returns_429_with_retry_after(client_for):
    runtime = build_runtime(rate_limit_per_minute=2)
    load_sample(runtime)
    client = client_for(runtime)
    assert [client.post("/perguntar", json=QUESTION).status_code for _ in range(3)] == [200, 200, 429]
    assert client.post("/perguntar", json=QUESTION).headers["retry-after"] == "60"


def test_rate_limiter_window_slides_and_is_per_client():
    now = [0.0]
    limiter = RateLimiter(per_minute=2, clock=lambda: now[0], max_clients=2)
    assert [limiter.allow("a"), limiter.allow("a"), limiter.allow("a")] == [True, True, False]
    assert limiter.allow("b") is True
    now[0] = 61.0
    assert limiter.allow("a") is True
    # Tabela cheia: os clientes parados saem e o novo entra.
    assert limiter.allow("c") is True
    assert RateLimiter(per_minute=0).allow("x") is True


def test_api_key_comparison():
    assert api_key_matches("", None) is True
    assert api_key_matches("abc", None) is False
    assert api_key_matches("abc", "abd") is False
    assert api_key_matches("abc", "abc") is True
    assert api_key_matches("chave-ç", "chave-ç") is True


class _Response:
    def __init__(self, payload: object, status: int = 207):
        self._payload = payload
        self.status_code = status

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise httpx.HTTPStatusError(
                "erro", request=httpx.Request("POST", "https://x.test"), response=httpx.Response(self.status_code)
            )

    def json(self) -> object:
        return self._payload


def test_langfuse_trace_shape_and_partial_failure(monkeypatch):
    captured = {}
    outcomes = iter(
        [
            _Response({"successes": [{"id": "1", "status": 201}], "errors": []}),
            _Response({"successes": [], "errors": [{"id": "1", "status": 400, "message": "inválido"}]}),
            _Response({}, status=401),
        ]
    )

    def fake_post(url, json, auth, timeout):
        captured.update(url=url, json=json, auth=auth)
        return next(outcomes)

    monkeypatch.setattr("app.tracing.httpx.post", fake_post)
    settings = make_settings(langfuse_public_key="pk-test", langfuse_secret_key="sk-test")
    contexts = [{"id": "lgpd-art-5-p1"}]
    assert trace_question(settings, "pergunta", "rrf", "resposta", contexts, "mock") is True
    assert captured["url"] == "https://cloud.langfuse.com/api/public/ingestion"
    assert captured["auth"] == ("pk-test", "sk-test")
    event = captured["json"]["batch"][0]
    assert event["type"] == "trace-create"
    assert event["body"]["metadata"]["chunks"] == ["lgpd-art-5-p1"]
    # 207 com erro no corpo não é sucesso, e 401 também não.
    assert trace_question(settings, "pergunta", "rrf", "resposta", contexts, "mock") is False
    assert trace_question(settings, "pergunta", "rrf", "resposta", contexts, "mock") is False


def test_langfuse_is_skipped_without_keys(monkeypatch):
    def fail(*_args, **_kwargs):
        raise AssertionError("não deveria chamar a rede")

    monkeypatch.setattr("app.tracing.httpx.post", fail)
    assert trace_question(make_settings(), "pergunta", "rrf", "resposta", [], "mock") is False


def test_trace_is_sent_after_the_answer(loaded, client_for, monkeypatch):
    sent = []
    monkeypatch.setattr("app.main.trace_question", lambda *args: sent.append(args))
    response = client_for(loaded).post("/perguntar", json=QUESTION)
    assert response.status_code == 200
    assert len(sent) == 1
    assert sent[0][1] == QUESTION["pergunta"]
    assert json.dumps(response.json())


def test_unreachable_database_answers_503_within_the_pool_timeout(client_for):
    runtime = build_runtime_without_database()
    client = client_for(runtime)
    started = perf_counter()
    health = client.get("/health")
    answer = client.post("/perguntar", json=QUESTION)
    assert (health.status_code, answer.status_code) == (503, 503)
    assert health.json() == {"status": "erro", "armazenamento": "postgres", "trechos": 0}
    assert "127.0.0.1" not in health.text + answer.text
    assert perf_counter() - started < 10


def build_runtime_without_database() -> Runtime:
    # Porta 9 (discard): nada escuta ali. O Runtime é montado sem tocar no banco.
    settings = make_settings(
        store_provider="postgres",
        database_url="postgresql://rag:rag@127.0.0.1:9/rag",
        db_pool_timeout_seconds=0.5,
    )
    runtime = Runtime(settings)
    _created.append(runtime)
    return runtime
