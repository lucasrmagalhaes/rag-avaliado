"""A documentação não pode divergir do relatório versionado nem apontar para o vazio.

Os números do README e de docs/AVALIACAO.md são conferidos contra
reports/eval_latest.json. Quem regenerar o relatório e esquecer os textos vê o
teste falhar, com a linha que ficou para trás.
"""

import json
import re
from datetime import datetime
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
README = ROOT / "README.md"
README_EN = ROOT / "README.en.md"
AVALIACAO = ROOT / "docs" / "AVALIACAO.md"
DOCUMENTS = [README, README_EN, ROOT / "CONTRIBUTING.md", *sorted((ROOT / "docs").glob("*.md"))]
BADGE_DATASETS = {
    "original": "original",
    "parafraseado": "parafraseado",
    "artigos_novos": "novas",
    "paraphrased": "parafraseado",
    "new_articles": "novas",
}
MODES = ("vector", "lexical", "rrf", "hybrid", "hybrid_rerank")
MONTHS = (
    "janeiro",
    "fevereiro",
    "março",
    "abril",
    "maio",
    "junho",
    "julho",
    "agosto",
    "setembro",
    "outubro",
    "novembro",
    "dezembro",
)
MERMAID_KINDS = ("flowchart", "sequenceDiagram", "stateDiagram-v2", "erDiagram")


@pytest.fixture(scope="module")
def report() -> dict:
    return json.loads((ROOT / "reports" / "eval_latest.json").read_text(encoding="utf-8"))


def br(value: float, digits: int = 3) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def interval(metrics: dict) -> str:
    low, high = metrics["hit_rate_ci95"]
    return f"{br(low, 2)} a {br(high, 2)}"


def section(text: str, start: str, end: str | None = None) -> str:
    begin = text.index(start)
    return text[begin : text.index(end, begin + len(start)) if end else len(text)]


def table_row(block: str, mode: str) -> list[str]:
    """Células da linha da tabela cujo primeiro campo é o modo (com ou sem negrito)."""

    for line in block.splitlines():
        cells = [cell.strip().replace("*", "") for cell in line.strip().strip("|").split("|")]
        if cells and cells[0].split(" ")[0] == f"`{mode}`":
            return cells
    raise AssertionError(f"Não achei a linha do modo {mode}.")


def github_anchor(heading: str) -> str:
    text = re.sub(r"`|\*|\[|\]|\([^)]*\)", "", heading).strip().lower()
    return re.sub(r"[^\w\- ]", "", text).replace(" ", "-")


def anchors(path: Path) -> set[str]:
    body = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.S)
    return {github_anchor(match) for match in re.findall(r"^#{1,6} (.+)$", body, flags=re.M)}


def test_readme_table_matches_the_report(report):
    block = section(README.read_text(encoding="utf-8"), "## Avaliação", "O que a tabela diz")
    for mode in MODES:
        original = report["datasets"]["original"]["modes"][mode]
        paraphrased = report["datasets"]["parafraseado"]["modes"][mode]
        expected = [
            br(original["hit_rate"]),
            interval(original),
            br(original["mrr"]),
            br(paraphrased["hit_rate"]),
            interval(paraphrased),
            br(paraphrased["mrr"]),
        ]
        assert table_row(block, mode)[1:] == expected, mode


@pytest.mark.parametrize(
    ("dataset", "start", "end"),
    [
        ("original", "Conjunto original:", "Conjunto parafraseado:"),
        ("parafraseado", "Conjunto parafraseado:", "O que as tabelas dizem"),
    ],
)
def test_evaluation_tables_match_the_report(report, dataset, start, end):
    block = section(AVALIACAO.read_text(encoding="utf-8"), start, end)
    for mode in MODES:
        metrics = report["datasets"][dataset]["modes"][mode]
        expected = [br(metrics["hit_rate"]), interval(metrics), br(metrics["mrr"]), br(metrics["context_recall"])]
        assert table_row(block, mode)[1:] == expected, mode


def test_printed_script_output_matches_the_report(report):
    text = AVALIACAO.read_text(encoding="utf-8")
    for dataset in ("original", "parafraseado"):
        block = section(text, f"{dataset} (50 perguntas)", "\n\n")
        for mode in MODES:
            metrics = report["datasets"][dataset]["modes"][mode]
            line = next(item for item in block.splitlines() if item.split()[:1] == [mode])
            fields = line.split()
            assert fields[1] == f"{metrics['hit_rate']:.3f}", (dataset, mode)
            assert fields[4] == f"{metrics['mrr']:.3f}", (dataset, mode)
            assert fields[5] == f"{metrics['context_recall']:.3f}", (dataset, mode)


