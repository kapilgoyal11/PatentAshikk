"""Step B: build the battery patent collection from the bulk files. Owner: Albarrak.

Reads the downloaded PatentsView tables (patentscout.data_pipeline.sources),
keeps the D1 scope with the D2 text fields, and writes to DATA_DIR:
- collection.parquet: one PatentRecord per patent (CLAUDE.md section 5)
- examiner_citations.parquet: citing patent, cited patent, category (D3)
- manifest.json: scope, sources with checksums, row counts, bad rows
plus the D4/D5 candidate lists under testcases/candidates/.

Bad rows never stop the build: each one is logged and counted under a reason
in the manifest.
"""

from __future__ import annotations

import csv
import hashlib
import json
import logging
from collections import Counter, defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
from pydantic import ValidationError

from patentscout.data_pipeline import scope, sources
from patentscout.data_pipeline.raw_files import BadRows, iter_chunks
from patentscout.data_pipeline.sources import SourceTable
from patentscout.state import Claim, PatentRecord

logger = logging.getLogger(__name__)

COLLECTION_FILE = "collection.parquet"
CITATIONS_FILE = "examiner_citations.parquet"
MANIFEST_FILE = "manifest.json"
EARLIEST_PATENT_DATE = date(1790, 7, 31)  # first U.S. patent; anything earlier is a typo

CANDIDATE_COLUMNS = (
    "patent_id",
    "domain",
    "owner",
    "title",
    "abstract",
    "filing_date",
    "grant_date",
    "examiner_cited_in_collection_count",
    "examiner_cited_ids_in_collection",
    "examiner_cited_outside_count",
    "examiner_cited_in_collection_filed_on_or_after_filing_date",
    "other_domains",
)

_COLLECTION_SCHEMA = pa.schema(
    [
        ("patent_id", pa.string()),
        ("title", pa.string()),
        ("abstract", pa.string()),
        ("claims", pa.list_(pa.struct([("number", pa.int32()), ("text", pa.string())]))),
        ("filing_date", pa.date32()),
        ("grant_date", pa.date32()),
        ("cpc_codes", pa.list_(pa.string())),
    ]
)
_CITATION_SCHEMA = pa.schema(
    [
        ("citing_patent_id", pa.string()),
        ("cited_patent_id", pa.string()),
        ("category", pa.string()),
        ("cited_in_collection", pa.bool_()),
    ]
)


@dataclass
class BuildLog:
    """Row counts per source file and excluded rows per reason, for the manifest."""

    rows_read: dict[str, int] = field(default_factory=dict)
    malformed_rows: dict[str, int] = field(default_factory=dict)
    excluded: Counter = field(default_factory=Counter)

    def read(self, raw_dir: Path, table: SourceTable) -> Iterator[pd.DataFrame]:
        """Stream a source table, counting rows read and malformed rows skipped."""
        bad = BadRows()
        logger.info("Reading %s", table.file)
        for chunk in iter_chunks(raw_dir / table.file, usecols=list(table.columns), bad_rows=bad):
            self.rows_read[table.file] = self.rows_read.get(table.file, 0) + len(chunk)
            yield chunk
        self.malformed_rows[table.file] = bad.count

    def exclude(self, reason: str, count: int) -> None:
        """Record `count` rows or patents dropped for `reason`."""
        if count:
            self.excluded[reason] += int(count)
            logger.info("Excluded %d: %s", count, reason)


@dataclass
class Patents:
    """The in-scope patents as columns keyed by patent_id, before assembly."""

    meta: pd.DataFrame  # index patent_id; title, grant_date, filing_date
    cpc: dict[str, list[str]]
    abstracts: dict[str, str] = field(default_factory=dict)
    claims: dict[str, list[Claim]] = field(default_factory=dict)


def parse_dates(values: pd.Series) -> pd.Series:
    """Parse YYYY-MM-DD text to dates; unreadable or impossible dates become None.

    A date before the first U.S. patent (1790-07-31) is a data-entry error,
    like the year 1074 seen in g_application, and counts as unreadable.
    """
    parsed = pd.to_datetime(values, format="%Y-%m-%d", errors="coerce")
    return parsed.dt.date.where(parsed >= pd.Timestamp(EARLIEST_PATENT_DATE), None)


