PYTHON ?= .venv/bin/python

.PHONY: help install lint format typecheck test check ingest eval eval-local eval-mock eval-check api demo demo-server demo-docker

help:  ## lista os alvos
	@grep -E '^[a-z-]+:.*##' $(MAKEFILE_LIST) | awk -F ':.*## ' '{printf "  %-12s %s\n", $$1, $$2}'

install:  ## cria .venv e instala dependências de execução e de desenvolvimento
	python3 -m venv .venv
	$(PYTHON) -m pip install -r requirements-dev.txt

lint:  ## ruff (regras e formatação)
	$(PYTHON) -m ruff check .
	$(PYTHON) -m ruff format --check .

format:  ## aplica a formatação e os consertos automáticos
	$(PYTHON) -m ruff check --fix .
	$(PYTHON) -m ruff format .

typecheck:  ## mypy em modo strict
	$(PYTHON) -m mypy

test:  ## testes com cobertura (os de Postgres são pulados sem TEST_DATABASE_URL)
	$(PYTHON) -m pytest --cov

check: lint typecheck test  ## o mesmo que o CI roda antes da avaliação

ingest:  ## grava o corpus no Postgres de DATABASE_URL
	$(PYTHON) scripts/ingest.py

eval:  ## avaliação contra o Postgres de DATABASE_URL, com os pisos de qualidade
	$(PYTHON) scripts/evaluate.py

eval-local:  ## avaliação sem banco (corpus em memória); não sobrescreve o relatório versionado
	STORE_PROVIDER=memory LLM_PROVIDER=mock $(PYTHON) scripts/evaluate.py --report reports/tmp/eval_memory.json

eval-mock:  ## regenera o relatório versionado sem banco e sem chave (reports/eval_mock.*)
	STORE_PROVIDER=memory LLM_PROVIDER=mock $(PYTHON) scripts/evaluate.py --report reports/eval_mock.json

eval-check:  ## roda a avaliação sem banco e confere se ela reproduz reports/eval_mock.json, como o CI
	STORE_PROVIDER=memory LLM_PROVIDER=mock $(PYTHON) scripts/evaluate.py --report reports/tmp/eval_mock.json
	$(PYTHON) scripts/compare_reports.py reports/eval_mock.json reports/tmp/eval_mock.json

api:  ## API em http://127.0.0.1:8000 usando o Postgres de DATABASE_URL
	$(PYTHON) -m uvicorn app.main:app --host 127.0.0.1 --port 8000

demo:  ## um comando: sobe a API sem banco e sem chave, faz duas perguntas, confere e derruba
	$(PYTHON) scripts/demo.py

demo-server:  ## deixa a API no ar sem banco e sem chave (corpus em memória e LLM mock), na porta 8000
	STORE_PROVIDER=memory LLM_PROVIDER=mock $(PYTHON) -m uvicorn app.main:app --host 127.0.0.1 --port 8000

demo-docker:  ## sobe Postgres e API pelo docker compose e roda a demo contra eles (deixa no ar)
	docker compose up --build --detach --wait --wait-timeout 600
	python3 scripts/demo.py --url http://127.0.0.1:8000
