PYTHON ?= .venv/bin/python

.PHONY: help install lint format typecheck test check ingest eval eval-local api demo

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

api:  ## API em http://127.0.0.1:8000 usando o Postgres de DATABASE_URL
	$(PYTHON) -m uvicorn app.main:app --host 127.0.0.1 --port 8000

demo:  ## API sem banco e sem chave: corpus em memória e LLM mock
	STORE_PROVIDER=memory LLM_PROVIDER=mock $(PYTHON) -m uvicorn app.main:app --host 127.0.0.1 --port 8000
