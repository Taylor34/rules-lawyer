"""依語料設定整批執行：寫檔、讀回、重跑雜湊相同、來源與設定不符時報錯、CLI。"""

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from rules_lawyer.ingest import iter_records, read_text_layer
from rules_lawyer.ingest.cli import main
from rules_lawyer.ingest.corpus import CorpusConfigError, load_corpus
from rules_lawyer.ingest.run import IngestError, ingest_corpus

PDF_DOC = "fake:core-rules:2nd@1.1"
SHEET_DOC = "fake:11th:000000101@20260102T030405"

CORPUS_TOML = """\
[corpus]
name = "fake"
data_root = "data/fake"

[[documents]]
id = "fake:core-rules:2nd"
title = "Fake Rulebook (2nd edition)"
kind = "core_rules"
edition = "2nd"
version = "1.1"
effective_date = "2026-01-01"
role = "primary"
source_type = "official"
format = "pdf"
path = "official/fake_rules.pdf"
sha256 = "{pdf_sha256}"
pages = 4

[[csv_sources]]
id_prefix = "fake:11th"
title = "Fake data export"
kind = "datasheet"
edition = "11th"
version = "2026-01-02 03:04:05"
effective_date = ""
role = "distractor"
source_type = "unofficial"
format = "csv"
delimiter = "|"
encoding = "utf-8-sig"
path = "export/11ed/20260102T030405"
manifest = "corpora/fake/manifest.json"
factions = 3
datasheets = 3
"""


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _tree_hashes(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): _sha256(path)
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


