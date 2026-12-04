# Auditoria do repositório

Leitura feita como um tech lead avaliando uma candidatura para AI Engineer: README, estrutura, testes, CI, código e a honestidade dos números. Data: 4 de dezembro de 2026.

## Como a auditoria foi feita

- Leitura de todo o código (`app/`, `scripts/`, `tests/`), workflows, Dockerfile e compose.
- Execução local em Python 3.12 com Postgres 16 e pgvector reais (binários do pacote `pgserver`, já que a máquina não tem Docker).
- `pytest`, `ruff`, `mypy`, ingestão e `scripts/evaluate.py` rodados antes de qualquer mudança.

Ponto de partida medido:

| Verificação | Resultado antes das mudanças |
| --- | --- |
| `pytest` sem Postgres | 11 passam, 5 pulam em silêncio |
| `pytest` com Postgres | 16 passam |
| `scripts/evaluate.py` | reproduz a tabela do README (0,720 / 0,940 / 0,880 de hit@5) |
| `ruff check` | 11 apontamentos |
| `mypy app scripts` | 8 erros |
| Segredos no repositório | nenhum encontrado (`.env.example` só tem placeholders) |

## O que já estava bom

- Os números do README são reais e reproduzíveis: a execução local bateu com a tabela publicada.
- O README não exagera. Ele diz que o LLM é um mock extrativo, que o juiz é lexical e que o corpus é a publicação original.
- Banco de verdade (pgvector com HNSW e `tsvector`), não um vetor em memória disfarçado.
- Avaliação no CI com piso de qualidade, sem chave paga.
- Dependências com versão fixa.

## Achados, em ordem de impacto

### 1. Bugs e segurança

| # | Achado | Onde |
| --- | --- | --- |
| 1.1 | O compose publica `8000:8000`, mas o contêiner escuta em 8080 (`ENV PORT=8080`). O quickstart com Docker do README não responde em `localhost:8000`. | `docker-compose.yml`, `Dockerfile` |
| 1.2 | A chave do Gemini vai na query string (`?key=`). A URL aparece na mensagem de erro do `httpx`, e a API devolve `str(exc)` no corpo do 502. Uma falha do provedor entrega a chave ao cliente e ao log. | `app/llm.py`, `app/main.py` |
| 1.3 | `/health` e `/perguntar` devolvem o texto da exceção do banco ao cliente. | `app/main.py` |
| 1.4 | A página monta a resposta com `innerHTML`. Com um LLM de verdade, o texto gerado vira HTML executável. | `app/static/index.html` |
| 1.5 | A métrica de fidelidade conta o marcador `[3]` como uma frase sem termos. O README explica o defeito (os 0,750 são `n/(n+1)`) em vez de corrigir. | `app/metrics.py` |
| 1.6 | O trace do Langfuse trata a resposta 207 como sucesso, mesmo quando o corpo lista erros. Ele também roda dentro da requisição, com timeout de 5 s. | `app/tracing.py`, `app/main.py` |
| 1.7 | Os modelos padrão (`gemini-2.0-flash`, `gpt-4o-mini`) estão desligados ou depreciados, segundo o próprio README. Quem põe a chave recebe erro do provedor. | `app/config.py`, `.env.example`, compose |
| 1.8 | O CI guarda `~/.cache/fastembed`, mas o fastembed grava em `/tmp/fastembed_cache`. O cache nunca acerta e o modelo é baixado a cada execução. | `.github/workflows/ci.yml` |
| 1.9 | O Dockerfile roda como root e baixa o modelo depois do `COPY . .`: qualquer mudança de código baixa o modelo de novo. | `Dockerfile` |
| 1.10 | O índice BM25 é reconstruído a cada pergunta (o corpus inteiro é tokenizado de novo). A cópia do corpus em memória nunca é invalidada: uma ingestão com a API no ar deixa a busca léxica desatualizada. | `app/store.py` |
| 1.11 | Sem autenticação e sem limite de taxa, e o deploy documentado usa `--allow-unauthenticated`. | `app/main.py`, README |

### 2. Avaliação

| # | Achado |
| --- | --- |
| 2.1 | O modo `hybrid` é quase BM25 puro: o prior léxico (até 0,05) é maior que o RRF inteiro (até 0,033). O README admite, mas não há linha de BM25 sozinho nem de RRF puro para o leitor conferir. |
| 2.2 | As 50 perguntas usam o vocabulário da lei, e parte delas cita o número do artigo. Isso favorece a busca léxica e explica boa parte da diferença para o vetor. Não há conjunto parafraseado. |
| 2.3 | O piso só olha o modo `hybrid`. Uma regressão só no lado vetorial passa. |
| 2.4 | Não há recusa: pergunta fora do corpus recebe resposta e cinco citações. O grafo do LangGraph é uma linha reta de dois nós, o que não justifica a dependência. |
| 2.5 | As citações devolvidas são os cinco trechos recuperados, não os que a resposta usou. Nada confere se o `[n]` do texto existe. |
| 2.6 | A tabela do README tem uma linha "preencher". Parece trabalho inacabado. |

