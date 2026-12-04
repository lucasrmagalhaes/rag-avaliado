# O que portar para o repositório privado

Mudanças desta revisão que valem para o `rag-avaliado-privado`, da mais urgente para a menos. Cada item cita os arquivos de origem neste repositório.

## Portar primeiro (bug ou vazamento)

1. **Chave do Gemini fora da URL e erros sem detalhe.** `app/llm.py` (cabeçalho `x-goog-api-key`, `LLMError`) e o tratamento de erro em `app/main.py`. Se o privado já rodou com chave de verdade e devolveu um 502, vale conferir os logs e trocar a chave.
2. **Porta do compose.** `docker-compose.yml`: `PORT: "8000"` no serviço `api`.
3. **`innerHTML` na página.** `app/static/index.html`.
4. **Modelos padrão desligados.** `app/config.py` e `app/llm.py`: sem padrão, com erro claro quando falta `*_MODEL`.
5. **Langfuse.** `app/tracing.py` (confere o corpo da resposta 207) e o `BackgroundTasks` em `app/main.py`.

6. **Títulos de seção dentro dos trechos.** `app/chunking.py` (`split_trailing_headings`). Se o corpus do privado saiu do mesmo `build_corpus.py`, ele tem o mesmo defeito. Depois de portar, refaça a ingestão.

## Portar em seguida (qualidade da medição)

7. **Fidelidade sem o marcador de citação.** `app/metrics.py` e `app/citations.py`. Os números de fidelidade do privado mudam depois disso.
8. **Conjunto parafraseado, perguntas fora do corpus e avaliação por modo.** `data/eval/questions_paraphrased.json`, `data/eval/out_of_corpus.json`, `scripts/evaluate.py`, `data/eval/thresholds.json`. Se o privado tem perguntas de usuários reais, elas valem mais que as paráfrases daqui.
9. **Modo `rrf` como padrão e modo `lexical`.** `app/retrieve.py`. Antes de trocar o padrão no privado, rode a avaliação lá: a decisão aqui saiu de 50 paráfrases.
10. **`hnsw.ef_search`.** `app/store.py`, em `vector_search`.
11. **Cobertura da resposta no contexto e varredura do prior.** `context_recall` em `app/metrics.py` e `scripts/sweep_prior.py`.
12. **Recusa e citações conferidas.** `app/graph.py`. O limiar 0,36 vale para o MiniLM multilíngue e para este corpus. Meça de novo com os dados do privado.

## Portar quando der (estrutura)

13. **Contrato `Store` e `MemoryStore`.** `app/store.py`, `app/types.py`, `app/ingest.py`, `app/runtime.py`. Faz os testes e a avaliação rodarem sem banco.
14. **Cache do BM25 com invalidação por `xmin` e pool de conexões.** `app/store.py` (precisa de `psycopg-pool` e de fechar o pool no encerramento, em `app/main.py`).
15. **Testes.** A pasta `tests/` inteira depende dos itens 13 e 1.
16. **Ferramentas.** `pyproject.toml` (ruff, mypy strict, cobertura), `requirements-dev.txt`, `Makefile`, `.github/workflows/ci.yml`.
17. **Dockerfile sem root**, com o modelo baixado antes do `COPY` do código.
18. **Chave de API, limite de taxa e log por pergunta sem o texto dela.** `app/security.py` e `app/main.py`.

## Não portar sem adaptar

- `reports/eval_latest.json` e os números do README: são desta base e deste corpus.
- `LICENSE`: só se o privado for aberto.
- O `.env.example` daqui não tem valores reais. Não copie o `.env` do privado para cá.
