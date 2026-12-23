import json
import sys
from pathlib import Path

import pytest

from tests.conftest import build_runtime

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import evaluate  # noqa: E402
import ingest  # noqa: E402
import sweep_prior  # noqa: E402


@pytest.fixture
def memory_runtime(monkeypatch):
    """Runtime em memória com embedding de hash: a avaliação inteira roda em menos de um segundo."""

    runtime = build_runtime(store_provider="memory", refusal_min_similarity=0.05)
    monkeypatch.setattr(evaluate, "get_runtime", lambda: runtime)
    return runtime


def test_evaluate_writes_report_and_rows(memory_runtime, tmp_path, monkeypatch, capsys):
    report_path = tmp_path / "eval.json"
    monkeypatch.setattr(sys, "argv", ["evaluate.py", "--report", str(report_path), "--skip-gate"])
    evaluate.main()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["store"] == "memory"
    assert report["embedding_model"] == "hash"
    assert report["n_chunks"] > 200
    assert report["cost"]["paid_llm_calls"] == 0
    for name in ("original", "parafraseado"):
        dataset = report["datasets"][name]
        assert dataset["n_questions"] == 50
        assert set(dataset["modes"]) == set(evaluate.MODES)
        assert dataset["modes"]["lexical"]["n"] == 50
        low, high = dataset["modes"]["lexical"]["hit_rate_ci95"]
        assert low <= dataset["modes"]["lexical"]["hit_rate"] <= high
    subsets = report["datasets"]["original"]["by_subset"]["lexical"]
    assert subsets["cita_artigo"]["n"] + subsets["nao_cita_artigo"]["n"] == 50
    assert "cita_artigo" not in report["datasets"]["parafraseado"]["by_subset"]["lexical"]
    assert report["refusal"]["n_out_of_corpus"] == 20
    assert report["refusal"]["n_sem_relacao"] == 10
    rows = [json.loads(line) for line in (tmp_path / "eval_rows.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 2 * 50 * len(evaluate.MODES) + 20
    assert "hit@5" in capsys.readouterr().out


def test_evaluate_exits_with_error_when_a_floor_is_missed(memory_runtime, tmp_path, monkeypatch, capsys):
    thresholds = tmp_path / "thresholds.json"
    thresholds.write_text(
        json.dumps({"k": 5, "gates": [{"dataset": "original", "mode": "vector", "min_hit_rate": 1.01}]}),
        encoding="utf-8",
    )
    argv = ["evaluate.py", "--report", str(tmp_path / "eval.json"), "--thresholds", str(thresholds)]
    monkeypatch.setattr(sys, "argv", argv)
    with pytest.raises(SystemExit) as raised:
        evaluate.main()
    assert raised.value.code == 1
    assert "original/vector: hit_rate=" in capsys.readouterr().out


def test_evaluate_refuses_a_k_different_from_the_thresholds(monkeypatch, tmp_path):
    runtime = build_runtime(store_provider="memory", top_k=3)
    monkeypatch.setattr(evaluate, "get_runtime", lambda: runtime)
    monkeypatch.setattr(sys, "argv", ["evaluate.py", "--report", str(tmp_path / "eval.json")])
    with pytest.raises(SystemExit, match="TOP_K=3"):
        evaluate.main()


def test_ingest_script_explains_that_memory_does_not_persist(monkeypatch):
    from tests.conftest import make_settings

    monkeypatch.setattr(ingest, "get_settings", lambda: make_settings(store_provider="memory"))
    with pytest.raises(SystemExit, match="memory"):
        ingest.main()


def test_prior_sweep_reports_both_datasets_per_alpha(monkeypatch, capsys):
    runtime = build_runtime(store_provider="memory")
    monkeypatch.setattr(sweep_prior, "get_runtime", lambda: runtime)
    table = sweep_prior.sweep((0.0, 0.05))
    assert [line["alpha"] for line in table] == [0.0, 0.05]
    for line in table:
        for name in ("original", "parafraseado"):
            assert 0.0 <= line[name]["hit_rate"] <= 1.0
            assert set(line[name]) == {"hit_rate", "mrr", "context_recall"}
    monkeypatch.setattr(sweep_prior, "ALPHAS", (0.0,))
    sweep_prior.main()
    assert "0.0000" in capsys.readouterr().out
