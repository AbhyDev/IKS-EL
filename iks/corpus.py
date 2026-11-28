import json
from math import log, sqrt
from threading import Lock
from unicodedata import category, normalize

from iks.config import ROOT, RUNTIME
from iks.models import Candidate, Example, Source, chronology


def load_catalog():
    sources = json.loads((ROOT / "data/sources.json").read_text(encoding="utf-8"))
    examples = json.loads((ROOT / "data/examples.json").read_text(encoding="utf-8"))
    return [Source.model_validate(row) for row in sources], [Example.model_validate(row) for row in examples]


def tokenize(text: str) -> list[str]:
    normalized = normalize("NFKC", text).casefold()
    return "".join(char if category(char)[0] in "LMN" else " " for char in normalized).split()


STOP = set("a an and are as at by for from in is it of on or that the to use using was which with method said having".split())


def words(text: str) -> set[str]:
    return set(tokenize(text)) - STOP


def matched_concepts(text: str, source: Source) -> list[tuple[str, str]]:
    """Find the original span for each documented concept, including Indic scripts."""
    tokens = []
    spans = []
    start = None
    for index, char in enumerate(text + " "):
        if category(char)[0] in "LMN":
            if start is None:
                start = index
        elif start is not None:
            tokens.append(normalize("NFKC", text[start:index]).casefold())
            spans.append((start, index))
            start = None

    found = []
    for group in source.concepts:
        for alias in group:
            needle = tokenize(alias)
            if not needle:
                continue
            position = next((i for i in range(len(tokens)) if tokens[i:i + len(needle)] == needle), None)
            if position is not None:
                end = spans[position + len(needle) - 1][1]
                found.append((group[0], text[spans[position][0]:end]))
                break
    return found


class DenseSearch:
    model_name = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

    def __init__(self):
        self.lock = Lock()
        self.model = None
        self.key = None
        self.vectors = None
        self.unavailable = False

    def scores(self, query: str, sources: list[Source]) -> dict[str, float]:
        from fastembed import TextEmbedding

        documents = tuple(f"{source.title}. {source.passage}" for source in sources)
        with self.lock:
            if self.unavailable:
                raise RuntimeError("Multilingual embedding model unavailable")
            try:
                if self.model is None:
                    self.model = TextEmbedding(self.model_name, cache_dir=str(RUNTIME / "models"), threads=2)
                if documents != self.key:
                    self.vectors = list(self.model.embed(documents))
                    self.key = documents
                (query_vector,) = self.model.query_embed(query)
            except Exception:
                self.unavailable = True
                raise
            query_norm = sqrt(float(query_vector @ query_vector))
            scores = {}
            for source, vector in zip(sources, self.vectors, strict=True):
                norm = sqrt(float(vector @ vector)) * query_norm
                scores[source.id] = max(-1.0, min(1.0, float(vector @ query_vector) / norm)) if norm else 0.0
            return scores


class SearchIndex:
    def __init__(self, dense: DenseSearch | None = None):
        self.dense = dense

    def search(self, query, sources, priority_date=None, *, limit=3, keyword=False, expansions=None):
        search_words = words(query)
        expanded = " ".join([query, *(expansions or [])])
        expanded_words = words(expanded)
        docs = [words(f"{source.title} {source.passage}") for source in sources]
        dense_scores = {}
        strategy = "Keyword matching" if keyword else "Lexical + multilingual concepts"
        if self.dense and sources and not keyword:
            try:
                dense_scores = self.dense.scores(expanded, sources)
                strategy = "Multilingual embeddings + lexical + concepts"
            except Exception:
                strategy += " (embedding model unavailable)"

        def weight(term):
            return 1 + log((len(docs) + 1) / (1 + sum(term in doc for doc in docs)))

        candidates = []
        for source, doc in zip(sources, docs, strict=True):
            overlap = search_words & doc
            lexical = min(1.0, sum(map(weight, overlap)) / 8)
            if keyword:
                score = lexical
            else:
                hybrid_overlap = expanded_words & doc
                lexical = min(1.0, sum(map(weight, hybrid_overlap)) / 8)
                concepts = min(1.0, len(matched_concepts(expanded, source)) / 2)
                similarity = max(0.0, (dense_scores.get(source.id, 0) - 0.28) / 0.72)
                score = 0.36 * lexical + 0.42 * concepts + 0.22 * similarity
            if score > 0.025:
                candidates.append(Candidate(source=source, score=round(score, 4), chronology=chronology(source, priority_date)))
        candidates.sort(key=lambda item: (-item.score, item.source.id))
        return candidates[:limit], strategy