def _keep_first(frame: pd.DataFrame, log: BuildLog, what: str) -> pd.DataFrame:
    """Drop repeated patent_id rows, counting them."""
    duplicated = frame["patent_id"].duplicated(keep="first")
    log.exclude(f"{what}: repeated patent_id row", duplicated.sum())
    return frame[~duplicated]


def read_cpc_scope(raw_dir: Path, log: BuildLog) -> dict[str, list[str]]:
    """Find patents with any in-scope CPC code (D1) and collect all their current codes."""
    cache: dict[str, bool] = {}
    in_scope_ids: set[str] = set()
    for chunk in log.read(raw_dir, sources.CPC):
        for code in chunk["cpc_group"].unique():
            if code not in cache:
                cache[code] = scope.in_scope(code)
        mask = chunk["cpc_group"].map(cache)
        in_scope_ids.update(chunk.loc[mask, "patent_id"])
    codes: dict[str, set[str]] = defaultdict(set)
    second_pass = BuildLog()
    for chunk in second_pass.read(raw_dir, sources.CPC):
        kept = chunk[chunk["patent_id"].isin(in_scope_ids)]
        for patent_id, code in zip(kept["patent_id"], kept["cpc_group"]):
            codes[patent_id].add(code.strip())
    return {patent_id: sorted(found) for patent_id, found in codes.items()}


def read_patent_meta(raw_dir: Path, ids: set[str], log: BuildLog) -> pd.DataFrame:
    """Title and grant date of in-scope U.S. utility patents granted from 2001 (D1)."""
    parts = [chunk[chunk["patent_id"].isin(ids)] for chunk in log.read(raw_dir, sources.PATENT)]
    frame = _keep_first(pd.concat(parts, ignore_index=True), log, sources.PATENT.file)
    not_utility = frame["patent_type"] != sources.UTILITY_TYPE
    log.exclude("not a utility patent", not_utility.sum())
    frame = frame[~not_utility]
    withdrawn = frame["withdrawn"].str.strip() == sources.WITHDRAWN_FLAG
    log.exclude("withdrawn patent", withdrawn.sum())
    frame = frame[~withdrawn].assign(grant_date=lambda f: parse_dates(f["patent_date"]))
    no_date = frame["grant_date"].isna()
    log.exclude("unreadable grant date", no_date.sum())
    frame = frame[~no_date]
    too_old = frame["grant_date"] < scope.GRANT_FROM
    log.exclude(f"granted before {scope.GRANT_FROM}", too_old.sum())
    frame = frame[~too_old].assign(title=lambda f: f["patent_title"].str.strip())
    no_title = frame["title"] == ""
    log.exclude("missing title", no_title.sum())
    frame = frame[~no_title]
    return frame.set_index("patent_id")[["title", "grant_date"]]


def add_filing_dates(raw_dir: Path, meta: pd.DataFrame, log: BuildLog) -> pd.DataFrame:
    """Attach the filing date; drop patents whose date is missing, unreadable or after grant."""
    ids = set(meta.index)
    parts = [chunk[chunk["patent_id"].isin(ids)] for chunk in log.read(raw_dir, sources.APPLICATION)]
    frame = _keep_first(pd.concat(parts, ignore_index=True), log, sources.APPLICATION.file)
    filing = pd.Series(parse_dates(frame["filing_date"]).values, index=frame["patent_id"].values)
    meta = meta.assign(filing_date=filing.reindex(meta.index))
    bad = meta["filing_date"].isna()
    log.exclude("missing or unreadable filing date", bad.sum())
    meta = meta[~bad]
    after_grant = meta["filing_date"] > meta["grant_date"]
    log.exclude("filing date after grant date", after_grant.sum())
    return meta[~after_grant]


def read_abstracts(raw_dir: Path, ids: set[str], log: BuildLog) -> dict[str, str]:
    """Abstract text per patent (D2)."""
    abstracts: dict[str, str] = {}
    for chunk in log.read(raw_dir, sources.ABSTRACT):
        kept = chunk[chunk["patent_id"].isin(ids)]
        for patent_id, text in zip(kept["patent_id"], kept["patent_abstract"]):
            abstracts.setdefault(patent_id, " ".join(text.split()))
    return abstracts


def _claim_numbers(chunk: pd.DataFrame) -> pd.Series:
    """Claim number from claim_number, falling back to claim_sequence + 1."""
    number = pd.to_numeric(chunk["claim_number"], errors="coerce")
    fallback = pd.to_numeric(chunk["claim_sequence"], errors="coerce") + 1
    return number.fillna(fallback)


