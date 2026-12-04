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

Com `STORE_PROVIDER=memory` o corpus é carregado em memória ao subir, e o LLM padrão é um mock extrativo. A subida leva de 10 a 30 segundos, porque gera os embeddings dos 451 trechos. Quando aparecer `Application startup complete`, em outro terminal:

```bash
curl -s http://127.0.0.1:8000/perguntar \
  -H 'content-type: application/json' \
  -d '{"pergunta":"Qual é o prazo de arrependimento do CDC quando a compra ocorre fora do estabelecimento comercial?"}'
```

Resposta desta versão (campos longos cortados com `...`):

```json
{
  "modo": "rrf",
  "resposta": "O consumidor pode desistir do contrato, no prazo de 7 dias a contar de sua assinatura ou do ato de recebimento do produto ou serviço, sempre que a contratação de fornecimento de produtos e serviços ocorrer fora do estabelecimento comercial, especialmente por telefone ou a domicílio. [1] Se o consumidor exercitar o direito de arrependimento previsto neste artigo, os valores eventualmente pagos, a qualquer título, durante o prazo de reflexão, serão devolvidos, de imediato, monetariamente atualizados. [1] ou II - por meio de declaração clara e completa, ... [3]",
  "recusada": false,
  "similaridade_maxima": 0.6073,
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

O artigo certo vem em primeiro, e as duas primeiras frases respondem à pergunta. A terceira frase, tirada de um trecho da LGPD, é ruído do mock: ele não entende a pergunta, só copia as frases do contexto com mais palavras em comum. Um caso em que a busca erra está em [Limitações](#limitações).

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
| `rrf` (padrão) | Vetor e BM25 fundidos por Reciprocal Rank Fusion, k = 60. No empate, o trecho da lista vetorial vem antes |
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
  sweep_prior.py sensibilidade da busca híbrida ao prior léxico
data/
  corpus/        as cinco normas em Markdown, com a URL oficial no frontmatter
  eval/          perguntas, paráfrases, perguntas fora do corpus e pisos
reports/         relatório da última avaliação versionada
tests/           113 testes, sem rede e sem chave
```

## Avaliação

Execução de 4 de dezembro de 2026, gravada em [`reports/eval_latest.json`](reports/eval_latest.json), com uma linha por pergunta em [`reports/eval_latest_rows.jsonl`](reports/eval_latest_rows.jsonl).

- Postgres 16.2 com pgvector 0.6.2, Python 3.12, CPU.
- Embeddings: `paraphrase-multilingual-MiniLM-L12-v2` (384 dimensões, ONNX via fastembed).
- LLM: `mock`. Nenhuma chamada paga.
- 451 trechos, k = 5.

Para repetir:

```bash
STORE_PROVIDER=memory .venv/bin/python scripts/evaluate.py --report reports/tmp/eval_memory.json   # sem banco
DATABASE_URL=postgresql://... .venv/bin/python scripts/ingest.py && .venv/bin/python scripts/evaluate.py   # Postgres
```

As duas formas deram as mesmas taxas de acerto e de recusa. Das 520 linhas, 5 trocaram a ordem de trechos empatados, e um MRR mudou (0,404 no Postgres, 0,394 em memória, no modo `hybrid` do conjunto parafraseado).

### Conjuntos de perguntas

| Arquivo | Perguntas | Como foi escrito |
| --- | ---: | --- |
| `data/eval/questions.json` | 50 | Usa o vocabulário da lei. 14 delas citam o número do artigo |
| `data/eval/questions_paraphrased.json` | 50 | As mesmas 50, reescritas em linguagem do dia a dia, sem número de artigo e quase sempre sem o nome da lei |
| `data/eval/out_of_corpus.json` | 20 | 10 sem relação com direito e 10 jurídicas sobre normas que não estão no corpus |

As paráfrases e as perguntas fora do corpus foram escritas de uma vez, antes de qualquer medição, e não foram ajustadas depois de ver o resultado.

### Recuperação

**Hit@5**: o artigo esperado aparece entre os 5 trechos recuperados. **IC 95%**: intervalo de Wilson do Hit@5. **MRR**: 1 dividido pela posição do primeiro trecho do artigo certo. **Cobertura**: fração dos termos da resposta do gabarito que aparece nos 5 trechos, juntos. Cada pergunta tem um artigo esperado, então recall@5 é igual a hit@5 e não ganhou coluna.

