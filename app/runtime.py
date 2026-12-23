import logging
from functools import lru_cache

from app.config import Settings, get_settings
from app.embeddings import get_embedder
from app.graph import compile_graph
from app.ingest import ingest_corpus
from app.llm import get_llm
from app.security import RateLimiter
from app.store import get_store

logger = logging.getLogger(__name__)


class Runtime:
    """Tudo o que uma pergunta precisa, montado uma vez a partir da configuração."""

    def __init__(self, settings: Settings):
        self.settings = settings
        self.store = get_store(settings)
        self.embedder = get_embedder(settings)
        self.llm, self.fallback_mock = get_llm(settings)
        self.graph = compile_graph(self.store, self.embedder, self.llm, settings)
        self.rate_limiter = RateLimiter(settings.rate_limit_per_minute)

    def ensure_corpus(self) -> None:
        """Carrega o corpus se o armazenamento estiver vazio.

        Sempre no modo memória (que nasce vazio a cada processo). No Postgres,
        só com AUTO_INGEST=true.
        """

        if self.settings.store_provider != "memory" and not self.settings.auto_ingest:
            return
        if self.store.count() > 0:
            return
        documents, chunks = ingest_corpus(self.store, self.embedder, self.settings)
        logger.info("Corpus carregado: %d documentos, %d trechos.", documents, chunks)


@lru_cache
def get_runtime() -> Runtime:
    return Runtime(get_settings())
