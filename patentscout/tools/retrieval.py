"""Keyword, meaning-based and combined search over the patent collection.

Owner: Kapil. Exact work only: tokenizing, BM25 scoring, embedding
similarity, the filing-date filter and every ranking decision run here in
code, never in the model (CLAUDE.md section 6.1).

- Keyword search: BM25 over title, abstract and all claims (D2).
- Meaning-based search: FAISS inner product over normalized embeddings of
  title, abstract and first independent claim (D7).
- Combined search: reciprocal rank fusion of the two, weights from config (D8).
- Date filter: only patents filed strictly before the cutoff date are ever
  scored, ranked or returned (section 6.2).
"""

from __future__ import annotations

import json
import logging
import pickle
import re
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Callable, Optional, Sequence

import faiss
import numpy as np
import pyarrow.parquet as pq
from rank_bm25 import BM25Okapi

from patentscout.config import Config
from patentscout.state import Candidate, Claim, PatentRecord

logger = logging.getLogger(__name__)

Embedder = Callable[[list[str]], np.ndarray]
"""Maps texts to an (n, d) float32 array of L2-normalized vectors."""

COLLECTION_FILE = "collection.parquet"
INDEX_DIRNAME = "index"
META_FILE = "meta.json"
BM25_FILE = "bm25.pkl"
FAISS_FILE = "semantic.faiss"
EMBED_BATCH_SIZE = 64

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
    return [PatentRecord.model_validate(row) for row in pq.read_table(path).to_pylist()]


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
class SearchIndex:
    """Both indexes plus the per-patent metadata the date filter needs."""

    patent_ids: list[str]
    filing_dates: np.ndarray  # datetime64[D], aligned with patent_ids
    id_order: np.ndarray  # rank of each patent_id in sorted order, for tie-breaks
    bm25: BM25Okapi
    vectors: faiss.Index
    embedding_model: str

    @classmethod
    def build(
        cls, patents: Sequence[PatentRecord], embedder: Embedder, embedding_model: str
    ) -> "SearchIndex":
        """Build BM25 and FAISS indexes over the given patents."""
        if not patents:
            raise ValueError("Cannot build an index over an empty collection")
        ids = [p.patent_id for p in patents]
        if len(set(ids)) != len(ids):
            raise ValueError("Collection has duplicate patent_id values")
        vectors = np.ascontiguousarray(
            embedder([embedding_text(p) for p in patents]), dtype=np.float32
        )
        index = faiss.IndexFlatIP(vectors.shape[1])
        index.add(vectors)
        return cls(
            patent_ids=ids,
            filing_dates=np.array([p.filing_date for p in patents], dtype="datetime64[D]"),
            id_order=np.argsort(np.argsort(np.array(ids, dtype=object))),
            bm25=BM25Okapi([tokenize(keyword_text(p)) for p in patents]),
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
        with open(directory / BM25_FILE, "wb") as handle:
            pickle.dump(self.bm25, handle)
        faiss.write_index(self.vectors, str(directory / FAISS_FILE))

    @classmethod
    def load(cls, directory: Path) -> "SearchIndex":
        """Read index files written by `save` (our own files in DATA_DIR only)."""
        meta_path = directory / META_FILE
        if not meta_path.exists():
            raise FileNotFoundError(
                f"Search index not found at {directory}. Run scripts/build_index.py."
            )
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        ids = meta["patent_ids"]
        with open(directory / BM25_FILE, "rb") as handle:
            bm25 = pickle.load(handle)
        return cls(
            patent_ids=ids,
            filing_dates=np.array(meta["filing_dates"], dtype="datetime64[D]"),
            id_order=np.argsort(np.argsort(np.array(ids, dtype=object))),
            bm25=bm25,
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
        scores = np.asarray(self.index.bm25.get_scores(tokens), dtype=np.float64)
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
