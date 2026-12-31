"""Escolhe a margem da recusa por tema (`REFUSAL_MIN_TOPIC_MARGIN`).

Só lê data/eval/recusa_ajuste.json. A nota final sai de scripts/evaluate.py, com
data/eval/recusa_teste.json, que este script não abre.

    STORE_PROVIDER=memory python scripts/tune_refusal.py

A regra foi fixada antes de medir o teste: média menos 2,33 desvios das
perguntas de dentro do corpus (cerca de 1% de recusa indevida se a distribuição
for normal), arredondada para baixo em centésimos. Não grava nada.
"""

from __future__ import annotations

import math
import sys
from pathlib import Path
from statistics import fmean, pstdev

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.retrieve import search  # noqa: E402
from app.runtime import Runtime, get_runtime  # noqa: E402
from app.scope import TopicScope  # noqa: E402
from scripts.evaluate import EVAL_DIR, load_json  # noqa: E402

TUNING_PATH = EVAL_DIR / "recusa_ajuste.json"
DEVIATIONS = 2.33


def measure(runtime: Runtime) -> list[tuple[str, float, float]]:
    """(grupo, similaridade, margem) de cada pergunta do conjunto de ajuste."""

    scope = TopicScope(runtime.embedder)
    rows = []
    for item in load_json(TUNING_PATH):
        result = search(runtime.store, runtime.embedder, item["question"], "vector", runtime.settings)
        assert result.top_similarity is not None  # noqa: S101
        assert result.query_vector is not None  # noqa: S101
        rows.append((item["kind"], result.top_similarity, scope.margin(result.query_vector, result.top_similarity)))
    return rows


def choose_margin(inside: list[float]) -> float:
    return math.floor((fmean(inside) - DEVIATIONS * pstdev(inside)) * 100) / 100


def main() -> None:
    runtime = get_runtime()
    runtime.store.migrate()
    runtime.ensure_corpus()
    rows = measure(runtime)
    margin = choose_margin([value for kind, _, value in rows if kind == "dentro"])
    floor = runtime.settings.refusal_min_similarity
    print(f"margem escolhida: {margin:.2f} (em uso: {runtime.settings.refusal_min_topic_margin:.2f})")
    for kind in ("sem_relacao", "juridica_fora", "dentro"):
        group = [row for row in rows if row[0] == kind]
        before = sum(similarity < floor for _, similarity, _ in group)
        after = sum(similarity < floor or value < margin for _, similarity, value in group)
        print(f"  {kind:<14} {len(group):>3} perguntas  só limiar: {before:>2} recusadas  com tema: {after:>2}")


if __name__ == "__main__":
    main()
