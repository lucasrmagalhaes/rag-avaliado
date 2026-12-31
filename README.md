# RAG Avaliado

[![CI](https://github.com/lucasrmagalhaes/rag-avaliado/actions/workflows/ci.yml/badge.svg)](https://github.com/lucasrmagalhaes/rag-avaliado/actions/workflows/ci.yml)
[![Licença: MIT](https://img.shields.io/badge/licen%C3%A7a-MIT-blue.svg)](LICENSE)
[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-3776AB.svg?logo=python&logoColor=white)](pyproject.toml)
[![Hit@5 original](https://img.shields.io/badge/Hit%405_original-0.940-brightgreen.svg)](reports/eval_mock.md)
[![Hit@5 parafraseado](https://img.shields.io/badge/Hit%405_parafraseado-0.640-yellow.svg)](reports/eval_mock.md)
[![Hit@5 artigos novos](https://img.shields.io/badge/Hit%405_artigos_novos-0.900-brightgreen.svg)](reports/eval_mock.md)
[![Recusa fora do corpus](https://img.shields.io/badge/recusa_sem_rela%C3%A7%C3%A3o-10%2F10-brightgreen.svg)](reports/eval_mock.md)

**Português** · [English](README.en.md)

API de perguntas e respostas sobre cinco normas brasileiras. Cada resposta aponta o artigo de onde saiu, pergunta fora do assunto é recusada, e a qualidade da busca é medida a cada pull request, sem chave de API.

O que este repositório mostra:

- **Busca híbrida em Postgres**: pgvector (HNSW) e BM25, fundidos por Reciprocal Rank Fusion.
- **Avaliação reproduzível**: 130 perguntas com gabarito em três conjuntos, cinco modos de busca comparados, intervalos de confiança, teste pareado entre modos, fatias por norma e pisos de qualidade que quebram o CI. O relatório versionado se regenera sem banco e sem chave, e o CI confere que ele se reproduz.
- **Números que contam contra o próprio projeto**: o conjunto parafraseado derruba o acerto de 0,94 para 0,64, e a tabela está aqui.
- **Roda em dois comandos**, sem Docker, sem banco e sem chave. `make demo` sobe a API, faz duas perguntas, confere as respostas e derruba a API.

> O corpus é a **publicação original** das normas na Câmara dos Deputados, não o texto consolidado vigente. A CLT aqui é a de 1943: o adicional de hora suplementar nela é de 20%. Não use o projeto como consulta jurídica.

| Para ver | Onde |
| --- | --- |
| Rodar e perguntar | [Rodar em dois comandos](#rodar-em-dois-comandos) |
| Como funciona | [Arquitetura](#arquitetura) e [docs/ARQUITETURA.md](docs/ARQUITETURA.md) |
| Os números e o que eles permitem concluir | [Avaliação](#avaliação) e [docs/AVALIACAO.md](docs/AVALIACAO.md) |
| O contrato HTTP, com erros e configuração | [docs/API.md](docs/API.md) |
| Postgres, Docker, logs e Cloud Run | [docs/OPERACAO.md](docs/OPERACAO.md) |
| O que não funciona bem | [Limitações](#limitações) |

## Rodar em dois comandos

Precisa de Python 3.11 ou mais novo. O primeiro uso baixa o modelo de embeddings (cerca de 240 MB).

Demonstração em um comando (sobe a API em memória com o LLM mock, faz uma pergunta do corpus e uma de fora, confere o resultado e derruba a API):

```bash
make install && make demo        # ou: .venv/bin/python scripts/demo.py
```

Ou, passo a passo:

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
  "margem_tema": -0.0125,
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
    retrieve[retrieve] -->|longe do corpus ou<br/>perto de outra lei| refuse[refuse]
    retrieve -->|caso contrário| generate[generate]
    generate --> check[check_citations]
  end

  retrieve --> vetor[(pgvector HNSW)]
  retrieve --> bm25[BM25 em memória<br/>ou candidatos do tsvector]
  vetor --> rrf[RRF]
  bm25 --> rrf
  generate --> llm[LLM: mock, OpenAI, Gemini ou Anthropic]
  api -.->|em background| langfuse[Langfuse opcional]
  ci[CI: evaluate.py] -->|pisos de qualidade| grafo
```

Uma pergunta passa por até quatro nós. `retrieve` busca os 5 trechos e guarda o cosseno do melhor. Se ele fica abaixo do limiar, ou se a pergunta está mais perto do tema de outra lei do que do corpus, `refuse` responde sem chamar modelo nenhum. Caso contrário, `generate` monta o prompt com os trechos numerados, e `check_citations` remove da resposta qualquer `[n]` que aponte para trecho inexistente.

| Modo de busca | O que faz |
| --- | --- |
| `vector` | Cosseno no pgvector |
| `lexical` | BM25 (Okapi) |
| `rrf` (padrão) | Vetor e BM25 fundidos por Reciprocal Rank Fusion, k = 60. No empate, o trecho da lista vetorial vem antes |
| `hybrid` | RRF mais um prior proporcional ao BM25 (até 0,05) |
| `hybrid_rerank` | `hybrid` reordenado por um reranker lexical |

[docs/ARQUITETURA.md](docs/ARQUITETURA.md) tem o diagrama de sequência de uma pergunta, o modelo de dados, o fluxo de ingestão e um exemplo real, com números, de como o desempate do RRF decide o resultado.

Estrutura:

```
app/
  main.py        API, tratamento de erro, chave e limite de taxa
  graph.py       grafo: retrieve, refuse, generate, check_citations
  retrieve.py    os cinco modos de busca
  scope.py       recusa por tema: corpus contra leis de fora
  store.py       contrato Store, PostgresStore (pgvector) e MemoryStore
  bm25.py rrf.py rerank.py    peças da busca, sem dependência externa
  llm.py         mock extrativo, OpenAI, Gemini e Anthropic por HTTP
  metrics.py     hit, MRR, intervalo de Wilson, fidelidade lexical, pisos
  chunking.py    um artigo vira um ou mais trechos de até 550 caracteres
scripts/
  ingest.py      corpus -> embeddings -> Postgres
  evaluate.py    avaliação completa, fatias, teste pareado, erros e pisos de qualidade
  compare_reports.py  confere se uma execução reproduz o relatório versionado
  demo.py        demonstração e smoke test: sobe a API (ou usa --url), pergunta e confere
  sweep_prior.py sensibilidade da busca híbrida ao prior léxico
  tune_refusal.py escolhe a margem da recusa, só com o conjunto de ajuste
data/
  corpus/        as cinco normas em Markdown, com a URL oficial no frontmatter
  eval/          perguntas, paráfrases, perguntas fora do corpus, ajuste e teste da recusa, e pisos
  refusal_topics.json  temas do corpus e de leis que não estão nele
reports/         relatórios versionados: Postgres (eval_latest) e memória (eval_mock), em JSON e Markdown
tests/           185 testes, sem rede e sem chave
docs/            arquitetura, avaliação, API, operação e auditoria
```

## Avaliação

Execução de 31 de dezembro de 2026, gravada em [`reports/eval_latest.json`](reports/eval_latest.json) e resumida em [`reports/eval_latest.md`](reports/eval_latest.md): Postgres 16.2 com pgvector 0.6.2, embeddings `paraphrase-multilingual-MiniLM-L12-v2`, LLM mock, 451 trechos, k = 5. Nenhuma chamada paga.

```bash
STORE_PROVIDER=memory .venv/bin/python scripts/evaluate.py --report reports/tmp/eval_memory.json
```

O comando acima repete a avaliação sem banco e dá as mesmas taxas de acerto e de recusa. `make eval-mock` regenera o relatório versionado sem banco ([`reports/eval_mock.md`](reports/eval_mock.md)), que é o de onde saem os badges, e `make eval-check` confere se uma execução nova o reproduz, como o CI faz.

São dois conjuntos de 50 perguntas com gabarito, mais um de 30 sobre artigos novos. O **original** usa o vocabulário da lei. O **parafraseado** reescreve as mesmas 50 em linguagem do dia a dia, sem número de artigo. As paráfrases foram escritas de uma vez, antes de qualquer medição.

**Hit@5**: o artigo esperado aparece entre os 5 trechos. **IC 95%**: intervalo de Wilson. **MRR**: 1 dividido pela posição do primeiro trecho do artigo certo.

| Modo | Original: Hit@5 | IC 95% | MRR | Parafraseado: Hit@5 | IC 95% | MRR |
| --- | ---: | :---: | ---: | ---: | :---: | ---: |
| `vector` | 0,700 | 0,56 a 0,81 | 0,505 | 0,600 | 0,46 a 0,72 | 0,448 |
| `lexical` | 0,900 | 0,79 a 0,96 | 0,830 | 0,480 | 0,35 a 0,61 | 0,371 |
| **`rrf`** (padrão) | **0,940** | 0,84 a 0,98 | 0,790 | **0,640** | 0,50 a 0,76 | **0,451** |
| `hybrid` | **0,940** | 0,84 a 0,98 | **0,858** | 0,540 | 0,40 a 0,67 | 0,404 |
| `hybrid_rerank` | 0,900 | 0,79 a 0,96 | 0,825 | 0,420 | 0,29 a 0,56 | 0,285 |

O que a tabela diz:

1. **O 0,940 depende do vocabulário.** Quando a pergunta deixa de repetir as palavras da lei, o modo padrão cai para 0,640. O número que descreve um usuário real está mais perto do segundo.
2. **A ordem entre vetor e BM25 inverte.** O BM25 ganha no original (0,900 contra 0,700) e perde no parafraseado (0,480 contra 0,600). A fusão é o único modo que fica em primeiro nos dois.
3. **O modo padrão mudou por causa desta medição.** O `hybrid` era o padrão. Ele tem MRR melhor no original e perde no parafraseado, 6 perguntas a 1. A diferença entre os dois é quem ganha o empate do RRF, e isso está medido em [Sensibilidade ao prior léxico](docs/AVALIACAO.md#sensibilidade-ao-prior-léxico).
4. **Com 50 perguntas, os intervalos se sobrepõem.** A vantagem do `rrf` sobre o `hybrid` é uma indicação, não uma prova, e foi decidida nos mesmos dados em que é reportada.

O terceiro conjunto, **artigos novos**, tem 30 perguntas sobre artigos que não aparecem no gabarito dos outros dois (14 no vocabulário da lei, 16 em linguagem comum). Foi escrito depois da escolha do modo padrão e medido uma vez, sem ajuste:

| Modo | Hit@5 | IC 95% | MRR |
| --- | ---: | :---: | ---: |
| `vector` | 0,733 | 0,56 a 0,86 | 0,633 |
| `lexical` | 0,733 | 0,56 a 0,86 | 0,619 |
| **`rrf`** (padrão) | **0,900** | 0,74 a 0,97 | **0,725** |
| `hybrid` | 0,767 | 0,59 a 0,88 | 0,667 |
| `hybrid_rerank` | 0,767 | 0,59 a 0,88 | 0,582 |

O `rrf` continua à frente em artigos que ninguém olhou ao ajustar o sistema. O estilo pesa de novo: 14 de 14 no vocabulário da lei, 13 de 16 em linguagem comum. No teste pareado (McNemar exato), o `rrf` ganha do `hybrid` por 6 a 1 no parafraseado e por 4 a 0 nos artigos novos, com p = 0,125 em ambos: a mesma direção duas vezes, sem significância a 5% em nenhuma.

Recusa, com limiar de similaridade 0,36 e margem de tema -0,12. A coluna "Só limiar" é a versão anterior, medida nas mesmas perguntas:

| Grupo | Perguntas | Recusadas | Só limiar |
| --- | ---: | ---: | ---: |
| Fora do corpus, sem relação com direito | 10 | 10 | 10 |
| Fora do corpus, jurídicas | 10 | 7 | 1 |
| Dentro do corpus, os três conjuntos | 130 | 0 | 0 |
| **Teste separado:** jurídicas fora do corpus | 60 | 20 | 8 |
| **Teste separado:** sem relação com direito | 10 | 10 | 10 |
| **Teste separado:** dentro do corpus (recusa indevida) | 40 | 5 | 4 |

O número que vale para pergunta jurídica vizinha é o do teste separado: **20 de 60**. A margem foi escolhida em outras 85 perguntas, por uma regra fixa. O 7 de 10 é otimista, porque essas dez perguntas já eram conhecidas quando os temas foram escritos.

A melhora é real e parcial. Duas em cada três perguntas jurídicas de fora ainda passam: "Qual é a pena para o crime de furto no Código Penal?" tem similaridade 0,668 e recebe uma resposta tirada dos crimes do CDC. E o teste novo mostrou um custo que os três conjuntos antigos escondiam: o limiar de 0,36, sozinho, já recusa 4 de 40 perguntas válidas em linguagem comum, e a regra de tema recusa mais uma.

A resposta em si não está avaliada: com o mock, ela é cópia do contexto, e a fidelidade vale 1,000 por construção.

O CI roda a mesma avaliação e falha se algum piso de [`data/eval/thresholds.json`](data/eval/thresholds.json) cair: há piso para o `rrf` nos três conjuntos, para o vetor e o BM25 isolados e para a recusa.

[docs/AVALIACAO.md](docs/AVALIACAO.md) tem a saída completa do script, a cobertura do contexto, a comparação pareada entre todos os modos, os erros pergunta a pergunta, os experimentos que pioraram o resultado e a lista do que esta avaliação não mede.

## Rodar com Postgres

Com Docker:

```bash
docker compose up --build -d
curl -s http://127.0.0.1:8000/health
```

Sem Docker, com um Postgres que tenha a extensão `vector`:

```bash
cp .env.example .env             # ajuste DATABASE_URL
.venv/bin/python scripts/ingest.py
.venv/bin/python -m uvicorn app.main:app --port 8000
```

`make demo-docker` sobe o compose e roda a demo contra ele. O `Dockerfile` e o compose rodam no CI: o job `docker` constrói a imagem, sobe Postgres e API com `docker compose up --wait` e usa `scripts/demo.py` como smoke test, que exige a citação do CDC Art. 49 e a recusa da pergunta fora do corpus. Ele passou [na execução de 24 de dezembro de 2026](https://github.com/lucasrmagalhaes/rag-avaliado/actions/runs/51498876761). A máquina desta revisão não tinha acesso ao Docker, então esse caminho foi verificado só no CI. O caminho sem Docker foi executado localmente contra Postgres 16.2.

As variáveis que mais importam (a lista completa está em [docs/API.md](docs/API.md#configuração)):

| Variável | Padrão | Para quê |
| --- | --- | --- |
| `STORE_PROVIDER` | `postgres` | `memory` roda sem banco |
| `LLM_PROVIDER` | `mock` | `openai`, `gemini` ou `anthropic`. Sem a chave, cai no mock e a resposta marca `fallback_mock` |
| `OPENAI_MODEL`, `GEMINI_MODEL`, `ANTHROPIC_MODEL` | vazio | Obrigatório com provedor pago. Não há modelo padrão. Para a Anthropic, o recomendado é `claude-sonnet-5-6` |
| `RETRIEVAL_MODE` | `rrf` | Modo quando a requisição não informa |
| `REFUSAL_MIN_SIMILARITY` | `0.36` | `0` desliga a recusa, inclusive a por tema |
| `REFUSAL_BY_TOPIC` | `true` | `false` volta à recusa só por limiar |
| `API_KEY` | vazio | Se preenchida, `/perguntar` exige o cabeçalho `X-API-Key` |
| `RATE_LIMIT_PER_MINUTE` | `30` | Por IP, em memória. `0` desliga |

Rotas: `POST /perguntar`, `GET /health`, `GET /modos`, `GET /relatorio` e a página em `GET /`. Os exemplos de resposta, inclusive 401, 422, 429 e 503, estão em [docs/API.md](docs/API.md). Logs, Langfuse, Cloud Run e problemas comuns estão em [docs/OPERACAO.md](docs/OPERACAO.md).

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
| `pytest` com Postgres | 185 passam, cobertura de 93% |
| `pytest` sem Postgres | 158 passam, 27 pulados, cobertura de 90% |
| `scripts/evaluate.py` em memória e no Postgres | todos os pisos atingidos; as duas execuções concordam em todos os acertos |
| `scripts/demo.py` | passa em memória (local) e contra o compose (CI) |

Os testes não usam rede nem chave: o embedding é um hash determinístico, o LLM é o mock, e os clientes OpenAI, Gemini e Anthropic são exercitados com `httpx.MockTransport`. Os testes que dependem do armazenamento rodam duas vezes, em memória e no Postgres. A versão Postgres é pulada quando `TEST_DATABASE_URL` não responde.

O workflow [`.github/workflows/ci.yml`](.github/workflows/ci.yml) não usa segredo nenhum e tem quatro jobs:

| Job | O que faz | Falha quando |
| --- | --- | --- |
| `qualidade` | ruff, mypy e testes com cobertura contra `pgvector/pgvector:pg16` | lint, tipo, teste ou cobertura abaixo de 85% |
| `avaliacao` | ingestão com o modelo real no Postgres e `evaluate.py` | um piso cai, ou o resultado se afasta de `reports/eval_latest.json` |
| `avaliacao-memoria` | `evaluate.py` sem banco e `compare_reports.py` | um piso cai, ou o resultado não reproduz `reports/eval_mock.json` |
| `docker` | build da imagem, `docker compose up --wait` e `scripts/demo.py` contra a API | a imagem não sobe, ou a demo não cita o artigo esperado ou não recusa |

Os quatro passaram [na execução de 24 de dezembro de 2026](https://github.com/lucasrmagalhaes/rag-avaliado/actions/runs/51498876761). No job em memória, Hit@5, MRR e cobertura das 15 combinações (três conjuntos, cinco modos) saíram iguais aos do relatório versionado, nas três casas decimais. Os resumos em Markdown da avaliação aparecem no sumário de cada job.

## Decisões e trade-offs

| Decisão | Por quê | Custo |
| --- | --- | --- |
| Postgres com pgvector, sem banco vetorial dedicado | Um serviço só para vetor, texto e metadados, com transação | HNSW é aproximado: com `ef_search` padrão ele errou o vizinho mais próximo em uma pergunta. O projeto usa 200 |
| BM25 em Python, não `ts_rank` | `ts_rank` não usa a raridade do termo no corpus (IDF). Em Python a fórmula é a mesma no Postgres e em memória | O corpus fica em memória até 5 mil trechos |
| RRF com desempate a favor do vetor como padrão | Melhor Hit@5 nos dois conjuntos, sem reconciliar escalas | Quem pergunta com as palavras da lei perde posição: MRR de 0,790 contra 0,858 do `hybrid` |
| Um artigo por trecho, com lei e artigo no cabeçalho | A unidade de citação de uma norma é o artigo | Artigos longos viram vários trechos, e acertar o artigo não garante acertar o inciso |
| Recusa por limiar de similaridade e por tema | Não precisa de LLM e roda no CI | Barra só 20 de 60 perguntas jurídicas vizinhas, e a lista de temas é escrita à mão |
| Mock extrativo como LLM padrão | CI e avaliação sem chave e sem custo | Só a recuperação e a recusa estão de fato avaliadas |
| LLM por HTTP direto, sem SDK | Duas chamadas simples, fáceis de simular em teste | Sem streaming |
| Dois armazenamentos atrás do mesmo contrato | Testes e avaliação rodam em qualquer máquina | Duas implementações para manter. Os testes rodam nas duas |

Cada linha está desenvolvida, com a alternativa descartada, em [docs/ARQUITETURA.md](docs/ARQUITETURA.md#decisões-e-trade-offs).

## Limitações

- **Acerto por artigo, não por trecho.** Para "O que a LGPD considera dado pessoal?", o modo padrão devolve dois trechos do Art. 5º, o que conta como acerto, mas nenhum é o que tem a definição (`lgpd-art-5-p1`). Esse trecho é o primeiro no BM25 e o 42º no vetor, e o RRF com 20 candidatos por lista o deixa de fora. O modo `hybrid` acerta esse caso. A conta está em [docs/ARQUITETURA.md](docs/ARQUITETURA.md#um-exemplo-real-o-empate-que-decide-o-resultado).
- **Conjunto pequeno e de um autor só.** 50 perguntas, 50 paráfrases e 30 perguntas sobre artigos novos, com intervalos de mais ou menos 0,12 a 0,15. Todas foram escritas por quem conhece o corpus.
- **Nenhuma medição com LLM de verdade.** Os clientes OpenAI, Gemini e Anthropic têm teste com transporte simulado, mas nunca foram chamados contra a API nesta revisão.
- **Recusa parcial, e resposta errada com citação verdadeira.** No teste separado, 40 de 60 perguntas jurídicas fora do corpus passam, e 5 de 40 perguntas válidas são recusadas. O limiar de 0,36 foi calibrado nos conjuntos antigos; só a margem de tema tem ajuste e teste separados, e os dois foram escritos pela mesma pessoa. A pergunta sobre furto recebe uma pena tirada do Art. 66 do CDC.
- **Corpus desatualizado.** É a publicação original. A LGPD não tem as alterações de 2019, e a CLT é a de 1943.
- **Langfuse não verificado.** A integração usa a API de ingestão em lote. A versão anterior deste README registrava que o Langfuse Cloud deixou de aceitar essa API em 16/11/2026. Não conferi essa informação nem testei contra um servidor real.
- **Limite de taxa por processo.** Com mais de uma réplica, cada uma conta sozinha. Atrás de um proxy, o IP visto é o do proxy.
- **Deploy não executado, e Docker só no CI.** O workflow de Cloud Run foi revisado à mão e nunca rodou. O Docker foi executado só no CI, e os alvos do `Makefile` foram rodados comando a comando, porque a máquina desta revisão não tinha `make`. A lista do que rodou e do que não rodou está em [docs/OPERACAO.md](docs/OPERACAO.md#o-que-foi-e-o-que-não-foi-executado).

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
4. Recusa em dois estágios: limiar e tema primeiro e, acima deles, o LLM decide se o contexto responde.
5. Conjunto de validação separado, escrito por outra pessoa, para escolher limiar e modo sem olhar o teste.
6. Texto consolidado no lugar da publicação original, com versão do corpus.
7. Trace e métricas por OpenTelemetry no lugar da ingestão em lote do Langfuse, com log estruturado.

## Licença

Código sob [MIT](LICENSE). Os textos em `data/corpus` são normas públicas e não são objeto dessa licença: veja o [aviso](NOTICE.md). Como contribuir: [CONTRIBUTING.md](CONTRIBUTING.md). A revisão que levou a esta versão está em [docs/AUDITORIA.md](docs/AUDITORIA.md).
