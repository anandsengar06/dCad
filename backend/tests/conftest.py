import os
from pathlib import Path

import pytest

# Test-time override: the server defaults to DRONECAD_AUTH=on; tests run with authentication off unless a test asks for
# it explicitly (Settings.from_env(auth="on" | "local")). See tests/test_auth.py and tests/test_release.py.
os.environ.setdefault("DRONECAD_AUTH", "off")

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


def with_joint_classes(rs, **classes):
    """Deep copy of a rule set whose JNT-FLD-001 joint classification sets the given locations to 'field' or 'factory'
    (e.g. with_joint_classes(rs, wing_segment="field")), to exercise the quick-release generators on every joint."""
    import copy
    rs2 = copy.deepcopy(rs)
    jc = rs2.joints.joint_classification
    locs = [e.model_copy(update={"joint_class": classes[e.location], "max_transport_length_mm": None}) if e.location in classes else e for e in jc.locations]
    object.__setattr__(jc, "locations", locs)                     # rule models are frozen
    return rs2