Conjunto original:

| Modo | Hit@5 | IC 95% | MRR | Cobertura |
| --- | ---: | :---: | ---: | ---: |
| `vector` | 0,700 | 0,56 a 0,81 | 0,505 | 0,671 |
| `lexical` | 0,900 | 0,79 a 0,96 | 0,830 | 0,845 |
| **`rrf`** (padrão) | **0,940** | 0,84 a 0,98 | 0,790 | 0,846 |
| `hybrid` | **0,940** | 0,84 a 0,98 | **0,858** | **0,868** |
| `hybrid_rerank` | 0,900 | 0,79 a 0,96 | 0,825 | 0,842 |

Conjunto parafraseado:

| Modo | Hit@5 | IC 95% | MRR | Cobertura |
| --- | ---: | :---: | ---: | ---: |
| `vector` | 0,600 | 0,46 a 0,72 | 0,448 | **0,678** |
| `lexical` | 0,480 | 0,35 a 0,61 | 0,371 | 0,464 |
| **`rrf`** (padrão) | **0,640** | 0,50 a 0,76 | **0,451** | 0,649 |
| `hybrid` | 0,540 | 0,40 a 0,67 | 0,404 | 0,571 |
| `hybrid_rerank` | 0,420 | 0,29 a 0,56 | 0,285 | 0,480 |

O que as tabelas dizem:

1. **O conjunto original favorece a busca léxica.** As perguntas repetem as palavras da lei. Nas 14 que citam o número do artigo, `lexical` e `rrf` acertam todas, e `vector` acerta 9 (0,643). Nas outras 36: `vector` 0,722, `lexical` 0,861, `rrf` 0,917.
2. **Na paráfrase a ordem inverte.** O vetor (0,600) passa o BM25 (0,480), e todos caem. O 0,940 do conjunto original não descreve o que um usuário real veria.
3. **A fusão é o modo mais estável.** Ela tem o melhor Hit@5 nos dois conjuntos. Pergunta a pergunta, no parafraseado, o `rrf` acerta 10 que o BM25 erra e erra 2 que ele acerta. Contra o vetor a vantagem é pequena: 7 a 5.
4. **O prior léxico e o reranker atrapalham na paráfrase.** O `hybrid` era o modo padrão. Ele empata com o `rrf` em Hit@5 no conjunto original, com MRR e cobertura melhores, e perde no parafraseado: 6 perguntas a 1. O reranker lexical é o pior modo híbrido nos dois conjuntos. Por isso o padrão passou a ser `rrf`.
5. **Com 50 perguntas, os intervalos se sobrepõem.** A diferença entre `rrf` e `hybrid` no parafraseado é uma indicação, não uma prova. Não há conjunto separado de validação: a troca do padrão foi decidida nos mesmos dados em que é reportada.

Latência do modo `rrf` nesta execução, por pergunta, com o mock: p50 de 19,2 ms e p95 de 37,9 ms no Postgres. Ela varia bastante com a máquina e não inclui LLM de verdade.

### Sensibilidade ao prior léxico

O modo `hybrid` soma ao RRF um prior de até `LEXICAL_PRIOR_ALPHA`, proporcional ao BM25 do trecho. `scripts/sweep_prior.py` mede o efeito do peso (alpha = 0 é o `rrf`):

| alpha | Original: Hit@5 | MRR | Parafraseado: Hit@5 | MRR |
| ---: | ---: | ---: | ---: | ---: |
| 0 | 0,940 | 0,790 | 0,640 | 0,451 |
| 0,002 | 0,940 | 0,842 | 0,520 | 0,412 |
| 0,01 | 0,940 | 0,842 | 0,520 | 0,412 |
| 0,03 | 0,940 | 0,848 | 0,540 | 0,401 |
| 0,05 | 0,940 | 0,858 | 0,540 | 0,404 |
| 0,1 | 0,920 | 0,853 | 0,500 | 0,377 |

O salto está entre 0 e 0,002, não no tamanho do prior. O motivo é o desempate: no RRF, um trecho que só o vetor achou na posição 3 empata com um que só o BM25 achou na posição 3. Sem prior, o trecho do vetor vem antes. Qualquer prior, por menor que seja, entrega todos esses empates ao BM25. Ou seja, o que separa `rrf` de `hybrid` neste corpus é quem ganha o empate, e a escolha certa depende de como o usuário escreve: vocabulário da lei favorece o BM25, linguagem comum favorece o vetor.

