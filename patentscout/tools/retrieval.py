"""Keyword, meaning-based and combined search over the patent collection.

Owner: Kapil. Exact work only: tokenizing, BM25 scoring, embedding
similarity, the filing-date filter and every ranking decision run here in
code, never in the model (CLAUDE.md section 6.1).

- Keyword search: BM25 over title, abstract and all claims (D2), stored as a
  sparse inverted index so the full collection fits in memory. Scores match
  the Okapi BM25 used before (k1 1.5, b 0.75, idf floor 0.25 x mean idf).
- Meaning-based search: FAISS inner product over normalized embeddings of
  title, abstract and first independent claim (D7).
- Combined search: reciprocal rank fusion of the two, weights from config (D8).
- Date filter: only patents filed strictly before the cutoff date are ever
  scored, ranked or returned (section 6.2).
"""

from __future__ import annotations

import json
import logging
import re
from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable, Iterable, Optional, Sequence

import faiss
import numpy as np
import pyarrow.parquet as pq

from patentscout.config import Config
from patentscout.state import Candidate, Claim, PatentRecord

logger = logging.getLogger(__name__)

Embedder = Callable[[list[str]], np.ndarray]
"""Maps texts to an (n, d) float32 array of L2-normalized vectors."""

COLLECTION_FILE = "collection.parquet"
INDEX_DIRNAME = "index"
META_FILE = "meta.json"
KEYWORD_FILE = "keyword.npz"
FAISS_FILE = "semantic.faiss"
EMBED_BATCH_SIZE = 64
LOAD_BATCH_ROWS = 2000

# Okapi BM25 constants. These are the algorithm's standard values (the same
# defaults rank_bm25 used before this index replaced it), not tuning knobs.
BM25_K1 = 1.5
BM25_B = 0.75
BM25_EPSILON = 0.25

_TOKEN = re.compile(r"[a-z0-9]+")
_DEPENDENT_CLAIM = re.compile(r"\bclaims?\s+\d+", re.IGNORECASE)


class IndexMismatchError(RuntimeError):
    """Raised when the saved index is missing or does not match the config."""


def tokenize(text: str) -> list[str]:
    """Lowercase alphanumeric tokens for BM25."""
    return _TOKEN.findall(text.lower())


def first_independent_claim(claims: Sequence[Claim]) -> str:
    """Return the first claim that does not refer to another claim."""
    for claim in sorted(claims, key=lambda c: c.number):
        if not _DEPENDENT_CLAIM.search(claim.text):
            return claim.text
    return claims[0].text if claims else ""


def keyword_text(patent: PatentRecord) -> str:
    """Text indexed for keyword search: title, abstract and all claims (D2)."""
    claims = " ".join(c.text for c in sorted(patent.claims, key=lambda c: c.number))
    return f"{patent.title} {patent.abstract} {claims}"


def embedding_text(patent: PatentRecord) -> str:
    """Text embedded for meaning-based search: title, abstract, first independent claim (D7)."""
    return f"{patent.title}. {patent.abstract} {first_independent_claim(patent.claims)}"


def sentence_transformer_embedder(model_name: str) -> Embedder:
    """Load the local sentence-transformers model named in config (D7)."""
    from sentence_transformers import SentenceTransformer

    model = SentenceTransformer(model_name)

    def embed(texts: list[str]) -> np.ndarray:
        """Embed texts as normalized float32 vectors."""
        vectors = model.encode(
            list(texts),
            batch_size=EMBED_BATCH_SIZE,
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=len(texts) > 1000,
        )
        return np.ascontiguousarray(vectors, dtype=np.float32)

    return embed


def load_collection(path: Path) -> list[PatentRecord]:
    """Read every patent from collection.parquet; each row is one PatentRecord."""
    if not path.exists():
        raise FileNotFoundError(
            f"Collection not found at {path}. Build it with scripts/build_collection.py."
        )
    records: list[PatentRecord] = []
    for batch in pq.ParquetFile(path).iter_batches(batch_size=LOAD_BATCH_ROWS):
        records.extend(PatentRecord.model_validate(row) for row in batch.to_pylist())
    return records


