from functools import lru_cache
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

RetrievalMode = Literal["vector", "lexical", "rrf", "hybrid", "hybrid_rerank"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # Armazenamento
    store_provider: Literal["postgres", "memory"] = "postgres"
    database_url: str = "postgresql://rag:rag@127.0.0.1:5432/rag"
    db_pool_size: int = 5
    db_pool_timeout_seconds: float = 5.0
    auto_migrate: bool = True
    auto_ingest: bool = False

    # Geração. Os modelos não têm padrão: nome de modelo envelhece, e um padrão
    # desligado pelo provedor só aparece como erro em produção.
    llm_provider: Literal["mock", "openai", "gemini", "anthropic"] = "mock"
    openai_api_key: str = ""
    openai_model: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    gemini_api_key: str = ""
    gemini_model: str = ""
    anthropic_api_key: str = ""
    anthropic_model: str = ""
    # O thinking adaptativo dos modelos Claude 5.6 conta dentro de max_tokens.
    # O limite folgado evita que o raciocínio consuma a resposta inteira. O piso
    # recusa ao subir um valor que deixaria o thinking sem espaço para o texto.
    anthropic_max_tokens: int = Field(default=4096, ge=1024)
    request_timeout_seconds: float = 60.0

    # Embeddings
    embedding_provider: Literal["local", "hash"] = "local"
    embedding_model: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    embedding_dim: int = 384

    # Recuperação
    retrieval_mode: RetrievalMode = "rrf"
    top_k: int = 5
    candidate_k: int = 20
    rrf_k: int = 60
    lexical_prior_alpha: float = 0.05
    lexical_pool: int = 40
    bm25_k1: float = 1.5
    bm25_b: float = 0.75
    bm25_full_scan_limit: int = 5000
    hnsw_ef_search: int = 200
    reranker_provider: Literal["lexical", "none"] = "lexical"
    chunk_max_chars: int = 550
    # Põe "Capítulo > Seção" no texto indexado de cada trecho. Medido e desligado:
    # piorou a busca nos dois conjuntos (ver README, "O que foi testado e não entrou").
    chunk_section_context: bool = False

    # Recusa: abaixo desta similaridade de cosseno no melhor trecho vetorial, a
    # pergunta é tratada como fora do corpus. 0 desliga. O valor foi calibrado
    # para o modelo de embeddings padrão (ver README, seção de recusa).
    refusal_min_similarity: float = 0.36
    # Segunda regra: recusa também a pergunta mais perto de um tema de outra lei
    # (data/refusal_topics.json) do que do corpus. A margem saiu de
    # scripts/tune_refusal.py, que só lê o conjunto de ajuste.
    refusal_by_topic: bool = True
    refusal_min_topic_margin: float = -0.12

    # Proteção da API
    api_key: str = ""
    rate_limit_per_minute: int = 30

    # Observabilidade
    langfuse_public_key: str = ""
    langfuse_secret_key: str = ""
    langfuse_host: str = "https://cloud.langfuse.com"

    @field_validator(
        "store_provider",
        "llm_provider",
        "embedding_provider",
        "retrieval_mode",
        "reranker_provider",
        mode="before",
    )
    @classmethod
    def _normalize_choice(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value


@lru_cache
def get_settings() -> Settings:
    return Settings()