### O que foi testado e não entrou

| Experimento | Resultado | Como repetir |
| --- | --- | --- |
| Caminho da seção ("Capítulo V > Seção III") no texto indexado de cada trecho | Piorou. `rrf`: 0,940 para 0,920 no original e 0,640 para 0,580 no parafraseado. A recusa de perguntas sem relação caiu de 10 para 8 em 10. Medido em memória | `CHUNK_SECTION_CONTEXT=true STORE_PROVIDER=memory .venv/bin/python scripts/evaluate.py --skip-gate --report reports/tmp/secao.json` |
| Reranker neural (`BAAI/bge-reranker-v2-m3-int8`, via fastembed) | Sem número. Na máquina desta revisão (cerca de 3 GB de RAM livre) o processo foi morto por falta de memória e, com lote de 4, não terminou uma pergunta em 4 minutos | Não está no código |
| Embeddings maiores (`paraphrase-multilingual-mpnet-base-v2`, 768 dimensões) | Sem número, pelo mesmo motivo: a ingestão foi morta por falta de memória | `EMBEDDING_MODEL=... EMBEDDING_DIM=768` e nova ingestão |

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

Com o LLM mock, a resposta é feita de frases copiadas do contexto. A **fidelidade** lexical (fração dos termos de cada frase que aparece em algum trecho) dá 1,000 por construção e só passa a medir alguma coisa com um LLM de verdade. A **relevância** (F1 de termos contra a resposta do gabarito) ficou em 0,368 no conjunto original e 0,149 no parafraseado, no modo `rrf`. Ela mede o mock, que é fraco, mais do que a busca.

Nenhuma linha desta seção usa LLM pago. Para medir com um:

```bash
LLM_PROVIDER=gemini GEMINI_API_KEY=... GEMINI_MODEL=... .venv/bin/python scripts/evaluate.py --report reports/tmp/eval_pago.json
```

### Pisos de qualidade no CI

`scripts/evaluate.py` termina com erro se algum piso de [`data/eval/thresholds.json`](data/eval/thresholds.json) não for atingido:

| Conjunto | Modo | Piso | Medido |
| --- | --- | --- | --- |
| original | `rrf` | Hit@5 ≥ 0,86 e MRR ≥ 0,72 | 0,940 e 0,790 |
| original | `vector` | Hit@5 ≥ 0,64 | 0,700 |
| original | `lexical` | Hit@5 ≥ 0,82 | 0,900 |
| parafraseado | `rrf` | Hit@5 ≥ 0,56 | 0,640 |
| parafraseado | `vector` | Hit@5 ≥ 0,50 | 0,600 |
| fora do corpus, sem relação | padrão | recusa ≥ 0,90 | 1,000 |
| original e parafraseado | padrão | recusa indevida ≤ 0,02 e ≤ 0,04 | 0,000 e 0,000 |

Cada piso fica de três a cinco perguntas abaixo do medido. Há piso para o vetor e para o BM25 isolados: uma regressão em um lado só não se esconde atrás da fusão.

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
| `DB_POOL_SIZE` | `5` | Conexões do pool com o Postgres |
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
| `pytest` com Postgres | 113 passam, cobertura de 95% |
| `pytest` sem Postgres | 86 passam, 27 pulados, cobertura de 91% |

Os testes não usam rede nem chave: o embedding é um hash determinístico, o LLM é o mock, e os clientes OpenAI e Gemini são exercitados com `httpx.MockTransport`. Os testes que dependem do armazenamento rodam duas vezes, em memória e no Postgres. A versão Postgres é pulada quando `TEST_DATABASE_URL` não responde.

O workflow [`.github/workflows/ci.yml`](.github/workflows/ci.yml) tem dois jobs: `qualidade` (ruff, mypy, testes com cobertura contra `pgvector/pgvector:pg16`) e `avaliacao` (ingestão com o modelo real e `evaluate.py` com os pisos). O workflow foi reescrito nesta revisão e ainda não rodou no GitHub. Os mesmos comandos passaram localmente.

## Decisões e trade-offs

