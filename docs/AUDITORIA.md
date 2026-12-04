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

Preenchido ao final do trabalho, na seção abaixo.
