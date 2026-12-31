# Arquitetura

Como uma pergunta vira uma resposta com citação, onde cada decisão mora no código e o que ela custa. Os exemplos numéricos desta página vêm da execução de 4 de dezembro de 2026 contra Postgres 16.2 com pgvector 0.6.2.

- [Visão geral](#visão-geral)
- [O caminho de uma pergunta](#o-caminho-de-uma-pergunta)
- [O grafo](#o-grafo)
- [Busca](#busca)
- [Ingestão e modelo de dados](#ingestão-e-modelo-de-dados)
- [Geração e citações](#geração-e-citações)
- [Proteção e erros](#proteção-e-erros)
- [Decisões e trade-offs](#decisões-e-trade-offs)

## Visão geral

```mermaid
flowchart TB
  subgraph online[Em cada pergunta]
    cliente[Cliente HTTP ou página] -->|POST /perguntar| api[app/main.py<br/>FastAPI]
    api --> seg[app/security.py<br/>chave e limite de taxa]
    api --> grafo[app/graph.py<br/>LangGraph]
    grafo --> busca[app/retrieve.py<br/>5 modos de busca]
    busca --> store[app/store.py<br/>contrato Store]
    grafo --> llm[app/llm.py<br/>mock, OpenAI, Gemini ou Anthropic]
    api -.->|depois da resposta| trace[app/tracing.py<br/>Langfuse opcional]
  end

  subgraph dados[Armazenamento]
    store --> pg[(Postgres<br/>pgvector e tsvector)]
    store --> mem[(Memória<br/>numpy)]
  end

  subgraph offline[Fora da requisição]
    corpus[data/corpus/*.md] --> chunking[app/chunking.py]
    chunking --> emb[app/embeddings.py<br/>MiniLM multilíngue, ONNX]
    emb --> store
    eval[scripts/evaluate.py] --> grafo
    eval --> pisos{Pisos de qualidade}
    pisos -->|abaixo| ci[CI vermelho]
  end
```

O projeto tem três partes que mudam por motivos diferentes:

| Parte | Arquivos | Muda quando |
| --- | --- | --- |
| Borda HTTP | `app/main.py`, `app/schemas.py`, `app/security.py` | O contrato da API ou a política de acesso muda |
| Núcleo de RAG | `app/graph.py`, `app/retrieve.py`, `app/bm25.py`, `app/rrf.py`, `app/rerank.py`, `app/llm.py`, `app/citations.py` | A estratégia de busca ou de geração muda |
| Dados | `app/store.py`, `app/chunking.py`, `app/embeddings.py`, `app/ingest.py` | O corpus, o banco ou o modelo de embeddings muda |

`app/runtime.py` monta tudo uma vez a partir de `app/config.py`. A avaliação (`scripts/evaluate.py`) usa o mesmo grafo que a API, sem passar por HTTP: o que o CI mede é o que a API serve.

## O caminho de uma pergunta

```mermaid
sequenceDiagram
  autonumber
  participant C as Cliente
  participant A as FastAPI
  participant G as Grafo
  participant S as Store
  participant L as LLM
  participant F as Langfuse

  C->>A: POST /perguntar {pergunta, modo}
  A->>A: confere a chave, o limite de taxa e o corpo
  A->>S: count()
  S-->>A: 451 trechos
  A->>G: invoke(question, mode)
  G->>S: vector_search(embedding, 20)
  G->>S: lexical_search(pergunta, 20)
  S-->>G: duas listas ordenadas
  G->>G: RRF, corte em 5, similaridade máxima
  G->>G: margem entre temas do corpus e de outras leis
  alt similaridade abaixo de 0,36 ou margem abaixo de -0,12
    G-->>A: recusa, sem chamar o LLM
  else caso contrário
    G->>L: prompt com os 5 trechos numerados
    L-->>G: texto com marcadores [n]
    G->>G: remove [n] inválido, marca os citados
    G-->>A: resposta e citações
  end
  A-->>C: 200 com JSON
  A-)F: trace, em background
```

Códigos de saída possíveis, na ordem em que são decididos:

| Código | Quando |
| --- | --- |
| 401 | `API_KEY` configurada e cabeçalho `X-API-Key` ausente ou errado |
| 429 | Mais de `RATE_LIMIT_PER_MINUTE` perguntas do mesmo IP em 60 segundos |
| 422 | Corpo inválido: pergunta com menos de 3 ou mais de 2000 caracteres, ou modo desconhecido |
| 503 | Banco fora do ar, ou corpus vazio |
| 502 | O provedor de LLM falhou |
| 500 | Qualquer outra falha no grafo |
| 200 | Resposta ou recusa. A recusa é um resultado válido, com `recusada: true` |

## O grafo

```mermaid
stateDiagram-v2
  [*] --> retrieve
  retrieve --> refuse: nada recuperado, similaridade abaixo do limiar, ou tema de outra lei
  retrieve --> generate: caso contrário
  generate --> check_citations
  check_citations --> [*]
  refuse --> [*]
```

| Nó | Lê do estado | Escreve no estado |
| --- | --- | --- |
| `retrieve` | `question`, `mode` | `contexts`, `top_similarity`, `topic_margin` |
| `refuse` | nada | `answer` fixa, `refused: true`, `llm_provider: "nenhum"` |
| `generate` | `question`, `contexts` | `answer`, `llm_provider`, contagem de caracteres e tokens |
| `check_citations` | `answer`, `contexts` | `answer` sem marcador inválido, `cited`, `invalid_citations` |

A aresta condicional é o motivo de usar LangGraph em vez de duas chamadas de função. A recusa acontece **antes** da geração: uma pergunta fora do corpus não gasta token nem dá ao modelo a chance de inventar. O próximo passo natural (recusa em dois estágios, com o LLM julgando o contexto) entra como mais um nó e mais uma aresta, sem mexer nos existentes.

## Busca

### Os cinco modos

| Modo | Lista vetorial | Lista BM25 | Fusão | Depois |
| --- | :---: | :---: | --- | --- |
| `vector` | 5 | não | não | não |
| `lexical` | não | 5 | não | não |
| `rrf` (padrão) | 20 | 20 | RRF, k = 60 | corta em 5 |
| `hybrid` | 20 | 20 | RRF + prior do BM25 | corta em 5 |
| `hybrid_rerank` | 20 | 20 | RRF + prior do BM25 | reranker lexical, corta em 5 |

**Vetorial.** Cosseno entre o embedding da pergunta e o de cada trecho. No Postgres, índice HNSW do pgvector com `hnsw.ef_search = 200`. Em memória, produto interno exato com numpy.

**BM25.** Okapi BM25 (k1 = 1,5, b = 0,75) implementado em `app/bm25.py`, sobre texto sem acento e sem stopwords. O índice fica em memória e é construído uma vez. No Postgres ele é refeito quando a contagem de trechos ou o `xmin` máximo da tabela mudam, o que cobre uma ingestão feita por outro processo.

**RRF.** Cada trecho recebe `1 / (60 + posição)` por lista em que aparece, e as parcelas são somadas. Só a posição conta, então a escala do cosseno (0 a 1) e a do BM25 (0 a 40) não precisam ser reconciliadas.

### Um exemplo real: o empate que decide o resultado

Pergunta: "O que a LGPD considera dado pessoal?". O trecho com a definição é `lgpd-art-5-p1`.

| Trecho | Posição no vetor | Posição no BM25 | RRF | Posição final no `rrf` |
| --- | :---: | :---: | ---: | :---: |
| `lgpd-art-5-p5` | 6 | 2 | 1/66 + 1/62 = 0,0313 | 1 |
| `lgpd-art-5-p2` | 8 | 4 | 1/68 + 1/64 = 0,0303 | 2 |
| `lgpd-art-20-p1` | 13 | 6 | 1/73 + 1/66 = 0,0289 | 3 |
| `lgpd-art-13-p3` | 15 | 8 | 1/75 + 1/68 = 0,0280 | 4 |
| `lgpd-art-12-p2` | 1 | fora dos 20 | 1/61 = 0,0164 | 5 |
| **`lgpd-art-5-p1`** | fora dos 20 | **1** | 1/61 = 0,0164 | 6, fora da resposta |

Duas coisas aparecem aqui:

1. **O RRF premia consenso mediano.** Um trecho em 6º e 2º ganha de um trecho em 1º em uma lista e ausente da outra. O trecho certo é o primeiro do BM25 com folga (18,7 contra 10,0 do segundo), e o RRF joga fora essa folga.
2. **Há um empate exato** entre o 1º do vetor e o 1º do BM25. A ordem de inserção resolve a favor do vetor (`app/rrf.py`), e o trecho certo fica de fora.

O modo `hybrid` soma um prior de até 0,05, proporcional ao BM25. Nesta pergunta ele resolve: `lgpd-art-5-p1` vai para 0,0164 + 0,05 = 0,0664 e fica em primeiro. O custo aparece nas perguntas parafraseadas, onde o BM25 erra mais que o vetor e o prior entrega a ele todos os empates. A medição completa está em [AVALIACAO.md](AVALIACAO.md#sensibilidade-ao-prior-léxico).

### Corpus grande

Até `BM25_FULL_SCAN_LIMIT` (5 mil) trechos, o BM25 pontua o corpus inteiro em memória. Acima disso, `PostgresStore` pede 40 candidatos ao índice GIN (`tsvector` em português, com OU entre as palavras da pergunta) e o BM25 só reordena esse conjunto. O corpus de demonstração nunca entra nesse caminho. Ele é exercitado por um teste que baixa o limite para 1.

## Ingestão e modelo de dados

```mermaid
flowchart LR
  md[data/corpus/lei.md<br/>frontmatter + ## Art. N] --> artigos[Artigos<br/>título de seção separado do texto]
  artigos --> trechos[Trechos de até 550 caracteres<br/>quebra por parágrafo, depois por frase]
  trechos --> texto[search_text<br/>lei + título + artigo + texto]
  texto --> emb[Embedding de 384 dimensões<br/>normalizado]
  texto --> tsv[tsvector em português<br/>coluna gerada]
  emb --> tabela[(chunks)]
  tsv --> tabela
```

Cada trecho guarda dois textos. `content` é o que o leitor e o LLM veem: "LGPD. Art. 5º." e o texto do artigo. `search_text` é o que é indexado: o mesmo texto, com o título completo da norma na frente.

O corpus atual tem 5 normas, 232 artigos e 451 trechos (mediana de 399 caracteres, máximo de 611: um parágrafo sem ponto final não é quebrado). Por norma: CDC 177, LGPD 147, Marco Civil 69, Constituição 40, CLT 18.

```mermaid
erDiagram
  documents ||--o{ chunks : contém
  documents {
    text id PK "lgpd"
    text law "LGPD"
    text title
    text source_url "URL oficial da Câmara"
    text edition "aviso sobre a edição"
  }
  chunks {
    text id PK "lgpd-art-5-p1"
    text document_id FK
    text article "Art. 5º"
    text article_key "lgpd-art-5"
    text content "texto mostrado"
    text search_text "texto indexado"
    vector embedding "384 dimensões, índice HNSW"
    tsvector tsv "gerada de search_text, índice GIN"
  }
```

A ingestão troca o corpus inteiro em uma transação: quem consulta durante a ingestão vê o corpus antigo ou o novo, nunca a metade. Se um `INSERT` falha, o corpus anterior fica.

`article_key` é a unidade do gabarito da avaliação. Vários trechos compartilham a mesma chave, e é por isso que "acertar o artigo" não garante "acertar o trecho", como no exemplo acima.

## Geração e citações

O prompt de sistema (`SYSTEM_PROMPT` em `app/llm.py`) pede resposta só com o contexto, citação por `[n]` e nenhuma atualização da norma com conhecimento externo, porque o corpus é a publicação original. O prompt do usuário numera os trechos:

```text
Pergunta:
Qual é o prazo de arrependimento do CDC?

Contexto:
[1] CDC, Art. 49, Lei nº 8.078, de 11 de setembro de 1990 (...)
CDC. Art. 49.
O consumidor pode desistir do contrato, no prazo de 7 dias (...)

[2] CDC, Art. 18, (...)
```

| Provedor | O que faz | Testado como |
| --- | --- | --- |
| `mock` | Copia até três frases do contexto, as que têm mais palavras em comum com a pergunta | Diretamente. É o provedor do CI e da avaliação |
| `openai` | `POST {OPENAI_BASE_URL}/chat/completions`, temperatura 0 | `httpx.MockTransport`. Nunca chamado contra a API real nesta revisão |
| `gemini` | `POST .../models/{modelo}:generateContent`, chave no cabeçalho `x-goog-api-key` | `httpx.MockTransport`. Nunca chamado contra a API real nesta revisão |
| `anthropic` | `POST https://api.anthropic.com/v1/messages`, chave em `x-api-key`, thinking adaptativo e effort `low`, sem temperatura. O texto vem dos blocos `type: text`, depois dos blocos de thinking; resposta sem texto, ou com `stop_reason` `max_tokens` ou `refusal` mesmo com texto parcial, é erro | `httpx.MockTransport`. Nunca chamado contra a API real nesta revisão |

Depois da geração, `check_citations` confere os marcadores. `[7]` com cinco trechos no contexto é uma fonte inventada: o marcador sai do texto e o caso vai para o log. Cada citação devolvida diz se foi `usada` na resposta.

O que isso **não** garante: que a frase marcada com `[1]` esteja de fato apoiada pelo trecho 1. Só a existência do índice é conferida. A conferência do conteúdo pede um juiz, e está em [próximos passos](../README.md#próximos-passos).

## Proteção e erros

| Risco | Tratamento | Onde |
| --- | --- | --- |
| Chave de provedor em log ou em resposta de erro | A chave vai em cabeçalho, nunca na URL. Toda falha vira `LLMError` com provedor e status, sem corpo nem URL | `app/llm.py` |
| Detalhe do banco no corpo de um erro | Mensagem fixa para o cliente, exceção completa no log | `app/main.py` |
| HTML executável vindo do LLM ou do corpus | A página monta a resposta com `textContent` | `app/static/index.html` |
| Abuso de uma URL pública | `API_KEY` opcional e limite de taxa por IP | `app/security.py` |
| Texto da pergunta em log | O log por pergunta leva modo, recusa, similaridade e latência, sem o texto | `app/main.py` |
| Chave real em teste | Os testes zeram as chaves do ambiente antes de montar a configuração | `tests/conftest.py` |

O que fica de fora: o limite de taxa vale por processo e enxerga o IP do proxy quando há um na frente. A pergunta vai inteira para o Langfuse quando ele está ligado. Não há defesa contra instrução maliciosa dentro do corpus, que aqui é fixo e público.

## Decisões e trade-offs

Cada decisão com a alternativa descartada, o motivo e o que ela custa.

### Postgres com pgvector, sem banco vetorial dedicado

- **Alternativa:** Qdrant, Weaviate ou Pinecone.
- **Por quê:** um serviço só guarda vetor, texto e metadados, com transação. A ingestão atômica sai de graça.
- **Custo:** o HNSW é aproximado. Com `ef_search` padrão (40) ele errou o vizinho mais próximo de uma pergunta em um corpus de 459 trechos, o que mudava uma decisão de recusa. O projeto usa 200.

### BM25 em Python, não `ts_rank`

- **Alternativa:** ordenar pelo `ts_rank_cd` do Postgres.
- **Por quê:** `ts_rank` não usa a raridade do termo no corpus (IDF). Com o BM25 em Python, a fórmula é a mesma no Postgres e em memória, e os dois armazenamentos dão o mesmo resultado na avaliação.
- **Custo:** o texto do corpus fica em memória até 5 mil trechos.

### RRF com desempate a favor do vetor como padrão

- **Alternativa:** o modo `hybrid` (padrão anterior), ou soma ponderada das pontuações.
- **Por quê:** melhor Hit@5 nos dois conjuntos de perguntas, sem precisar normalizar escalas.
- **Custo:** quem pergunta com as palavras da lei perde posição (MRR de 0,790 contra 0,858 do `hybrid`), e o caso do Art. 5º acima fica errado. A escolha foi feita nos mesmos dados em que é reportada.

### Um artigo por trecho, com lei e artigo no cabeçalho

- **Alternativa:** janelas de tamanho fixo com sobreposição.
- **Por quê:** a unidade de citação de uma norma é o artigo. A resposta precisa dizer "Art. 49 do CDC", e uma janela que atravessa dois artigos não sabe dizer isso.
- **Custo:** artigos longos viram vários trechos com o mesmo cabeçalho, e o trecho certo disputa com os irmãos.

### Recusa por limiar de similaridade e por tema

- **Alternativa:** pedir ao LLM que diga se o contexto responde.
- **Por quê:** não custa token, roda no CI e é medida.
- **Como a regra de tema decide:** a proximidade do corpus é a média entre o melhor trecho e o melhor tema de dentro. Dela se subtrai a similaridade com o melhor tema de fora. Abaixo de -0,12, recusa.
- **Custo:** no teste separado, barra 20 de 60 perguntas jurídicas fora do corpus e recusa por engano 5 de 40 válidas. O limiar e a margem dependem do modelo de embeddings, e os temas são escritos à mão. Detalhes em [AVALIACAO.md](AVALIACAO.md#recusa).

### Mock extrativo como LLM padrão

- **Alternativa:** exigir chave, ou rodar um modelo local pequeno.
- **Por quê:** CI, testes e avaliação rodam sem custo e sem segredo, e o resultado é determinístico.
- **Custo:** fidelidade e relevância medem o mock. Só a recuperação e a recusa estão de fato avaliadas.

### LLM por HTTP direto, sem SDK

- **Alternativa:** os SDKs oficiais ou uma camada como o LangChain.
- **Por quê:** são duas chamadas `POST`. Menos dependências, e o teste troca o transporte por um simulado sem monkeypatch.
- **Custo:** sem streaming. Só a falha de conexão é repetida; erro 429 ou 5xx do provedor vira 502.

### Dois armazenamentos atrás do mesmo contrato

- **Alternativa:** só Postgres, com testes de integração obrigatórios.
- **Por quê:** quem clona o repositório roda API, testes e avaliação sem instalar nada além do Python.
- **Custo:** duas implementações para manter. Os testes que tocam o armazenamento rodam nas duas.

### Pool de conexões aberto na primeira consulta

- **Alternativa:** uma conexão por consulta (versão anterior), ou pool aberto no construtor.
- **Por quê:** importar a aplicação e montar o `Runtime` não exige banco no ar, e a API sobe mesmo com o banco fora. O `/health` mostra o problema.
- **Custo:** a primeira pergunta paga a abertura da conexão.
