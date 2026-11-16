"""loader.py：讀檔、檢查，以及 `Dataset.select()` 的預設值（只給 dev、只給 ready）。"""

import hashlib

import pytest

from eval.harness import Dataset, DatasetError, load_dataset

from .support import EXAMPLE, example_text


@pytest.fixture
def dataset() -> Dataset:
    return load_dataset(EXAMPLE)


def ids(questions) -> list[str]:
    return [item.id for item in questions]


def test_load_returns_dataset_with_file_hash(dataset: Dataset) -> None:
    assert (dataset.meta.name, dataset.meta.version) == ("example", "0.1.0")
    assert dataset.file_sha256 == hashlib.sha256(EXAMPLE.read_bytes()).hexdigest()
    assert len(dataset.documents) == 3
    assert len(dataset.all_questions) == 8


def test_load_accepts_str_path() -> None:
    assert load_dataset(str(EXAMPLE)).meta.name == "example"


def test_select_defaults_to_dev_and_ready(dataset: Dataset) -> None:
    selected = dataset.select()
    assert ids(selected) == ["example-001", "example-003", "example-004", "example-006"]
    assert {item.split for item in selected} == {"dev"}
    assert {item.status for item in selected} == {"ready"}


def test_select_test_must_be_explicit(dataset: Dataset) -> None:
    assert ids(dataset.select(split="test")) == ["example-008"]


def test_select_other_statuses(dataset: Dataset) -> None:
    assert ids(dataset.select(statuses=("draft", "ready"))) == [
        f"example-00{n}" for n in range(1, 7)
    ]
    assert ids(dataset.select(statuses=("retired",))) == ["example-007"]
    assert dataset.select(split="test", statuses=("draft",)) == ()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"split": "all"},
        {"split": None},
        {"statuses": "ready"},  # 要給集合，不是字串
        {"statuses": ("done",)},
    ],
)
def test_select_rejects_invalid_arguments(dataset: Dataset, kwargs: dict) -> None:
    with pytest.raises(ValueError):
        dataset.select(**kwargs)


def test_select_arguments_are_keyword_only(dataset: Dataset) -> None:
    with pytest.raises(TypeError):
        dataset.select("test")


def test_load_rejects_dataset_with_rule_error(tmp_path) -> None:
    path = tmp_path / "example.toml"
    text = example_text()
    assert text.count('split = "test"') == 1
    path.write_text(text.replace('split = "test"', 'split = "dev"'), encoding="utf-8")
    with pytest.raises(DatasetError) as caught:
        load_dataset(path)
    assert [issue.code for issue in caught.value.report.errors] == ["split-mismatch"]
    assert str(path) in str(caught.value)
    assert "split-mismatch" in str(caught.value)


def test_load_rejects_dataset_with_structural_error(tmp_path) -> None:
    path = tmp_path / "example.toml"
    path.write_text(
        example_text().replace("schema = 1", "schema = 2"), encoding="utf-8"
    )
    with pytest.raises(DatasetError) as caught:
        load_dataset(path)
    assert [issue.code for issue in caught.value.report.errors] == [
        "unsupported-schema"
    ]


def test_load_rejects_invalid_toml(tmp_path) -> None:
    path = tmp_path / "example.toml"
    path.write_text('[dataset]\nname = "example"\nname = "again"\n', encoding="utf-8")
    with pytest.raises(DatasetError) as caught:
        load_dataset(path)
    assert [issue.code for issue in caught.value.report.errors] == ["toml-syntax"]


def test_load_accepts_dataset_with_only_warnings(tmp_path) -> None:
    path = tmp_path / "example.toml"
    text = example_text()
    # 讓 test 題 example-008 的必要段落與 dev 題 example-003 重疊，只會有警告
    assert text.count("start = 419\nend = 435") == 1
    path.write_text(
        text.replace("start = 419\nend = 435", "start = 300\nend = 330"),
        encoding="utf-8",
    )
    assert len(load_dataset(path).all_questions) == 8


def test_load_missing_file_raises_os_error(tmp_path) -> None:
    with pytest.raises(FileNotFoundError):
        load_dataset(tmp_path / "missing.toml")
