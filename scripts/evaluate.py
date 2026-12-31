"""Avalia a recuperação e a recusa. Sai com erro se algum piso de qualidade cair.

Roda os cinco modos de busca sobre três conjuntos de perguntas (o original, que
usa o vocabulário da lei; o parafraseado, em linguagem do dia a dia; e o de
artigos novos, sobre artigos que os outros dois não cobrem) e mede a recusa
sobre perguntas fora do corpus. Além da tabela por modo, o relatório traz
fatias por norma e por estilo, comparação pareada contra o modo padrão (teste
exato de McNemar) e a análise de erros do modo padrão. Nada aqui chama API paga
quando LLM_PROVIDER=mock.

    python scripts/evaluate.py                       # Postgres (DATABASE_URL)
    STORE_PROVIDER=memory python scripts/evaluate.py --report reports/eval_mock.json  # sem banco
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

from app.metrics import (  # noqa: E402
    aggregate,
    classify_miss,
    context_recall,
    faithfulness,
    paired_comparison,
    quality_failures,
    retrieval_at_k,
    slice_summary,
    token_f1,
)
from app.retrieve import MODES  # noqa: E402
from app.runtime import Runtime, get_runtime  # noqa: E402
from app.textutil import mentioned_articles  # noqa: E402

EVAL_DIR = ROOT / "data" / "eval"
DATASETS = {
    "original": EVAL_DIR / "questions.json",
    "parafraseado": EVAL_DIR / "questions_paraphrased.json",
    "novas": EVAL_DIR / "questions_novas.json",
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


def dataset_analysis(
    questions: list[dict[str, Any]], modes: dict[str, list[dict[str, Any]]], default: str
) -> dict[str, Any]:
    """Fatias, comparação pareada e erros de um conjunto. Tudo derivado das linhas por pergunta."""

    by_id = {item["id"]: item for item in questions}
    analysis: dict[str, Any] = {
        "by_law": {mode: slice_summary(rows, lambda row: by_id[row["id"]].get("law")) for mode, rows in modes.items()}
    }
    if any("style" in item for item in questions):
        analysis["by_style"] = {
            mode: slice_summary(rows, lambda row: by_id[row["id"]].get("style")) for mode, rows in modes.items()
        }
    analysis["paired_vs_default"] = {
        mode: paired_comparison(modes[default], rows) for mode, rows in modes.items() if mode != default
    }
    default_rows = modes[default]
    analysis["rank_distribution"] = {
        "first": sum(1 for row in default_rows if row["rank"] == 1),
        "second_to_k": sum(1 for row in default_rows if row["rank"] is not None and row["rank"] > 1),
        "miss": sum(1 for row in default_rows if row["rank"] is None),
    }
    hit_by_mode = {mode: {row["id"]: row["hit"] for row in rows} for mode, rows in modes.items()}
    errors = []
    for row in default_rows:
        if row["hit"]:
            continue
        item = by_id[row["id"]]
        errors.append(
            {
                "id": row["id"],
                "law": item.get("law"),
                "question": item["question"],
                "expected": item["expected_articles"],
                "retrieved": list(dict.fromkeys(row["retrieved"])),
                "type": classify_miss(item["expected_articles"], row["retrieved"]),
                "missed_by_all_modes": all(not hits[row["id"]] for hits in hit_by_mode.values()),
            }
        )
    analysis["errors"] = {
        "mode": default,
        "n": len(errors),
        "by_type": {
            kind: sum(1 for error in errors if error["type"] == kind)
            for kind in sorted({error["type"] for error in errors})
        },
        "missed_by_all_modes": sum(1 for error in errors if error["missed_by_all_modes"]),
        "items": errors,
    }
    return analysis


def evaluate_refusal(
    runtime: Runtime, per_dataset: dict[str, dict[str, list[dict[str, Any]]]], mode: str
) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Recusa: quanto do que está fora do corpus é recusado, e quanto do que está dentro é recusado por engano."""

    def ask(path: Path) -> list[dict[str, Any]]:
        answered = []
        for item in load_json(path):
            state = runtime.graph.invoke({"question": item["question"], "mode": mode})
            answered.append(
                {
                    "id": item["id"],
                    "kind": item["kind"],
                    "refused": bool(state.get("refused")),
                    "top_similarity": state.get("top_similarity"),
                    "topic_margin": state.get("topic_margin"),
                }
            )
        return answered

    rows = ask(EVAL_DIR / "out_of_corpus.json")
    # Conjunto separado do de ajuste (recusa_ajuste.json), que só scripts/tune_refusal.py lê.
    test_rows = ask(EVAL_DIR / "recusa_teste.json")

    def rate(group: list[dict[str, Any]]) -> float:
        return sum(1 for row in group if row["refused"]) / len(group) if group else 0.0

    summary: dict[str, Any] = {
        "mode": mode,
        "threshold": runtime.settings.refusal_min_similarity,
        "topic_margin": runtime.settings.refusal_min_topic_margin if runtime.settings.refusal_by_topic else None,
        "n_out_of_corpus": len(rows),
        "refusal_rate_out_of_corpus": rate(rows),
    }
    for kind in sorted({row["kind"] for row in rows}):
        group = [row for row in rows if row["kind"] == kind]
        summary[f"n_{kind}"] = len(group)
        summary[f"refusal_rate_{kind}"] = rate(group)
    for name, modes in per_dataset.items():
        summary[f"false_refusal_rate_{name}"] = rate(modes[mode])
    for kind in ("sem_relacao", "juridica_fora", "dentro"):
        group = [row for row in test_rows if row["kind"] == kind]
        prefix = "false_refusal_rate" if kind == "dentro" else "refusal_rate"
        summary[f"n_teste_{kind}"] = len(group)
        summary[f"{prefix}_teste_{kind}"] = rate(group)
    return summary, rows + [{**row, "kind": f"teste_{row['kind']}"} for row in test_rows]


