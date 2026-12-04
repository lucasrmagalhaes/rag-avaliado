import psycopg
import pytest

from app.bm25 import BM25Index
from app.rerank import rerank
from app.retrieve import MODES, apply_lexical_prior, search
from app.rrf import reciprocal_rank_fusion
from app.store import LexicalIndex, PostgresStore, fts_or_query
from tests.conftest import SAMPLE_CHUNKS, SAMPLE_DOCUMENTS, build_runtime, chunk, load_sample


def test_bm25_ranks_rare_term_first():
    index = BM25Index.from_texts(
        [
            "o intervalo de repouso é de uma hora",
            "zetaunico aparece apenas neste trecho da norma",
            "outro artigo fala de férias anuais",
        ]
    )
    scores = index.scores("onde está zetaunico")
    assert scores.index(max(scores)) == 1
    assert scores[0] == 0.0


def test_bm25_handles_empty_index_and_empty_query():
    assert BM25Index.from_texts([]).scores("qualquer coisa") == []
    assert BM25Index.from_texts(["um texto"]).scores("de a o") == [0.0]


def test_bm25_penalizes_longer_document_with_same_term_frequency():
    index = BM25Index.from_texts(["multa simples", "multa simples " + "palavra extra " * 20])
    short, long = index.scores("multa")
    assert short > long > 0


def test_rrf_prefers_document_present_in_both_lists():
    fused = reciprocal_rank_fusion([["a", "b", "c"], ["b", "c", "a"]], k=60)
    assert fused[0][0] == "b"
    assert fused[0][1] == pytest.approx(1 / 62 + 1 / 61)


def test_rrf_tie_goes_to_the_first_ranking():
    # "v" só está na lista vetorial e "l" só na léxica, na mesma posição: empate, e o vetor leva.
    assert [doc for doc, _ in reciprocal_rank_fusion([["v"], ["l"]])] == ["v", "l"]
    assert [doc for doc, _ in reciprocal_rank_fusion([["l"], ["v"]])] == ["l", "v"]


def test_lexical_prior_keeps_a_strong_bm25_lead():
    fused = [
        {"id": "ambos", "score": 0.031, "detail": {"rrf": 0.031}},
        {"id": "so_lexical", "score": 0.016, "detail": {"rrf": 0.016}},
    ]
    lexical = [
        {"id": "so_lexical", "detail": {"bm25": 18.0}},
        {"id": "ambos", "detail": {"bm25": 10.0}},
    ]
    ranked = apply_lexical_prior(fused, lexical, alpha=0.05)
    assert ranked[0]["id"] == "so_lexical"
    assert ranked[0]["detail"]["lexical_prior"] == pytest.approx(0.05)
    assert apply_lexical_prior(fused, lexical, alpha=0) is fused


def test_reranker_boosts_named_article_and_law():
    hits = [
        {
            "id": "cdc",
            "law": "CDC",
            "article": "Art. 7º",
            "content": "CDC. Art. 7º. Direitos previstos neste código.",
            "detail": {},
        },
        {
            "id": "lgpd",
            "law": "LGPD",
            "article": "Art. 7º",
            "content": "LGPD. Art. 7º. Consentimento do titular para o tratamento.",
            "detail": {},
        },
    ]
    ranked = rerank("Quais hipóteses do art. 7 da LGPD autorizam o tratamento?", hits)
    assert ranked[0]["id"] == "lgpd"
    assert "rerank" in ranked[0]["detail"]
    assert rerank("qualquer", []) == []


def test_lexical_index_drops_documents_without_any_query_term():
    rows = [
        {"id": "a", "search_text": "prazo de guarda dos registros", "content": "a"},
        {"id": "b", "search_text": "férias anuais remuneradas", "content": "b"},
    ]
    filler = {
        "document_id": "d",
        "law": "L",
        "article": "Art. 1º",
        "article_key": "d-art-1",
        "title": "t",
        "source_url": "u",
    }
    hits = LexicalIndex([{**filler, **row} for row in rows], k1=1.5, b=0.75).search("registros", 5)
    assert [hit["id"] for hit in hits] == ["a"]


def test_fts_query_uses_or_keeps_accents_and_drops_stopwords():
    assert fts_or_query("O que é a informação da criança?") == "informação | criança"
    assert fts_or_query("de a o") == ""


@pytest.mark.parametrize("mode", MODES)
def test_every_mode_finds_the_rare_term(loaded, mode):
    result = search(loaded.store, loaded.embedder, "O que é dado pessoal zetaunico?", mode, loaded.settings)
    assert result.hits[0]["article_key"] == "lgpd-art-5"
    assert len(result.hits) <= loaded.settings.top_k


def test_search_rejects_unknown_mode(loaded):
    with pytest.raises(ValueError, match="Modo inválido"):
        search(loaded.store, loaded.embedder, "pergunta", "bm42", loaded.settings)