@pytest.fixture
def repo(tmp_path: Path, data_root: Path, snapshot_dir: Path) -> Path:
    """假的 repo 根目錄：語料設定、快照 manifest，加上 conftest 準備的 data/fake。"""
    config_dir = tmp_path / "corpora" / "fake"
    config_dir.mkdir(parents=True)
    manifest = {
        "files": [
            {"name": path.name, "sha256": _sha256(path)}
            for path in sorted(snapshot_dir.iterdir())
        ]
    }
    (config_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    pdf_sha256 = _sha256(data_root / "official" / "fake_rules.pdf")
    (config_dir / "corpus.toml").write_text(
        CORPUS_TOML.format(pdf_sha256=pdf_sha256), encoding="utf-8"
    )
    return tmp_path


def _corpus_path(repo: Path) -> Path:
    return repo / "corpora" / "fake" / "corpus.toml"


def _edit_corpus(repo: Path, old: str, new: str) -> None:
    path = _corpus_path(repo)
    content = path.read_text(encoding="utf-8")
    assert old in content
    path.write_text(content.replace(old, new), encoding="utf-8")


def test_writes_text_layers_under_data_root(repo: Path, lancers_text: str) -> None:
    report = ingest_corpus(_corpus_path(repo), repo_root=repo)
    text_root = repo / "data" / "fake" / "text"
    assert report["text_root"] == str(text_root)
    assert sorted(_tree_hashes(text_root)) == [
        "fake/11th/000000101@20260102T030405.json",
        "fake/11th/000000101@20260102T030405.txt",
        "fake/11th/000000102@20260102T030405.json",
        "fake/11th/000000102@20260102T030405.txt",
        "fake/11th/000000201@20260102T030405.json",
        "fake/11th/000000201@20260102T030405.txt",
        "fake/core-rules/2nd@1.1.json",
        "fake/core-rules/2nd@1.1.txt",
    ]
    assert (text_root / "fake/11th/000000101@20260102T030405.txt").read_bytes() == (
        lancers_text.encode("utf-8")
    )
    assert report["documents"] == 4


def test_report_counts(repo: Path) -> None:
    report = ingest_corpus(_corpus_path(repo), repo_root=repo)
    (pdf,) = report["pdf"]
    assert pdf["doc"] == PDF_DOC
    assert pdf["pages"] == 4
    layer = read_text_layer(repo / "data" / "fake" / "text", PDF_DOC)
    assert (pdf["chars"], pdf["text_sha256"]) == (
        len(layer.text),
        layer.record["text_sha256"],
    )
    (csv,) = report["csv"]
    assert csv["id_prefix"] == "fake:11th"
    assert csv["edition"] == "11th"
    assert csv["version"] == "20260102T030405"
    assert csv["last_update"] == "2026-01-02 03:04:05"
    assert csv["datasheets"] == 3
    assert csv["factions"] == 3
    assert csv["factions_with_datasheets"] == 2


def test_pdf_record_and_slices_after_reading_back(repo: Path) -> None:
    ingest_corpus(_corpus_path(repo), repo_root=repo)
    text_root = repo / "data" / "fake" / "text"
    layer = read_text_layer(text_root, PDF_DOC)
    record = layer.record
    # 每筆都帶文件、版本、生效日、類型與來源
    assert record["doc"] == PDF_DOC
    assert record["version"] == "1.1"
    assert record["effective_date"] == "2026-01-01"
    assert record["kind"] == "core_rules"
    assert record["source_type"] == "official"
    assert record["role"] == "primary"
    assert record["title"] == "Fake Rulebook (2nd edition)"
    assert record["sources"] == [
        {
            "path": "official/fake_rules.pdf",
            "sha256": _sha256(repo / "data" / "fake" / "official" / "fake_rules.pdf"),
        }
    ]
    assert record["extractor"]["method"] == "pdf-text-v1"
    assert "sections" not in record
    # 從磁碟讀回後，text[start:end] 還原各頁的原文
    pages = record["pages"]
    assert [page["page"] for page in pages] == [1, 2, 3, 4]
    assert "1.01 Marsh stride" in layer.text[pages[0]["start"] : pages[0]["end"]]
    assert "1.02 Tide check" in layer.text[pages[1]["start"] : pages[1]["end"]]
    assert layer.text[pages[2]["start"] : pages[2]["end"]] == ""
    assert "".join(layer.text[p["start"] : p["end"]] for p in pages) == layer.text
    # 文字層檔案的 sha256 就是紀錄的 text_sha256
    assert _sha256(text_root / "fake/core-rules/2nd@1.1.txt") == record["text_sha256"]


def test_datasheet_record_and_slices_after_reading_back(
    repo: Path, lancers_text: str
) -> None:
    ingest_corpus(_corpus_path(repo), repo_root=repo)
    text_root = repo / "data" / "fake" / "text"
    layer = read_text_layer(text_root, SHEET_DOC)
    record = layer.record
    assert layer.text == lancers_text
    assert record["version"] == "20260102T030405"
    assert record["effective_date"] is None
    assert record["kind"] == "datasheet"
    assert record["role"] == "distractor"
    # CSV 另外帶 source_type、來源 CSV 的 sha256、renderer 版本
    assert record["source_type"] == "unofficial"
    assert record["extractor"]["version"] == "1"
    assert record["extractor"]["method"] == "datasheet-text-v1"
    for source in record["sources"]:
        assert source["sha256"] == _sha256(repo / "data" / "fake" / source["path"])
    sections = {
        s["name"]: layer.text[s["start"] : s["end"]] for s in record["sections"]
    }
    assert sections["transport"] == "Transport\nCarries 6 REEDFOLK models."
    assert sections["keywords"] == (
        "Faction keywords: Tidewatch Combine\n"
        "Keywords: Infantry, Reedfolk\n"
        "Keywords (LANCE PRIME): Officer"
    )
    assert (
        _sha256(text_root / "fake/11th/000000101@20260102T030405.txt")
        == (record["text_sha256"])
    )


def test_two_runs_produce_identical_output(repo: Path) -> None:
    first = ingest_corpus(_corpus_path(repo), repo_root=repo, out=repo / "out1")
    second = ingest_corpus(_corpus_path(repo), repo_root=repo, out=repo / "out2")
    hashes = _tree_hashes(repo / "out1")
    assert len(hashes) == 8
    assert hashes == _tree_hashes(repo / "out2")
    assert first["digest"] == second["digest"]
    assert first["csv"][0]["digest"] == second["csv"][0]["digest"]
    # 重跑到同一個目錄也不會改變任何檔案
    ingest_corpus(_corpus_path(repo), repo_root=repo, out=repo / "out1")
    assert hashes == _tree_hashes(repo / "out1")


def test_digest_changes_when_a_source_changes(repo: Path, snapshot_dir: Path) -> None:
    first = ingest_corpus(_corpus_path(repo), repo_root=repo, out=repo / "out1")
    _edit_corpus(repo, 'manifest = "corpora/fake/manifest.json"\n', "")
    path = snapshot_dir / "Datasheets_unit_composition.csv"
    path.write_bytes(path.read_bytes().replace(b"4-9 Lancers", b"4-8 Lancers"))
    second = ingest_corpus(_corpus_path(repo), repo_root=repo, out=repo / "out2")
    assert first["digest"] != second["digest"]
    assert first["pdf"] == second["pdf"]


def test_iter_records_after_ingest(repo: Path) -> None:
    ingest_corpus(_corpus_path(repo), repo_root=repo)
    records = list(iter_records(repo / "data" / "fake" / "text"))
    assert [record["doc"] for record in records] == [
        "fake:11th:000000101@20260102T030405",
        "fake:11th:000000102@20260102T030405",
        "fake:11th:000000201@20260102T030405",
        PDF_DOC,
    ]


def test_only_limits_the_sources(repo: Path) -> None:
    report = ingest_corpus(
        _corpus_path(repo), repo_root=repo, out=repo / "out", only=frozenset({"pdf"})
    )
    assert report["csv"] == []
    assert sorted(_tree_hashes(repo / "out")) == [
        "fake/core-rules/2nd@1.1.json",
        "fake/core-rules/2nd@1.1.txt",
    ]


def test_pdf_sha256_mismatch_is_an_error(repo: Path, data_root: Path) -> None:
    path = data_root / "official" / "fake_rules.pdf"
    path.write_bytes(path.read_bytes() + b"\n")
    with pytest.raises(IngestError, match="sha256"):
        ingest_corpus(_corpus_path(repo), repo_root=repo)


def test_pdf_page_count_mismatch_is_an_error(repo: Path) -> None:
    _edit_corpus(repo, "pages = 4", "pages = 5")
    with pytest.raises(IngestError, match="4 頁"):
        ingest_corpus(_corpus_path(repo), repo_root=repo)


def test_csv_manifest_mismatch_is_an_error(repo: Path, snapshot_dir: Path) -> None:
    path = snapshot_dir / "Factions.csv"
    path.write_bytes(path.read_bytes().replace(b"Nullharbor", b"Nullharbour"))
    with pytest.raises(IngestError, match=r"Factions\.csv"):
        ingest_corpus(_corpus_path(repo), repo_root=repo)


def test_snapshot_directory_must_match_last_update(
    repo: Path, snapshot_dir: Path
) -> None:
    snapshot_dir.rename(snapshot_dir.with_name("20260102T030406"))
    _edit_corpus(repo, "export/11ed/20260102T030405", "export/11ed/20260102T030406")
    with pytest.raises(IngestError, match="快照目錄名"):
        ingest_corpus(_corpus_path(repo), repo_root=repo)


def test_configured_last_update_must_match(repo: Path) -> None:
    _edit_corpus(
        repo, 'version = "2026-01-02 03:04:05"', 'version = "2026-01-02 03:04:06"'
    )
    with pytest.raises(IngestError, match="Last_update"):
        ingest_corpus(_corpus_path(repo), repo_root=repo)


def test_configured_counts_must_match(repo: Path) -> None:
    _edit_corpus(repo, "datasheets = 3", "datasheets = 4")
    with pytest.raises(IngestError, match="datasheets"):
        ingest_corpus(_corpus_path(repo), repo_root=repo)


def test_corpus_config_is_validated(repo: Path) -> None:
    corpus = load_corpus(_corpus_path(repo))
    assert corpus.name == "fake"
    assert corpus.data_root == "data/fake"
    assert corpus.documents[0].effective_date == "2026-01-01"
    # 空字串的生效日代表未確認或不適用，讀進來是 None
    assert corpus.csv_sources[0].effective_date is None
    assert corpus.csv_sources[0].last_update == "2026-01-02 03:04:05"

    _edit_corpus(repo, 'effective_date = "2026-01-01"', "effective_date = 2026-01-01")
    assert load_corpus(_corpus_path(repo)).documents[0].effective_date == "2026-01-01"


@pytest.mark.parametrize(
    ("old", "new", "message"),
    [
        ('format = "pdf"', 'format = "epub"', "format"),
        ('delimiter = "|"', 'delimiter = ","', "delimiter"),
        ('encoding = "utf-8-sig"', 'encoding = "big5"', "encoding"),
        ('id_prefix = "fake:11th"\n', "", "id_prefix"),
        ('kind = "core_rules"\n', "", "kind"),
        (
            'effective_date = "2026-01-01"',
            'effective_date = "next week"',
            "effective_date",
        ),
        ('data_root = "data/fake"\n', "", "data_root"),
    ],
)
def test_bad_corpus_config_is_an_error(
    repo: Path, old: str, new: str, message: str
) -> None:
    _edit_corpus(repo, old, new)
    with pytest.raises(CorpusConfigError, match=message):
        load_corpus(_corpus_path(repo))


def test_cli_prints_report(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["--corpus", str(_corpus_path(repo)), "--repo-root", str(repo)])
    output = capsys.readouterr().out
    assert code == 0
    assert f"[pdf] {PDF_DOC}" in output
    assert "頁數 4" in output
    assert "datasheet 3 張，陣營 3 個" in output
    assert "共 4 份文件" in output
    # 輸出只有統計，不含文字層的內容
    assert "Marsh stride" not in output
    assert "Glimmerfen" not in output


def test_cli_json_report(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    args = ["--corpus", str(_corpus_path(repo)), "--repo-root", str(repo), "--json"]
    assert main([*args, "--only", "csv", "--out", str(repo / "out")]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["pdf"] == []
    assert report["csv"][0]["datasheets"] == 3
    assert report["documents"] == 3


def test_cli_reports_errors(repo: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _edit_corpus(repo, "pages = 4", "pages = 5")
    code = main(["--corpus", str(_corpus_path(repo)), "--repo-root", str(repo)])
    assert code == 1
    assert "錯誤" in capsys.readouterr().err


def test_module_is_runnable(repo: Path) -> None:
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "rules_lawyer.ingest",
            "--corpus",
            str(_corpus_path(repo)),
            "--repo-root",
            str(repo),
            "--only",
            "pdf",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert f"[pdf] {PDF_DOC}" in result.stdout