def read_claims(raw_dir: Path, meta: pd.DataFrame, log: BuildLog) -> dict[str, list[Claim]]:
    """Claims per patent (D2), read from the claims file of each grant year."""
    claims: dict[str, dict[int, str]] = defaultdict(dict)
    years = sorted({grant.year for grant in meta["grant_date"]})
    ids = set(meta.index)
    for year in years:
        for chunk in log.read(raw_dir, sources.claims_table(year)):
            kept = chunk[chunk["patent_id"].isin(ids)]
            numbers = _claim_numbers(kept)
            log.exclude("claim row with no usable claim number", numbers.isna().sum())
            for patent_id, number, text in zip(kept["patent_id"], numbers, kept["claim_text"]):
                if pd.isna(number):
                    continue  # counted above
                text = " ".join(text.split())
                if not text:
                    log.exclude("empty claim text", 1)
                    continue
                if int(number) in claims[patent_id]:
                    log.exclude("repeated claim number", 1)
                    continue
                claims[patent_id][int(number)] = text
    return {
        patent_id: [Claim(number=n, text=t) for n, t in sorted(by_number.items())]
        for patent_id, by_number in claims.items()
    }


def needed_claim_files(meta: pd.DataFrame) -> list[SourceTable]:
    """The claims files for every grant year in the collection."""
    return [sources.claims_table(year) for year in sorted({g.year for g in meta["grant_date"]})]


def assemble_records(patents: Patents, log: BuildLog) -> list[PatentRecord]:
    """Validate every patent into a PatentRecord, counting the ones that fail."""
    records: list[PatentRecord] = []
    for patent_id, row in patents.meta.sort_index().iterrows():
        try:
            records.append(
                PatentRecord(
                    patent_id=str(patent_id),
                    title=row["title"],
                    abstract=patents.abstracts.get(patent_id, ""),
                    claims=patents.claims.get(patent_id, []),
                    filing_date=row["filing_date"],
                    grant_date=row["grant_date"],
                    cpc_codes=patents.cpc.get(patent_id, []),
                )
            )
        except ValidationError as error:
            logger.warning("Patent %s failed validation: %s", patent_id, error)
            log.exclude("failed PatentRecord validation", 1)
    return records


def write_collection(records: list[PatentRecord], path: Path) -> None:
    """Write one row per PatentRecord to parquet."""
    rows = [record.model_dump() for record in records]
    table = pa.Table.from_pylist(rows, schema=_COLLECTION_SCHEMA)
    pq.write_table(table, path)


def read_collection(path: Path) -> list[PatentRecord]:
    """Read collection.parquet back into PatentRecords."""
    return [PatentRecord.model_validate(row) for row in pq.read_table(path).to_pylist()]


@dataclass
class Citations:
    """Examiner citations to granted U.S. patents, and counts of everything excluded."""

    examiner: pd.DataFrame  # citing_patent_id, cited_patent_id, category, cited_in_collection
    us_patent_by_category: dict[str, int]
    excluded_by_source: dict[str, dict[str, int]]


def _count_categories(raw_dir: Path, table: SourceTable, ids: set[str], log: BuildLog) -> dict[str, int]:
    """Count citations by category for citing patents in the collection."""
    counts: Counter = Counter()
    for chunk in log.read(raw_dir, table):
        kept = chunk[chunk["patent_id"].isin(ids)]
        if "citation_category" in kept:
            counts.update(kept["citation_category"].str.strip().replace("", "(blank)"))
        else:
            counts["all (file has no category column)"] += len(kept)
    return dict(sorted(counts.items()))


