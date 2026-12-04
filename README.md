# RAG Avaliado

[![CI](https://github.com/lucasrmagalhaes/rag-avaliado/actions/workflows/ci.yml/badge.svg)](https://github.com/lucasrmagalhaes/rag-avaliado/actions/workflows/ci.yml)

API de perguntas e respostas sobre cinco normas brasileiras. Cada resposta aponta o artigo de onde saiu, pergunta fora do assunto é recusada, e a qualidade da busca é medida a cada pull request, sem chave de API.

O que este repositório mostra:

- **Busca híbrida em Postgres**: pgvector (HNSW) e BM25, fundidos por Reciprocal Rank Fusion.
- **Avaliação reproduzível**: 100 perguntas com gabarito, cinco modos de busca comparados, intervalo de confiança e pisos de qualidade que quebram o CI.
- **Números que contam contra o próprio projeto**: o conjunto parafraseado derruba o acerto de 0,94 para 0,64, e a tabela está aqui.
- **Roda em dois comandos**, sem Docker, sem banco e sem chave.

> O corpus é a **publicação original** das normas na Câmara dos Deputados, não o texto consolidado vigente. A CLT aqui é a de 1943: o adicional de hora suplementar nela é de 20%. Não use o projeto como consulta jurídica.

## Rodar em dois comandos

Precisa de Python 3.11 ou mais novo. O primeiro uso baixa o modelo de embeddings (cerca de 240 MB).

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
STORE_PROVIDER=memory .venv/bin/python -m uvicorn app.main:app --port 8000
```

Com `STORE_PROVIDER=memory` o corpus é carregado em memória ao subir, e o LLM padrão é um mock extrativo. Em outro terminal:

```bash
curl -s http://127.0.0.1:8000/perguntar \
  -H 'content-type: application/json' \
  -d '{"pergunta":"O que a LGPD considera dado pessoal?"}'
```

Resposta desta versão (campos longos cortados):

```json
{
  "pergunta": "O que a LGPD considera dado pessoal?",
  "modo": "rrf",
  "resposta": "XIII - bloqueio: suspensão temporária de qualquer operação de tratamento, mediante guarda do dado pessoal ou do banco de dados; [1] XI - anonimização: ... [1] III - dado anonimizado: ... [2]",
  "recusada": false,
  "similaridade_maxima": 0.5864,
  "citacoes": [
    {"indice": 1, "usada": true,  "lei": "LGPD", "artigo": "Art. 5º",  "chunk_id": "lgpd-art-5-p5",  "score": 0.031054, "fonte": "https://www2.camara.leg.br/...", "trecho": "LGPD. Art. 5º.\nXI - anonimização: ..."},
    {"indice": 2, "usada": true,  "lei": "LGPD", "artigo": "Art. 5º",  "chunk_id": "lgpd-art-5-p2",  "score": 0.030118, "...": "..."},
    {"indice": 3, "usada": false, "lei": "LGPD", "artigo": "Art. 13", "chunk_id": "lgpd-art-13-p3", "score": 0.029877, "...": "..."}
  ],
  "provedor_llm": "mock",
  "fallback_mock": false
}
```

O exemplo é ruim de propósito: a busca achou o artigo certo (Art. 5º), mas não o trecho com a definição (o inciso I está em `lgpd-art-5-p1`), e o mock só copia frases. A avaliação conta acerto por artigo, então este caso entra como acerto. Isso está em [Limitações](#limitações).

Uma pergunta fora do corpus não chama o modelo:

```bash
curl -s http://127.0.0.1:8000/perguntar -H 'content-type: application/json' \
  -d '{"pergunta":"Como faço um bolo de cenoura com cobertura de chocolate?"}'
```

```json
{
  "resposta": "Não encontrei no corpus um trecho que trate dessa pergunta. O corpus cobre a LGPD, o Marco Civil da Internet, o CDC e recortes da Constituição de 1988 e da CLT de 1943.",
  "recusada": true,
  "similaridade_maxima": 0.1071,
  "citacoes": [],
  "provedor_llm": "nenhum"
}
```

A página em `http://127.0.0.1:8000/` faz a mesma pergunta por formulário. A especificação OpenAPI fica em `/docs`.

## Arquitetura

```mermaid
flowchart LR
  cliente[Cliente] -->|POST /perguntar| api[FastAPI<br/>chave opcional e limite de taxa]
  api --> grafo

  subgraph grafo[LangGraph]
    direction LR
    retrieve[retrieve] -->|similaridade abaixo do limiar| refuse[refuse]
    retrieve -->|caso contrário| generate[generate]
    generate --> check[check_citations]
  end

  retrieve --> vetor[(pgvector HNSW)]
  retrieve --> bm25[BM25 em memória<br/>ou candidatos do tsvector]
  vetor --> rrf[RRF]
  bm25 --> rrf
  generate --> llm[LLM: mock, OpenAI ou Gemini]
  api -.->|em background| langfuse[Langfuse opcional]
  ci[CI: evaluate.py] -->|pisos de qualidade| grafo
```

| Nó | O que faz |
| --- | --- |
| `retrieve` | Busca os 5 trechos no modo pedido e guarda o cosseno do melhor trecho vetorial |
| `refuse` | Responde que o corpus não cobre a pergunta. Nenhum LLM é chamado |
| `generate` | Monta o prompt com os trechos numerados e chama o provedor |
| `check_citations` | Remove da resposta os `[n]` que apontam para trecho inexistente e marca os trechos citados |

Modos de busca (`modo` na requisição, ou `RETRIEVAL_MODE`):

| Modo | O que faz |
| --- | --- |
| `vector` | Cosseno no pgvector |
| `lexical` | BM25 (Okapi) |
| `rrf` (padrão) | Vetor e BM25 fundidos por Reciprocal Rank Fusion, k = 60 |
| `hybrid` | RRF mais um prior proporcional ao BM25 (até 0,05) |
| `hybrid_rerank` | `hybrid` reordenado por um reranker lexical (cobertura de termos, número do artigo, nome da lei) |

Estrutura:

```
app/
  main.py        API, tratamento de erro, chave e limite de taxa
  graph.py       grafo: retrieve, refuse, generate, check_citations
  retrieve.py    os cinco modos de busca
  store.py       contrato Store, PostgresStore (pgvector) e MemoryStore
  bm25.py rrf.py rerank.py    peças da busca, sem dependência externa
  llm.py         mock extrativo, OpenAI e Gemini por HTTP
  metrics.py     hit, MRR, intervalo de Wilson, fidelidade lexical, pisos
  chunking.py    um artigo vira um ou mais trechos de até 550 caracteres
scripts/
  ingest.py      corpus -> embeddings -> Postgres
  evaluate.py    avaliação completa e pisos de qualidade
data/
  corpus/        as cinco normas em Markdown, com a URL oficial no frontmatter
  eval/          perguntas, paráfrases, perguntas fora do corpus e pisos
reports/         relatório da última avaliação versionada
tests/           101 testes, sem rede e sem chave
```

## Avaliação

Execução de 4 de dezembro de 2026, gravada em [`reports/eval_latest.json`](reports/eval_latest.json), com uma linha por pergunta em [`reports/eval_latest_rows.jsonl`](reports/eval_latest_rows.jsonl).

- Postgres 16.2 com pgvector 0.6.2, Python 3.12, CPU.
- Embeddings: `paraphrase-multilingual-MiniLM-L12-v2` (384 dimensões, ONNX via fastembed).
- LLM: `mock`. Nenhuma chamada paga.
- 459 trechos, k = 5.

Para repetir:

```bash
STORE_PROVIDER=memory .venv/bin/python scripts/evaluate.py --report reports/tmp/eval_memory.json   # sem banco
DATABASE_URL=postgresql://... .venv/bin/python scripts/ingest.py && .venv/bin/python scripts/evaluate.py   # Postgres
```

As duas formas deram as mesmas taxas de acerto e de recusa. Das 520 linhas, 6 trocaram a ordem de trechos empatados, e um MRR mudou (0,400 no Postgres, 0,390 em memória, no modo `hybrid` do conjunto parafraseado).

### Conjuntos de perguntas

| Arquivo | Perguntas | Como foi escrito |
| --- | ---: | --- |
| `data/eval/questions.json` | 50 | Usa o vocabulário da lei. 14 delas citam o número do artigo |
| `data/eval/questions_paraphrased.json` | 50 | As mesmas 50, reescritas em linguagem do dia a dia, sem número de artigo e quase sempre sem o nome da lei |
| `data/eval/out_of_corpus.json` | 20 | 10 sem relação com direito e 10 jurídicas sobre normas que não estão no corpus |

As paráfrases e as perguntas fora do corpus foram escritas de uma vez, antes de qualquer medição, e não foram ajustadas depois de ver o resultado.

### Recuperação

**Hit@5**: o artigo esperado aparece entre os 5 trechos recuperados. **MRR**: 1 dividido pela posição do primeiro trecho do artigo certo. **IC 95%**: intervalo de Wilson. Cada pergunta tem um artigo esperado, então recall@5 é igual a hit@5 e não ganhou coluna.

| Modo | Original: Hit@5 | IC 95% | MRR | Parafraseado: Hit@5 | IC 95% | MRR |
| --- | ---: | :---: | ---: | ---: | :---: | ---: |
| `vector` | 0,720 | 0,58 a 0,83 | 0,515 | 0,580 | 0,44 a 0,71 | 0,434 |
| `lexical` | 0,900 | 0,79 a 0,96 | 0,820 | 0,480 | 0,35 a 0,61 | 0,371 |
| **`rrf`** (padrão) | **0,940** | 0,84 a 0,98 | 0,810 | **0,640** | 0,50 a 0,76 | **0,448** |
| `hybrid` | 0,940 | 0,84 a 0,98 | **0,854** | 0,520 | 0,39 a 0,65 | 0,400 |
| `hybrid_rerank` | 0,880 | 0,76 a 0,94 | 0,807 | 0,420 | 0,29 a 0,56 | 0,288 |

O que a tabela diz:

1. **O conjunto original favorece a busca léxica.** As perguntas repetem as palavras da lei. Nas 14 que citam o número do artigo, `lexical` e `rrf` acertam todas, e `vector` acerta 9 (0,643). Nas outras 36: `vector` 0,750, `lexical` 0,861, `rrf` 0,917.
2. **Na paráfrase a ordem inverte.** O vetor (0,580) passa o BM25 (0,480), e todos caem. O 0,940 do conjunto original não descreve o que um usuário real veria.
3. **A fusão ganha dos dois lados nos dois conjuntos.** Pergunta a pergunta, no parafraseado, o `rrf` acerta 10 que o BM25 erra e erra 2 que ele acerta. Contra o vetor, 7 a 4.
4. **O prior léxico e o reranker atrapalham.** O `hybrid` era o modo padrão. Ele empata com o `rrf` em Hit@5 no conjunto original (com MRR melhor) e perde no parafraseado: 7 perguntas a 1. O reranker lexical é pior que não reordenar nos dois conjuntos. Por isso o padrão passou a ser `rrf`.
5. **Com 50 perguntas, os intervalos se sobrepõem.** A diferença entre `rrf` e `hybrid` no parafraseado é uma indicação, não uma prova. Não há conjunto separado de validação: a troca do padrão foi decidida nos mesmos dados em que é reportada.

Latência do modo `rrf` nesta execução, por pergunta, com o mock: p50 de 25,6 ms e p95 de 47,3 ms no Postgres. Ela varia bastante com a máquina e não inclui LLM de verdade.

### Recusa

A pergunta é recusada quando o cosseno do melhor trecho vetorial fica abaixo de `REFUSAL_MIN_SIMILARITY` (0,36).

| Grupo | Perguntas | Recusadas |
| --- | ---: | ---: |
| Fora do corpus, sem relação com direito | 10 | 10 |
| Fora do corpus, jurídicas | 10 | 1 |
| Dentro do corpus, conjunto original | 50 | 0 |
| Dentro do corpus, conjunto parafraseado | 50 | 0 |

O limiar barra o que não tem nada a ver e não custa nenhuma pergunta válida nestes conjuntos. Ele **não** barra pergunta jurídica vizinha: "Qual é a pena para o crime de furto?" tem similaridade 0,67 com o melhor trecho do corpus e passa. O valor 0,36 foi escolhido olhando estes mesmos conjuntos (a maior similaridade do grupo sem relação foi 0,348, e a menor de uma pergunta válida foi 0,376), então os 10 de 10 são otimistas. O limiar vale para este modelo de embeddings e precisa ser medido de novo se o modelo mudar.

### Resposta

Com o LLM mock, a resposta é feita de frases copiadas do contexto. A **fidelidade** lexical (fração dos termos de cada frase que aparece em algum trecho) dá 1,000 por construção e só passa a medir alguma coisa com um LLM de verdade. A **relevância** (F1 de termos contra a resposta do gabarito) ficou em 0,295 no conjunto original e 0,142 no parafraseado, no modo `rrf`. Ela mede o mock, que é fraco, mais do que a busca.

Nenhuma linha desta seção usa LLM pago. Para medir com um:

```bash
LLM_PROVIDER=gemini GEMINI_API_KEY=... GEMINI_MODEL=... .venv/bin/python scripts/evaluate.py --report reports/tmp/eval_pago.json
```

### Pisos de qualidade no CI

`scripts/evaluate.py` termina com erro se algum piso de [`data/eval/thresholds.json`](data/eval/thresholds.json) não for atingido:

| Conjunto | Modo | Piso | Medido |
| --- | --- | --- | --- |
| original | `rrf` | Hit@5 ≥ 0,86 e MRR ≥ 0,72 | 0,940 e 0,810 |
| original | `vector` | Hit@5 ≥ 0,64 | 0,720 |
| original | `lexical` | Hit@5 ≥ 0,82 | 0,900 |
| parafraseado | `rrf` | Hit@5 ≥ 0,56 | 0,640 |
| parafraseado | `vector` | Hit@5 ≥ 0,50 | 0,580 |
| fora do corpus, sem relação | padrão | recusa ≥ 0,90 | 1,000 |
| original e parafraseado | padrão | recusa indevida ≤ 0,02 e ≤ 0,04 | 0,000 e 0,000 |

Cada piso fica cerca de quatro perguntas abaixo do medido. Há piso para o vetor e para o BM25 isolados: uma regressão em um lado só não se esconde atrás da fusão.

## Rodar com Postgres

Com Docker:

```bash
docker compose up --build -d
curl -s http://127.0.0.1:8000/health
```

O compose sobe Postgres 16 com pgvector e a API. Com `AUTO_INGEST=true` (padrão do compose), a API grava o corpus na primeira subida. Não validei o `Dockerfile` nem o compose em execução nesta revisão, porque a máquina não tinha Docker. Os dois foram revisados à mão.

Sem Docker, com um Postgres que tenha a extensão `vector` disponível:

```bash
cp .env.example .env             # ajuste DATABASE_URL
.venv/bin/python scripts/ingest.py
.venv/bin/python -m uvicorn app.main:app --port 8000
```

### Configuração

Todas as variáveis estão em [`.env.example`](.env.example). As principais:

| Variável | Padrão | Para quê |
| --- | --- | --- |
| `STORE_PROVIDER` | `postgres` | `memory` roda sem banco |
| `LLM_PROVIDER` | `mock` | `openai` ou `gemini`. Sem a chave, cai no mock e a resposta marca `fallback_mock` |
| `OPENAI_MODEL`, `GEMINI_MODEL` | vazio | Obrigatório com provedor pago. Não há modelo padrão |
| `OPENAI_BASE_URL` | API da OpenAI | Qualquer servidor compatível com `/chat/completions` |
| `RETRIEVAL_MODE` | `rrf` | Modo quando a requisição não informa |
| `REFUSAL_MIN_SIMILARITY` | `0.36` | `0` desliga a recusa |
| `API_KEY` | vazio | Se preenchida, `/perguntar` exige o cabeçalho `X-API-Key` |
| `RATE_LIMIT_PER_MINUTE` | `30` | Por IP, em memória. `0` desliga |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | vazio | Com as duas, cada pergunta vira um trace |

### Endpoints

| Rota | O que devolve |
| --- | --- |
| `POST /perguntar` | Resposta, citações, se houve recusa, provedor e latência |
| `GET /health` | Estado do armazenamento e número de trechos. 503 se o banco não responde |
| `GET /modos` | Modos de busca e o padrão |
| `GET /relatorio` | O `reports/eval_latest.json` versionado |
| `GET /` | Página com formulário |

## Testes e CI

```bash
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy
.venv/bin/pytest --cov
```

Ou `make check`, que roda os três.

| Verificação | Resultado nesta revisão |
| --- | --- |
| `ruff check` e `ruff format --check` | sem apontamentos |
| `mypy` (strict, `app/` e `scripts/`) | sem erros |
| `pytest` com Postgres | 101 passam, cobertura de 95% |
| `pytest` sem Postgres | 77 passam, 24 pulados, cobertura de 90% |

Os testes não usam rede nem chave: o embedding é um hash determinístico, o LLM é o mock, e os clientes OpenAI e Gemini são exercitados com `httpx.MockTransport`. Os testes que dependem do armazenamento rodam duas vezes, em memória e no Postgres. A versão Postgres é pulada quando `TEST_DATABASE_URL` não responde.

O workflow [`.github/workflows/ci.yml`](.github/workflows/ci.yml) tem dois jobs: `qualidade` (ruff, mypy, testes com cobertura contra `pgvector/pgvector:pg16`) e `avaliacao` (ingestão com o modelo real e `evaluate.py` com os pisos). O workflow foi reescrito nesta revisão e ainda não rodou no GitHub. Os mesmos comandos passaram localmente.

## Decisões e trade-offs

| Decisão | Por quê | Custo |
| --- | --- | --- |
| Postgres com pgvector, sem banco vetorial dedicado | Um serviço só para vetor, texto e metadados, com transação | HNSW é aproximado: com `ef_search` padrão ele errou o vizinho mais próximo em uma pergunta. O projeto usa 200 |
| BM25 em Python, não `ts_rank` | `ts_rank` não é BM25: não usa a raridade do termo no corpus (IDF). Em Python a fórmula é a mesma no Postgres e em memória | O corpus fica em memória até 5 mil trechos. Acima disso o `tsvector` escolhe 40 candidatos e o BM25 só reordena |
| RRF em vez de combinar pontuações | Cosseno e BM25 têm escalas diferentes. O RRF só usa posição | Perde a informação de quão à frente o primeiro colocado está. O modo `hybrid` tenta devolver isso e piorou na paráfrase |
| Um artigo por trecho, com lei e artigo no cabeçalho | A unidade de citação de uma norma é o artigo | Artigos longos (o Art. 5º da LGPD) viram vários trechos, e acertar o artigo não garante acertar o inciso |
| Recusa por limiar de similaridade | Não precisa de LLM e roda no CI | Não separa pergunta jurídica vizinha. Para isso é preciso um juiz |
| Mock extrativo como LLM padrão | CI e avaliação sem chave e sem custo | As métricas de resposta medem o mock. Só a recuperação e a recusa estão de fato avaliadas |
| Avaliação lexical, sem RAGAS ou DeepEval | Determinística e gratuita | Fidelidade e relevância por sobreposição de termos são aproximações fracas |
| Repositório em memória ao lado do Postgres | Testes e avaliação rodam em qualquer máquina | Duas implementações do mesmo contrato para manter. Os testes rodam nas duas |
| LLM por HTTP direto, sem SDK | Duas chamadas simples, menos dependências, fácil de simular em teste | Sem streaming, e só a conexão é repetida em caso de falha |

## Limitações

- **Acerto por artigo, não por trecho.** O exemplo do início mostra o caso: Art. 5º certo, inciso errado. O Hit@5 superestima a utilidade da resposta em artigos longos.
- **Conjunto pequeno e de um autor só.** 50 perguntas e 50 paráfrases, com intervalos de mais ou menos 0,13. As paráfrases foram escritas por quem conhece o corpus.
- **Nenhuma medição com LLM de verdade.** Os clientes OpenAI e Gemini têm teste com transporte simulado, mas nunca foram chamados contra a API nesta revisão.
- **Recusa otimista.** O limiar foi calibrado nos mesmos dados em que é reportado, e 9 de 10 perguntas jurídicas fora do corpus passam.
- **Corpus desatualizado.** É a publicação original. A LGPD não tem as alterações de 2019, e a CLT é a de 1943.
- **Langfuse não verificado.** A integração usa a API de ingestão em lote. A versão anterior deste README registrava que o Langfuse Cloud deixou de aceitar essa API em 16/11/2026. Não conferi essa informação nem testei contra um servidor real.
- **Uma conexão por consulta.** Não há pool. Cada pergunta abre pelo menos duas conexões com o Postgres.
- **Limite de taxa por processo.** Com mais de uma réplica, cada uma conta sozinha. Atrás de um proxy, o IP visto é o do proxy.
- **Deploy não executado.** O workflow de Cloud Run existe e nunca rodou.

## Deploy no Cloud Run (não executado)

O `Dockerfile` usa a variável `PORT` e roda sem root. O Postgres fica fora do Cloud Run (Supabase, Cloud SQL ou outro com pgvector), e a connection string vai em um segredo:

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

O cliente usa `prepare_threshold=None`, que convive com o pooler do Supabase em modo transação. A ingestão é um passo separado, contra o mesmo `DATABASE_URL`. O workflow [`deploy-cloud-run.yml`](.github/workflows/deploy-cloud-run.yml) faz o mesmo deploy por disparo manual e exige os segredos `GCP_SA_KEY` e `GCP_PROJECT`. Para abrir a URL ao público, defina `API_KEY` e troque a flag por `--allow-unauthenticated`.

## Corpus

| Arquivo | Norma | Recorte |
| --- | --- | --- |
| `data/corpus/lgpd.md` | Lei nº 13.709/2018 | Publicação original, integral |
| `data/corpus/marco-civil.md` | Lei nº 12.965/2014 | Publicação original, integral |
| `data/corpus/cdc.md` | Lei nº 8.078/1990 | Publicação original, integral |
| `data/corpus/constituicao.md` | Constituição de 1988 | Arts. 5º, 6º e 7º da publicação original |
| `data/corpus/clt.md` | Decreto-Lei nº 5.452/1943 | Arts. 2º, 3º, 58, 59, 71, 129, 130, 134, 442, 473, 477, 482 e 487 |

A URL oficial de cada norma está no frontmatter do arquivo. `scripts/build_corpus.py --html-dir <pasta>` recria o Markdown a partir do HTML baixado da Câmara.

## Próximos passos

1. Medir com um LLM de verdade e um juiz (fidelidade por afirmação, no estilo RAGAS), e publicar a linha.
2. Avaliar acerto por trecho, com o inciso esperado no gabarito.
3. Reranker neural multilíngue (cross-encoder) no lugar do lexical, medido nos dois conjuntos.
4. Recusa em dois estágios: limiar barato e, acima dele, o LLM decide se o contexto responde.
5. Conjunto de validação separado, escrito por outra pessoa, para escolher limiar e modo sem olhar o teste.
6. Texto consolidado no lugar da publicação original, com versão do corpus.
7. Pool de conexões e trace por OpenTelemetry.

## Licença

Código sob [MIT](LICENSE). Os textos em `data/corpus` são normas públicas. Como contribuir: [CONTRIBUTING.md](CONTRIBUTING.md). A revisão que levou a esta versão está em [docs/AUDITORIA.md](docs/AUDITORIA.md).
