from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "config"


@pytest.fixture(scope="session")
def schema_dir():
    return CONFIG / "schemas"


@pytest.fixture()
def texts():
    """Fresh copy of the shipped rule texts (mutate freely)."""
    from dronecad.rules.loader import read_texts
    return read_texts(CONFIG / "rules")


@pytest.fixture()
def rules_copy(tmp_path):
    """A writable copy of config/rules for manager tests."""
    import shutil
    dst = tmp_path / "rules"
    shutil.copytree(CONFIG / "rules", dst)
    return dst