def separate_test_rows(refusal: dict, language: str) -> list[tuple[str, int, int]]:
    """(rótulo, perguntas, recusadas) do conjunto recusa_teste.json."""

    labels = {
        "juridica_fora": ("jurídicas fora do corpus", "out-of-corpus legal questions"),
        "sem_relacao": ("sem relação com direito", "unrelated to law"),
        "dentro": ("dentro do corpus (recusa indevida)", "inside the corpus (wrong refusal)"),
    }
    rows = []
    for kind, (portuguese, english) in labels.items():
        prefix = "false_refusal_rate" if kind == "dentro" else "refusal_rate"
        count = refusal[f"n_teste_{kind}"]
        label = portuguese if language == "pt" else english
        rows.append((label, count, round(refusal[f"{prefix}_teste_{kind}"] * count)))
    return rows


def test_refusal_numbers_match_the_report(report):
    refusal = report["refusal"]
    unrelated = round(refusal["refusal_rate_sem_relacao"] * refusal["n_sem_relacao"])
    legal = round(refusal["refusal_rate_juridica_fora"] * refusal["n_juridica_fora"])
    for path in (README, AVALIACAO):
        text = path.read_text(encoding="utf-8")
        assert f"| Fora do corpus, sem relação com direito | {refusal['n_sem_relacao']} | {unrelated} |" in text, (
            path.name
        )
        assert f"| Fora do corpus, jurídicas | {refusal['n_juridica_fora']} | {legal} |" in text, path.name
        for label, count, refused in separate_test_rows(refusal, "pt"):
            assert f"| **Teste separado:** {label} | {count} | {refused} |" in text, (path.name, label)
        assert f"{br(refusal['topic_margin'], 2)}" in text, path.name
        assert (
            f"limiar de similaridade {br(refusal['threshold'], 2)}" in text
            or f"({br(refusal['threshold'], 2)})" in text
        )
    assert refusal["false_refusal_rate_original"] == 0
    assert refusal["false_refusal_rate_parafraseado"] == 0


def test_documented_floors_match_the_thresholds_file():
    thresholds = json.loads((ROOT / "data" / "eval" / "thresholds.json").read_text(encoding="utf-8"))
    block = section(AVALIACAO.read_text(encoding="utf-8"), "## Pisos de qualidade no CI", "```mermaid")
    for gate in thresholds["gates"]:
        row = next(line for line in block.splitlines() if line.startswith(f"| {gate['dataset']} | `{gate['mode']}` |"))
        assert f"Hit@5 ≥ {br(gate['min_hit_rate'], 2)}" in row, row
        if "min_mrr" in gate:
            assert f"MRR ≥ {br(gate['min_mrr'], 2)}" in row, row
    assert f"recusa ≥ {br(thresholds['refusal']['min_refusal_rate_sem_relacao'], 2)}" in block


def test_run_conditions_match_the_report(report):
    generated = datetime.fromisoformat(report["generated_at"])
    date = f"{generated.day} de {MONTHS[generated.month - 1]} de {generated.year}"
    chunks = f"{report['n_chunks']} trechos"
    for path in (README, AVALIACAO):
        text = path.read_text(encoding="utf-8")
        assert date in text, f"{path.name} não cita a data do relatório ({date})"
        assert chunks in text, f"{path.name} não cita {chunks}"
    assert report["llm_effective"] == "mock"
    assert report["cost"]["paid_llm_calls"] == 0


@pytest.mark.parametrize("path", DOCUMENTS, ids=lambda item: item.name)
def test_relative_links_point_to_something(path):
    text = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.S)
    for target in re.findall(r"\]\(([^)\s]+)\)", text):
        if target.startswith(("http://", "https://", "mailto:")):
            continue
        file_part, _, anchor = target.partition("#")
        destination = (path.parent / file_part).resolve() if file_part else path
        assert destination.exists(), f"{path.name}: {target} não existe"
        if anchor and destination.suffix == ".md":
            assert anchor in anchors(destination), f"{path.name}: âncora #{anchor} não existe em {destination.name}"