### 3. Testes e ferramentas

| # | Achado |
| --- | --- |
| 3.1 | Sem Postgres, os 5 testes de API e de busca são pulados. Quem clona e roda `pytest` não exercita a API. Não há como rodar a avaliação sem banco. |
| 3.2 | Nenhum teste cobre os clientes OpenAI e Gemini, o tratamento de erro da API, o reranker desligado ou o caminho de FTS acima do limite. Não há medição de cobertura. |
| 3.3 | Sem lint, formatação nem checagem de tipos, nem local nem no CI. `mypy` acusa 8 erros, um deles um `None` não tratado em `chunking.py`. |
| 3.4 | Configuração duplicada (`pytest.ini` e `pyproject.toml`), e `requirements.txt` mistura dependência de produção com `pytest`. |
| 3.5 | `Settings` aceita qualquer string em `LLM_PROVIDER`, `RETRIEVAL_MODE` e afins. O erro aparece tarde. |

### 4. Documentação e higiene

| # | Achado |
| --- | --- |
| 4.1 | Falta `LICENSE` e `CONTRIBUTING`. |
| 4.2 | O README é honesto, mas os avisos estão espalhados no meio das instruções. Faltam exemplo de saída, decisões técnicas e limitações em seções próprias. |
| 4.3 | O workflow de deploy nunca foi executado e publica uma API aberta. |

## Plano de execução

Em ordem de impacto. O que foi feito está marcado no fim deste arquivo.

1. Corrigir os bugs e os vazamentos (1.1 a 1.10).
2. Ferramentas: ruff, mypy, cobertura, Makefile, CI com lint e tipos (3.3, 3.4, 3.5, 1.8).
3. Repositório em memória com o mesmo contrato do Postgres, para testes e avaliação rodarem sem banco (3.1), e testes novos (3.2).
4. Avaliação: linhas de BM25 e de RRF puro, conjunto parafraseado, piso também no vetor, fidelidade corrigida (2.1, 2.2, 2.3, 1.5, 2.6).
5. Recusa fora do corpus com aresta condicional no grafo, e citações conferidas (2.4, 2.5).
6. Chave de API opcional e limite de taxa (1.11).
7. README reescrito com os números novos, LICENSE, CONTRIBUTING (4.1, 4.2).

## Resultado

### O que foi feito

| Achado | Situação | Como conferir |
| --- | --- | --- |
| 1.1 Porta do compose | Corrigido (`PORT: "8000"` no serviço `api`) | Revisão do arquivo. Sem Docker na máquina, não foi executado |
| 1.2 Chave do Gemini na URL | Corrigido: cabeçalho `x-goog-api-key` e `LLMError` sem detalhes | `tests/test_llm.py::test_provider_errors_never_carry_the_key` |
| 1.3 Exceção do banco no corpo da resposta | Corrigido: mensagem fixa, detalhe no log | `tests/test_api.py::test_database_failure_does_not_leak_connection_details` |
| 1.4 `innerHTML` na página | Corrigido: `textContent` | `tests/test_api.py::test_health_modes_page_and_report` |
| 1.5 Fidelidade contando o marcador | Corrigido | `tests/test_metrics.py::test_faithfulness_ignores_citation_markers` |
| 1.6 Langfuse 207 e trace síncrono | Corrigido: confere `errors` e roda em background | `tests/test_api.py::test_langfuse_trace_shape_and_partial_failure`. Não testado contra um Langfuse real |
| 1.7 Modelos padrão desligados | Sem padrão: provedor pago exige `*_MODEL` | `tests/test_llm.py::test_provider_with_key_requires_an_explicit_model` |
| 1.8 Cache do fastembed no CI | Corrigido (`/tmp/fastembed_cache`) | Revisão. O workflow ainda não rodou no GitHub |
| 1.9 Dockerfile como root | Corrigido: usuário `app`, modelo antes do código | Revisão. Não foi construído |
| 1.10 BM25 refeito a cada pergunta | Corrigido: índice em cache, invalidado por contagem e `xmin` | `tests/test_retrieval_units.py::test_postgres_notices_an_ingestion_made_by_another_process` |
| 1.11 Sem autenticação e limite | `API_KEY` opcional e limite de taxa por IP | `tests/test_api.py::test_api_key_is_required_when_configured`, `test_rate_limit_returns_429_with_retry_after` |
| 2.1 Sem linha de BM25 e de RRF | Modos `lexical` e `rrf` na avaliação | Tabela do README |
| 2.2 Sem conjunto parafraseado | 50 paráfrases | `data/eval/questions_paraphrased.json` |
| 2.3 Piso só no híbrido | Pisos para `rrf`, `vector`, `lexical` e recusa | `data/eval/thresholds.json` |
| 2.4 Sem recusa | Aresta condicional no grafo, medida com 20 perguntas fora do corpus | Seção "Recusa" do README |
| 2.5 Citações não conferidas | `[n]` inválido é removido; cada citação tem `usada` | `tests/test_api.py::test_invented_citation_is_removed_from_the_answer` |
| 2.6 Linha "preencher" | Removida | README |
| 3.1 Testes pulados sem banco | Repositório em memória: 77 testes rodam sem Postgres | `pytest` |
| 3.2 Lacunas de teste | 16 testes viraram 101. Cobertura de 95% com Postgres, 90% sem | `pytest --cov` |
| 3.3 Sem lint e tipos | ruff e mypy strict, local e no CI | `ruff check .`, `mypy` |
| 3.4 Configuração duplicada | `pytest.ini` removido; `requirements-dev.txt` separado | Arquivos |
| 3.5 `Settings` aceita qualquer string | `Literal` com normalização | `tests/test_llm.py::test_provider_name_is_normalized_and_validated` |
| 4.1 LICENSE e CONTRIBUTING | Adicionados | Arquivos |
| 4.2 README | Reescrito | README |
| 4.3 Deploy aberto | Flag trocada para `--no-allow-unauthenticated` | Workflow. Continua sem ter sido executado |