def reciprocal_rank_fusion(
    ranked_lists: Sequence[Sequence[str]], weights: Sequence[float], k: int
) -> list[tuple[str, float]]:
    """Fuse ranked id lists: score = sum of weight / (k + rank). Ties break by id."""
    scores: dict[str, float] = {}
    for ranked, weight in zip(ranked_lists, weights):
        for rank, patent_id in enumerate(ranked, start=1):
            scores[patent_id] = scores.get(patent_id, 0.0) + weight / (k + rank)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


@dataclass
class KeywordIndex:
    """Okapi BM25 over an inverted index: for each term, the documents and counts."""

    vocab: dict[str, int]
    offsets: np.ndarray  # int64, len(vocab) + 1; postings of term t are offsets[t]:offsets[t+1]
    doc_ids: np.ndarray  # int32 document positions, ascending within each term
    term_counts: np.ndarray  # int32 count of the term in that document
    doc_lengths: np.ndarray  # int64 tokens per document
    idf: np.ndarray  # float64 per term

    @classmethod
    def build(cls, texts: Iterable[str]) -> "KeywordIndex":
        """Tokenize one text at a time and build the postings without keeping token lists."""
        vocab: dict[str, int] = {}
        term_chunks: list[np.ndarray] = []
        count_chunks: list[np.ndarray] = []
        lengths: list[int] = []
        for text in texts:
            counts = Counter(tokenize(text))
            lengths.append(sum(counts.values()))
            term_chunks.append(
                np.fromiter(
                    (vocab.setdefault(term, len(vocab)) for term in counts),
                    dtype=np.int32,
                    count=len(counts),
                )
            )
            count_chunks.append(np.fromiter(counts.values(), dtype=np.int32, count=len(counts)))
        if not lengths:
            raise ValueError("Cannot build a keyword index over no documents")
        terms = np.concatenate(term_chunks)
        docs = np.repeat(
            np.arange(len(lengths), dtype=np.int32), [chunk.size for chunk in term_chunks]
        )
        term_counts = np.concatenate(count_chunks)
        del term_chunks, count_chunks
        doc_freq = np.bincount(terms, minlength=len(vocab)).astype(np.int64)
        order = np.argsort(terms, kind="stable")
        del terms
        docs = docs[order]
        term_counts = term_counts[order]
        del order
        offsets = np.zeros(len(vocab) + 1, dtype=np.int64)
        np.cumsum(doc_freq, out=offsets[1:])
        doc_lengths = np.asarray(lengths, dtype=np.int64)
        return cls(
            vocab=vocab,
            offsets=offsets,
            doc_ids=docs,
            term_counts=term_counts,
            doc_lengths=doc_lengths,
            idf=okapi_idf(doc_freq, doc_lengths.size),
        )

    def scores(self, tokens: Sequence[str]) -> np.ndarray:
        """BM25 score of every document; a repeated query token counts each time."""
        scores = np.zeros(self.doc_lengths.size, dtype=np.float64)
        avgdl = self.doc_lengths.sum() / self.doc_lengths.size
        for token in tokens:
            term = self.vocab.get(token)
            if term is None:
                continue
            start, end = self.offsets[term], self.offsets[term + 1]
            docs = self.doc_ids[start:end]
            freq = self.term_counts[start:end].astype(np.float64)
            norm = BM25_K1 * (1 - BM25_B + BM25_B * self.doc_lengths[docs] / avgdl)
            scores[docs] += self.idf[term] * (freq * (BM25_K1 + 1) / (freq + norm))
        return scores

    def save(self, path: Path) -> None:
        """Write the index as plain arrays (no pickle)."""
        terms = [""] * len(self.vocab)
        for term, position in self.vocab.items():
            terms[position] = term
        np.savez(
            path,
            vocab=np.frombuffer("\n".join(terms).encode("utf-8"), dtype=np.uint8),
            offsets=self.offsets,
            doc_ids=self.doc_ids,
            term_counts=self.term_counts,
            doc_lengths=self.doc_lengths,
            idf=self.idf,
        )

    @classmethod
    def load(cls, path: Path) -> "KeywordIndex":
        """Read an index written by `save`."""
        with np.load(path, allow_pickle=False) as data:
            terms = data["vocab"].tobytes().decode("utf-8").split("\n")
            return cls(
                vocab={term: position for position, term in enumerate(terms)},
                offsets=data["offsets"],
                doc_ids=data["doc_ids"],
                term_counts=data["term_counts"],
                doc_lengths=data["doc_lengths"],
                idf=data["idf"],
            )


