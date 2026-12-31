import json
import sys
from pathlib import Path

import pytest

from tests.conftest import build_runtime

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import compare_reports  # noqa: E402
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
    assert report["datasets"]["novas"]["n_questions"] == 30
    assert "false_refusal_rate_novas" in report["refusal"]
    rows = [json.loads(line) for line in (tmp_path / "eval_rows.jsonl").read_text(encoding="utf-8").splitlines()]
    assert len(rows) == (2 * 50 + 30) * len(evaluate.MODES) + 20 + 110
    assert "hit@5" in capsys.readouterr().out


def test_evaluate_reports_slices_paired_tests_and_errors(memory_runtime, tmp_path, monkeypatch):
    report_path = tmp_path / "eval.json"
    monkeypatch.setattr(sys, "argv", ["evaluate.py", "--report", str(report_path), "--skip-gate"])
    evaluate.main()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    default = report["refusal"]["mode"]
    for name, dataset in report["datasets"].items():
        by_law = dataset["by_law"][default]
        assert sum(item["n"] for item in by_law.values()) == dataset["n_questions"], name
        assert set(dataset["paired_vs_default"]) == set(evaluate.MODES) - {default}
        ranks = dataset["rank_distribution"]
        assert ranks["first"] + ranks["second_to_k"] + ranks["miss"] == dataset["n_questions"]
        errors = dataset["errors"]
        assert errors["n"] == ranks["miss"] == len(errors["items"])
        assert sum(errors["by_type"].values()) == errors["n"]
        low, high = dataset["modes"][default]["mrr_ci95"]
        assert low <= dataset["modes"][default]["mrr"] <= high
    styles = report["datasets"]["novas"]["by_style"][default]
    assert set(styles) == {"coloquial", "lei"}
    assert "by_style" not in report["datasets"]["original"]
    markdown = (tmp_path / "eval.md").read_text(encoding="utf-8")
    assert "## Pisos de qualidade" in markdown
    assert "McNemar" in markdown
    assert "Por estilo" in markdown
    assert "p50" not in markdown  # sem latência: o arquivo é reproduzível
    assert "latência" not in markdown.lower()


def test_markdown_marks_a_failed_floor(memory_runtime, tmp_path, monkeypatch):
    thresholds = {"k": 5, "gates": [{"dataset": "original", "mode": "vector", "min_hit_rate": 1.01}], "refusal": {}}
    report_path = tmp_path / "eval.json"
    monkeypatch.setattr(sys, "argv", ["evaluate.py", "--report", str(report_path), "--skip-gate"])
    evaluate.main()
    report = json.loads(report_path.read_text(encoding="utf-8"))
    markdown = evaluate.render_markdown(report, thresholds)
    assert "| original / `vector` | hit_rate | ≥ 1,01 |" in markdown
    assert "**falha**" in markdown
    missing = evaluate.render_markdown(report, {"gates": [], "refusal": {"min_inexistente": 0.5}})
    assert "| recusa | inexistente | 0,50 | ausente | **falha** |" in missing


def test_compare_reports_accepts_itself_and_flags_drift(tmp_path, monkeypatch, capsys):
    reference_path = ROOT / "reports" / "eval_mock.json"
    reference = json.loads(reference_path.read_text(encoding="utf-8"))
    assert compare_reports.differences(reference, reference, 0, 0.0) == []

    drifted = json.loads(reference_path.read_text(encoding="utf-8"))
    rrf = drifted["datasets"]["original"]["modes"]["rrf"]
    rrf["hit_rate"] -= 2 / rrf["n"]
    rrf["mrr"] -= 0.05
    drifted["refusal"]["refusal_rate_sem_relacao"] = 0.9
    problems = compare_reports.differences(reference, drifted, 1, 0.02)
    assert len(problems) == 3
    assert compare_reports.differences(reference, drifted, 2, 0.06)[0].startswith("recusa/")

    candidate = tmp_path / "novo.json"
    candidate.write_text(json.dumps(drifted), encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["compare_reports.py", str(reference_path), str(candidate)])
    with pytest.raises(SystemExit) as raised:
        compare_reports.main()
    assert raised.value.code == 1
    assert "não reproduz" in capsys.readouterr().out
    monkeypatch.setattr(sys, "argv", ["compare_reports.py", str(reference_path), str(reference_path)])
    compare_reports.main()
    assert "dentro da tolerância" in capsys.readouterr().out

    del drifted["datasets"]["novas"]
    assert compare_reports.differences(reference, drifted, 1, 0.02)[0].startswith("conjuntos:")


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


def test_demo_check_accepts_the_expected_answers_and_flags_the_rest():
    import demo

    answered, refused = demo.CASES
    good = {"recusada": False, "resposta": "Sete dias. [1]", "citacoes": [{"chunk_id": "cdc-art-49-p1"}]}
    assert demo.check(answered, good) == []
    wrong = {"recusada": False, "resposta": "Sem citação.", "citacoes": [{"chunk_id": "cdc-art-18-p3"}]}
    assert len(demo.check(answered, wrong)) == 2
    assert demo.check(refused, {"recusada": True, "citacoes": []}) == []
    problems = demo.check(refused, {"recusada": False, "citacoes": [{"chunk_id": "x"}]})
    assert len(problems) == 2


def test_demo_against_a_running_api(monkeypatch, capsys):
    """O caminho `--url` (o do docker compose), com as respostas da API simuladas."""

    import demo

    answers = {
        demo.CASES[0].question: {
            "modo": "rrf",
            "recusada": False,
            "resposta": "Sete dias. [1]",
            "citacoes": [
                {
                    "indice": 1,
                    "usada": True,
                    "lei": "CDC",
                    "artigo": "Art. 49",
                    "chunk_id": "cdc-art-49-p1",
                    "score": 0.03,
                }
            ],
        },
        demo.CASES[1].question: {"modo": "rrf", "recusada": True, "resposta": "Não encontrei.", "citacoes": []},
    }

    def fake_request(url, payload=None, api_key="", timeout=60):
        if url.endswith("/health"):
            return {"status": "ok", "armazenamento": "postgres", "trechos": 451}
        return answers[payload["pergunta"]]

    monkeypatch.setattr(demo, "request", fake_request)
    monkeypatch.setattr(sys, "argv", ["demo.py", "--url", "http://127.0.0.1:8000/"])
    demo.main()
    out = capsys.readouterr().out
    assert "451 trechos" in out
    assert "Demonstração concluída" in out

    answers[demo.CASES[1].question] = {
        "recusada": False,
        "resposta": "Bolo.",
        "citacoes": answers[demo.CASES[0].question]["citacoes"],
    }
    with pytest.raises(SystemExit) as raised:
        demo.main()
    assert raised.value.code == 1


def test_demo_waits_for_the_corpus_and_gives_up_with_a_clear_message(monkeypatch):
    import demo

    with pytest.raises(ValueError, match="http"):
        demo.request("file:///etc/passwd")
    monkeypatch.setattr(demo, "request", lambda *args, **kwargs: {"status": "ok", "trechos": 0})
    monkeypatch.setattr(demo.time, "sleep", lambda seconds: None)
    with pytest.raises(SystemExit, match="não ficou pronta"):
        demo.wait_until_ready("http://127.0.0.1:1", timeout=0.01)