def print_table(name: str, modes: dict[str, dict[str, Any]], k: int) -> None:
    print(f"\n{name}")
    print(f"  {'modo':<14} hit@{k}  IC95           MRR    ctx    recusas  p50 ms  p95 ms")
    for mode, summary in modes.items():
        low, high = summary["hit_rate_ci95"]
        print(
            f"  {mode:<14} {summary['hit_rate']:.3f}  [{low:.2f}, {high:.2f}]  {summary['mrr']:.3f}  {summary['context_recall']:.3f}  "
            f"{summary['refused']:>7}  {summary['latency_ms_p50']:>6.1f}  {summary['latency_ms_p95']:>6.1f}"
        )


DATASET_TITLES = {
    "original": "Original (vocabulário da lei)",
    "parafraseado": "Parafraseado (linguagem do dia a dia)",
    "novas": "Artigos novos (fora do gabarito dos outros dois)",
}
MISS_TYPES = {
    "norma_certa_artigo_errado": "norma certa, artigo errado",
    "norma_errada": "norma errada",
}


def br(value: float, digits: int = 3) -> str:
    return f"{value:.{digits}f}".replace(".", ",")


def interval(bounds: list[float]) -> str:
    return f"{br(bounds[0], 2)} a {br(bounds[1], 2)}"


def gate_rows(report: dict[str, Any], thresholds: dict[str, Any]) -> list[tuple[str, str, str, str, bool]]:
    """Uma linha por piso: (alvo, métrica, piso, medido, passou)."""

    rows = []
    for gate in thresholds.get("gates", []):
        metrics = report["datasets"].get(gate["dataset"], {}).get("modes", {}).get(gate["mode"])
        for name, floor in gate.items():
            if not name.startswith("min_"):
                continue
            metric = name.removeprefix("min_")
            actual = None if metrics is None else float(metrics[metric])
            rows.append(
                (
                    f"{gate['dataset']} / `{gate['mode']}`",
                    metric,
                    f"≥ {br(float(floor), 2)}",
                    "ausente" if actual is None else br(actual),
                    actual is not None and actual + 1e-9 >= float(floor),
                )
            )
    refusal = report.get("refusal") or {}
    for name, limit in (thresholds.get("refusal") or {}).items():
        key = name.removeprefix("min_").removeprefix("max_")
        actual = refusal.get(key)
        if actual is None:
            rows.append(("recusa", key, br(float(limit), 2), "ausente", False))
            continue
        if name.startswith("min_"):
            rows.append(("recusa", key, f"≥ {br(float(limit), 2)}", br(actual), actual + 1e-9 >= float(limit)))
        else:
            rows.append(("recusa", key, f"≤ {br(float(limit), 2)}", br(actual), actual - 1e-9 <= float(limit)))
    return rows


