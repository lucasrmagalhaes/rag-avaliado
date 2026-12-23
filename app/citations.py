"""Marcadores de citação no texto da resposta: [1], [2, 3]."""

import re

_MARKER = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


def cited_indices(answer: str, available: int) -> list[int]:
    """Índices citados na resposta que existem no contexto (1 a `available`), sem repetição."""

    found: list[int] = []
    for match in _MARKER.finditer(answer):
        for raw in match.group(1).split(","):
            index = int(raw)
            if 1 <= index <= available and index not in found:
                found.append(index)
    return found


def drop_invalid_markers(answer: str, available: int) -> tuple[str, list[int]]:
    """Remove da resposta os marcadores que apontam para um trecho que não existe.

    Devolve o texto limpo e os índices inválidos encontrados. Um modelo que cita
    [7] com cinco trechos no contexto inventou a fonte, e o leitor não deve ver
    esse número como se fosse uma citação.
    """

    invalid: list[int] = []

    def replace(match: re.Match[str]) -> str:
        kept = []
        for raw in match.group(1).split(","):
            index = int(raw)
            if 1 <= index <= available:
                kept.append(str(index))
            elif index not in invalid:
                invalid.append(index)
        return f"[{', '.join(kept)}]" if kept else ""

    cleaned = _MARKER.sub(replace, answer)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([.,;:!?])", r"\1", cleaned)
    return cleaned.strip(), invalid


def strip_markers(text: str) -> str:
    """Tira todos os marcadores. Usado antes de medir a resposta por termos."""

    return re.sub(r"[ \t]{2,}", " ", _MARKER.sub("", text)).strip()
