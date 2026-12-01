"""Desktop launcher: config install/upgrade, single instance, self-test (fast, no CAD builds)."""
import importlib.util
import json
import os
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("launcher", ROOT / "desktop" / "launcher.py")
launcher = importlib.util.module_from_spec(spec)
spec.loader.exec_module(launcher)


def _shipped(tmp_path, text="a: 1\n"):
    s = tmp_path / "shipped"
    (s / "rules").mkdir(parents=True, exist_ok=True)
    (s / "rules" / "x.yaml").write_text(text)
    return s


def test_first_run_copies_rules_and_is_idempotent(tmp_path):
    data = tmp_path / "data"; data.mkdir()
    cfg = launcher.prepare_config(_shipped(tmp_path), data, "1.0")
    assert (cfg / "rules" / "x.yaml").read_text() == "a: 1\n"
    (cfg / "rules" / "x.yaml").write_text("a: edited\n")                         # a user edit survives a restart of the same version
    assert launcher.prepare_config(_shipped(tmp_path), data, "1.0") == cfg
    assert (cfg / "rules" / "x.yaml").read_text() == "a: edited\n"


def test_upgrade_backs_up_user_rules_and_installs_shipped(tmp_path):
    data = tmp_path / "data"; data.mkdir()
    cfg = launcher.prepare_config(_shipped(tmp_path), data, "1.0")
    (cfg / "rules" / "x.yaml").write_text("a: edited\n")
    cfg2 = launcher.prepare_config(_shipped(tmp_path, "a: 2\n"), data, "1.1")
    assert (cfg2 / "rules" / "x.yaml").read_text() == "a: 2\n"
    assert (data / "config-backup-1.0" / "rules" / "x.yaml").read_text() == "a: edited\n"


def test_running_instance_detection(tmp_path):
    assert launcher.running_instance(tmp_path) is None
    (tmp_path / "instance.json").write_text(json.dumps({"url": "http://127.0.0.1:9"}))   # nothing listens there
    assert launcher.running_instance(tmp_path) is None


def test_shipped_config_installs_and_validates(tmp_path):
    from dronecad.rules.cli import main as validate
    cfg = launcher.prepare_config(ROOT / "config", tmp_path, "t")
    assert validate(["--config-dir", str(cfg)]) == 0


def test_selftest_runs_from_source(tmp_path, monkeypatch):
    monkeypatch.setenv("DRONECAD_SELFTEST_DIR", str(tmp_path / "st"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv("DRONECAD_CONFIG_DIR", str(ROOT / "config"))   # selftest must not need the user's data dir to hold rules
    assert launcher.main(["--selftest"]) == 0


@pytest.mark.skipif(os.name == "nt", reason="uses a shell-script stand-in for the browser; the Windows CI job checks the windowed app instead")
def test_window_closing_stops_the_server(tmp_path, monkeypatch):
    """A stub 'browser' that lives for 4 s stands in for the app window; when it exits the launcher must shut down and clean up."""
    import stat
    stub = tmp_path / "fakebrowser.sh"
    stub.write_text("#!/bin/sh\nsleep 4\n")
    stub.chmod(stub.stat().st_mode | stat.S_IEXEC)
    monkeypatch.setenv("DRONECAD_BROWSER", str(stub))
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path / "xdg"))
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setenv("DRONECAD_STATE_DIR", str(tmp_path / "state"))
    monkeypatch.setenv("DRONECAD_CONFIG_DIR", str(ROOT / "config"))
    assert launcher.main([]) == 0
    assert not (tmp_path / "xdg" / "dronecad" / "instance.json").exists()


def test_quit_without_instance_is_harmless(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert launcher.main(["--quit"]) == 0
