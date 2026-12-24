"""Demonstração em um comando: sobe a API, faz duas perguntas, mostra as respostas e confere o resultado.

Sem argumentos, sobe a API em memória com o LLM mock (sem banco e sem chave),
numa porta livre, e a derruba no fim. Com `--url`, usa uma API que já está no
ar, como a do docker compose. Também serve de smoke test: termina com código 1
se a pergunta do corpus não citar o artigo esperado ou se a pergunta fora do
corpus não for recusada.

    python scripts/demo.py                              # sobe e derruba a API sozinho
    python scripts/demo.py --url http://127.0.0.1:8000  # contra o docker compose

Só usa a biblioteca padrão, para rodar também fora do .venv.
"""

from __future__ import annotations

import argparse
import json
import os
import socket
import subprocess
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Case:
    question: str
    refused: bool
    expected_chunk_prefix: str | None = None


CASES = (
    Case(
        "Qual é o prazo de arrependimento do CDC quando a compra ocorre fora do estabelecimento comercial?",
        refused=False,
        expected_chunk_prefix="cdc-art-49",
    ),
    Case("Como faço um bolo de cenoura com cobertura de chocolate?", refused=True),
)


def request(url: str, payload: dict[str, Any] | None = None, api_key: str = "", timeout: float = 60) -> Any:
    headers = {"content-type": "application/json"}
    if api_key:
        headers["X-API-Key"] = api_key
    data = None if payload is None else json.dumps(payload).encode("utf-8")
    if not url.startswith(("http://", "https://")):
        raise ValueError(f"URL sem http(s): {url}")
    req = urllib.request.Request(url, data=data, headers=headers, method="GET" if data is None else "POST")  # noqa: S310
    with urllib.request.urlopen(req, timeout=timeout) as response:  # noqa: S310 - esquema conferido acima
        return json.loads(response.read().decode("utf-8"))


def wait_until_ready(base_url: str, timeout: float, process: subprocess.Popen[bytes] | None = None) -> dict[str, Any]:
    """Espera /health responder com o corpus carregado. Em memória, a subida gera os embeddings."""

    deadline = time.monotonic() + timeout
    last_error = "sem resposta"
    while time.monotonic() < deadline:
        if process is not None and process.poll() is not None:
            raise SystemExit(f"A API terminou antes de ficar pronta (código {process.returncode}).")
        try:
            health: dict[str, Any] = request(f"{base_url}/health", timeout=5)
            if health.get("status") == "ok" and health.get("trechos", 0) > 0:
                return health
            last_error = f"health: {health}"
        except (urllib.error.URLError, ConnectionError, TimeoutError, json.JSONDecodeError) as error:
            last_error = str(error)
        time.sleep(2)
    raise SystemExit(f"A API em {base_url} não ficou pronta em {timeout:.0f} s ({last_error}).")


def check(case: Case, answer: dict[str, Any]) -> list[str]:
    """O que deu errado na resposta, se algo deu. Lista vazia é sucesso."""

    problems = []
    if bool(answer.get("recusada")) != case.refused:
        problems.append(f"esperava recusada={case.refused}, veio {answer.get('recusada')}")
    if case.expected_chunk_prefix:
        chunks = [citation["chunk_id"] for citation in answer.get("citacoes", [])]
        if not any(chunk.startswith(case.expected_chunk_prefix) for chunk in chunks):
            problems.append(f"nenhuma citação de {case.expected_chunk_prefix}: {chunks}")
        if "[1]" not in answer.get("resposta", ""):
            problems.append("a resposta não cita o trecho [1]")
    if case.refused and answer.get("citacoes"):
        problems.append("pergunta recusada não deveria trazer citações")
    return problems


def show(case: Case, answer: dict[str, Any]) -> None:
    print(f"\n> {case.question}")
    print(
        f"  modo: {answer.get('modo')}  recusada: {answer.get('recusada')}  "
        f"similaridade máxima: {answer.get('similaridade_maxima')}  LLM: {answer.get('provedor_llm')}"
    )
    print(f"  resposta: {answer.get('resposta', '')[:400]}")
    for citation in answer.get("citacoes", []):
        mark = "*" if citation.get("usada") else " "
        print(
            f"  {mark}[{citation['indice']}] {citation['lei']} {citation['artigo']} ({citation['chunk_id']}, score {citation['score']})"
        )


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def start_api(port: int) -> subprocess.Popen[bytes]:
    env = {
        **os.environ,
        "STORE_PROVIDER": "memory",
        "LLM_PROVIDER": "mock",
        "API_KEY": "",
        "RATE_LIMIT_PER_MINUTE": "0",
    }
    command = [sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(port)]
    print(f"Subindo a API em memória, com LLM mock, na porta {port}. A primeira vez baixa o modelo (cerca de 240 MB).")
    return subprocess.Popen(command, cwd=ROOT, env=env)  # noqa: S603 - comando fixo, sem entrada do usuário


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", help="API já no ar; sem ela, o script sobe uma em memória")
    parser.add_argument("--timeout", type=float, default=300, help="segundos para a API ficar pronta")
    parser.add_argument("--api-key", default=os.environ.get("DEMO_API_KEY", ""), help="valor de X-API-Key, se exigido")
    args = parser.parse_args()

    process = None
    base_url = (args.url or "").rstrip("/")
    if not base_url:
        port = free_port()
        base_url = f"http://127.0.0.1:{port}"
        process = start_api(port)
    try:
        health = wait_until_ready(base_url, args.timeout, process)
        print(f"API pronta em {base_url}: armazenamento {health['armazenamento']}, {health['trechos']} trechos.")
        failures = []
        for case in CASES:
            answer = request(f"{base_url}/perguntar", {"pergunta": case.question}, api_key=args.api_key)
            show(case, answer)
            failures += [f"{case.question[:50]}...: {problem}" for problem in check(case, answer)]
    finally:
        if process is not None:
            process.terminate()
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
    if failures:
        print("\nA demonstração falhou:")
        for failure in failures:
            print(f" - {failure}")
        raise SystemExit(1)
    print("\nDemonstração concluída: a resposta cita o artigo esperado e a pergunta fora do corpus foi recusada.")


if __name__ == "__main__":
    main()
