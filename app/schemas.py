from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

from app.config import RetrievalMode


class PerguntaIn(BaseModel):
    pergunta: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=2000)]
    modo: RetrievalMode | None = Field(default=None, description="Vazio usa RETRIEVAL_MODE.")


class Citacao(BaseModel):
    indice: int = Field(description="Número do trecho no contexto. É o [n] que aparece na resposta.")
    usada: bool = Field(description="A resposta cita este trecho.")
    chunk_id: str
    documento: str
    lei: str
    artigo: str
    titulo: str
    fonte: str
    trecho: str
    score: float


class PerguntaOut(BaseModel):
    pergunta: str
    modo: str
    resposta: str
    recusada: bool = Field(description="A pergunta foi tratada como fora do corpus e nenhum modelo foi chamado.")
    similaridade_maxima: float | None = Field(description="Cosseno do melhor trecho vetorial. Base da recusa.")
    margem_tema: float | None = Field(
        description="Proximidade do corpus menos a do tema de outra lei mais parecido. Negativa: mais perto de fora."
    )
    citacoes: list[Citacao]
    provedor_llm: str
    fallback_mock: bool
    latencia_ms: float
    prompt_chars: int
    completion_chars: int


class HealthOut(BaseModel):
    status: str
    armazenamento: str
    trechos: int
