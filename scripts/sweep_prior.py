"""Sensibilidade da busca híbrida ao peso do prior léxico (`LEXICAL_PRIOR_ALPHA`).

alpha = 0 é o RRF puro. O RRF de duas listas com k = 60 vale no máximo 2/61
(cerca de 0,033), então um alpha acima disso deixa o BM25 decidir a ordem.

    STORE_PROVIDER=memory python scripts/sweep_prior.py

Só imprime a tabela. Não grava relatório nem confere pisos.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.metrics import context_recall, retrieval_at_k  # noqa: E402
from app.retrieve import search  # noqa: E402
from app.runtime import get_runtime  # noqa: E402
from scripts.evaluate import DATASETS, load_json  # noqa: E402

ALPHAS = (0.0, 0.002, 0.005, 0.01, 1 / 61, 0.03, 0.05, 0.1)


def sweep(alphas: tuple[float, ...] = ALPHAS) -> list[dict[str, Any]]:
    runtime = get_runtime()
    runtime.store.migrate()
    runtime.ensure_corpus()
    k = runtime.settings.top_k
    questions = {name: load_json(path) for name, path in DATASETS.items()}
    table = []
    for alpha in alphas:
        settings = runtime.settings.model_copy(update={"lexical_prior_alpha": alpha, "refusal_min_similarity": 0.0})
        line: dict[str, Any] = {"alpha": alpha}
        for name, items in questions.items():
            hits = mrr = ctx = 0.0
            for item in items:
                found = search(runtime.store, runtime.embedder, item["question"], "hybrid", settings).hits
                scored = retrieval_at_k(item["expected_articles"], [hit["article_key"] for hit in found], k)
                hits += scored["hit"]
                mrr += scored["mrr"]
                ctx += context_recall(item["expected_answer"], [hit["content"] for hit in found])
            line[name] = {"hit_rate": hits / len(items), "mrr": mrr / len(items), "context_recall": ctx / len(items)}
        table.append(line)
    return table


def main() -> None:
    print(f"{'alpha':>7}  " + "  ".join(f"{name:^25}" for name in DATASETS))
    print(f"{'':>7}  " + "  ".join(f"{'hit@5':>7} {'MRR':>7} {'ctx':>7}  " for _ in DATASETS))
    for line in sweep():
        cells = "  ".join(
            f"{line[name]['hit_rate']:>7.3f} {line[name]['mrr']:>7.3f} {line[name]['context_recall']:>7.3f}  "
            for name in DATASETS
        )
        print(f"{line['alpha']:>7.4f}  {cells}")


if __name__ == "__main__":
    main()
