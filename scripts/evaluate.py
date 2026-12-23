"""Avalia a recuperação e a recusa. Sai com erro se algum piso de qualidade cair.

Roda os cinco modos de busca sobre dois conjuntos de perguntas (o original, que
usa o vocabulário da lei, e o parafraseado, em linguagem do dia a dia) e mede a
recusa sobre perguntas fora do corpus. Nada aqui chama API paga quando
LLM_PROVIDER=mock.

    python scripts/evaluate.py                       # Postgres (DATABASE_URL)
    STORE_PROVIDER=memory python scripts/evaluate.py # sem banco
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.metrics import aggregate, context_recall, faithfulness, quality_failures, retrieval_at_k, token_f1  # noqa: E402
from app.retrieve import MODES  # noqa: E402
from app.runtime import Runtime, get_runtime  # noqa: E402
from app.textutil import mentioned_articles  # noqa: E402

EVAL_DIR = ROOT / "data" / "eval"
DATASETS = {
    "original": EVAL_DIR / "questions.json",
    "parafraseado": EVAL_DIR / "questions_paraphrased.json",
}


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def evaluate_question(runtime: Runtime, item: dict[str, Any], mode: str, k: int) -> dict[str, Any]:
    started = perf_counter()
    state = runtime.graph.invoke({"question": item["question"], "mode": mode})
    latency_ms = (perf_counter() - started) * 1000
    contexts = state.get("contexts") or []
    answer = state.get("answer") or ""
    refused = bool(state.get("refused"))
    retrieved = [context["article_key"] for context in contexts]
    retrieval = retrieval_at_k(item["expected_articles"], retrieved, k=k)
    return {
        "id": item["id"],
        "hit": retrieval["hit"],
        "recall": retrieval["recall"],
        "mrr": retrieval["mrr"],
        "rank": retrieval["rank"],
        "context_recall": context_recall(item["expected_answer"], [context["content"] for context in contexts]),
        "refused": refused,
        "top_similarity": state.get("top_similarity"),
        "faithfulness": 0.0 if refused else faithfulness(answer, [context["content"] for context in contexts]),
        "relevancy": 0.0 if refused else token_f1(answer, item["expected_answer"]),
        "latency_ms": latency_ms,
        "retrieved": retrieved,
        "prompt_chars": int(state.get("prompt_chars") or 0),
        "completion_chars": int(state.get("completion_chars") or 0),
    }


def evaluate_dataset(runtime: Runtime, questions: list[dict[str, Any]], k: int) -> dict[str, list[dict[str, Any]]]:
    return {mode: [evaluate_question(runtime, item, mode, k) for item in questions] for mode in MODES}


def subset_summary(questions: list[dict[str, Any]], rows: list[dict[str, Any]]) -> dict[str, Any]:
    """Separa as perguntas que citam o número do artigo das que não citam.

    Pergunta com "art. 52" entrega a resposta para a busca léxica. A diferença
    entre os dois grupos mostra quanto do resultado vem disso.
    """

    cites = {item["id"] for item in questions if mentioned_articles(item["question"])}
    summary = {}
    for name, group in (
        ("cita_artigo", [row for row in rows if row["id"] in cites]),
        ("nao_cita_artigo", [row for row in rows if row["id"] not in cites]),
    ):
        if group:
            summary[name] = {
                "n": len(group),
                "hit_rate": sum(row["hit"] for row in group) / len(group),
                "mrr": sum(row["mrr"] for row in group) / len(group),
            }
    return summary


def evaluate_refusal(
    runtime: Runtime, per_dataset: dict[str, dict[str, list[dict[str, Any]]]], mode: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Recusa: quanto do que está fora do corpus é recusado, e quanto do que está dentro é recusado por engano."""

    outside = load_json(EVAL_DIR / "out_of_corpus.json")
    rows = []
    for item in outside:
        state = runtime.graph.invoke({"question": item["question"], "mode": mode})
        rows.append(
            {
                "id": item["id"],
                "kind": item["kind"],
                "refused": bool(state.get("refused")),
                "top_similarity": state.get("top_similarity"),
            }
        )

    def rate(group: list[dict[str, Any]]) -> float:
        return sum(1 for row in group if row["refused"]) / len(group) if group else 0.0

    summary: dict[str, Any] = {
        "mode": mode,
        "threshold": runtime.settings.refusal_min_similarity,
        "n_out_of_corpus": len(rows),
        "refusal_rate_out_of_corpus": rate(rows),
    }
    for kind in sorted({row["kind"] for row in rows}):
        group = [row for row in rows if row["kind"] == kind]
        summary[f"n_{kind}"] = len(group)
        summary[f"refusal_rate_{kind}"] = rate(group)
    for name, modes in per_dataset.items():
        summary[f"false_refusal_rate_{name}"] = rate(modes[mode])
    return summary, rows