def test_vector_search_returns_identical_embedding_first(loaded):
    target = SAMPLE_CHUNKS[2]
    hits = loaded.store.vector_search(loaded.embedder.embed_query(target.search_text), 1)
    assert hits[0]["id"] == target.id
    assert hits[0]["score"] > 0.99
    assert set(hits[0]["detail"]) == {"vector"}


def test_hybrid_detail_records_each_stage(loaded):
    result = search(loaded.store, loaded.embedder, "dado pessoal zetaunico", "hybrid", loaded.settings)
    assert {"vector", "bm25", "rrf", "lexical_prior"} <= set(result.hits[0]["detail"])
    plain = search(loaded.store, loaded.embedder, "dado pessoal zetaunico", "rrf", loaded.settings)
    assert "lexical_prior" not in plain.hits[0]["detail"]


def test_top_similarity_is_reported_in_lexical_mode_only_when_refusal_is_on(store_provider):
    off = build_runtime(store_provider=store_provider, refusal_min_similarity=0.0)
    load_sample(off)
    assert search(off.store, off.embedder, "zetaunico", "lexical", off.settings).top_similarity is None
    on = build_runtime(store_provider=store_provider, refusal_min_similarity=0.2)
    load_sample(on)
    assert search(on.store, on.embedder, "zetaunico", "lexical", on.settings).top_similarity is not None


def test_store_is_empty_after_clear_and_rejects_mismatched_vectors(loaded):
    assert loaded.store.count() == 3
    with pytest.raises(ValueError, match="embeddings"):
        loaded.store.replace_all([], SAMPLE_CHUNKS, [])
    loaded.store.clear()
    assert loaded.store.count() == 0
    assert loaded.store.vector_search(loaded.embedder.embed_query("x"), 3) == []
    assert loaded.store.lexical_search("zetaunico", 3) == []


def test_lexical_search_sees_a_new_ingestion(loaded):
    assert loaded.store.lexical_search("zetaunico", 3)[0]["id"] == "lgpd-art-5-p1"
    kept = SAMPLE_CHUNKS[1:]
    loaded.store.replace_all(
        SAMPLE_DOCUMENTS, kept, loaded.embedder.embed_documents([item.search_text for item in kept])
    )
    assert loaded.store.count() == 2
    assert loaded.store.lexical_search("zetaunico", 3) == []


def test_postgres_notices_an_ingestion_made_by_another_process(postgres_available):
    if not postgres_available:
        pytest.skip("Postgres de teste indisponível")
    api = build_runtime(store_provider="postgres")
    load_sample(api)
    assert api.store.count() == 3
    assert api.store.lexical_search("zetaunico", 3)[0]["id"] == "lgpd-art-5-p1"
    # Outro processo troca o corpus por um do mesmo tamanho, sem o termo raro.
    other = PostgresStore(api.settings)
    swapped = [chunk("lgpd-art-5-p1", "LGPD", 5, "Texto novo sem o termo raro."), *SAMPLE_CHUNKS[1:]]
    try:
        other.replace_all(
            SAMPLE_DOCUMENTS, swapped, api.embedder.embed_documents([item.search_text for item in swapped])
        )
    finally:
        other.close()
    assert api.store.count() == 3
    assert api.store.lexical_search("zetaunico", 3) == []


def test_postgres_uses_fts_candidates_above_the_full_scan_limit(postgres_available):
    if not postgres_available:
        pytest.skip("Postgres de teste indisponível")
    runtime = build_runtime(store_provider="postgres", bm25_full_scan_limit=1)
    load_sample(runtime)
    hits = runtime.store.lexical_search("Quem é o consumidor destinatário final?", 2)
    assert hits[0]["article_key"] == "cdc-art-2"
    assert runtime.store.lexical_search("xyzzy inexistente", 2) == []


def test_failed_ingestion_rolls_back_and_keeps_the_previous_corpus(postgres_available):
    if not postgres_available:
        pytest.skip("Postgres de teste indisponível")
    runtime = build_runtime(store_provider="postgres")
    load_sample(runtime)
    duplicated = [SAMPLE_CHUNKS[0], SAMPLE_CHUNKS[0]]
    vectors = runtime.embedder.embed_documents([item.search_text for item in duplicated])
    with pytest.raises(psycopg.errors.UniqueViolation):
        runtime.store.replace_all(SAMPLE_DOCUMENTS, duplicated, vectors)
    assert runtime.store.count() == 3


def test_pool_reuses_connections_and_reopens_after_close(postgres_available):
    if not postgres_available:
        pytest.skip("Postgres de teste indisponível")
    runtime = build_runtime(store_provider="postgres", db_pool_size=1)
    store = runtime.store
    assert isinstance(store, PostgresStore)
    with store.connect() as connection:
        first = connection.info.backend_pid
    with store.connect() as connection:
        assert connection.info.backend_pid == first
    store.close()
    assert store.count() == 0
