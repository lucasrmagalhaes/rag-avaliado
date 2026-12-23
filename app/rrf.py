def reciprocal_rank_fusion(rankings: list[list[str]], k: int = 60) -> list[tuple[str, float]]:
    """Combina listas ordenadas. rankings[i] vai do melhor para o pior.

    Empate fica na ordem de primeira aparição: quem está na primeira lista
    ganha de quem só aparece nas seguintes. Na busca híbrida a lista vetorial
    vem primeiro, então o vetor desempata. Isso pesa mais do que parece: um
    trecho que só o vetor achou na posição 3 empata com um que só o BM25
    achou na posição 3, e a avaliação mostra que inverter o desempate derruba
    o resultado nas perguntas parafraseadas.
    """

    scores: dict[str, float] = {}
    for ranking in rankings:
        for position, doc_id in enumerate(ranking, start=1):
            scores[doc_id] = scores.get(doc_id, 0.0) + 1.0 / (k + position)
    return sorted(scores.items(), key=lambda item: item[1], reverse=True)
