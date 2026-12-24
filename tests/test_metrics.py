import json
from pathlib import Path

import pytest

from app.metrics import (
    aggregate,
    bootstrap_mean_interval,
    classify_miss,
    context_recall,
    faithfulness,
    mcnemar_exact,
    paired_comparison,
    percentile,
    quality_failures,
    retrieval_at_k,
    slice_summary,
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


def test_bootstrap_interval_is_reproducible_and_contains_the_mean():
    values = [1.0, 0.5, 0.0, 1.0, 0.25, 0.0, 1.0, 0.333]
    low, high = bootstrap_mean_interval(values)
    assert low <= sum(values) / len(values) <= high
    assert bootstrap_mean_interval(values) == (low, high)
    assert bootstrap_mean_interval([1.0] * 10) == (1.0, 1.0)
    assert bootstrap_mean_interval([]) == (0.0, 0.0)


def test_mcnemar_exact_matches_the_binomial():
    assert mcnemar_exact(0, 0) == 1.0
    assert mcnemar_exact(5, 5) == 1.0
    # 12 a 0: 2 * 0,5^12
    assert mcnemar_exact(12, 0) == pytest.approx(2 / 4096)
    # 10 a 2: 2 * (1 + 12 + 66) / 4096
    assert mcnemar_exact(10, 2) == pytest.approx(2 * 79 / 4096)
    assert mcnemar_exact(2, 10) == mcnemar_exact(10, 2)


def test_paired_comparison_counts_only_discordant_questions():
    a = [{"id": "x", "hit": 1}, {"id": "y", "hit": 1}, {"id": "z", "hit": 0}, {"id": "w", "hit": 0}]
    b = [{"id": "x", "hit": 1}, {"id": "y", "hit": 0}, {"id": "z", "hit": 1}, {"id": "w", "hit": 0}]
    result = paired_comparison(a, b)
    assert result["only_a_ids"] == ["y"]
    assert result["only_b_ids"] == ["z"]
    assert result["p_value_mcnemar"] == 1.0


def test_slice_summary_groups_and_skips_none():
    rows = [{"hit": 1, "mrr": 1.0, "g": "a"}, {"hit": 0, "mrr": 0.0, "g": "a"}, {"hit": 1, "mrr": 0.5, "g": None}]
    summary = slice_summary(rows, lambda row: row["g"])
    assert list(summary) == ["a"]
    assert summary["a"]["n"] == 2
    assert summary["a"]["hits"] == 1
    assert summary["a"]["mrr"] == 0.5


def test_classify_miss_separates_wrong_law_from_wrong_article():
    assert classify_miss(["lgpd-art-5"], ["lgpd-art-7", "cdc-art-2"]) == "norma_certa_artigo_errado"
    assert classify_miss(["cf-art-5"], ["lgpd-art-17", "mci-art-10"]) == "norma_errada"


@pytest.mark.parametrize("name", ["eval_latest.json", "eval_mock.json"])
def test_committed_report_meets_the_committed_thresholds(name):
    """Os relatórios versionados são os que o README cita. Eles precisam passar nos pisos versionados."""

    report = json.loads((ROOT / "reports" / name).read_text(encoding="utf-8"))
    thresholds = json.loads((ROOT / "data" / "eval" / "thresholds.json").read_text(encoding="utf-8"))
    assert report["llm_effective"] == "mock"
    assert report["cost"]["billed"] is None
    assert report["cost"]["paid_llm_calls"] == 0
    assert report["k"] == thresholds["k"]
    assert set(report["datasets"]) == {"original", "parafraseado", "novas"}
    minimum = {"original": 50, "parafraseado": 50, "novas": 30}
    for name, dataset in report["datasets"].items():
        assert dataset["n_questions"] >= minimum[name], name
        assert set(dataset["modes"]) == {"vector", "lexical", "rrf", "hybrid", "hybrid_rerank"}
    assert quality_failures(report, thresholds) == []


def test_memory_and_postgres_reports_agree_on_hits_and_refusal():
    """A execução sem banco reproduz a de referência no Postgres: mesmas taxas de acerto e de recusa."""

    postgres = json.loads((ROOT / "reports" / "eval_latest.json").read_text(encoding="utf-8"))
    memory = json.loads((ROOT / "reports" / "eval_mock.json").read_text(encoding="utf-8"))
    assert postgres["store"] == "postgres"
    assert memory["store"] == "memory"
    for name, dataset in postgres["datasets"].items():
        for mode, metrics in dataset["modes"].items():
            assert memory["datasets"][name]["modes"][mode]["hit_rate"] == metrics["hit_rate"], (name, mode)
    assert {key: value for key, value in postgres["refusal"].items() if "rate" in key} == {
        key: value for key, value in memory["refusal"].items() if "rate" in key
    }
