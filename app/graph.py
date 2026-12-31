from typing import Any, Literal, TypedDict

from langgraph.graph import END, StateGraph

from app.citations import cited_indices, drop_invalid_markers
from app.config import Settings
from app.embeddings import EmbeddingModel
from app.llm import LanguageModel
from app.retrieve import search
from app.scope import TopicScope
from app.store import Store
from app.types import Hit

REFUSAL_TEXT = (
    "Não encontrei no corpus um trecho que trate dessa pergunta. "
    "O corpus cobre a LGPD, o Marco Civil da Internet, o CDC e recortes da Constituição de 1988 e da CLT de 1943."
)


class RAGState(TypedDict, total=False):
    question: str
    mode: str
    contexts: list[Hit]
    top_similarity: float | None
    topic_margin: float | None
    refused: bool
    answer: str
    cited: list[int]
    invalid_citations: list[int]
    llm_provider: str
    prompt_chars: int
    completion_chars: int
    prompt_tokens: int | None
    completion_tokens: int | None


def compile_graph(store: Store, embedder: EmbeddingModel, llm: LanguageModel, settings: Settings) -> Any:
    """Monta o grafo da resposta.

    retrieve -> generate -> check_citations
             \\-> refuse (similaridade abaixo do limiar, tema de fora do corpus, ou nada recuperado)
    """

    scope = TopicScope(embedder) if settings.refusal_min_similarity > 0 and settings.refusal_by_topic else None

    def retrieve_node(state: RAGState) -> RAGState:
        result = search(store, embedder, state["question"], state["mode"], settings)
        margin = None
        if scope is not None and result.query_vector is not None and result.top_similarity is not None:
            margin = scope.margin(result.query_vector, result.top_similarity)
        return {"contexts": result.hits, "top_similarity": result.top_similarity, "topic_margin": margin}

    def route_after_retrieve(state: RAGState) -> Literal["generate", "refuse"]:
        if not state.get("contexts"):
            return "refuse"
        similarity = state.get("top_similarity")
        threshold = settings.refusal_min_similarity
        if threshold > 0 and similarity is not None and similarity < threshold:
            return "refuse"
        margin = state.get("topic_margin")
        if margin is not None and margin < settings.refusal_min_topic_margin:
            return "refuse"
        return "generate"

    def refuse_node(state: RAGState) -> RAGState:
        return {
            "answer": REFUSAL_TEXT,
            "refused": True,
            "cited": [],
            "invalid_citations": [],
            "llm_provider": "nenhum",
            "prompt_chars": 0,
            "completion_chars": len(REFUSAL_TEXT),
        }

    def generate_node(state: RAGState) -> RAGState:
        result = llm.generate(state["question"], state["contexts"])
        return {
            "answer": result.text,
            "refused": False,
            "llm_provider": result.provider,
            "prompt_chars": result.prompt_chars,
            "completion_chars": result.completion_chars,
            "prompt_tokens": result.prompt_tokens,
            "completion_tokens": result.completion_tokens,
        }

    def check_citations_node(state: RAGState) -> RAGState:
        available = len(state["contexts"])
        answer, invalid = drop_invalid_markers(state["answer"], available)
        return {"answer": answer, "cited": cited_indices(answer, available), "invalid_citations": invalid}

    builder = StateGraph(RAGState)
    builder.add_node("retrieve", retrieve_node)
    builder.add_node("generate", generate_node)
    builder.add_node("check_citations", check_citations_node)
    builder.add_node("refuse", refuse_node)
    builder.set_entry_point("retrieve")
    builder.add_conditional_edges("retrieve", route_after_retrieve, {"generate": "generate", "refuse": "refuse"})
    builder.add_edge("generate", "check_citations")
    builder.add_edge("check_citations", END)
    builder.add_edge("refuse", END)
    return builder.compile()
