"""Lê data/corpus, fatia os artigos e grava os embeddings no armazenamento configurado."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import get_settings  # noqa: E402
from app.embeddings import get_embedder  # noqa: E402
from app.ingest import ingest_corpus  # noqa: E402
from app.store import get_store  # noqa: E402


def main() -> None:
    settings = get_settings()
    if settings.store_provider == "memory":
        raise SystemExit(
            "STORE_PROVIDER=memory não guarda nada entre processos. "
            "Nesse modo a API e a avaliação carregam o corpus sozinhas ao iniciar."
        )
    embedder = get_embedder(settings)
    store = get_store(settings)
    documents, chunks = ingest_corpus(store, embedder, settings)
    print(f"Ingestão concluída. Documentos: {documents}. Trechos: {chunks}. Modelo: {embedder.name}.")


if __name__ == "__main__":
    main()