def print_table(name: str, modes: dict[str, dict[str, Any]], k: int) -> None:
    print(f"\n{name}")
    print(f"  {'modo':<14} hit@{k}  IC95           MRR    ctx    recusas  p50 ms  p95 ms")
    for mode, summary in modes.items():
        low, high = summary["hit_rate_ci95"]
        print(
            f"  {mode:<14} {summary['hit_rate']:.3f}  [{low:.2f}, {high:.2f}]  {summary['mrr']:.3f}  {summary['context_recall']:.3f}  "
            f"{summary['refused']:>7}  {summary['latency_ms_p50']:>6.1f}  {summary['latency_ms_p95']:>6.1f}"
        )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--thresholds", type=Path, default=EVAL_DIR / "thresholds.json")
    parser.add_argument("--report", type=Path, default=ROOT / "reports" / "eval_latest.json")
    parser.add_argument("--skip-gate", action="store_true", help="grava o relatório sem conferir os pisos")
    args = parser.parse_args()

    thresholds = load_json(args.thresholds)
    k = int(thresholds.get("k", 5))
    runtime = get_runtime()
    if runtime.settings.top_k != k:
        raise SystemExit(f"TOP_K={runtime.settings.top_k}, mas os pisos foram medidos com k={k}.")
    runtime.store.migrate()
    runtime.ensure_corpus()
    total = runtime.store.count()
    if total == 0:
        raise SystemExit("Corpus vazio. Rode python scripts/ingest.py antes da avaliação.")

    # A primeira chamada do modelo de embeddings carrega o ONNX. Fica fora da latência medida.
    runtime.embedder.embed_query("aquecimento da avaliação")

    questions = {name: load_json(path) for name, path in DATASETS.items()}
    per_dataset = {name: evaluate_dataset(runtime, items, k) for name, items in questions.items()}
    refusal, refusal_rows = evaluate_refusal(runtime, per_dataset, runtime.settings.retrieval_mode)

    datasets_report: dict[str, Any] = {}
    for name, modes in per_dataset.items():
        summaries = {mode: aggregate(rows) for mode, rows in modes.items()}
        datasets_report[name] = {
            "file": str(DATASETS[name].relative_to(ROOT)),
            "n_questions": len(questions[name]),
            "modes": summaries,
            "by_subset": {mode: subset_summary(questions[name], rows) for mode, rows in modes.items()},
        }
        print_table(f"{name} ({len(questions[name])} perguntas)", summaries, k)

    print(
        f"\nrecusa (limiar {refusal['threshold']}): "
        + ", ".join(f"{key}={value:.3f}" for key, value in refusal.items() if "rate" in key)
    )

    all_rows = [row for modes in per_dataset.values() for rows in modes.values() for row in rows]
    paid = runtime.llm.provider != "mock"
    report = {
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "python": platform.python_version(),
        "store": runtime.settings.store_provider,
        "embedding_provider": runtime.settings.embedding_provider,
        "embedding_model": runtime.embedder.name,
        "llm_provider": runtime.settings.llm_provider,
        "llm_effective": runtime.llm.provider,
        "fallback_mock": runtime.fallback_mock,
        "judge": "lexical",
        "judge_note": (
            "Fidelidade e relevância são sobreposição de termos, sem LLM juiz. "
            "Com o LLM mock a resposta é copiada do contexto, então a fidelidade vale 1 por construção."
        ),
        "k": k,
        "n_chunks": total,
        "settings": {
            "candidate_k": runtime.settings.candidate_k,
            "rrf_k": runtime.settings.rrf_k,
            "lexical_prior_alpha": runtime.settings.lexical_prior_alpha,
            "refusal_min_similarity": runtime.settings.refusal_min_similarity,
            "chunk_max_chars": runtime.settings.chunk_max_chars,
        },
        "datasets": datasets_report,
        "refusal": refusal,
        "cost": {
            "billed": None,
            "paid_llm_calls": sum(1 for row in all_rows if not row["refused"]) if paid else 0,
            "prompt_chars_total": sum(row["prompt_chars"] for row in all_rows),
            "completion_chars_total": sum(row["completion_chars"] for row in all_rows),
            "note": "Nenhum valor foi lido de fatura. Os totais medem o texto do prompt e da resposta.",
        },
    }

    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    rows_path = args.report.with_name(args.report.stem + "_rows.jsonl")
    with rows_path.open("w", encoding="utf-8") as handle:
        for name, modes in per_dataset.items():
            for mode, rows in modes.items():
                for row in rows:
                    line = {"dataset": name, "mode": mode, **row, "latency_ms": round(row["latency_ms"], 2)}
                    handle.write(json.dumps(line, ensure_ascii=False) + "\n")
        for row in refusal_rows:
            handle.write(
                json.dumps({"dataset": "fora_do_corpus", "mode": refusal["mode"], **row}, ensure_ascii=False) + "\n"
            )
    print(f"\nRelatório: {args.report}\nLinhas por pergunta: {rows_path}")

    if args.skip_gate:
        return
    failures = quality_failures(report, thresholds)
    if failures:
        print("Piso de qualidade não atingido:")
        for failure in failures:
            print(f" - {failure}")
        raise SystemExit(1)
    print("Todos os pisos de qualidade foram atingidos.")


if __name__ == "__main__":
    main()
