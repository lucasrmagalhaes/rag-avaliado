# Como contribuir

## Preparar o ambiente

```bash
make install        # cria .venv e instala requirements-dev.txt
make check          # ruff, mypy e testes com cobertura
```

Os testes não precisam de banco nem de chave. Os que exercitam o Postgres rodam também em memória, e a versão Postgres é pulada quando `TEST_DATABASE_URL` não responde. Para rodar tudo:

```bash
docker compose up -d db
docker compose exec db createdb -U rag rag_test
TEST_DATABASE_URL=postgresql://rag:rag@127.0.0.1:5432/rag_test make test
```

## Antes de abrir um pull request

1. `make check` passa.
2. Se a mudança toca a busca, o fatiamento ou os embeddings, rode `make eval-local` (ou `make eval` com Postgres) e diga no pull request como os números mudaram.
3. Se os números mudaram, rode `make eval-mock` e versione `reports/eval_mock.*`. O CI compara uma execução nova com esse relatório e falha se ele ficou para trás. Os badges do README saem dele, e `tests/test_docs.py` confere se batem.
4. Não baixe um piso em `data/eval/thresholds.json` para fazer o CI passar. Se o piso precisa mudar, explique o motivo.
5. Número novo no README (e no README.en.md, que é a tradução) só entra se vier de `scripts/evaluate.py`, junto com o relatório da mesma execução.

## Convenções

- Commits em português, no formato Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `refactor:`, `chore:`).
- Código e nomes em inglês. Comentários, mensagens de erro e documentação em português.
- Nenhuma chave, `.env` ou dado pessoal no repositório. O `.env.example` só leva nomes de variável.
- Teste que precisa de LLM usa `MockLLM` ou `httpx.MockTransport`. Nenhum teste chama API paga.