### Segunda rodada

Revisão do que a primeira rodada deixou, com o mesmo critério.

| Achado novo | Situação | Como conferir |
| --- | --- | --- |
| Títulos de seção ("SEÇÃO IV / Das Práticas Abusivas") ficavam no fim do artigo anterior e entravam no texto indexado dele | Corrigido no fatiamento. O corpus passou de 459 para 451 trechos | `tests/test_text_and_chunking.py::test_no_corpus_chunk_carries_a_section_heading` |
| Uma conexão nova com o Postgres a cada consulta | Pool de conexões (`psycopg-pool`), fechado no encerramento da API | `tests/test_retrieval_units.py::test_pool_reuses_connections_and_reopens_after_close` |
| Com o banco fora do ar, `/health` esperava o timeout de conexão | Responde 503 no tempo do pool (5 s) | `tests/test_api.py::test_unreachable_database_answers_503_within_the_pool_timeout` |
| O acerto por artigo escondia o caso "artigo certo, trecho errado" | Métrica de cobertura (`context_recall`) na avaliação | Tabelas do README |
| A diferença entre `rrf` e `hybrid` não tinha explicação | Varredura do prior: o que muda o resultado é o desempate do RRF, não o tamanho do prior | `scripts/sweep_prior.py`, seção "Sensibilidade ao prior léxico" do README |
| Nenhum log por pergunta | Uma linha com modo, recusa, similaridade e latência, sem o texto da pergunta | `tests/test_api.py::test_request_log_has_the_metrics_but_not_the_question` |
| O mock completava a resposta com frases sem relação | Frases com menos da metade da pontuação da melhor ficam de fora | `tests/test_llm.py::test_mock_answer_leaves_out_sentences_much_weaker_than_the_best` |
| O exemplo de abertura do README era um caso de falha | Trocado por um caso que funciona. A falha foi para "Limitações", com a causa | README |

Experimentos que não entraram:

- **Caminho da seção no texto indexado**: medido, piorou nos dois conjuntos. Fica como opção desligada (`CHUNK_SECTION_CONTEXT`).
- **Reranker neural** (`bge-reranker-v2-m3-int8`) e **embeddings maiores** (`paraphrase-multilingual-mpnet-base-v2`): os dois processos foram mortos por falta de memória nesta máquina (cerca de 3 GB livres). Não há número, e nada disso está no código.

Totais ao fim da segunda rodada: 113 testes (86 sem Postgres), cobertura de 95% com Postgres e 91% sem, ruff e mypy strict sem apontamentos.

### O que a avaliação nova mostrou

- O número publicado antes (0,940 de hit@5 no modo `hybrid`) se reproduz, mas depende do vocabulário das perguntas. Nas paráfrases, o mesmo modo fica em 0,540 (0,520 antes da correção dos títulos de seção).
- O RRF puro empata com o `hybrid` em Hit@5 no conjunto original e ganha no parafraseado (0,640 contra 0,540, com o corpus de 451 trechos). O padrão passou de `hybrid` para `rrf`.
- O reranker lexical piora o resultado nos dois conjuntos.
- O HNSW com `ef_search` padrão errou o vizinho mais próximo em uma pergunta de um corpus de 459 trechos. O valor subiu para 200.

### Pendências

- Dockerfile, compose e os dois workflows foram revisados, não executados (máquina sem Docker, e nada foi enviado ao GitHub).
- Nenhuma chamada real a OpenAI, Gemini ou Langfuse. Os clientes só têm teste com transporte simulado.
- O limiar de recusa e a troca do modo padrão foram decididos nos mesmos dados em que são reportados. Falta um conjunto de validação.
- O ambiente em que a auditoria rodou tinha uma `GEMINI_API_KEY` exportada. Ela não foi usada, não foi gravada em arquivo e os testes passaram a ignorar chaves do ambiente.