def read_citations(raw_dir: Path, ids: set[str], log: BuildLog) -> Citations:
    """Keep examiner citations to granted U.S. patents (D3); count all other citations."""
    parts = []
    category_counts: Counter = Counter()
    for chunk in log.read(raw_dir, sources.US_PATENT_CITATION):
        kept = chunk[chunk["patent_id"].isin(ids)]
        category_counts.update(kept["citation_category"].str.strip().replace("", "(blank)"))
        parts.append(kept[kept["citation_category"].str.strip() == sources.EXAMINER_CATEGORY])
    frame = pd.concat(parts, ignore_index=True)
    frame = frame.assign(cited=frame["citation_patent_id"].str.strip())
    no_cited = frame["cited"] == ""
    log.exclude("examiner citation with no cited patent id", no_cited.sum())
    frame = frame[~no_cited]
    repeated = frame.duplicated(["patent_id", "cited"])
    log.exclude("repeated examiner citation pair", repeated.sum())
    frame = frame[~repeated]
    examiner = pd.DataFrame(
        {
            "citing_patent_id": frame["patent_id"].values,
            "cited_patent_id": frame["cited"].values,
            "category": sources.EXAMINER_CATEGORY,
            "cited_in_collection": frame["cited"].isin(ids).values,
        }
    ).sort_values(["citing_patent_id", "cited_patent_id"], ignore_index=True)
    excluded = {
        table.file: _count_categories(raw_dir, table, ids, log)
        for table in (
            sources.US_APPLICATION_CITATION,
            sources.FOREIGN_CITATION,
            sources.OTHER_REFERENCE,
        )
    }
    return Citations(examiner, dict(sorted(category_counts.items())), excluded)


def write_citations(citations: Citations, path: Path) -> None:
    """Write the examiner citation list to parquet."""
    table = pa.Table.from_pandas(citations.examiner, schema=_CITATION_SCHEMA, preserve_index=False)
    pq.write_table(table, path)


def candidate_rows(records: list[PatentRecord], examiner: pd.DataFrame) -> dict[str, list[dict[str, str]]]:
    """Recent patents per domain meeting D4 and D5, newest grant first, at most 200 each."""
    by_id = {record.patent_id: record for record in records}
    cited = examiner.groupby("citing_patent_id")
    rows: dict[str, list[tuple[date, str, dict[str, str]]]] = defaultdict(list)
    for record in records:
        if record.grant_date < scope.CANDIDATE_GRANT_FROM or not record.claims:
            continue
        if record.patent_id not in cited.groups:
            continue
        group = cited.get_group(record.patent_id)
        inside = sorted(group.loc[group["cited_in_collection"], "cited_patent_id"])
        if len(inside) < scope.CANDIDATE_MIN_CITED_IN_COLLECTION:
            continue
        after_cutoff = sum(1 for p in inside if by_id[p].filing_date >= record.filing_date)
        domains = scope.domains_for_codes(record.cpc_codes)
        for domain in domains:
            rows[domain].append(
                (
                    record.grant_date,
                    record.patent_id,
                    {
                        "patent_id": record.patent_id,
                        "domain": domain,
                        "owner": scope.DOMAIN_OWNERS[domain],
                        "title": record.title,
                        "abstract": record.abstract,
                        "filing_date": record.filing_date.isoformat(),
                        "grant_date": record.grant_date.isoformat(),
                        "examiner_cited_in_collection_count": str(len(inside)),
                        "examiner_cited_ids_in_collection": ";".join(inside),
                        "examiner_cited_outside_count": str(int((~group["cited_in_collection"]).sum())),
                        "examiner_cited_in_collection_filed_on_or_after_filing_date": str(after_cutoff),
                        "other_domains": ";".join(d for d in domains if d != domain),
                    },
                )
            )
    return {
        domain: [row for _, _, row in sorted(rows.get(domain, []), key=lambda r: (r[0], r[1]), reverse=True)]
        for domain in scope.DOMAINS
    }


