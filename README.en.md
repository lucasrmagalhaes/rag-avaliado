# RAG Avaliado

[![CI](https://github.com/lucasrmagalhaes/rag-avaliado/actions/workflows/ci.yml/badge.svg)](https://github.com/lucasrmagalhaes/rag-avaliado/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB.svg?logo=python&logoColor=white)](pyproject.toml)
[![Hit@5 original](https://img.shields.io/badge/Hit%405_original-0.940-brightgreen.svg)](reports/eval_mock.md)
[![Hit@5 paraphrased](https://img.shields.io/badge/Hit%405_paraphrased-0.640-yellow.svg)](reports/eval_mock.md)
[![Hit@5 new articles](https://img.shields.io/badge/Hit%405_new_articles-0.900-brightgreen.svg)](reports/eval_mock.md)
[![Refusal out of corpus](https://img.shields.io/badge/refusal_unrelated-10%2F10-brightgreen.svg)](reports/eval_mock.md)

[Português](README.md) · **English**

A question-answering API over five Brazilian laws. Every answer points to the article it came from, off-topic questions are refused, and retrieval quality is measured on every pull request, with no API key.

What this repository shows:

- **Hybrid search in Postgres**: pgvector (HNSW) and BM25, fused with Reciprocal Rank Fusion.
- **Reproducible evaluation**: 130 questions with ground truth in three sets, five retrieval modes compared, confidence intervals, a paired test between modes, slices per law, and quality floors that break CI. The versioned report regenerates with no database and no key, and CI checks that it reproduces.
- **Numbers that count against the project itself**: the paraphrased set drops the hit rate from 0.94 to 0.64, and the table is right here.
- **Runs with two commands**, no Docker, no database and no key. `make demo` starts the API, asks two questions, checks the answers and shuts the API down.

> The corpus is the **original publication** of the laws on the Chamber of Deputies website, not the current consolidated text. The CLT (labor code) here is the 1943 one: its overtime premium is 20%. Do not use this project as legal advice.

The project is written in Portuguese: the API fields, the corpus, the questions and the detailed docs under `docs/` are in Portuguese. This page translates the README; the linked documents are in Portuguese.

| To see | Where |
| --- | --- |
| Run it and ask a question | [Run with two commands](#run-with-two-commands) |
| How it works | [Architecture](#architecture) and [docs/ARQUITETURA.md](docs/ARQUITETURA.md) (Portuguese) |
| The numbers and what they allow you to conclude | [Evaluation](#evaluation) and [docs/AVALIACAO.md](docs/AVALIACAO.md) (Portuguese) |
| The HTTP contract, with errors and configuration | [docs/API.md](docs/API.md) (Portuguese) |
| Postgres, Docker, logs and Cloud Run | [docs/OPERACAO.md](docs/OPERACAO.md) (Portuguese) |
| What does not work well | [Limitations](#limitations) |

## Run with two commands

Requires Python 3.11 or newer. The first run downloads the embedding model (about 240 MB).

One-command demo (starts the API in memory with the mock LLM, asks one question from the corpus and one from outside it, checks the result and shuts the API down):

```bash
make install && make demo        # or: .venv/bin/python scripts/demo.py
```

Or, step by step:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
STORE_PROVIDER=memory .venv/bin/python -m uvicorn app.main:app --port 8000
```

With `STORE_PROVIDER=memory` the corpus is loaded into memory at startup, and the default LLM is an extractive mock. Startup takes 10 to 30 seconds, because it embeds the 451 chunks. When `Application startup complete` shows up, in another terminal (the question asks for the CDC's cooling-off period when the purchase happens outside the store):

```bash
curl -s http://127.0.0.1:8000/perguntar \
  -H 'content-type: application/json' \
  -d '{"pergunta":"Qual é o prazo de arrependimento do CDC quando a compra ocorre fora do estabelecimento comercial?"}'
```

Response from this version (long fields cut with `...`):

```json
{
  "modo": "rrf",
  "resposta": "O consumidor pode desistir do contrato, no prazo de 7 dias a contar de sua assinatura ou do ato de recebimento do produto ou serviço, sempre que a contratação de fornecimento de produtos e serviços ocorrer fora do estabelecimento comercial, especialmente por telefone ou a domicílio. [1] Se o consumidor exercitar o direito de arrependimento previsto neste artigo, os valores eventualmente pagos, a qualquer título, durante o prazo de reflexão, serão devolvidos, de imediato, monetariamente atualizados. [1] ou II - por meio de declaração clara e completa, ... [3]",
  "recusada": false,
  "similaridade_maxima": 0.6073,
  "margem_tema": 0.0595,
  "citacoes": [
    {"indice": 1, "usada": true,  "lei": "CDC",  "artigo": "Art. 49", "chunk_id": "cdc-art-49-p1",  "score": 0.032787, "fonte": "https://www2.camara.leg.br/...", "trecho": "CDC. Art. 49.\nO consumidor pode desistir do contrato, no prazo de 7 dias ..."},
    {"indice": 2, "usada": false, "lei": "CDC",  "artigo": "Art. 18", "chunk_id": "cdc-art-18-p3",  "score": 0.028139, "...": "..."},
    {"indice": 3, "usada": true,  "lei": "LGPD", "artigo": "Art. 19", "chunk_id": "lgpd-art-19-p1", "score": 0.02781,  "...": "..."},
    {"indice": 4, "usada": false, "lei": "CDC",  "artigo": "Art. 43", "chunk_id": "cdc-art-43-p2",  "score": 0.027222, "...": "..."},
    {"indice": 5, "usada": false, "lei": "CDC",  "artigo": "Art. 74", "chunk_id": "cdc-art-74-p1",  "score": 0.016129, "...": "..."}
  ],
  "provedor_llm": "mock",
  "fallback_mock": false
}
```

The right article comes first, and the first two sentences answer the question (7 days from signing or from receiving the product, with a refund). The third sentence, taken from an LGPD chunk, is noise from the mock: it does not understand the question, it only copies the context sentences with the most words in common. A case where retrieval fails is in [Limitations](#limitations).

A question outside the corpus (a carrot cake recipe) does not call the model:

```bash
curl -s http://127.0.0.1:8000/perguntar -H 'content-type: application/json' \
  -d '{"pergunta":"Como faço um bolo de cenoura com cobertura de chocolate?"}'
```

```json
{
  "resposta": "Não encontrei no corpus um trecho que trate dessa pergunta. O corpus cobre a LGPD, o Marco Civil da Internet, o CDC e recortes da Constituição de 1988 e da CLT de 1943.",
  "recusada": true,
  "similaridade_maxima": 0.1071,
  "margem_tema": -0.0125,
  "citacoes": [],
  "provedor_llm": "nenhum"
}
```

The page at `http://127.0.0.1:8000/` asks the same question through a form. The OpenAPI spec is at `/docs`.

## Architecture

```mermaid
flowchart LR
  client[Client] -->|POST /perguntar| api[FastAPI<br/>optional key and rate limit]
  api --> graph

  subgraph graph[LangGraph]
    direction LR
    retrieve[retrieve] -->|far from the corpus or<br/>close to another law| refuse[refuse]
    retrieve -->|otherwise| generate[generate]
    generate --> check[check_citations]
  end

  retrieve --> vector[(pgvector HNSW)]
  retrieve --> bm25[In-memory BM25<br/>or tsvector candidates]
  vector --> rrf[RRF]
  bm25 --> rrf
  generate --> llm[LLM: mock, OpenAI, Gemini or Anthropic]
  api -.->|in background| langfuse[Optional Langfuse]
  ci[CI: evaluate.py] -->|quality floors| graph
```

A question goes through up to four nodes. `retrieve` fetches the top 5 chunks and keeps the cosine of the best one. If it falls below the threshold, or if the question is closer to the topic of another law than to the corpus, `refuse` answers without calling any model. Otherwise, `generate` builds the prompt with numbered chunks, and `check_citations` removes from the answer any `[n]` that points to a chunk that does not exist.

| Retrieval mode | What it does |
| --- | --- |
| `vector` | Cosine in pgvector |
| `lexical` | BM25 (Okapi) |
| `rrf` (default) | Vector and BM25 fused with Reciprocal Rank Fusion, k = 60. On ties, the chunk from the vector list comes first |
| `hybrid` | RRF plus a prior proportional to BM25 (up to 0.05) |
| `hybrid_rerank` | `hybrid` reordered by a lexical reranker |

[docs/ARQUITETURA.md](docs/ARQUITETURA.md) has the sequence diagram of a question, the data model, the ingestion flow and a real example, with numbers, of how the RRF tie-break decides the result.

Layout:

```
app/
  main.py        API, error handling, key and rate limit
  graph.py       graph: retrieve, refuse, generate, check_citations
  retrieve.py    the five retrieval modes
  scope.py      refusal by topic: the corpus against other laws
  store.py       Store contract, PostgresStore (pgvector) and MemoryStore
  bm25.py rrf.py rerank.py    retrieval pieces, no external dependency
  llm.py         extractive mock, OpenAI, Gemini and Anthropic over HTTP
  metrics.py     hit, MRR, Wilson interval, bootstrap, McNemar, lexical faithfulness, floors
  chunking.py    one article becomes one or more chunks of up to 550 characters
scripts/
  ingest.py      corpus -> embeddings -> Postgres
  evaluate.py    full evaluation, slices, paired test, errors and quality floors
  compare_reports.py  checks whether a run reproduces the versioned report
  demo.py        demo and smoke test: starts the API (or uses --url), asks and checks
  sweep_prior.py sensitivity of hybrid search to the lexical prior
  tune_refusal.py  chooses the refusal margin, using the tuning set only
data/
  corpus/        the five laws in Markdown, with the official URL in the frontmatter
  eval/          questions, paraphrases, out-of-corpus questions and floors
reports/         versioned reports: Postgres (eval_latest) and memory (eval_mock), in JSON and Markdown
tests/           185 tests, no network and no key
docs/            architecture, evaluation, API, operations and audit (Portuguese)
```

## Evaluation

Run of December 31, 2026, saved in [`reports/eval_latest.json`](reports/eval_latest.json) and summarized in [`reports/eval_latest.md`](reports/eval_latest.md): Postgres 16.2 with pgvector 0.6.2, `paraphrase-multilingual-MiniLM-L12-v2` embeddings, mock LLM, 451 chunks, k = 5. No paid calls.

```bash
STORE_PROVIDER=memory .venv/bin/python scripts/evaluate.py --report reports/tmp/eval_memory.json
```

The command above repeats the evaluation with no database and gives the same hit and refusal rates. `make eval-mock` regenerates the versioned no-database report ([`reports/eval_mock.md`](reports/eval_mock.md)), which is where the badges come from, and `make eval-check` checks whether a new run reproduces it, as CI does.

There are two sets of 50 questions with ground truth, plus one of 30 about new articles. The **original** set uses the vocabulary of the law. The **paraphrased** set rewrites the same 50 in everyday language, without article numbers. The paraphrases were written in one go, before any measurement.

**Hit@5**: the expected article appears among the 5 chunks. **95% CI**: Wilson interval. **MRR**: 1 divided by the position of the first chunk of the right article.

| Mode | Original: Hit@5 | 95% CI | MRR | Paraphrased: Hit@5 | 95% CI | MRR |
| --- | ---: | :---: | ---: | ---: | :---: | ---: |
| `vector` | 0.700 | 0.56 to 0.81 | 0.505 | 0.600 | 0.46 to 0.72 | 0.448 |
| `lexical` | 0.900 | 0.79 to 0.96 | 0.830 | 0.480 | 0.35 to 0.61 | 0.371 |
| **`rrf`** (default) | **0.940** | 0.84 to 0.98 | 0.790 | **0.640** | 0.50 to 0.76 | **0.451** |
| `hybrid` | **0.940** | 0.84 to 0.98 | **0.858** | 0.540 | 0.40 to 0.67 | 0.404 |
| `hybrid_rerank` | 0.900 | 0.79 to 0.96 | 0.825 | 0.420 | 0.29 to 0.56 | 0.285 |

What the table says:

1. **The 0.940 depends on vocabulary.** When the question stops repeating the words of the law, the default mode drops to 0.640. The number that describes a real user is closer to the second one.
2. **The order between vector and BM25 flips.** BM25 wins on the original set (0.900 against 0.700) and loses on the paraphrased one (0.480 against 0.600). Fusion is the only mode that comes first on both.
3. **The default mode changed because of this measurement.** `hybrid` used to be the default. It has a better MRR on the original set and loses on the paraphrased one, 6 questions to 1. The difference between the two is who wins the RRF tie, and that is measured in [Sensibilidade ao prior léxico](docs/AVALIACAO.md#sensibilidade-ao-prior-léxico) (Portuguese).
4. **With 50 questions, the intervals overlap.** The advantage of `rrf` over `hybrid` is an indication, not a proof, and it was decided on the same data it is reported on.

The third set, **new articles**, has 30 questions about articles that do not appear in the ground truth of the other two (14 in the vocabulary of the law, 16 in everyday language). It was written after the default mode was chosen and measured once, with no tuning:

| Mode | Hit@5 | 95% CI | MRR |
| --- | ---: | :---: | ---: |
| `vector` | 0.733 | 0.56 to 0.86 | 0.633 |
| `lexical` | 0.733 | 0.56 to 0.86 | 0.619 |
| **`rrf`** (default) | **0.900** | 0.74 to 0.97 | **0.725** |
| `hybrid` | 0.767 | 0.59 to 0.88 | 0.667 |
| `hybrid_rerank` | 0.767 | 0.59 to 0.88 | 0.582 |

`rrf` stays ahead on articles nobody looked at while tuning the system. Style matters again: 14 of 14 in the vocabulary of the law, 13 of 16 in everyday language. In the paired test (exact McNemar), `rrf` beats `hybrid` 6 to 1 on the paraphrased set and 4 to 0 on the new articles, with p = 0.125 on both: the same direction twice, not significant at 5% on either.

Refusal, with a similarity threshold of 0.36 and a topic margin of -0.12. The "Threshold only" column is the previous version, measured on the same questions:

| Group | Questions | Refused | Threshold only |
| --- | ---: | ---: | ---: |
| Out of corpus, unrelated to law | 10 | 10 | 10 |
| Out of corpus, legal questions | 10 | 7 | 1 |
| In the corpus, all three sets | 130 | 0 | 0 |
| **Separate test:** out-of-corpus legal questions | 60 | 20 | 8 |
| **Separate test:** unrelated to law | 10 | 10 | 10 |
| **Separate test:** inside the corpus (wrong refusal) | 40 | 5 | 4 |

The number that counts for neighboring legal questions is the separate test: **20 of 60**. The margin was chosen on 85 other questions, by a fixed rule. The 7 of 10 is optimistic, because those ten questions were already known when the topics were written.

The gain is real and partial. Two in three out-of-corpus legal questions still get through: "Qual é a pena para o crime de furto no Código Penal?" (what is the penalty for theft in the Penal Code) has similarity 0.668 and gets an answer taken from the CDC's crimes. And the new test showed a cost the three old sets were hiding: the 0.36 threshold alone already refuses 4 of 40 valid questions in everyday language, and the topic rule refuses one more.

The answer itself is not evaluated: with the mock, it is a copy of the context, and faithfulness is 1.000 by construction.

CI runs the same evaluation and fails if any floor in [`data/eval/thresholds.json`](data/eval/thresholds.json) is missed: there are floors for `rrf` on all three sets, for vector and BM25 on their own, and for refusal.

[docs/AVALIACAO.md](docs/AVALIACAO.md) (Portuguese) has the full script output, context coverage, the paired comparison between all modes, the errors question by question, the experiments that made the result worse, and the list of what this evaluation does not measure.

## Run with Postgres

With Docker:

```bash
docker compose up --build -d
curl -s http://127.0.0.1:8000/health
```

Without Docker, with a Postgres that has the `vector` extension:

```bash
cp .env.example .env             # adjust DATABASE_URL
.venv/bin/python scripts/ingest.py
.venv/bin/python -m uvicorn app.main:app --port 8000
```

`make demo-docker` starts the compose stack and runs the demo against it. The `Dockerfile` and the compose file run in CI: the `docker` job builds the image, starts Postgres and the API with `docker compose up --wait` and uses `scripts/demo.py` as a smoke test, which requires the citation of CDC Art. 49 and the refusal of the out-of-corpus question. It passed [in the run of December 24, 2026](https://github.com/lucasrmagalhaes/rag-avaliado/actions/runs/51498876761). The machine used for this revision had no access to Docker, so this path was verified only in CI. The path without Docker was run locally against Postgres 16.2.

The variables that matter most (the full list is in [docs/API.md](docs/API.md#configuração), Portuguese):

| Variable | Default | What for |
| --- | --- | --- |
| `STORE_PROVIDER` | `postgres` | `memory` runs with no database |
| `LLM_PROVIDER` | `mock` | `openai`, `gemini` or `anthropic`. Without the key, it falls back to the mock and the response sets `fallback_mock` |
| `OPENAI_MODEL`, `GEMINI_MODEL`, `ANTHROPIC_MODEL` | empty | Required with a paid provider. There is no default model. For Anthropic, the recommended value is `claude-sonnet-5-6` |
| `RETRIEVAL_MODE` | `rrf` | Mode when the request does not set one |
| `REFUSAL_MIN_SIMILARITY` | `0.36` | `0` turns refusal off, including refusal by topic |
| `REFUSAL_BY_TOPIC` | `true` | `false` goes back to refusal by threshold only |
| `API_KEY` | empty | If set, `/perguntar` requires the `X-API-Key` header |
| `RATE_LIMIT_PER_MINUTE` | `30` | Per IP, in memory. `0` turns it off |

Routes: `POST /perguntar`, `GET /health`, `GET /modos`, `GET /relatorio` and the page at `GET /`. Response examples, including 401, 422, 429 and 503, are in [docs/API.md](docs/API.md). Logs, Langfuse, Cloud Run and common problems are in [docs/OPERACAO.md](docs/OPERACAO.md).

## Tests and CI

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy
.venv/bin/pytest --cov
```

Or `make check`, which runs all three.

| Check | Result in this revision |
| --- | --- |
| `ruff check` and `ruff format --check` | no findings |
| `mypy` (strict, `app/` and `scripts/`) | no errors |
| `pytest` with Postgres | 185 pass, 93% coverage |
| `pytest` without Postgres | 158 pass, 27 skipped, 90% coverage |
| `scripts/evaluate.py` in memory and on Postgres | all floors met; the two runs agree on every hit |
| `scripts/demo.py` | passes in memory (locally) and against compose (CI) |

The tests use no network and no key: the embedding is a deterministic hash, the LLM is the mock, and the OpenAI, Gemini and Anthropic clients are exercised with `httpx.MockTransport`. Tests that depend on storage run twice, in memory and on Postgres. The Postgres version is skipped when `TEST_DATABASE_URL` does not respond.

The workflow [`.github/workflows/ci.yml`](.github/workflows/ci.yml) uses no secrets and has four jobs:

| Job | What it does | Fails when |
| --- | --- | --- |
| `qualidade` | ruff, mypy and tests with coverage against `pgvector/pgvector:pg16` | lint, type, test, or coverage below 85% |
| `avaliacao` | ingestion with the real model into Postgres and `evaluate.py` | a floor is missed, or the result drifts from `reports/eval_latest.json` |
| `avaliacao-memoria` | `evaluate.py` with no database and `compare_reports.py` | a floor is missed, or the result does not reproduce `reports/eval_mock.json` |
| `docker` | image build, `docker compose up --wait` and `scripts/demo.py` against the API | the image does not start, or the demo does not cite the expected article or does not refuse |

All four passed [in the run of December 24, 2026](https://github.com/lucasrmagalhaes/rag-avaliado/actions/runs/51498876761). In the in-memory job, Hit@5, MRR and coverage for all 15 combinations (three sets, five modes) matched the versioned report to three decimal places. The Markdown evaluation summaries show up in each job's summary.

## Decisions and trade-offs

| Decision | Why | Cost |
| --- | --- | --- |
| Postgres with pgvector, no dedicated vector database | One service for vectors, text and metadata, with transactions | HNSW is approximate: with the default `ef_search` it missed the nearest neighbor on one question. The project uses 200 |
| BM25 in Python, not `ts_rank` | `ts_rank` does not use term rarity in the corpus (IDF). In Python the formula is the same in Postgres and in memory | The corpus stays in memory up to 5 thousand chunks |
| RRF with vector-first tie-break as the default | Best Hit@5 on both sets, with no score scales to reconcile | Whoever asks with the words of the law loses rank: MRR of 0.790 against 0.858 for `hybrid` |
| One article per chunk, with law and article in the header | The citation unit of a law is the article | Long articles become several chunks, and getting the article right does not guarantee getting the clause right |
| Refusal by similarity threshold and by topic | Needs no LLM and runs in CI | Blocks only 20 of 60 neighboring legal questions, and the topic list is written by hand |
| Extractive mock as the default LLM | CI and evaluation with no key and no cost | Only retrieval and refusal are actually evaluated |
| LLM over plain HTTP, no SDK | Two simple calls, easy to simulate in tests | No streaming |
| Two storage backends behind the same contract | Tests and evaluation run on any machine | Two implementations to maintain. The tests run on both |

Each row is developed, with the discarded alternative, in [docs/ARQUITETURA.md](docs/ARQUITETURA.md#decisões-e-trade-offs) (Portuguese).

## Limitations

- **Hit per article, not per chunk.** For "O que a LGPD considera dado pessoal?" (what the LGPD considers personal data), the default mode returns two chunks of Art. 5, which counts as a hit, but neither is the one with the definition (`lgpd-art-5-p1`). That chunk is first in BM25 and 42nd in vector search, and RRF with 20 candidates per list leaves it out. The `hybrid` mode gets this case right. The arithmetic is in [docs/ARQUITETURA.md](docs/ARQUITETURA.md#um-exemplo-real-o-empate-que-decide-o-resultado) (Portuguese).
- **Small sets from a single author.** 50 questions, 50 paraphrases and 30 questions about new articles, with intervals of roughly ±0.12 to ±0.15. All of them were written by someone who knows the corpus.
- **No measurement with a real LLM.** The OpenAI, Gemini and Anthropic clients are tested with a simulated transport, but were never called against the real API in this revision.
- **Partial refusal, and wrong answers with real citations.** On the separate test set, 40 of 60 out-of-corpus legal questions get through, and 5 of 40 valid questions are refused. The 0.36 threshold was calibrated on the old sets; only the topic margin has separate tuning and test data, and the same person wrote both. The theft question gets a penalty taken from Art. 66 of the CDC.
- **Outdated corpus.** It is the original publication. The LGPD lacks the 2019 amendments, and the CLT is the 1943 one.
- **Langfuse not verified.** The integration uses the batch ingestion API. The previous version of this README recorded that Langfuse Cloud stopped accepting that API on 11/16/2026. I did not check this nor test against a real server.
- **Per-process rate limit.** With more than one replica, each one counts on its own. Behind a proxy, the IP seen is the proxy's.
- **Deploy not run, and Docker only in CI.** The Cloud Run workflow was reviewed by hand and never ran. Docker was run only in CI, and the `Makefile` targets were run command by command, because the machine used for this revision had no `make`. The list of what ran and what did not is in [docs/OPERACAO.md](docs/OPERACAO.md#o-que-foi-e-o-que-não-foi-executado) (Portuguese).

## Corpus

| File | Law | Scope |
| --- | --- | --- |
| `data/corpus/lgpd.md` | Lei nº 13.709/2018 (LGPD, data protection) | Original publication, full |
| `data/corpus/marco-civil.md` | Lei nº 12.965/2014 (Marco Civil da Internet) | Original publication, full |
| `data/corpus/cdc.md` | Lei nº 8.078/1990 (CDC, consumer protection) | Original publication, full |
| `data/corpus/constituicao.md` | 1988 Constitution | Arts. 5, 6 and 7 of the original publication |
| `data/corpus/clt.md` | Decreto-Lei nº 5.452/1943 (CLT, labor code) | Arts. 2, 3, 58, 59, 71, 129, 130, 134, 442, 473, 477, 482 and 487 |

The official URL of each law is in the file's frontmatter. `scripts/build_corpus.py --html-dir <folder>` rebuilds the Markdown from the HTML downloaded from the Chamber of Deputies.

## Next steps

1. Measure with a real LLM and a judge (claim-level faithfulness, RAGAS-style), and publish the row.
2. Evaluate hits per chunk, with the expected clause in the ground truth.
3. Multilingual neural reranker and larger embeddings, measured on both sets on a machine with more memory.
4. Two-stage refusal: threshold and topic first and, above them, the LLM decides whether the context answers the question.
5. A separate validation set, written by someone else, to choose threshold and mode without looking at the test set.
6. Consolidated text instead of the original publication, with a corpus version.
7. Traces and metrics via OpenTelemetry instead of Langfuse batch ingestion, with structured logging.

## License

Code under [MIT](LICENSE). The texts in `data/corpus` are public laws and are not covered by that license: see the [notice](NOTICE.md) (Portuguese). How to contribute: [CONTRIBUTING.md](CONTRIBUTING.md) (Portuguese). The review that led to this version is in [docs/AUDITORIA.md](docs/AUDITORIA.md) (Portuguese).