def render_markdown(report: dict[str, Any], thresholds: dict[str, Any]) -> str:
    """Resumo legível do relatório. Não inclui latência, que varia entre execuções."""

    default = report["refusal"]["mode"]
    k = report["k"]
    lines = [
        "# Relatório de avaliação",
        "",
        "Gerado por `scripts/evaluate.py` a partir do JSON ao lado. Não edite à mão: rode a avaliação de novo.",
        "",
        f"- Data: {report['generated_at']}",
        f"- Armazenamento: `{report['store']}`; embeddings: `{report['embedding_model']}`; LLM: `{report['llm_effective']}`",
        f"- {report['n_chunks']} trechos, k = {k}, modo padrão `{default}`, chamadas pagas: {report['cost']['paid_llm_calls']}",
        "",
        "## Pisos de qualidade",
        "",
        "| Alvo | Métrica | Piso | Medido | Resultado |",
        "| --- | --- | ---: | ---: | :---: |",
    ]
    lines += [
        f"| {target} | {metric} | {floor} | {actual} | {'passa' if ok else '**falha**'} |"
        for target, metric, floor, actual, ok in gate_rows(report, thresholds)
    ]
    for name, dataset in report["datasets"].items():
        title = DATASET_TITLES.get(name, name)
        lines += [
            "",
            f"## {title}: {dataset['n_questions']} perguntas",
            "",
            f"| Modo | Hit@{k} | IC 95% (Wilson) | MRR | IC 95% (bootstrap) | Cobertura |",
            "| --- | ---: | :---: | ---: | :---: | ---: |",
        ]
        for mode, metrics in dataset["modes"].items():
            label = f"**`{mode}`** (padrão)" if mode == default else f"`{mode}`"
            lines.append(
                f"| {label} | {br(metrics['hit_rate'])} | {interval(metrics['hit_rate_ci95'])} | {br(metrics['mrr'])} | "
                f"{interval(metrics['mrr_ci95'])} | {br(metrics['context_recall'])} |"
            )
        paired = dataset.get("paired_vs_default") or {}
        if paired:
            lines += [
                "",
                f"Comparação pareada com `{default}` (perguntas em que só um dos dois acerta):",
                "",
                f"| Modo | Só `{default}` acerta | Só o outro acerta | p (McNemar exato) |",
                "| --- | ---: | ---: | ---: |",
            ]
            lines += [
                f"| `{mode}` | {item['only_a']} | {item['only_b']} | {br(item['p_value_mcnemar'], 3)} |"
                for mode, item in paired.items()
            ]
        for slice_name, label in (("by_law", "Norma"), ("by_style", "Estilo")):
            slices = (dataset.get(slice_name) or {}).get(default)
            if not slices:
                continue
            lines += [
                "",
                f"Por {label.lower()}, modo `{default}`:",
                "",
                f"| {label} | Perguntas | Acertos | Hit@{k} | IC 95% | MRR |",
                "| --- | ---: | ---: | ---: | :---: | ---: |",
            ]
            lines += [
                f"| {group} | {item['n']} | {item['hits']} | {br(item['hit_rate'])} | {interval(item['hit_rate_ci95'])} | "
                f"{br(item['mrr'])} |"
                for group, item in slices.items()
            ]
        ranks = dataset.get("rank_distribution")
        if ranks:
            lines += [
                "",
                f"Posição do primeiro trecho do artigo certo, modo `{default}`: 1ª em {ranks['first']}, "
                f"2ª a {k}ª em {ranks['second_to_k']}, fora dos {k} em {ranks['miss']}.",
            ]
        errors = dataset.get("errors")
        if errors and errors["n"]:
            kinds = ", ".join(f"{MISS_TYPES.get(kind, kind)}: {count}" for kind, count in errors["by_type"].items())
            lines += [
                "",
                f"Erros do modo `{default}`: {errors['n']} ({kinds}). "
                f"{errors['missed_by_all_modes']} deles nenhum dos cinco modos acerta.",
                "",
                "| Pergunta | Esperado | Veio (artigos, em ordem) | Tipo |",
                "| --- | --- | --- | --- |",
            ]
            lines += [
                f"| `{item['id']}` {item['question']} | {', '.join(item['expected'])} | {', '.join(item['retrieved'])} | "
                f"{MISS_TYPES.get(item['type'], item['type'])}{' (todos os modos erram)' if item['missed_by_all_modes'] else ''} |"
                for item in errors["items"]
            ]
    refusal = report["refusal"]
    lines += [
        "",
        f"## Recusa (limiar de similaridade {br(refusal['threshold'], 2)}, "
        f"margem de tema {'desligada' if refusal['topic_margin'] is None else br(refusal['topic_margin'], 2)}, "
        f"modo `{refusal['mode']}`)",
        "",
        "| Grupo | Perguntas | Taxa de recusa |",
        "| --- | ---: | ---: |",
    ]
    for key, value in refusal.items():
        if key.startswith("refusal_rate_") and key != "refusal_rate_out_of_corpus":
            group = key.removeprefix("refusal_rate_")
            lines.append(f"| fora do corpus: {group} | {refusal.get('n_' + group, '')} | {br(value)} |")
    for name, dataset in report["datasets"].items():
        key = f"false_refusal_rate_{name}"
        if key in refusal:
            lines.append(
                f"| dentro do corpus: {name} (recusa indevida) | {dataset['n_questions']} | {br(refusal[key])} |"
            )
    lines.append(
        f"| dentro do corpus: teste_dentro (recusa indevida) | {refusal['n_teste_dentro']} | "
        f"{br(refusal['false_refusal_rate_teste_dentro'])} |"
    )
    lines += [
        "",
        "Os grupos `teste_` vêm de `data/eval/recusa_teste.json`, separado das perguntas usadas para escolher a margem.",
        "",
        f"_{report['judge_note']}_",
        "",
    ]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--thresholds", type=Path, default=EVAL_DIR / "thresholds.json")
    parser.add_argument("--report", type=Path, default=ROOT / "reports" / "eval_latest.json")
    parser.add_argument(
        "--markdown", type=Path, default=None, help="relatório legível; padrão: o caminho de --report com extensão .md"
    )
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
            **dataset_analysis(questions[name], modes, runtime.settings.retrieval_mode),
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
            "refusal_by_topic": runtime.settings.refusal_by_topic,
            "refusal_min_topic_margin": runtime.settings.refusal_min_topic_margin,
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
    markdown_path = args.markdown or args.report.with_suffix(".md")
    markdown_path.write_text(render_markdown(report, thresholds), encoding="utf-8")
    print(f"\nRelatório: {args.report}\nLinhas por pergunta: {rows_path}\nResumo legível: {markdown_path}")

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
