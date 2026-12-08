"""冒煙測試：確認套件可以 import，且版本號與安裝的套件 metadata 一致。"""

from importlib.metadata import version

import rules_lawyer


def test_import_and_version() -> None:
    assert rules_lawyer.__version__ == version("rules-lawyer")
