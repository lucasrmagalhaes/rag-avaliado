"""Métricas da avaliação. Todas lexicais ou de posição: nenhuma chama um LLM juiz."""

import math
from collections.abc import Sequence
from typing import Any

from app.citations import strip_markers
from app.textutil import split_sentences, tokens


def token_f1(left: str, right: str) -> float:
    left_tokens = set(tokens(left))
    right_tokens = set(tokens(right))
    if not left_tokens or not right_tokens:
        return 0.0
    overlap = len(left_tokens & right_tokens)
    if overlap == 0:
        return 0.0
    precision = overlap / len(left_tokens)
    recall = overlap / len(right_tokens)
    return 2 * precision * recall / (precision + recall)


def token_recall(answer: str, source: str) -> float:
    answer_tokens = set(tokens(answer))
    if not answer_tokens:
        return 0.0
    return len(answer_tokens & set(tokens(source))) / len(answer_tokens)


def context_recall(expected_answer: str, contexts: Sequence[str]) -> float:
    """Fração dos termos da resposta do gabarito que aparece nos trechos recuperados, juntos.

    Complementa o acerto por artigo: um artigo longo vira vários trechos, e
    recuperar o artigo certo não garante recuperar o trecho que responde.
    """

    return token_recall(expected_answer, "\n".join(contexts))


def faithfulness(answer: str, contexts: Sequence[str]) -> float:
    """Fidelidade lexical: média, por frase, da fração dos termos que aparece em algum trecho.

    Os marcadores de citação saem antes da conta, e frase sem termo (só
    pontuação ou stopword) não entra na média.
    """

    if not contexts:
        return 0.0
    sentences = [sentence for sentence in split_sentences(strip_markers(answer)) if tokens(sentence)]
    if not sentences:
        return 0.0
    scores = [max(token_recall(sentence, context) for context in contexts) for sentence in sentences]
    return sum(scores) / len(scores)


def retrieval_at_k(expected_articles: Sequence[str], retrieved_keys: Sequence[str], k: int) -> dict[str, Any]:
    """Compara artigos esperados com os artigos recuperados, sem repetição, nos k primeiros."""

    top = list(dict.fromkeys(retrieved_keys))[:k]
    expected = list(dict.fromkeys(expected_articles))
    found = [item for item in expected if item in top]
    rank = next((index for index, item in enumerate(top, start=1) if item in expected), None)
    return {
        "hit": 1 if found else 0,
        "recall": (len(found) / len(expected)) if expected else 0.0,
        "mrr": 0.0 if rank is None else 1.0 / rank,
        "rank": rank,
    }


def percentile(values: Sequence[float], fraction: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    index = min(len(ordered) - 1, max(0, math.ceil(fraction * len(ordered)) - 1))
    return ordered[index]


def wilson_interval(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """Intervalo de Wilson (95% por padrão) para uma proporção. Com n = 50 ele é largo, e é bom ver isso."""

    if n == 0:
        return 0.0, 0.0
    p = successes / n
    denominator = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denominator
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denominator
    return max(0.0, center - margin), min(1.0, center + margin)


def aggregate(rows: Sequence[dict[str, Any]]) -> dict[str, Any]:
    if not rows:
        raise ValueError("A avaliação não tem perguntas.")

    def mean(values: Sequence[float]) -> float:
        return sum(values) / len(values) if values else 0.0

    hits = sum(row["hit"] for row in rows)
    answered = [row for row in rows if not row.get("refused")]
    low, high = wilson_interval(hits, len(rows))
    return {
        "n": len(rows),
        "hit_rate": hits / len(rows),
        "hit_rate_ci95": [round(low, 4), round(high, 4)],
        "recall": mean([row["recall"] for row in rows]),
        "mrr": mean([row["mrr"] for row in rows]),
        "context_recall": mean([row["context_recall"] for row in rows]),
        "refused": len(rows) - len(answered),
        # Fidelidade e relevância só fazem sentido onde houve resposta.
        "faithfulness": mean([row["faithfulness"] for row in answered]),
        "answer_relevancy": mean([row["relevancy"] for row in answered]),
        "latency_ms_p50": percentile([row["latency_ms"] for row in rows], 0.50),
        "latency_ms_p95": percentile([row["latency_ms"] for row in rows], 0.95),
    }


def quality_failures(report: dict[str, Any], thresholds: dict[str, Any]) -> list[str]:
    """Lista os pisos de `thresholds` que o relatório não atingiu. Lista vazia é aprovação."""

    failures: list[str] = []
    for gate in thresholds.get("gates", []):
        dataset, mode = gate["dataset"], gate["mode"]
        try:
            metrics = report["datasets"][dataset]["modes"][mode]
        except KeyError:
            failures.append(f"{dataset}/{mode}: ausente do relatório")
            continue
        for name, floor in gate.items():
            if not name.startswith("min_"):
                continue
            actual = float(metrics[name.removeprefix("min_")])
            if actual + 1e-9 < float(floor):
                failures.append(
                    f"{dataset}/{mode}: {name.removeprefix('min_')}={actual:.4f} abaixo de {float(floor):.4f}"
                )
    refusal_gate = thresholds.get("refusal") or {}
    refusal = report.get("refusal") or {}
    for name, limit in refusal_gate.items():
        key = name.removeprefix("min_").removeprefix("max_")
        if key not in refusal:
            failures.append(f"recusa: {key} ausente do relatório")
            continue
        actual = float(refusal[key])
        if name.startswith("min_") and actual + 1e-9 < float(limit):
            failures.append(f"recusa: {key}={actual:.4f} abaixo de {float(limit):.4f}")
        if name.startswith("max_") and actual - 1e-9 > float(limit):
            failures.append(f"recusa: {key}={actual:.4f} acima de {float(limit):.4f}")
    return failures