def okapi_idf(doc_freq: np.ndarray, corpus_size: int) -> np.ndarray:
    """Okapi idf; negative values are floored at epsilon times the mean idf."""
    idf = np.log(corpus_size - doc_freq + 0.5) - np.log(doc_freq + 0.5)
    floor = BM25_EPSILON * (idf.sum() / idf.size) if idf.size else 0.0
    return np.where(idf < 0, floor, idf)


@dataclass
class SearchIndex:
    """Both indexes plus the per-patent metadata the date filter needs."""

    patent_ids: list[str]
    filing_dates: np.ndarray  # datetime64[D], aligned with patent_ids
    id_order: np.ndarray  # rank of each patent_id in sorted order, for tie-breaks
    keyword: KeywordIndex
    vectors: faiss.Index
    embedding_model: str

    @classmethod
    def build(
        cls,
        patents: Sequence[PatentRecord],
        embedder: Embedder,
        embedding_model: str,
        vectors: Optional[np.ndarray] = None,
    ) -> "SearchIndex":
        """Build BM25 and FAISS indexes; pass `vectors` to reuse saved embeddings."""
        if not patents:
            raise ValueError("Cannot build an index over an empty collection")
        ids = [p.patent_id for p in patents]
        if len(set(ids)) != len(ids):
            raise ValueError("Collection has duplicate patent_id values")
        if vectors is None:
            vectors = embedder([embedding_text(p) for p in patents])
        vectors = np.ascontiguousarray(vectors, dtype=np.float32)
        if vectors.shape[0] != len(ids):
            raise ValueError("Need exactly one embedding per patent")
        index = faiss.IndexFlatIP(vectors.shape[1])
        index.add(vectors)
        return cls(
            patent_ids=ids,
            filing_dates=np.array([p.filing_date for p in patents], dtype="datetime64[D]"),
            id_order=np.argsort(np.argsort(np.array(ids, dtype=object))),
            keyword=KeywordIndex.build(keyword_text(p) for p in patents),
            vectors=index,
            embedding_model=embedding_model,
        )

    def save(self, directory: Path) -> None:
        """Write the index files into `directory`."""
        directory.mkdir(parents=True, exist_ok=True)
        meta = {
            "patent_ids": self.patent_ids,
            "filing_dates": [str(d) for d in self.filing_dates],
            "embedding_model": self.embedding_model,
            "count": len(self.patent_ids),
            "dimension": self.vectors.d,
            "built_at": datetime.now(timezone.utc).isoformat(),
        }
        (directory / META_FILE).write_text(json.dumps(meta), encoding="utf-8")
        self.keyword.save(directory / KEYWORD_FILE)
        faiss.write_index(self.vectors, str(directory / FAISS_FILE))

    @classmethod
    def load(cls, directory: Path) -> "SearchIndex":
        """Read index files written by `save` (our own files in DATA_DIR only)."""
        meta_path = directory / META_FILE
        if not meta_path.exists():
            raise FileNotFoundError(
                f"Search index not found at {directory}. Run scripts/build_index.py."
            )
        if not (directory / KEYWORD_FILE).exists():
            raise FileNotFoundError(
                f"Keyword index {KEYWORD_FILE} missing in {directory}. Rerun scripts/build_index.py."
            )
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        ids = meta["patent_ids"]
        return cls(
            patent_ids=ids,
            filing_dates=np.array(meta["filing_dates"], dtype="datetime64[D]"),
            id_order=np.argsort(np.argsort(np.array(ids, dtype=object))),
            keyword=KeywordIndex.load(directory / KEYWORD_FILE),
            vectors=faiss.read_index(str(directory / FAISS_FILE)),
            embedding_model=meta["embedding_model"],
        )


def index_dir(config: Config) -> Path:
    """Where the built index lives: DATA_DIR/index."""
    return config.data_dir / INDEX_DIRNAME


