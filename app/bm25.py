import math

from app.textutil import tokens


class BM25Index:
    """Okapi BM25 em memória sobre uma lista de textos."""

    def __init__(self, documents: list[list[str]], k1: float = 1.5, b: float = 0.75):
        self.k1 = k1
        self.b = b
        self.doc_count = len(documents)
        self.doc_len = [len(doc) for doc in documents]
        self.avgdl = (sum(self.doc_len) / self.doc_count) if self.doc_count else 0.0
        self.df: dict[str, int] = {}
        self.tf: list[dict[str, int]] = []
        for doc in documents:
            counts: dict[str, int] = {}
            for term in doc:
                counts[term] = counts.get(term, 0) + 1
            self.tf.append(counts)
            for term in counts:
                self.df[term] = self.df.get(term, 0) + 1

    @classmethod
    def from_texts(cls, texts: list[str], k1: float = 1.5, b: float = 0.75) -> "BM25Index":
        return cls([tokens(text) for text in texts], k1=k1, b=b)

    def idf(self, term: str) -> float:
        df = self.df.get(term, 0)
        return math.log(1 + (self.doc_count - df + 0.5) / (df + 0.5))

    def scores(self, query: str) -> list[float]:
        query_terms = tokens(query)
        if not query_terms or not self.doc_count:
            return [0.0] * self.doc_count
        # Termo repetido na pergunta conta de novo, como na versão original.
        weights = [(term, self.idf(term)) for term in query_terms if term in self.df]
        avgdl = self.avgdl or 1.0
        scored = []
        for counts, length in zip(self.tf, self.doc_len, strict=True):
            score = 0.0
            norm = self.k1 * (1 - self.b + self.b * (length or 1) / avgdl)
            for term, idf in weights:
                freq = counts.get(term, 0)
                if freq:
                    score += idf * freq * (self.k1 + 1) / (freq + norm)
            scored.append(score)
        return scored
