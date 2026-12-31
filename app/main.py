import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from time import perf_counter
from typing import Annotated, Any

from fastapi import BackgroundTasks, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from app import __version__
from app.llm import LLMError
from app.retrieve import MODES
from app.runtime import Runtime, get_runtime
from app.schemas import Citacao, HealthOut, PerguntaIn, PerguntaOut
from app.security import api_key_matches
from app.tracing import trace_question

logger = logging.getLogger("rag_avaliado")
STATIC_DIR = Path(__file__).resolve().parent / "static"
REPORT_PATH = Path(__file__).resolve().parents[1] / "reports" / "eval_latest.json"


@asynccontextmanager
async def lifespan(app_: FastAPI) -> AsyncIterator[None]:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    runtime: Runtime = app_.dependency_overrides.get(get_runtime, get_runtime)()
    try:
        if runtime.settings.auto_migrate:
            runtime.store.migrate()
        runtime.ensure_corpus()
        # A primeira chamada carrega o modelo ONNX. Melhor pagar isso na subida do que na primeira pergunta.
        runtime.embedder.embed_query("aquecimento")
    except Exception:
        # A API sobe mesmo sem banco: /health mostra o problema e o orquestrador decide.
        logger.exception("Preparação do armazenamento não concluída")
    yield
    runtime.store.close()


app = FastAPI(
    title="RAG Avaliado",
    version=__version__,
    description="Perguntas com citação da fonte sobre normas públicas brasileiras, com qualidade medida.",
    lifespan=lifespan,
)

RuntimeDep = Annotated[Runtime, Depends(get_runtime)]


def require_api_key(runtime: RuntimeDep, x_api_key: Annotated[str | None, Header()] = None) -> None:
    if not api_key_matches(runtime.settings.api_key, x_api_key):
        raise HTTPException(status_code=401, detail="Chave de API ausente ou inválida. Envie o cabeçalho X-API-Key.")


def rate_limit(request: Request, runtime: RuntimeDep) -> None:
    client = request.client.host if request.client else "desconhecido"
    if not runtime.rate_limiter.allow(client):
        raise HTTPException(
            status_code=429,
            detail="Muitas perguntas em um minuto. Tente de novo em instantes.",
            headers={"Retry-After": "60"},
        )


@app.get("/", include_in_schema=False)
def pagina() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/health", response_model=HealthOut)
def health(runtime: RuntimeDep) -> Any:
    try:
        total = runtime.store.count()
    except Exception:
        logger.exception("Armazenamento indisponível")
        return JSONResponse(
            status_code=503,
            content={"status": "erro", "armazenamento": runtime.settings.store_provider, "trechos": 0},
        )
    return HealthOut(status="ok", armazenamento=runtime.settings.store_provider, trechos=total)


@app.get("/modos")
def modos(runtime: RuntimeDep) -> dict[str, Any]:
    return {"modos": list(MODES), "padrao": runtime.settings.retrieval_mode}


@app.get("/relatorio")
def relatorio() -> JSONResponse:
    if not REPORT_PATH.exists():
        raise HTTPException(status_code=404, detail="Ainda não há relatório. Rode scripts/evaluate.py.")
    return JSONResponse(content=json.loads(REPORT_PATH.read_text(encoding="utf-8")))


@app.post("/perguntar", response_model=PerguntaOut, dependencies=[Depends(require_api_key), Depends(rate_limit)])
def perguntar(body: PerguntaIn, runtime: RuntimeDep, background: BackgroundTasks) -> PerguntaOut:
    mode = body.modo or runtime.settings.retrieval_mode
    # Os detalhes das falhas ficam no log. O cliente recebe uma mensagem fixa:
    # texto de exceção pode carregar endereço do banco ou dados do provedor.
    try:
        total = runtime.store.count()
    except Exception as exc:
        logger.exception("Armazenamento indisponível")
        raise HTTPException(status_code=503, detail="Armazenamento indisponível.") from exc
    if total == 0:
        raise HTTPException(status_code=503, detail="Corpus vazio. Rode python scripts/ingest.py.")
    started = perf_counter()
    try:
        state = runtime.graph.invoke({"question": body.pergunta, "mode": mode})
    except LLMError as exc:
        logger.error("Falha do provedor de LLM: %s", exc)
        raise HTTPException(status_code=502, detail="O provedor de LLM não respondeu. Tente de novo.") from exc
    except Exception as exc:
        logger.exception("Falha ao responder")
        raise HTTPException(status_code=500, detail="Falha interna ao responder.") from exc
    elapsed_ms = (perf_counter() - started) * 1000

    refused = bool(state.get("refused"))
    contexts = [] if refused else state.get("contexts") or []
    answer = state.get("answer") or ""
    provider = state.get("llm_provider") or runtime.llm.provider
    cited = set(state.get("cited") or [])
    if state.get("invalid_citations"):
        logger.warning("A resposta citou trechos que não existem: %s", state["invalid_citations"])
    # O trace sai depois da resposta, para o Langfuse não entrar na latência.
    background.add_task(trace_question, runtime.settings, body.pergunta, mode, answer, contexts, provider)
    similarity = state.get("top_similarity")
    margin = state.get("topic_margin")
    # Uma linha por pergunta, sem o texto dela: dá para acompanhar recusa e latência sem guardar o que o usuário escreveu.
    logger.info(
        "pergunta modo=%s recusada=%s similaridade=%s margem_tema=%s trechos=%d citados=%d provedor=%s latencia_ms=%.1f",
        mode,
        refused,
        "-" if similarity is None else f"{similarity:.3f}",
        "-" if margin is None else f"{margin:.3f}",
        len(contexts),
        len(cited),
        provider,
        elapsed_ms,
    )
    return PerguntaOut(
        pergunta=body.pergunta,
        modo=mode,
        resposta=answer,
        recusada=refused,
        similaridade_maxima=None if similarity is None else round(float(similarity), 4),
        margem_tema=None if margin is None else round(float(margin), 4),
        citacoes=[
            Citacao(
                indice=index,
                usada=index in cited,
                chunk_id=item["id"],
                documento=item["document_id"],
                lei=item["law"],
                artigo=item["article"],
                titulo=item["title"],
                fonte=item["source_url"],
                trecho=item["content"][:500],
                score=round(float(item["score"]), 6),
            )
            for index, item in enumerate(contexts, start=1)
        ],
        provedor_llm=provider,
        fallback_mock=runtime.fallback_mock,
        latencia_ms=round(elapsed_ms, 2),
        prompt_chars=int(state.get("prompt_chars") or 0),
        completion_chars=int(state.get("completion_chars") or 0),
    )
