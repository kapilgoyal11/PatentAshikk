"""Step B build on synthetic raw files that copy the real PatentsView columns."""

from __future__ import annotations

import csv
import json
import shutil
import zipfile
from pathlib import Path

import pyarrow.parquet as pq
import pytest

from patentscout.data_pipeline.build import (
    CANDIDATE_COLUMNS,
    CITATIONS_FILE,
    COLLECTION_FILE,
    MANIFEST_FILE,
    BuildResult,
    build,
)
from patentscout.testcase import load_testcase
from patentscout.tools.retrieval import load_collection

import scripts.build_collection as build_script
import scripts.new_testcase as new_testcase

RAW_FIXTURES = Path(__file__).resolve().parent / "fixtures" / "raw_bulk"


def _zip_fixtures(raw_dir: Path) -> Path:
    """Zip each fixture TSV the way the portal ships it: name.tsv.zip with one member."""
    raw_dir.mkdir(parents=True)
    for tsv in RAW_FIXTURES.glob("*.tsv"):
        with zipfile.ZipFile(raw_dir / f"{tsv.name}.zip", "w", zipfile.ZIP_DEFLATED) as archive:
            archive.write(tsv, arcname=tsv.name)
    return raw_dir


@pytest.fixture()
def built(tmp_path: Path) -> tuple[BuildResult, Path, Path]:
    """Run the build once on the fixtures."""
    raw_dir = _zip_fixtures(tmp_path / "raw")
    data_dir = tmp_path / "data"
    candidates_dir = tmp_path / "candidates"
    result = build(raw_dir, data_dir, candidates_dir, git_commit="abc123")
    return result, data_dir, candidates_dir


