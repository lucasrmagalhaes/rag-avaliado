import logging
from pathlib import Path

from app.chunking import load_chunks
from app.config import Settings
from app.embeddings import EmbeddingModel
from app.store import Store

logger = logging.getLogger(__name__)

CORPUS_DIR = Path(__file__).resolve().parents[1] / "data" / "corpus"


def ingest_corpus(
    store: Store,
    embedder: EmbeddingModel,
    settings: Settings,
    corpus_dir: Path = CORPUS_DIR,
) -> tuple[int, int]:
    """Lê o corpus, fatia, gera embeddings e substitui o conteúdo do armazenamento.

    Devolve (documentos, trechos).
    """

    documents, chunks = load_chunks(corpus_dir, settings)
    if not chunks:
        raise ValueError(f"Nenhum trecho encontrado em {corpus_dir}.")
    vectors = embedder.embed_documents([chunk.search_text for chunk in chunks])
    store.migrate()
    store.replace_all(documents, chunks, vectors)
    return len(documents), len(chunks)
