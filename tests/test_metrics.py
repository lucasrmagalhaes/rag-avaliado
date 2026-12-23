import json
from pathlib import Path

import pytest

from app.metrics import (
    aggregate,
    context_recall,
    faithfulness,
    percentile,
    quality_failures,
    retrieval_at_k,
    token_f1,
    wilson_interval,
)

ROOT = Path(__file__).resolve().parents[1]


def test_retrieval_at_k_counts_articles_not_chunks():
    # Dois trechos do mesmo artigo ocupam uma posição só.
    scored = retrieval_at_k(["lgpd-art-5"], ["lgpd-art-7", "lgpd-art-7", "lgpd-art-5"], k=5)
    assert scored == {"hit": 1, "recall": 1.0, "mrr": 0.5, "rank": 2}


def test_retrieval_at_k_respects_k_and_partial_recall():
    assert retrieval_at_k(["a"], ["x", "y", "a"], k=2) == {"hit": 0, "recall": 0.0, "mrr": 0.0, "rank": None}
    assert retrieval_at_k(["a", "b"], ["b", "x"], k=5)["recall"] == 0.5
    assert retrieval_at_k([], ["x"], k=5)["recall"] == 0.0


def test_faithfulness_ignores_citation_markers():
    context = "A multa simples é de até 2% do faturamento. O prazo é de trinta dias."
    answer = "A multa simples é de até 2% do faturamento. [1] O prazo é de trinta dias. [1]"
    assert faithfulness(answer, [context]) == 1.0


def test_faithfulness_drops_when_a_sentence_is_not_in_the_context():
    context = "A multa simples é de até 2% do faturamento."
    answer = "A multa simples é de até 2% do faturamento. [1] Reincidentes vão para a prisão perpétua. [1]"
    assert faithfulness(answer, [context]) == pytest.approx(0.5)
    assert faithfulness(answer, []) == 0.0
    assert faithfulness("[1]", [context]) == 0.0


def test_context_recall_looks_at_all_contexts_together():
    expected = "Sete dias, a contar do recebimento do produto."
    contexts = ["O consumidor pode desistir no prazo de sete dias.", "A contar do recebimento do produto ou serviço."]
    assert context_recall(expected, contexts) == 1.0
    assert context_recall(expected, contexts[:1]) == pytest.approx(2 / 5)
    assert context_recall(expected, []) == 0.0


def test_token_f1():
    assert token_f1("multa de 2% do faturamento", "multa de 2% do faturamento") == 1.0
    assert token_f1("multa", "férias") == 0.0
    assert token_f1("", "férias") == 0.0
    assert token_f1("multa simples", "multa") == pytest.approx(2 / 3)


def test_percentile_and_wilson_interval():
    assert percentile([], 0.5) == 0.0
    assert percentile([5.0, 1.0, 3.0], 0.5) == 3.0
    assert percentile([5.0, 1.0, 3.0], 0.95) == 5.0
    low, high = wilson_interval(47, 50)
    assert 0.83 < low < 0.85
    assert 0.97 < high < 0.99
    assert wilson_interval(0, 0) == (0.0, 0.0)


def _row(hit: int, refused: bool = False, faith: float = 1.0) -> dict:
    return {
        "hit": hit,
        "recall": float(hit),
        "mrr": float(hit),
        "context_recall": 0.5,
        "refused": refused,
        "faithfulness": faith,
        "relevancy": 0.5,
        "latency_ms": 10.0,
    }


def test_aggregate_leaves_refused_answers_out_of_the_answer_metrics():
    summary = aggregate([_row(1), _row(0, refused=True, faith=0.0)])
    assert summary["n"] == 2
    assert summary["hit_rate"] == 0.5
    assert summary["refused"] == 1
    assert summary["faithfulness"] == 1.0
    with pytest.raises(ValueError, match="perguntas"):
        aggregate([])


def test_gate_reports_each_floor_that_fails():
    report = {
        "datasets": {"original": {"modes": {"rrf": {"hit_rate": 0.9, "mrr": 0.5}}}},
        "refusal": {"refusal_rate_sem_relacao": 1.0, "false_refusal_rate_original": 0.1},
    }
    thresholds = {
        "gates": [
            {"dataset": "original", "mode": "rrf", "min_hit_rate": 0.8, "min_mrr": 0.7},
            {"dataset": "original", "mode": "vector", "min_hit_rate": 0.5},
        ],
        "refusal": {
            "min_refusal_rate_sem_relacao": 0.9,
            "max_false_refusal_rate_original": 0.02,
            "min_inexistente": 0.5,
        },
    }
    failures = quality_failures(report, thresholds)
    assert failures == [
        "original/rrf: mrr=0.5000 abaixo de 0.7000",
        "original/vector: ausente do relatório",
        "recusa: false_refusal_rate_original=0.1000 acima de 0.0200",
        "recusa: inexistente ausente do relatório",
    ]


def test_committed_report_meets_the_committed_thresholds():
    """O relatório versionado é o que o README cita. Ele precisa passar nos pisos versionados."""

    report = json.loads((ROOT / "reports" / "eval_latest.json").read_text(encoding="utf-8"))
    thresholds = json.loads((ROOT / "data" / "eval" / "thresholds.json").read_text(encoding="utf-8"))
    assert report["llm_effective"] == "mock"
    assert report["cost"]["billed"] is None
    assert report["cost"]["paid_llm_calls"] == 0
    assert report["k"] == thresholds["k"]
    assert set(report["datasets"]) == {"original", "parafraseado"}
    for dataset in report["datasets"].values():
        assert dataset["n_questions"] >= 50
        assert set(dataset["modes"]) == {"vector", "lexical", "rrf", "hybrid", "hybrid_rerank"}
    assert quality_failures(report, thresholds) == []
