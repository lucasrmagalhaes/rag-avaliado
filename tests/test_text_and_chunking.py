import json
from pathlib import Path

import pytest

from app.chunking import Document, chunk_document, load_chunks, parse_frontmatter
from app.textutil import article_number, fold, mentioned_articles, split_sentences, tokens
from tests.conftest import make_settings

ROOT = Path(__file__).resolve().parents[1]


def test_tokens_fold_accents_drop_stopwords_and_keep_numbers():
    assert tokens("Informação de 20% à CRIANÇA") == ["informacao", "20", "crianca"]
    assert fold("Art. 5º") == "art. 5o"


def test_mentioned_articles_accepts_the_usual_spellings():
    assert mentioned_articles("Veja o art. 52, o artigo 7º e o Art 3") == [52, 7, 3]
    assert mentioned_articles("nenhum número aqui") == []
    assert article_number("Art. 5º") == 5
    assert article_number("Preâmbulo") is None


def test_split_sentences_breaks_on_period_and_semicolon():
    assert split_sentences("Primeira frase. Segunda; terceira?  Quarta") == [
        "Primeira frase.",
        "Segunda;",
        "terceira?",
        "Quarta",
    ]


def test_frontmatter_is_required():
    meta, body = parse_frontmatter("---\nid: x\nlaw: Lei X\n---\n\n## Art. 1º\n\nTexto.")
    assert meta == {"id": "x", "law": "Lei X"}
    assert "Art. 1º" in body
    with pytest.raises(ValueError, match="frontmatter"):
        parse_frontmatter("## Art. 1º\n\nTexto.")


def test_long_article_is_split_and_every_chunk_keeps_law_and_article():
    document = Document("x", "Lei X", "Lei X de teste", "https://example.test/x", "teste")
    paragraph = "Esta frase tem um tamanho razoável para o teste de fatiamento. "
    articles = [("Art. 9º", "\n".join([paragraph * 3] * 4), 9)]
    chunks = chunk_document(document, articles, make_settings(chunk_max_chars=300))
    assert len(chunks) > 1
    assert [item.id for item in chunks] == [f"x-art-9-p{index}" for index in range(1, len(chunks) + 1)]
    for item in chunks:
        assert item.content.startswith("Lei X. Art. 9º.")
        assert item.article_key == "x-art-9"
        assert len(item.content) <= 300 + len(paragraph)


def test_corpus_has_unique_ids_and_respects_the_size_limit():
    settings = make_settings()
    documents, chunks = load_chunks(ROOT / "data" / "corpus", settings)
    assert len(documents) == 5
    assert len(chunks) > 200
    ids = [item.id for item in chunks]
    assert len(ids) == len(set(ids))
    # Um parágrafo sem ponto final pode passar um pouco do limite; nada deve passar do dobro.
    assert max(len(item.content) for item in chunks) < 2 * settings.chunk_max_chars


@pytest.mark.parametrize("name", ["questions.json", "questions_paraphrased.json"])
def test_every_expected_article_exists_in_the_corpus(name):
    _, chunks = load_chunks(ROOT / "data" / "corpus", make_settings())
    keys = {item.article_key for item in chunks}
    questions = json.loads((ROOT / "data" / "eval" / name).read_text(encoding="utf-8"))
    assert len(questions) >= 50
    assert len({item["id"] for item in questions}) == len(questions)
    for item in questions:
        assert item["question"].strip()
        assert item["expected_answer"].strip()
        assert item["expected_articles"]
        assert set(item["expected_articles"]) <= keys, item["id"]


def test_paraphrases_do_not_cite_article_numbers():
    questions = json.loads((ROOT / "data" / "eval" / "questions_paraphrased.json").read_text(encoding="utf-8"))
    assert [item["id"] for item in questions if mentioned_articles(item["question"])] == []