def write_candidates(rows: dict[str, list[dict[str, str]]], out_dir: Path) -> dict[str, dict[str, int]]:
    """Write testcases/candidates/<domain>.csv; return eligible and written counts."""
    out_dir.mkdir(parents=True, exist_ok=True)
    summary: dict[str, dict[str, int]] = {}
    for domain in scope.DOMAINS:
        eligible = rows.get(domain, [])
        written = eligible[: scope.CANDIDATES_PER_DOMAIN]
        with open(out_dir / f"{domain}.csv", "w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=CANDIDATE_COLUMNS)
            writer.writeheader()
            writer.writerows(written)
        summary[domain] = {"eligible": len(eligible), "written": len(written)}
    return summary


def sha256_of(path: Path) -> str:
    """SHA-256 of a file, read in 8 MB blocks."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(8 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _file_entry(path: Path, with_download_date: bool) -> dict[str, object]:
    """Name, size, checksum (and download date) of one file."""
    entry: dict[str, object] = {"file": path.name, "bytes": path.stat().st_size, "sha256": sha256_of(path)}
    if with_download_date:
        stamp = datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc)
        entry["downloaded"] = stamp.date().isoformat()
    return entry


def collection_summary(records: list[PatentRecord]) -> dict[str, object]:
    """Patent counts per domain and per D1 class, and how many lack text."""
    by_domain: Counter = Counter()
    by_rule: Counter = Counter()
    for record in records:
        by_domain.update(scope.domains_for_codes(record.cpc_codes))
        by_rule.update(scope.rules_for_codes(record.cpc_codes))
    return {
        "patents": len(records),
        "claims": sum(len(record.claims) for record in records),
        "patents_by_domain": dict(sorted(by_domain.items())),
        "patents_by_class": dict(sorted(by_rule.items())),
        "patents_missing_abstract": sum(1 for r in records if not r.abstract),
        "patents_missing_claims": sum(1 for r in records if not r.claims),
        "grant_date_range": [
            min(r.grant_date for r in records).isoformat() if records else None,
            max(r.grant_date for r in records).isoformat() if records else None,
        ],
    }


def citation_summary(citations: Citations) -> dict[str, object]:
    """Counts behind the D3 answer key."""
    examiner = citations.examiner
    return {
        "us_patent_citations_by_category": citations.us_patent_by_category,
        "examiner_citations_kept": len(examiner),
        "examiner_cited_inside_collection": int(examiner["cited_in_collection"].sum()),
        "examiner_cited_outside_collection": int((~examiner["cited_in_collection"]).sum()),
        "excluded_citations_by_file": citations.excluded_by_source,
    }


@dataclass
class BuildResult:
    """What one build produced."""

    records: list[PatentRecord]
    citations: Citations
    candidates: dict[str, dict[str, int]]
    manifest: dict[str, object]


def build(
    raw_dir: Path,
    data_dir: Path,
    candidates_dir: Path,
    git_commit: str = "",
) -> BuildResult:
    """Run the whole build; raise FileNotFoundError listing any missing source file."""
    missing = sources.missing_files(raw_dir, sources.CORE_TABLES)
    if missing:
        raise FileNotFoundError(sources.describe_missing(raw_dir, missing))
    log = BuildLog()
    cpc = read_cpc_scope(raw_dir, log)
    meta = read_patent_meta(raw_dir, set(cpc), log)
    meta = add_filing_dates(raw_dir, meta, log)
    claim_files = needed_claim_files(meta)
    missing = sources.missing_files(raw_dir, claim_files)
    if missing:
        raise FileNotFoundError(sources.describe_missing(raw_dir, missing))
    ids = set(meta.index)
    patents = Patents(meta=meta, cpc=cpc)
    patents.abstracts = read_abstracts(raw_dir, ids, log)
    patents.claims = read_claims(raw_dir, meta, log)
    records = assemble_records(patents, log)
    collection_ids = {record.patent_id for record in records}
    citations = read_citations(raw_dir, collection_ids, log)

    data_dir.mkdir(parents=True, exist_ok=True)
    write_collection(records, data_dir / COLLECTION_FILE)
    write_citations(citations, data_dir / CITATIONS_FILE)
    candidates = write_candidates(candidate_rows(records, citations.examiner), candidates_dir)

    manifest = {
        "built_at": datetime.now(tz=timezone.utc).isoformat(timespec="seconds"),
        "git_commit": git_commit,
        "scope": scope.describe(),
        "sources": [
            _file_entry(raw_dir / table.file, with_download_date=True)
            for table in (*sources.CORE_TABLES, *claim_files)
        ],
        "rows_read": log.rows_read,
        "malformed_rows_skipped": log.malformed_rows,
        "excluded": dict(sorted(log.excluded.items())),
        "collection": collection_summary(records),
        "citations": citation_summary(citations),
        "candidates": candidates,
        "outputs": [
            _file_entry(data_dir / name, with_download_date=False)
            for name in (COLLECTION_FILE, CITATIONS_FILE)
        ]
        + [
            _file_entry(candidates_dir / f"{domain}.csv", with_download_date=False)
            for domain in scope.DOMAINS
        ],
    }
    (data_dir / MANIFEST_FILE).write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return BuildResult(records, citations, candidates, manifest)
