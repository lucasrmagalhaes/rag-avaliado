"""Recusa por tema: conta da margem, decisão no grafo e separação entre ajuste e teste."""

import json
from pathlib import Path

import pytest

from app.scope import TOPICS_PATH, TopicScope
from scripts import evaluate, tune_refusal
from tests.conftest import build_runtime, load_sample

QUESTION = "Dado pessoal zetaunico é informação de pessoa natural?"


class AxisEmbedding:
    """Um eixo por texto, para a conta sair exata."""

    name, dim = "eixos", 2

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[1.0, 0.0] if text == "dentro" else [0.0, 1.0] for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return [0.6, 0.8]


def write_topics(path: Path, inside: str, outside: str) -> Path:
    path.write_text(json.dumps({"inside": [{"topic": inside}], "outside": [{"topic": outside}]}), encoding="utf-8")
    return path


def test_margin_compares_the_corpus_with_the_closest_outside_topic(tmp_path):
    scope = TopicScope(AxisEmbedding(), write_topics(tmp_path / "temas.json", "dentro", "fora"))
    # (0,6 do tema de dentro + 0,4 do trecho) / 2 - 0,8 do tema de fora
    assert scope.margin([0.6, 0.8], 0.4) == pytest.approx(-0.3)


@pytest.mark.parametrize("mode", ["vector", "lexical", "rrf", "hybrid", "hybrid_rerank"])
def test_question_closer_to_another_law_is_refused_in_every_mode(monkeypatch, tmp_path, mode):
    # O tema de fora é a própria pergunta: similaridade alta com o corpus não basta para responder.
    path = write_topics(tmp_path / "temas.json", "x", QUESTION)
    monkeypatch.setattr("app.graph.TopicScope", lambda embedder: TopicScope(embedder, path))
    runtime = build_runtime(refusal_min_similarity=0.05, refusal_by_topic=True, refusal_min_topic_margin=-0.12)
    load_sample(runtime)
    state = runtime.graph.invoke({"question": QUESTION, "mode": mode})
    assert state["top_similarity"] > 0.05
    assert state["topic_margin"] < -0.12
    assert state["refused"] is True


@pytest.mark.parametrize("off", [{"refusal_by_topic": False}, {"refusal_min_similarity": 0.0}])
def test_topic_rule_can_be_turned_off(off):
    runtime = build_runtime(**{"refusal_min_similarity": 0.05, "refusal_by_topic": True, **off})
    load_sample(runtime)
    state = runtime.graph.invoke({"question": QUESTION, "mode": "rrf"})
    assert state["topic_margin"] is None
    assert state["refused"] is False


def test_tuning_and_test_questions_do_not_overlap():
    used = [
        *evaluate.DATASETS.values(),
        evaluate.EVAL_DIR / "out_of_corpus.json",
        evaluate.EVAL_DIR / "recusa_teste.json",
    ]
    final = {item["question"] for path in used for item in evaluate.load_json(path)}
    tuning = {item["question"] for item in evaluate.load_json(tune_refusal.TUNING_PATH)}
    assert len(tuning) == 85
    assert not tuning & final


def test_choose_margin_rounds_down():
    assert tune_refusal.choose_margin([0.1, 0.1]) == pytest.approx(0.1)
    assert tune_refusal.choose_margin([0.0, 0.2]) == pytest.approx(-0.14)


def test_topics_name_the_laws_and_do_not_repeat():
    topics = json.loads(TOPICS_PATH.read_text(encoding="utf-8"))
    laws = {item["law"] for item in evaluate.load_json(evaluate.DATASETS["original"])}
    assert {item["law"] for item in topics["inside"]} == laws
    texts = [item["topic"] for side in ("inside", "outside") for item in topics[side]]
    assert len(texts) == len(set(texts))
