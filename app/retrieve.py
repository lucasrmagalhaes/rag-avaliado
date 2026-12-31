from dataclasses import dataclass
from typing import get_args

from app.config import RetrievalMode, Settings
from app.embeddings import EmbeddingModel
from app.rerank import rerank
from app.rrf import reciprocal_rank_fusion
from app.store import Store
from app.types import Hit

MODES: tuple[str, ...] = get_args(RetrievalMode)


@dataclass(frozen=True)
class SearchResult:
    hits: list[Hit]
    # Cosseno do melhor trecho vetorial, em qualquer modo. É o sinal usado para
    # recusar pergunta fora do corpus. None quando a recusa está desligada e o
    # modo não fez busca vetorial.
    top_similarity: float | None
    # Embedding da pergunta, para a recusa por tema. None quando o modo não precisou dele.
    query_vector: list[float] | None = None


def search(store: Store, embedder: EmbeddingModel, query: str, mode: str, settings: Settings) -> SearchResult:
    """Recupera os `top_k` trechos.

    - `vector`: cosseno no índice vetorial.
    - `lexical`: BM25.
    - `rrf`: vetor e BM25 fundidos por Reciprocal Rank Fusion.
    - `hybrid`: RRF mais um prior proporcional ao BM25 (`lexical_prior_alpha`).
    - `hybrid_rerank`: o conjunto híbrido reordenado pelo reranker lexical.
    """

    if mode not in MODES:
        raise ValueError(f"Modo inválido: {mode}")
    k = settings.top_k
    refusal_on = settings.refusal_min_similarity > 0

    if mode == "lexical":
        if not refusal_on:
            return SearchResult(store.lexical_search(query, k), None)
        query_vector = embedder.embed_query(query)
        best = store.vector_search(query_vector, 1)
        return SearchResult(store.lexical_search(query, k), best[0]["score"] if best else None, query_vector)

    query_vector = embedder.embed_query(query)
    if mode == "vector":
        hits = store.vector_search(query_vector, k)
        return SearchResult(hits, hits[0]["score"] if hits else None, query_vector)

    pool = max(settings.candidate_k, k)
    vector_hits = store.vector_search(query_vector, pool)
    lexical_hits = store.lexical_search(query, pool)
    top_similarity = vector_hits[0]["score"] if vector_hits else None

    by_id: dict[str, Hit] = {}
    for hit in vector_hits + lexical_hits:
        current = by_id.get(hit["id"])
        if current is None:
            by_id[hit["id"]] = hit.copy()
        else:
            current["detail"] = {**current["detail"], **hit["detail"]}
    fused: list[Hit] = []
    rankings = [[hit["id"] for hit in vector_hits], [hit["id"] for hit in lexical_hits]]
    for doc_id, score in reciprocal_rank_fusion(rankings, k=settings.rrf_k):
        hit = by_id[doc_id].copy()
        hit["detail"] = {**hit["detail"], "rrf": float(score)}
        hit["score"] = float(score)
        fused.append(hit)

    if mode != "rrf":
        fused = apply_lexical_prior(fused, lexical_hits, alpha=settings.lexical_prior_alpha)
    fused = fused[:pool]
    if mode == "hybrid_rerank" and settings.reranker_provider != "none":
        fused = rerank(query, fused)
    return SearchResult(fused[:k], top_similarity, query_vector)


def apply_lexical_prior(fused: list[Hit], lexical_hits: list[Hit], alpha: float) -> list[Hit]:
    """Soma ao RRF um prior de até `alpha`, proporcional ao BM25 do trecho.

    O RRF com k=60 quase não separa a 1ª posição da 2ª (1/61 contra 1/62). O
    prior devolve essa distância quando o BM25 tem um líder claro. Com alpha
    0,05 ele é maior que o RRF inteiro (no máximo 2/61), então quem decide a
    ordem é o BM25 e a fusão só desempata. A linha `rrf` da avaliação mostra o
    resultado sem o prior.
    """

    if not fused or alpha <= 0:
        return fused
    bm25 = {hit["id"]: hit["detail"].get("bm25", 0.0) for hit in lexical_hits}
    peak = max(bm25.values(), default=0.0) or 1.0
    adjusted: list[Hit] = []
    for hit in fused:
        updated = hit.copy()
        prior = alpha * (bm25.get(hit["id"], 0.0) / peak)
        updated["detail"] = {**hit["detail"], "lexical_prior": prior}
        updated["score"] = hit["score"] + prior
        adjusted.append(updated)
    adjusted.sort(key=lambda item: item["score"], reverse=True)
    return adjusted
