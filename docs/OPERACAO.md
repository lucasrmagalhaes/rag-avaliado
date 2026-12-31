# Operação

Como subir, ingerir, observar e diagnosticar. Cada seção diz o que foi executado nesta revisão e o que foi só revisado à mão.

- [O que foi e o que não foi executado](#o-que-foi-e-o-que-não-foi-executado)
- [Três formas de subir](#três-formas-de-subir)
- [Ingestão](#ingestão)
- [Logs](#logs)
- [Traces no Langfuse](#traces-no-langfuse)
- [Deploy no Cloud Run](#deploy-no-cloud-run)
- [Problemas comuns](#problemas-comuns)

## O que foi e o que não foi executado

| Item | Situação |
| --- | --- |
| API em memória (`STORE_PROVIDER=memory`) | Executada, em venv limpo, pelos comandos do README |
| API, ingestão, avaliação e testes contra Postgres 16.2 com pgvector 0.6.2 | Executados. O Postgres foi o do pacote `pgserver`, sem Docker |
| `ruff`, `mypy`, `pytest` | Executados |
| `Dockerfile` e `docker-compose.yml` | Executados no CI (job `docker`): build, `docker compose up --wait` e `scripts/demo.py` como smoke test, [execução de 24/12/2026](https://github.com/lucasrmagalhaes/rag-avaliado/actions/runs/51498876761). **Não executados localmente**: a máquina não tinha acesso ao Docker |
| Demo em um comando (`scripts/demo.py`) | Executada localmente em memória e, no CI, contra o compose com Postgres |
| `Makefile` | **Não executado.** A máquina não tinha `make`. Os comandos de cada alvo foram rodados um a um |
| Workflow de CI | Rodou no GitHub no pull request #13: os quatro jobs passaram ([execução](https://github.com/lucasrmagalhaes/rag-avaliado/actions/runs/51498876761)) |
| Deploy no Cloud Run | **Não executado** |
| Chamadas reais a OpenAI, Gemini, Anthropic e Langfuse | **Nenhuma.** Os clientes têm teste com transporte simulado |

## Três formas de subir

```mermaid
flowchart TD
  inicio{Tem Docker?} -->|sim| compose[docker compose up --build -d<br/>Postgres, ingestão e API]
  inicio -->|não| pg{Tem um Postgres<br/>com pgvector?}
  pg -->|sim| manual[scripts/ingest.py<br/>e uvicorn]
  pg -->|não| memoria[STORE_PROVIDER=memory<br/>corpus em memória]
```

### Em memória

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
STORE_PROVIDER=memory .venv/bin/python -m uvicorn app.main:app --port 8000
```

A subida leva de 10 a 30 segundos, porque gera os embeddings dos 451 trechos. Nada é gravado em disco além do cache do modelo. Serve para demonstração, testes e avaliação. Não serve para mais de um processo: cada um carrega a própria cópia.

### Docker Compose

```bash
docker compose up --build -d
curl -s http://127.0.0.1:8000/health
```

O compose sobe `pgvector/pgvector:pg16` e a API, as duas portas presas em `127.0.0.1`. Com `AUTO_INGEST=true` (padrão do compose), a API grava o corpus na primeira subida, quando encontra o banco vazio. A senha `rag` do compose é de desenvolvimento local.

A imagem roda como usuário sem privilégio (uid 10001) e já leva o modelo de embeddings: o contêiner não baixa nada ao subir.

### Postgres próprio

Precisa da extensão `vector` disponível no servidor.

```bash
cp .env.example .env             # ajuste DATABASE_URL
.venv/bin/python scripts/ingest.py
.venv/bin/python -m uvicorn app.main:app --port 8000
```

Com `AUTO_MIGRATE=true` (padrão), a API e o script criam a extensão, as tabelas e os índices. O usuário do banco precisa de permissão para `CREATE EXTENSION`, ou a extensão precisa já existir.

Sem Docker e sem Postgres instalado, esta revisão usou o pacote `pgserver`, que traz um Postgres 16 com pgvector dentro do venv. Ele não está nos requirements:

```bash
.venv/bin/pip install pgserver
.venv/bin/python -c "import pgserver; s = pgserver.get_server('/tmp/pgdata', cleanup_mode=None); print(s.get_uri())"
```

## Ingestão

```bash
.venv/bin/python scripts/ingest.py
```

```text
Ingestão concluída. Documentos: 5. Trechos: 451. Modelo: sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2.
```

- **Troca atômica.** O corpus inteiro é substituído em uma transação. Quem consulta durante a ingestão vê o corpus antigo ou o novo. Se a ingestão falha no meio, o corpus antigo fica.
- **Pode repetir.** Rodar duas vezes dá o mesmo resultado.
- **A API percebe.** O índice BM25 em memória é refeito quando a contagem de trechos ou o `xmin` máximo da tabela mudam. Não é preciso reiniciar a API depois de uma ingestão.
- **Mudou o modelo, o tamanho do trecho ou o corpus?** Rode a ingestão de novo e depois a avaliação. O limiar e a margem de recusa valem para o modelo padrão. Se uma lei entrar no corpus, atualize também `data/refusal_topics.json`.

## Logs

Uma linha por pergunta, em `INFO`, no logger `rag_avaliado`:

```text
INFO rag_avaliado pergunta modo=hybrid recusada=False similaridade=0.711 margem_tema=0.224 trechos=5 citados=3 provedor=mock latencia_ms=58.0
```

| Campo | Para que serve |
| --- | --- |
| `modo` | Qual busca atendeu |
| `recusada`, `similaridade` e `margem_tema` | Acompanhar a taxa de recusa e ver quão perto do limiar (0,36) e da margem (-0,12) as perguntas ficam |
| `trechos` e `citados` | `citados=0` com `recusada=False` é uma resposta sem fonte: vale olhar |
| `provedor` | `mock` em produção com provedor pago configurado indica chave ou modelo faltando |
| `latencia_ms` | Tempo do grafo, com o LLM |

O texto da pergunta **não** vai para o log. Dá para acompanhar o serviço sem guardar o que o usuário escreveu.

Outras linhas que merecem alerta:

| Linha | Nível | Significado |
| --- | --- | --- |
| `A resposta citou trechos que não existem: [9]` | WARNING | O LLM inventou uma fonte. O marcador foi removido da resposta |
| `Falha do provedor de LLM: ...` | ERROR | Virou 502. A mensagem traz provedor e status, sem corpo nem chave |
| `Armazenamento indisponível` | ERROR, com traceback | Virou 503 |
| `Langfuse não recebeu o trace: ...` | WARNING | A pergunta foi respondida. Só o trace se perdeu |

Não há métricas no formato Prometheus nem log estruturado em JSON. As duas coisas estão em [próximos passos](../README.md#próximos-passos) como parte da troca para OpenTelemetry.

## Traces no Langfuse

Com `LANGFUSE_PUBLIC_KEY` e `LANGFUSE_SECRET_KEY` preenchidas, cada pergunta vira um trace com a pergunta, o modo, a resposta e os identificadores dos trechos recuperados. O envio acontece depois da resposta (`BackgroundTasks`), então não entra na latência, e uma falha do Langfuse não derruba a pergunta.

Três avisos:

1. **A pergunta vai inteira para o Langfuse.** O cuidado do log não vale aqui. Não ligue com dados de usuários sem avaliar isso.
2. **Não foi testado contra um servidor real.** O teste usa transporte simulado e confere o corpo enviado e o tratamento da resposta 207.
3. **A API usada pode estar aposentada.** A integração usa a ingestão em lote (`/api/public/ingestion`). A versão anterior do README registrava que o Langfuse Cloud deixou de aceitar essa API em 16/11/2026. Não conferi essa informação.

## Deploy no Cloud Run

Não executado. O `Dockerfile` usa a variável `PORT` e roda sem root. O Postgres fica fora do Cloud Run (Supabase, Cloud SQL ou outro com pgvector), e a connection string vai em um segredo:

```bash
gcloud run deploy rag-avaliado \
  --source . \
  --region southamerica-east1 \
  --port 8080 \
  --memory 1Gi \
  --no-allow-unauthenticated \
  --set-env-vars LLM_PROVIDER=mock,EMBEDDING_PROVIDER=local,AUTO_MIGRATE=true \
  --set-secrets DATABASE_URL=rag-database-url:latest
```

- O cliente do banco usa `prepare_threshold=None`, que convive com poolers em modo transação (Supabase, PgBouncer).
- A ingestão é um passo separado, contra o mesmo `DATABASE_URL`.
- O workflow [`deploy-cloud-run.yml`](../.github/workflows/deploy-cloud-run.yml) faz o mesmo deploy por disparo manual e exige os segredos `GCP_SA_KEY` e `GCP_PROJECT`.
- O serviço sobe fechado (`--no-allow-unauthenticated`). Para abrir a URL ao público, defina `API_KEY` e troque a flag por `--allow-unauthenticated`.

Antes de pôr em produção de verdade:

| Ponto | Por quê |
| --- | --- |
| Limite de taxa | Vale por processo. Com mais de uma instância, cada uma conta sozinha. Atrás do proxy do Cloud Run, o IP visto é o do proxy |
| Partida a frio | A instância carrega o modelo de embeddings antes de atender. Com instâncias mínimas em zero, a primeira pergunta espera |
| Memória | `1Gi` é uma estimativa. Não medi o consumo no Cloud Run |
| Chaves de provedor | Em `--set-secrets`, nunca em `--set-env-vars` |

## Problemas comuns

| Sintoma | Causa provável | O que fazer |
| --- | --- | --- |
| `503` com `Corpus vazio` | Banco no ar, sem ingestão | `scripts/ingest.py`, ou `AUTO_INGEST=true` |
| `503` com `Armazenamento indisponível` | `DATABASE_URL` errado ou banco fora do ar | Veja o traceback no log da API. O corpo da resposta não traz o detalhe de propósito |
| A API demora para aceitar conexão | Em memória, ela gera 451 embeddings ao subir | Espere `Application startup complete` |
| `provedor_llm: mock` e `fallback_mock: true` com provedor pago configurado | Falta a chave do provedor | Preencha `OPENAI_API_KEY`, `GEMINI_API_KEY` ou `ANTHROPIC_API_KEY` |
| A API não sobe com `Defina ..._MODEL` | Chave preenchida, nome do modelo vazio | Preencha `OPENAI_MODEL`, `GEMINI_MODEL` ou `ANTHROPIC_MODEL` (recomendado: `claude-sonnet-5-6`). Não há modelo padrão |
| `502` com provedor `anthropic` e `sem bloco de texto (stop_reason: max_tokens)` ou `resposta incompleta (stop_reason: max_tokens)` no log | O thinking ou a resposta consumiu o limite de saída | Aumente `ANTHROPIC_MAX_TOKENS` |
| `502` com provedor `anthropic` e `HTTP 400 (confira se ANTHROPIC_MODEL aceita thinking adaptativo ...)` no log | Modelo anterior ao 5.6, que recusa `thinking: adaptive` ou `output_config.effort` | Use `ANTHROPIC_MODEL=claude-sonnet-5-6`. O cliente não tenta de novo sem esses campos |
| Tudo é recusado depois de trocar o modelo de embeddings | O limiar 0,36 vale para o MiniLM | Rode a avaliação e recalibre `REFUSAL_MIN_SIMILARITY` e `REFUSAL_MIN_TOPIC_MARGIN` |
| Erro de dimensão do vetor na ingestão | `EMBEDDING_DIM` mudou e a tabela `chunks` foi criada com a dimensão antiga | Apague as tabelas `chunks` e `documents` e rode a ingestão |
| 27 testes pulados | `TEST_DATABASE_URL` não responde | Suba um Postgres com pgvector e aponte a variável para um banco de teste |
| `evaluate.py` termina com `TOP_K=..., mas os pisos foram medidos com k=5` | `TOP_K` diferente no ambiente | Rode com `TOP_K=5`, ou use `--skip-gate` |
| A avaliação mudou sem o código mudar | O relatório registra armazenamento, modelo e parâmetros | Compare o bloco `settings` dos dois relatórios |
