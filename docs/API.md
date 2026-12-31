# API

Contrato HTTP, com respostas reais desta versão. As saídas foram capturadas em 4 de dezembro de 2026 contra Postgres, com o LLM mock. Campos longos estão cortados com `...`. A especificação OpenAPI gerada pelo FastAPI fica em `/docs`.

- [Rotas](#rotas)
- [POST /perguntar](#post-perguntar)
- [Erros](#erros)
- [GET /health](#get-health)
- [GET /modos](#get-modos)
- [GET /relatorio](#get-relatorio)
- [Configuração](#configuração)

## Rotas

| Rota | O que devolve | Protegida por `API_KEY` |
| --- | --- | :---: |
| `POST /perguntar` | Resposta, citações, recusa, provedor e latência | sim |
| `GET /health` | Estado do armazenamento e número de trechos | não |
| `GET /modos` | Modos de busca e o padrão | não |
| `GET /relatorio` | O `reports/eval_latest.json` versionado | não |
| `GET /` | Página com formulário | não |

## POST /perguntar

Corpo:

| Campo | Tipo | Regra |
| --- | --- | --- |
| `pergunta` | texto | De 3 a 2000 caracteres, depois de tirar espaços das pontas |
| `modo` | texto, opcional | `vector`, `lexical`, `rrf`, `hybrid` ou `hybrid_rerank`. Vazio usa `RETRIEVAL_MODE` |

```bash
curl -s http://127.0.0.1:8000/perguntar \
  -H 'content-type: application/json' \
  -d '{"pergunta":"Por quanto tempo o Marco Civil manda guardar os registros de conexão à internet?","modo":"hybrid"}'
```

```json
{
  "pergunta": "Por quanto tempo o Marco Civil manda guardar os registros de conexão à internet?",
  "modo": "hybrid",
  "resposta": "Na provisão de conexão, onerosa ou gratuita, é vedado guardar os registros de acesso a aplicações de internet. [1] Na provisão de conexão à internet, cabe ao administrador de sistema autônomo respectivo o dever de manter os registros de conexão, sob sigilo, em ambiente controlado e de segurança, pelo prazo de 1 (um) ano, nos termos do regulamento. [2] VI - informações claras e completas constantes dos contratos de prestação de serviços, ... [3]",
  "recusada": false,
  "similaridade_maxima": 0.7113,
  "margem_tema": 0.2242,
  "citacoes": [
    {
      "indice": 1,
      "usada": true,
      "chunk_id": "mci-art-14-p1",
      "documento": "mci",
      "lei": "Marco Civil da Internet",
      "artigo": "Art. 14",
      "titulo": "Lei nº 12.965, de 23 de abril de 2014 (Marco Civil da Internet), publicação original",
      "fonte": "https://www2.camara.leg.br/legin/fed/lei/2014/lei-12965-23-abril-2014-778630-publicacaooriginal-143980-pl.html",
      "trecho": "Marco Civil da Internet. Art. 14.\nNa provisão de conexão, onerosa ou gratuita, é vedado guardar os registros de acesso a aplicações de internet.",
      "score": 0.082787
    },
    {"indice": 2, "usada": true,  "chunk_id": "mci-art-13-p1", "artigo": "Art. 13", "score": 0.070127, "...": "..."},
    {"indice": 3, "usada": true,  "chunk_id": "mci-art-7-p2",  "artigo": "Art. 7º", "score": 0.067534, "...": "..."},
    {"indice": 4, "usada": false, "chunk_id": "mci-art-17-p1", "artigo": "Art. 17", "score": 0.065848, "...": "..."},
    {"indice": 5, "usada": false, "chunk_id": "mci-art-15-p2", "artigo": "Art. 15", "score": 0.064735, "...": "..."}
  ],
  "provedor_llm": "mock",
  "fallback_mock": false,
  "latencia_ms": 84.54,
  "prompt_chars": 2748,
  "completion_chars": 647
}
```

Como ler esta resposta: a frase que responde à pergunta é a segunda (um ano, Art. 13). A primeira vem do Art. 14, que trata de outro tipo de registro e ficou na frente na busca. O mock copia frases na ordem dos trechos e não sabe escolher. Um LLM de verdade recebe os mesmos cinco trechos.

Campos da resposta:

| Campo | Significado |
| --- | --- |
| `resposta` | Texto com marcadores `[n]`. Marcador que aponta para trecho inexistente é removido antes de sair |
| `recusada` | A pergunta foi tratada como fora do corpus. Nenhum modelo foi chamado |
| `similaridade_maxima` | Cosseno do melhor trecho vetorial. É o número comparado com `REFUSAL_MIN_SIMILARITY`. `null` só no modo `lexical` com a recusa desligada, quando a busca vetorial não roda |
| `margem_tema` | Proximidade do corpus menos a do tema de outra lei mais parecido. É o número comparado com `REFUSAL_MIN_TOPIC_MARGIN`. `null` com a recusa por tema desligada |
| `citacoes[].indice` | O `n` do marcador `[n]` |
| `citacoes[].usada` | A resposta cita este trecho. Os outros foram recuperados e não citados |
| `citacoes[].score` | Pontuação no modo usado. A escala muda por modo: cosseno em `vector`, BM25 em `lexical`, soma de RRF nos demais. Não compare entre modos |
| `citacoes[].trecho` | Até 500 caracteres do trecho |
| `citacoes[].fonte` | URL oficial da norma na Câmara dos Deputados |
| `provedor_llm` | `mock`, `openai`, `gemini`, `anthropic` ou `nenhum` (recusa) |
| `fallback_mock` | Um provedor pago foi pedido sem chave, e o mock respondeu no lugar. Com chave e sem modelo, a API não sobe |
| `latencia_ms` | Tempo do grafo, sem a rede até o cliente |
| `prompt_chars`, `completion_chars` | Tamanho do prompt e da resposta. Com o mock não há contagem de tokens |

Recusa:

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

A recusa responde 200. Ela é um resultado do sistema, não um erro do cliente.

## Erros

Na ordem em que são decididos. Todos devolvem JSON com o campo `detail`.

### 401: chave ausente ou errada

Só acontece com `API_KEY` configurada.

```json
{"detail": "Chave de API ausente ou inválida. Envie o cabeçalho X-API-Key."}
```

A comparação é em tempo constante (`secrets.compare_digest`).

### 429: limite de taxa

Mais de `RATE_LIMIT_PER_MINUTE` perguntas do mesmo IP em 60 segundos. A resposta leva o cabeçalho `Retry-After: 60`.

```json
{"detail": "Muitas perguntas em um minuto. Tente de novo em instantes."}
```

### 422: corpo inválido

Modo desconhecido:

```json
{
  "detail": [
    {
      "type": "literal_error",
      "loc": ["body", "modo"],
      "msg": "Input should be 'vector', 'lexical', 'rrf', 'hybrid' or 'hybrid_rerank'",
      "input": "bm42",
      "ctx": {"expected": "'vector', 'lexical', 'rrf', 'hybrid' or 'hybrid_rerank'"}
    }
  ]
}
```

Pergunta curta demais:

```json
{
  "detail": [
    {
      "type": "string_too_short",
      "loc": ["body", "pergunta"],
      "msg": "String should have at least 3 characters",
      "input": "a",
      "ctx": {"min_length": 3}
    }
  ]
}
```

As mensagens do 422 são as do Pydantic, em inglês.

### 503: armazenamento fora do ar ou corpus vazio

```json
{"detail": "Armazenamento indisponível."}
```

```json
{"detail": "Corpus vazio. Rode python scripts/ingest.py."}
```

### 502 e 500

| Código | Corpo | Quando |
| --- | --- | --- |
| 502 | `{"detail": "O provedor de LLM não respondeu. Tente de novo."}` | Erro de rede ou status de erro do provedor |
| 500 | `{"detail": "Falha interna ao responder."}` | Qualquer outra exceção no grafo |

O corpo é sempre uma mensagem fixa. O texto da exceção pode trazer endereço do banco ou dados do provedor, e fica só no log do servidor. Os dois caminhos têm teste (`tests/test_api.py`), com o provedor simulado.

## GET /health

```json
{"status": "ok", "armazenamento": "postgres", "trechos": 451}
```

Com o banco fora do ar, o código é 503:

```json
{"status": "erro", "armazenamento": "postgres", "trechos": 0}
```

`trechos: 0` com `status: ok` significa banco no ar e corpus não ingerido.

## GET /modos

```json
{"modos": ["vector", "lexical", "rrf", "hybrid", "hybrid_rerank"], "padrao": "rrf"}
```

## GET /relatorio

Devolve o relatório versionado da avaliação, o mesmo arquivo de [`reports/eval_latest.json`](../reports/eval_latest.json). Chaves do primeiro nível:

```text
generated_at, python, store, embedding_provider, embedding_model, llm_provider,
llm_effective, fallback_mock, judge, judge_note, k, n_chunks, settings,
datasets, refusal, cost
```

É o arquivo que estava no repositório quando a imagem foi construída, não uma medição da instância que responde. Devolve 404 se o arquivo não existe.

## Configuração

Por variável de ambiente ou arquivo `.env`. O modelo está em [`.env.example`](../.env.example), e o código em `app/config.py`.

Armazenamento:

| Variável | Padrão | Para quê |
| --- | --- | --- |
| `STORE_PROVIDER` | `postgres` | `memory` roda sem banco, com o corpus carregado ao subir |
| `DATABASE_URL` | Postgres local do compose | Connection string |
| `AUTO_MIGRATE` | `true` | Cria extensão, tabelas e índices ao subir |
| `AUTO_INGEST` | `false` | Com o Postgres vazio, faz a ingestão ao subir. O compose liga |
| `DB_POOL_SIZE` | `5` | Conexões do pool |
| `DB_POOL_TIMEOUT_SECONDS` | `5` | Espera por uma conexão livre |
| `HNSW_EF_SEARCH` | `200` | Candidatos examinados pelo HNSW. Mais alto é mais exato e mais lento |

Geração:

| Variável | Padrão | Para quê |
| --- | --- | --- |
| `LLM_PROVIDER` | `mock` | `openai`, `gemini` ou `anthropic`. Sem chave, cai no mock e a resposta marca `fallback_mock`. Com chave e sem modelo, a API não sobe |
| `OPENAI_API_KEY`, `GEMINI_API_KEY`, `ANTHROPIC_API_KEY` | vazio | Só no seu `.env`. Nunca no repositório |
| `OPENAI_MODEL`, `GEMINI_MODEL`, `ANTHROPIC_MODEL` | vazio | Obrigatório com provedor pago. Não há modelo padrão: nome de modelo envelhece. Para a Anthropic, o recomendado é `claude-sonnet-5-6` |
| `ANTHROPIC_MAX_TOKENS` | `4096` | Limite de saída da Anthropic, no mínimo `1024`. O thinking adaptativo (sempre ligado nos modelos 5.6, com effort `low`) conta nele |
| `OPENAI_BASE_URL` | API da OpenAI | Qualquer servidor compatível com `/chat/completions`, inclusive local |
| `REQUEST_TIMEOUT_SECONDS` | `60` | Tempo limite da chamada ao provedor |

Busca e recusa:

| Variável | Padrão | Para quê |
| --- | --- | --- |
| `RETRIEVAL_MODE` | `rrf` | Modo quando a requisição não informa |
| `TOP_K` | `5` | Trechos devolvidos. Os pisos da avaliação valem para 5 |
| `CANDIDATE_K` | `20` | Tamanho de cada lista antes da fusão |
| `RRF_K` | `60` | Constante do RRF |
| `LEXICAL_PRIOR_ALPHA` | `0.05` | Peso do prior do BM25 no modo `hybrid` |
| `BM25_FULL_SCAN_LIMIT` | `5000` | Acima disso, o `tsvector` escolhe os candidatos do BM25 |
| `REFUSAL_MIN_SIMILARITY` | `0.36` | `0` desliga a recusa, inclusive a por tema. Calibrado para o modelo de embeddings padrão |
| `REFUSAL_BY_TOPIC` | `true` | Recusa também a pergunta mais perto do tema de outra lei (`data/refusal_topics.json`) |
| `REFUSAL_MIN_TOPIC_MARGIN` | `-0.12` | Margem dessa regra. `scripts/tune_refusal.py` recalcula com o conjunto de ajuste |
| `CHUNK_MAX_CHARS` | `550` | Tamanho do trecho. Mudar exige nova ingestão |
| `EMBEDDING_MODEL`, `EMBEDDING_DIM` | MiniLM multilíngue, `384` | Mudar exige nova ingestão e nova calibração do limiar e da margem de tema |

Proteção e observabilidade:

| Variável | Padrão | Para quê |
| --- | --- | --- |
| `API_KEY` | vazio | Se preenchida, `/perguntar` exige o cabeçalho `X-API-Key` |
| `RATE_LIMIT_PER_MINUTE` | `30` | Por IP e por processo. `0` desliga |
| `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY` | vazio | Com as duas, cada pergunta vira um trace |
| `LANGFUSE_HOST` | Langfuse Cloud | Endereço de uma instância própria |

Valores inválidos em `STORE_PROVIDER`, `LLM_PROVIDER`, `EMBEDDING_PROVIDER` ou `RETRIEVAL_MODE` impedem a subida, com o erro de validação apontando a variável.
