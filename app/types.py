from typing import TypedDict


class Row(TypedDict):
    """Um trecho como sai do armazenamento, sem pontuação."""

    id: str
    document_id: str
    law: str
    article: str
    article_key: str
    title: str
    source_url: str
    content: str
    search_text: str


class Hit(TypedDict):
    """Um trecho recuperado. `detail` guarda a pontuação de cada etapa (vector, bm25, rrf...)."""

    id: str
    document_id: str
    law: str
    article: str
    article_key: str
    title: str
    source_url: str
    content: str
    score: float
    detail: dict[str, float]
