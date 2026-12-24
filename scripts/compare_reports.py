"""Confere se um relatório recém-gerado reproduz o relatório versionado.

O CI roda a avaliação em memória, sem banco e sem chave, e compara o resultado
com `reports/eval_mock.json`. Se alguém mudar código, dados ou dependências e
não regenerar o relatório, o CI falha e mostra o que mudou.

Os embeddings são calculados em ponto flutuante, e outra CPU pode trocar a
ordem de dois trechos quase empatados. Por isso há tolerância: no máximo
`--max-hit-diff` perguntas de diferença por conjunto e modo, e `--max-mrr-diff`
no MRR. Latência e data não são comparadas.

    python scripts/compare_reports.py reports/eval_mock.json reports/tmp/eval_mock.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def differences(
    reference: dict[str, Any], candidate: dict[str, Any], max_hit_diff: int, max_mrr_diff: float
) -> list[str]:
    """Lista o que passa da tolerância. Lista vazia quer dizer que o relatório foi reproduzido."""

    problems = [
        f"{field}: {reference.get(field)!r} no versionado, {candidate.get(field)!r} no novo"
        for field in ("k", "n_chunks", "embedding_model", "llm_effective")
        if reference.get(field) != candidate.get(field)
    ]
    if set(reference["datasets"]) != set(candidate["datasets"]):
        problems.append(f"conjuntos: {sorted(reference['datasets'])} contra {sorted(candidate['datasets'])}")
        return problems
    for name, dataset in reference["datasets"].items():
        other = candidate["datasets"][name]
        if dataset["n_questions"] != other["n_questions"]:
            problems.append(f"{name}: {dataset['n_questions']} perguntas contra {other['n_questions']}")
            continue
        for mode, metrics in dataset["modes"].items():
            new = other["modes"].get(mode)
            if new is None:
                problems.append(f"{name}/{mode}: ausente do relatório novo")
                continue
            hits, new_hits = round(metrics["hit_rate"] * metrics["n"]), round(new["hit_rate"] * new["n"])
            if abs(hits - new_hits) > max_hit_diff:
                problems.append(f"{name}/{mode}: {hits} acertos no versionado, {new_hits} no novo")
            if abs(metrics["mrr"] - new["mrr"]) > max_mrr_diff + 1e-9:
                problems.append(f"{name}/{mode}: MRR {metrics['mrr']:.4f} no versionado, {new['mrr']:.4f} no novo")
    for key, value in reference["refusal"].items():
        if "rate" in key and abs(float(value) - float(candidate["refusal"].get(key, -1))) > 1e-9:
            problems.append(f"recusa/{key}: {value} no versionado, {candidate['refusal'].get(key)} no novo")
    return problems


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("reference", type=Path, help="relatório versionado")
    parser.add_argument("candidate", type=Path, help="relatório recém-gerado")
    parser.add_argument("--max-hit-diff", type=int, default=1, help="perguntas de diferença toleradas por modo")
    parser.add_argument("--max-mrr-diff", type=float, default=0.02)
    args = parser.parse_args()
    problems = differences(load(args.reference), load(args.candidate), args.max_hit_diff, args.max_mrr_diff)
    if problems:
        print(f"{args.candidate} não reproduz {args.reference}:")
        for problem in problems:
            print(f" - {problem}")
        print("Se a mudança é intencional, regenere o relatório versionado (make eval-mock) e os textos que o citam.")
        raise SystemExit(1)
    print(f"{args.candidate} reproduz {args.reference} dentro da tolerância.")


if __name__ == "__main__":
    main()