def _read_csv(path: Path) -> list[dict[str, str]]:
    """Rows of a candidate CSV."""
    with open(path, newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_collection_scope(built: tuple[BuildResult, Path, Path]) -> None:
    """Only in-scope, utility, 2001+, not withdrawn patents with a sane filing date are kept."""
    result, data_dir, _ = built
    ids = [record.patent_id for record in load_collection(data_dir / COLLECTION_FILE)]
    assert ids == ["TST0001", "TST0002", "TST0003", "TST0004", "TST0005", "TST0011", "TST0012", "TST0013"]
    excluded = result.manifest["excluded"]
    assert excluded["not a utility patent"] == 1  # TST0006
    assert excluded["granted before 2001-01-01"] == 1  # TST0007
    assert excluded["withdrawn patent"] == 1  # TST0008
    assert excluded["missing or unreadable filing date"] == 1  # TST0009, year 1074


def test_records_carry_d2_text_and_codes(built: tuple[BuildResult, Path, Path]) -> None:
    """Title, abstract and claims are kept; claims are ordered, de-duplicated and non-empty."""
    _, data_dir, _ = built
    records = {r.patent_id: r for r in load_collection(data_dir / COLLECTION_FILE)}
    first = records["TST0001"]
    assert [c.number for c in first.claims] == [1, 2]
    assert first.claims[0].text.startswith("A fake electrode stack")
    assert first.cpc_codes == ["H01M10/44", "Y02E60/10"]
    assert str(first.filing_date) == "2021-05-01"
    assert records["TST0003"].cpc_codes == ["H01M4/134", "H02J7/0048"]
    assert records["TST0004"].abstract == ""
    assert records["TST0013"].claims == []


def test_bad_rows_are_counted_not_fatal(built: tuple[BuildResult, Path, Path]) -> None:
    """Malformed rows and bad values end up as counts in the manifest."""
    result, _, _ = built
    manifest = result.manifest
    assert manifest["malformed_rows_skipped"]["g_us_patent_citation.tsv.zip"] == 1
    assert manifest["excluded"]["repeated claim number"] == 1
    assert manifest["excluded"]["empty claim text"] == 1
    assert manifest["excluded"]["repeated examiner citation pair"] == 1
    assert manifest["collection"]["patents_missing_abstract"] == 1
    assert manifest["collection"]["patents_missing_claims"] == 1


def test_examiner_citations_follow_d3(built: tuple[BuildResult, Path, Path]) -> None:
    """Only examiner citations to U.S. patents are kept; other kinds are counted separately."""
    result, data_dir, _ = built
    rows = pq.read_table(data_dir / CITATIONS_FILE).to_pylist()
    first = [(r["cited_patent_id"], r["cited_in_collection"]) for r in rows if r["citing_patent_id"] == "TST0001"]
    assert first == [("OUT0001", False), ("TST0002", True), ("TST0003", True), ("TST0004", True)]
    assert {r["category"] for r in rows} == {"cited by examiner"}
    assert not any(r["citing_patent_id"] == "TST0010" for r in rows)
    excluded = result.manifest["citations"]["excluded_citations_by_file"]
    assert excluded["g_us_application_citation.tsv.zip"] == {
        "cited by applicant": 1,
        "cited by examiner": 1,
    }
    assert excluded["g_foreign_citation.tsv.zip"] == {"cited by examiner": 1}
    assert excluded["g_other_reference.tsv.zip"] == {"all (file has no category column)": 2}
    assert result.manifest["citations"]["us_patent_citations_by_category"]["cited by applicant"] == 1


def test_candidates_follow_d4_d5(built: tuple[BuildResult, Path, Path]) -> None:
    """Recent patents with 3+ examiner-cited patents in the collection, newest first, per domain."""
    _, _, candidates_dir = built
    chemistry = _read_csv(candidates_dir / "chemistry.csv")
    assert [row["patent_id"] for row in chemistry] == ["TST0012", "TST0001"]
    assert chemistry[1]["examiner_cited_ids_in_collection"] == "TST0002;TST0003;TST0004"
    assert chemistry[1]["examiner_cited_outside_count"] == "1"
    assert chemistry[0]["examiner_cited_in_collection_filed_on_or_after_filing_date"] == "1"
    assert chemistry[0]["owner"] == ""
    medical = _read_csv(candidates_dir / "medical.csv")
    assert [row["patent_id"] for row in medical] == ["TST0005"]
    assert medical[0]["owner"] == "Hamdan"
    assert _read_csv(candidates_dir / "electronics.csv") == []  # TST0011 has only 2


def test_candidates_never_contain_claim_text(built: tuple[BuildResult, Path, Path]) -> None:
    """The fairness rule: candidate lists carry the abstract but no claim text."""
    result, _, candidates_dir = built
    claim_texts = [c.text for r in result.records for c in r.claims]
    for domain in ("chemistry", "electronics", "medical"):
        content = (candidates_dir / f"{domain}.csv").read_text(encoding="utf-8")
        assert content.splitlines()[0].split(",") == list(CANDIDATE_COLUMNS)
        assert not any(text in content for text in claim_texts)


def test_candidate_rows_work_with_new_testcase(
    built: tuple[BuildResult, Path, Path], tmp_path: Path
) -> None:
    """Kapil's new_testcase.py turns a candidate row into a valid case file."""
    _, _, candidates_dir = built
    out = tmp_path / "testcases"
    assert new_testcase.main([str(candidates_dir / "medical.csv"), "TST0005", "--out-dir", str(out)]) == 0
    case = load_testcase(out / "medical" / "TST0005.json")
    assert case.examiner_cited_ids_in_collection == ["TST0001", "TST0002", "TST0003"]
    assert case.owner == "Hamdan"


def test_manifest_records_sources_and_outputs(built: tuple[BuildResult, Path, Path]) -> None:
    """The manifest lists scope, source files with checksums, row counts and outputs."""
    _, data_dir, _ = built
    manifest = json.loads((data_dir / MANIFEST_FILE).read_text(encoding="utf-8"))
    assert manifest["git_commit"] == "abc123"
    assert manifest["scope"]["grant_from"] == "2001-01-01"
    files = {entry["file"] for entry in manifest["sources"]}
    assert "g_claims_2023.tsv.zip" in files and "g_patent.tsv.zip" in files
    assert all(len(entry["sha256"]) == 64 for entry in manifest["sources"] + manifest["outputs"])
    assert manifest["rows_read"]["g_patent.tsv.zip"] == 13
    assert manifest["collection"]["patents_by_class"]["H01M"] == 4
    assert manifest["candidates"]["chemistry"] == {"eligible": 2, "written": 2}


def test_missing_core_file_is_reported(tmp_path: Path) -> None:
    """A missing download stops the build with the file name and where to get it."""
    raw_dir = _zip_fixtures(tmp_path / "raw")
    (raw_dir / "g_cpc_current.tsv.zip").unlink()
    with pytest.raises(FileNotFoundError, match="g_cpc_current.tsv.zip"):
        build(raw_dir, tmp_path / "data", tmp_path / "candidates")


def test_missing_claims_year_is_reported(tmp_path: Path) -> None:
    """A grant year without its claims file is reported before any output is written."""
    raw_dir = _zip_fixtures(tmp_path / "raw")
    (raw_dir / "g_claims_2012.tsv.zip").unlink()
    with pytest.raises(FileNotFoundError, match="g_claims_2012.tsv.zip"):
        build(raw_dir, tmp_path / "data", tmp_path / "candidates")
    assert not (tmp_path / "data").exists()


def test_rebuild_is_identical(tmp_path: Path) -> None:
    """Two builds of the same files give the same collection and candidate lists."""
    raw_dir = _zip_fixtures(tmp_path / "raw")
    build(raw_dir, tmp_path / "a", tmp_path / "ca")
    build(raw_dir, tmp_path / "b", tmp_path / "cb")
    assert (tmp_path / "a" / COLLECTION_FILE).read_bytes() == (tmp_path / "b" / COLLECTION_FILE).read_bytes()
    for domain in ("chemistry", "electronics", "medical"):
        assert (tmp_path / "ca" / f"{domain}.csv").read_text() == (tmp_path / "cb" / f"{domain}.csv").read_text()


def test_script_lists_files_and_builds(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """The script prints the expected files, and builds from a raw folder."""
    assert build_script.main(["--raw-dir", str(tmp_path), "--list-files"]) == 0
    assert "g_us_patent_citation.tsv.zip" in capsys.readouterr().out
    assert build_script.main(["--raw-dir", str(tmp_path / "empty"), "--data-dir", str(tmp_path / "d")]) == 1
    assert "Missing" in capsys.readouterr().out
    raw_dir = _zip_fixtures(tmp_path / "raw")
    code = build_script.main(
        ["--raw-dir", str(raw_dir), "--data-dir", str(tmp_path / "d"), "--candidates-dir", str(tmp_path / "c")]
    )
    assert code == 0
    assert "Patents: 8" in capsys.readouterr().out
    shutil.rmtree(tmp_path / "d")
