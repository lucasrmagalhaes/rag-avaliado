"""Recusa por tema: a pergunta fala do que o corpus cobre ou de outro ramo do direito?

A similaridade com o melhor trecho não separa uma pergunta sobre furto dos
crimes do CDC: as duas falam de crime e pena. Aqui a pergunta também é comparada
com dois conjuntos de temas curtos (`data/refusal_topics.json`): os do corpus e
os de leis que não estão nele. Usa o mesmo modelo de embeddings, sem LLM.
"""

import json
from pathlib import Path

import numpy as np

from app.embeddings import EmbeddingModel

TOPICS_PATH = Path(__file__).resolve().parents[1] / "data" / "refusal_topics.json"


class TopicScope:
    def __init__(self, embedder: EmbeddingModel, path: Path = TOPICS_PATH):
        self._embedder = embedder
        self._path = path
        self._vectors: tuple[np.ndarray, np.ndarray] | None = None

    def _load(self) -> tuple[np.ndarray, np.ndarray]:
        # Na primeira pergunta, não no construtor: montar o Runtime não gera embedding.
        if self._vectors is None:
            topics = json.loads(self._path.read_text(encoding="utf-8"))
            inside, outside = (
                np.asarray(self._embedder.embed_documents([item["topic"] for item in topics[side]]))
                for side in ("inside", "outside")
            )
            self._vectors = (inside, outside)
        return self._vectors

    def margin(self, query_vector: list[float], top_similarity: float) -> float:
        """Proximidade do corpus menos proximidade do tema de fora mais parecido. Negativa: mais perto de fora.

        A proximidade do corpus é a média entre o melhor trecho e o melhor tema
        de dentro: o tema ajuda a pergunta em linguagem comum, que fica longe do
        texto da lei.
        """

        inside, outside = self._load()
        query = np.asarray(query_vector)
        near_corpus = (float((inside @ query).max()) + top_similarity) / 2
        return near_corpus - float((outside @ query).max())
