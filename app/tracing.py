import logging
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime

import httpx

from app.config import Settings
from app.types import Hit

logger = logging.getLogger(__name__)


def trace_question(
    settings: Settings,
    question: str,
    mode: str,
    answer: str,
    contexts: Sequence[Hit],
    provider: str,
) -> bool:
    """Envia um trace ao Langfuse quando as chaves existem. Devolve se o trace foi aceito.

    Usa a API de ingestão em lote (`/api/public/ingestion`). Ela responde 207
    mesmo quando recusa um evento, então o corpo também é conferido. Falha de
    rede ou de formato vira aviso no log e nunca derruba a resposta.
    """

    if not settings.langfuse_public_key or not settings.langfuse_secret_key:
        return False
    now = datetime.now(UTC).isoformat().replace("+00:00", "Z")
    batch = [
        {
            "id": str(uuid.uuid4()),
            "type": "trace-create",
            "timestamp": now,
            "body": {
                "id": str(uuid.uuid4()),
                "timestamp": now,
                "name": "rag.perguntar",
                "input": {"pergunta": question, "modo": mode},
                "output": {"resposta": answer},
                "metadata": {
                    "provedor_llm": provider,
                    "chunks": [item["id"] for item in contexts],
                },
                "tags": ["rag-avaliado", mode],
            },
        }
    ]
    try:
        response = httpx.post(
            f"{settings.langfuse_host.rstrip('/')}/api/public/ingestion",
            json={"batch": batch},
            auth=(settings.langfuse_public_key, settings.langfuse_secret_key),
            timeout=5.0,
        )
        response.raise_for_status()
        payload = response.json()
    except (httpx.HTTPError, ValueError) as exc:
        logger.warning("Langfuse não recebeu o trace: %s", type(exc).__name__)
        return False
    errors = payload.get("errors") if isinstance(payload, dict) else None
    if errors:
        logger.warning("Langfuse recusou %d evento(s) do trace.", len(errors))
        return False
    return True