class Retriever:
    """Keyword, meaning-based and combined search with the date filter in code."""

    def __init__(
        self,
        config: Config,
        collection: Sequence[PatentRecord],
        embedder: Optional[Embedder] = None,
    ):
        """Build in-memory indexes over `collection` (tests, small sets)."""
        self.config = config
        self._embedder = embedder
        self.index = SearchIndex.build(collection, self._get_embedder(), config.embedding_model)

    @classmethod
    def load(cls, config: Config, embedder: Optional[Embedder] = None) -> "Retriever":
        """Load the index built by scripts/build_index.py from DATA_DIR."""
        index = SearchIndex.load(index_dir(config))
        if index.embedding_model != config.embedding_model:
            raise IndexMismatchError(
                f"Index was built with {index.embedding_model} but config says "
                f"{config.embedding_model}. Rebuild the index."
            )
        retriever = cls.__new__(cls)
        retriever.config = config
        retriever._embedder = embedder
        retriever.index = index
        return retriever

    def _get_embedder(self) -> Embedder:
        """Return the embedder, loading the real model only on first use."""
        if self._embedder is None:
            self._embedder = sentence_transformer_embedder(self.config.embedding_model)
        return self._embedder

    def _eligible(self, cutoff_date: date) -> np.ndarray:
        """Boolean mask of patents filed strictly before the cutoff (rule 6.2)."""
        return self.index.filing_dates < np.datetime64(cutoff_date, "D")

    def _ranked(
        self, scores: np.ndarray, mask: np.ndarray, top_k: int, method: str
    ) -> list[Candidate]:
        """Sort masked positions by score (desc) then patent_id; keep top_k."""
        positions = np.flatnonzero(mask)
        if positions.size == 0 or top_k <= 0:
            return []
        order = np.lexsort((self.index.id_order[positions], -scores[positions]))
        return [
            Candidate(
                patent_id=self.index.patent_ids[pos],
                rank=rank,
                score=float(scores[pos]),
                method=method,  # type: ignore[arg-type]
            )
            for rank, pos in enumerate(positions[order[:top_k]], start=1)
        ]

    def keyword_search(self, query: str, cutoff_date: date, top_k: int) -> list[Candidate]:
        """BM25 search; only patents with a positive score are returned."""
        tokens = tokenize(query)
        if not tokens:
            return []
        scores = self.index.keyword.scores(tokens)
        return self._ranked(scores, self._eligible(cutoff_date) & (scores > 0), top_k, "keyword")

    def semantic_search(self, query: str, cutoff_date: date, top_k: int) -> list[Candidate]:
        """FAISS cosine search restricted to date-eligible patents (D7)."""
        eligible = np.flatnonzero(self._eligible(cutoff_date)).astype(np.int64)
        k = min(top_k, eligible.size)
        if k <= 0:
            return []
        vector = np.ascontiguousarray(self._get_embedder()([query]), dtype=np.float32)
        params = faiss.SearchParameters(sel=faiss.IDSelectorBatch(eligible))
        distances, positions = self.index.vectors.search(vector, k, params=params)
        scores = np.full(len(self.index.patent_ids), -np.inf)
        mask = np.zeros(len(self.index.patent_ids), dtype=bool)
        for score, pos in zip(distances[0], positions[0]):
            if pos >= 0:
                scores[pos] = score
                mask[pos] = True
        return self._ranked(scores, mask & self._eligible(cutoff_date), top_k, "semantic")

    def combined_search(self, query: str, cutoff_date: date, top_k: int) -> list[Candidate]:
        """Reciprocal rank fusion of keyword and meaning-based results (D8)."""
        keyword = [c.patent_id for c in self.keyword_search(query, cutoff_date, top_k)]
        semantic = [c.patent_id for c in self.semantic_search(query, cutoff_date, top_k)]
        fused = reciprocal_rank_fusion(
            [keyword, semantic],
            [self.config.fusion_weight_keyword, self.config.fusion_weight_semantic],
            self.config.rrf_k,
        )
        return [
            Candidate(patent_id=pid, rank=rank, score=score, method="combined")
            for rank, (pid, score) in enumerate(fused[:top_k], start=1)
        ]