@pytest.mark.parametrize("path", DOCUMENTS, ids=lambda item: item.name)
def test_code_fences_are_closed_and_mermaid_blocks_declare_a_kind(path):
    text = path.read_text(encoding="utf-8")
    assert len(re.findall(r"^```", text, flags=re.M)) % 2 == 0, f"{path.name}: bloco de código sem fechar"
    for block in re.findall(r"^```mermaid\n(.*?)^```", text, flags=re.M | re.S):
        first = block.strip().splitlines()[0].split(" ")[0]
        assert first in MERMAID_KINDS, f"{path.name}: diagrama começa com {first!r}"


@pytest.fixture(scope="module")
def mock_report() -> dict:
    return json.loads((ROOT / "reports" / "eval_mock.json").read_text(encoding="utf-8"))


@pytest.mark.parametrize("path", [README, README_EN], ids=lambda item: item.name)
def test_metric_badges_match_the_versioned_mock_report(path, mock_report):
    """Os badges de métrica são estáticos. Este teste impede que fiquem para trás quando o relatório mudar."""

    text = path.read_text(encoding="utf-8")
    badges = re.findall(r"img\.shields\.io/badge/Hit%405_([a-z_]+)-([0-9.]+)-", text)
    assert {BADGE_DATASETS[name] for name, _ in badges} == set(mock_report["datasets"]), badges
    for name, value in badges:
        assert value == f"{mock_report['datasets'][BADGE_DATASETS[name]]['modes']['rrf']['hit_rate']:.3f}", name
    refusal = mock_report["refusal"]
    refused = round(refusal["refusal_rate_sem_relacao"] * refusal["n_sem_relacao"])
    assert re.search(rf"img\.shields\.io/badge/[^)]*-{refused}%2F{refusal['n_sem_relacao']}-", text)
    for badge in ("actions/workflows/ci.yml/badge.svg", "badge/python-3.11%2B", "-MIT-"):
        assert badge in text, badge


def test_both_readmes_link_to_each_other():
    assert "[English](README.en.md)" in README.read_text(encoding="utf-8").split("## ")[0]
    assert "[Português](README.md)" in README_EN.read_text(encoding="utf-8").split("## ")[0]


def en(value: float, digits: int = 3) -> str:
    return f"{value:.{digits}f}"


def test_english_readme_tables_match_the_report(report):
    text = README_EN.read_text(encoding="utf-8")
    block = section(text, "## Evaluation", "What the table says")
    for mode in MODES:
        original = report["datasets"]["original"]["modes"][mode]
        paraphrased = report["datasets"]["parafraseado"]["modes"][mode]
        expected = []
        for metrics in (original, paraphrased):
            low, high = metrics["hit_rate_ci95"]
            expected += [en(metrics["hit_rate"]), f"{en(low, 2)} to {en(high, 2)}", en(metrics["mrr"])]
        assert table_row(block, mode)[1:] == expected, mode
    new = section(text, "The third set", "## Run with Postgres")
    for mode in MODES:
        metrics = report["datasets"]["novas"]["modes"][mode]
        low, high = metrics["hit_rate_ci95"]
        assert table_row(new, mode)[1:] == [
            en(metrics["hit_rate"]),
            f"{en(low, 2)} to {en(high, 2)}",
            en(metrics["mrr"]),
        ]
    refusal = report["refusal"]
    unrelated = round(refusal["refusal_rate_sem_relacao"] * refusal["n_sem_relacao"])
    legal = round(refusal["refusal_rate_juridica_fora"] * refusal["n_juridica_fora"])
    assert f"| Out of corpus, unrelated to law | {refusal['n_sem_relacao']} | {unrelated} |" in text
    assert f"| Out of corpus, legal questions | {refusal['n_juridica_fora']} | {legal} |" in text
    for label, count, refused in separate_test_rows(refusal, "en"):
        assert f"| **Separate test:** {label} | {count} | {refused} |" in text, label
    generated = datetime.fromisoformat(report["generated_at"])
    assert generated.strftime("%B ") + str(generated.day) + generated.strftime(", %Y") in text
    assert f"{report['n_chunks']} chunks" in text


def test_portuguese_readme_new_articles_table_matches_the_report(report):
    block = section(README.read_text(encoding="utf-8"), "O terceiro conjunto", "## Rodar com Postgres")
    for mode in MODES:
        metrics = report["datasets"]["novas"]["modes"][mode]
        assert table_row(block, mode)[1:] == [br(metrics["hit_rate"]), interval(metrics), br(metrics["mrr"])]