| Decisão | Por quê | Custo |
| --- | --- | --- |
| Postgres com pgvector, sem banco vetorial dedicado | Um serviço só para vetor, texto e metadados, com transação | HNSW é aproximado: com `ef_search` padrão ele errou o vizinho mais próximo em uma pergunta. O projeto usa 200 |
| BM25 em Python, não `ts_rank` | `ts_rank` não é BM25: não usa a raridade do termo no corpus (IDF). Em Python a fórmula é a mesma no Postgres e em memória | O corpus fica em memória até 5 mil trechos. Acima disso o `tsvector` escolhe 40 candidatos e o BM25 só reordena |
| RRF em vez de combinar pontuações | Cosseno e BM25 têm escalas diferentes. O RRF só usa posição | Perde a informação de quão à frente o primeiro colocado está. O modo `hybrid` tenta devolver isso e piorou na paráfrase |
| Um artigo por trecho, com lei e artigo no cabeçalho | A unidade de citação de uma norma é o artigo | Artigos longos (o Art. 5º da LGPD) viram vários trechos, e acertar o artigo não garante acertar o inciso |
| RRF com desempate a favor do vetor como padrão | Melhor Hit@5 nos dois conjuntos | No conjunto original o `hybrid` tem MRR melhor (0,858 contra 0,790). Quem pergunta com as palavras da lei perde posição |
| Recusa por limiar de similaridade | Não precisa de LLM e roda no CI | Não separa pergunta jurídica vizinha. Para isso é preciso um juiz |
| Mock extrativo como LLM padrão | CI e avaliação sem chave e sem custo | As métricas de resposta medem o mock. Só a recuperação e a recusa estão de fato avaliadas |
| Avaliação lexical, sem RAGAS ou DeepEval | Determinística e gratuita | Fidelidade e relevância por sobreposição de termos são aproximações fracas |
| Repositório em memória ao lado do Postgres | Testes e avaliação rodam em qualquer máquina | Duas implementações do mesmo contrato para manter. Os testes rodam nas duas |
| LLM por HTTP direto, sem SDK | Duas chamadas simples, menos dependências, fácil de simular em teste | Sem streaming, e só a conexão é repetida em caso de falha |

## Limitações

- **Acerto por artigo, não por trecho.** Para "O que a LGPD considera dado pessoal?", o modo padrão devolve dois trechos do Art. 5º, o que conta como acerto, mas nenhum é o que tem a definição (`lgpd-art-5-p1`). Esse trecho é o primeiro no BM25 e o 42º no vetor, e o RRF com 20 candidatos por lista o deixa de fora. O modo `hybrid` acerta esse caso. A coluna de cobertura existe para mostrar esse tipo de erro.
- **Conjunto pequeno e de um autor só.** 50 perguntas e 50 paráfrases, com intervalos de mais ou menos 0,13. As paráfrases foram escritas por quem conhece o corpus.
- **Nenhuma medição com LLM de verdade.** Os clientes OpenAI e Gemini têm teste com transporte simulado, mas nunca foram chamados contra a API nesta revisão.
- **Recusa otimista.** O limiar foi calibrado nos mesmos dados em que é reportado, e 9 de 10 perguntas jurídicas fora do corpus passam.
- **Corpus desatualizado.** É a publicação original. A LGPD não tem as alterações de 2019, e a CLT é a de 1943.
- **Langfuse não verificado.** A integração usa a API de ingestão em lote. A versão anterior deste README registrava que o Langfuse Cloud deixou de aceitar essa API em 16/11/2026. Não conferi essa informação nem testei contra um servidor real.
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
3. Reranker neural multilíngue e embeddings maiores, medidos nos dois conjuntos em uma máquina com mais memória.
4. Recusa em dois estágios: limiar barato e, acima dele, o LLM decide se o contexto responde.
5. Conjunto de validação separado, escrito por outra pessoa, para escolher limiar e modo sem olhar o teste.
6. Texto consolidado no lugar da publicação original, com versão do corpus.
7. Trace por OpenTelemetry no lugar da ingestão em lote do Langfuse.

## Licença

Código sob [MIT](LICENSE). Os textos em `data/corpus` são normas públicas. Como contribuir: [CONTRIBUTING.md](CONTRIBUTING.md). A revisão que levou a esta versão está em [docs/AUDITORIA.md](docs/AUDITORIA.md).
