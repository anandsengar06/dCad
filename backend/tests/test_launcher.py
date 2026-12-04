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


def test_changed_rules_under_the_same_version_are_installed(tmp_path):
    # A build can add rules (for example a new permission) without a version bump; the old copy must not be kept.
    data = tmp_path / "data"; data.mkdir()
    cfg = launcher.prepare_config(_shipped(tmp_path), data, "1.0")
    (cfg / "rules" / "x.yaml").write_text("a: edited\n")
    cfg2 = launcher.prepare_config(_shipped(tmp_path, "a: 2\n"), data, "1.0")
    assert (cfg2 / "rules" / "x.yaml").read_text() == "a: 2\n"
    assert (data / "config-backup-1.0" / "rules" / "x.yaml").read_text() == "a: edited\n"
    (tmp_path / "shipped" / "rules" / "y.yaml").write_text("b: 1\n")               # a new file counts as a change too
    cfg3 = launcher.prepare_config(tmp_path / "shipped", data, "1.0")
    assert (cfg3 / "rules" / "y.yaml").exists()
    assert (data / "config-backup-1.0-2").exists()


def test_version_only_stamp_from_older_builds_is_refreshed(tmp_path):
    data = tmp_path / "data"; data.mkdir()
    (data / "config" / "rules").mkdir(parents=True)
    (data / "config" / "rules" / "x.yaml").write_text("a: old\n")
    (data / "config.version").write_text("1.0")                                   # stamp written by launchers before the digest
    cfg = launcher.prepare_config(_shipped(tmp_path), data, "1.0")
    assert (cfg / "rules" / "x.yaml").read_text() == "a: 1\n"
    assert (data / "config-backup-1.0" / "rules" / "x.yaml").read_text() == "a: old\n"
    assert launcher.prepare_config(_shipped(tmp_path), data, "1.0") == cfg              # and stays put afterwards
    assert not (data / "config-backup-1.0-2").exists()


def test_read_instance_tolerates_missing_and_broken_files(tmp_path):
    assert launcher.read_instance(tmp_path) is None
    (tmp_path / "instance.json").write_text("not json")
    assert launcher.read_instance(tmp_path) is None
    (tmp_path / "instance.json").write_text(json.dumps({"url": "http://127.0.0.1:8770", "pid": 42}))
    assert launcher.read_instance(tmp_path) == launcher.Instance("http://127.0.0.1:8770", 8770, 42)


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
    monkeypatch.setattr(launcher, "QUICK_EXIT_S", 1.0)                         # the 4 s stub counts as real use of the window (the real threshold is 10 s)
    monkeypatch.setattr(launcher, "window_outcome", lambda e, quick_s=1.0: "closed" if e >= quick_s else "handed_off")
    monkeypatch.setattr(launcher, "port_is_free", lambda p: True)
    assert launcher.main([]) == 0
    assert not (tmp_path / "xdg" / "dronecad" / "instance.json").exists()


def test_quit_without_instance_is_harmless(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    assert launcher.main(["--quit"]) == 0


# ---- single instance, port choice, quick browser exit (pure logic; no real browser, server or Windows needed) ----
import subprocess
import threading
from types import SimpleNamespace

HEALTH = {"ok": True, "ruleset_id": "rs-1", "startup_issues": 0}


class _Resp:
    def __init__(self, body): self._b = body if isinstance(body, bytes) else json.dumps(body).encode()
    def read(self): return self._b
    def __enter__(self): return self
    def __exit__(self, *a): return False


def test_health_identifies_dronecad_only():
    assert launcher.is_dronecad_health(HEALTH)
    assert not launcher.is_dronecad_health({"ok": True})                          # some other program's health endpoint
    assert not launcher.is_dronecad_health({"status": "up"})
    assert not launcher.is_dronecad_health(["ok"])
    assert not launcher.is_dronecad_health(None)


def test_probe_true_for_dronecad_false_for_other_program_or_silence():
    assert launcher.probe_dronecad(8765, opener=lambda url, timeout: _Resp(HEALTH))
    assert not launcher.probe_dronecad(8765, opener=lambda url, timeout: _Resp({"ok": True, "service": "other"}))
    assert not launcher.probe_dronecad(8765, opener=lambda url, timeout: _Resp(b"<html>nginx</html>"))
    def boom(url, timeout): raise OSError("refused")
    assert not launcher.probe_dronecad(8765, opener=boom)


def test_probe_retries_once_when_the_server_is_slow():
    calls = []
    def flaky(url, timeout):
        calls.append(url)
        if len(calls) == 1:
            raise TimeoutError("slow")
        return _Resp(HEALTH)
    assert launcher.probe_dronecad(8765, opener=flaky)
    assert len(calls) == 2


def _decide(tmp_path, **kw):
    kw.setdefault("probe", lambda p: False)
    kw.setdefault("port_free", lambda p: True)
    kw.setdefault("pid_alive", lambda pid: False)
    return launcher.decide_start(tmp_path, 8765, sleep=lambda s: None, me=1, **kw)


def test_decide_reuses_dronecad_on_preferred_port(tmp_path):
    d = _decide(tmp_path, probe=lambda p: p == 8765, port_free=lambda p: False)
    assert (d.action, d.port, d.url, d.note) == ("reuse", 8765, "http://127.0.0.1:8765", "")


def test_decide_reuses_dronecad_on_the_port_recorded_in_instance_json(tmp_path):
    (tmp_path / "instance.json").write_text(json.dumps({"url": "http://127.0.0.1:8801", "pid": 7}))
    d = _decide(tmp_path, probe=lambda p: p == 8801, port_free=lambda p: p == 8765)
    assert (d.action, d.port) == ("reuse", 8801)


def test_decide_starts_on_preferred_port_when_free(tmp_path):
    d = _decide(tmp_path)
    assert (d.action, d.port, d.note) == ("start", 8765, "")


def test_decide_other_program_on_port_picks_another_port_and_says_so(tmp_path):
    d = _decide(tmp_path, port_free=lambda p: False, pick_free=lambda: 50123)
    assert (d.action, d.port, d.url) == ("start", 50123, "http://127.0.0.1:50123")
    assert "8765" in d.note and "50123" in d.note and "not DroneCAD" in d.note


def test_decide_fails_with_a_code_when_no_port_at_all(tmp_path):
    def none(): raise RuntimeError("no free local port")
    d = _decide(tmp_path, port_free=lambda p: False, pick_free=none)
    assert d.action == "fail" and "DC-LAUNCH-02" in d.note and "What happened" in d.note and "What to do" in d.note


def test_decide_waits_for_a_starting_instance_instead_of_starting_a_second(tmp_path):
    """Second double-click while the first is still loading the CAD libraries: wait for it, do not start another server or error."""
    (tmp_path / "instance.json").write_text(json.dumps({"url": "http://127.0.0.1:8765", "pid": 7}))
    answers = iter([False, False, False, False, True])                            # 2 initial probes (preferred; same port is deduped -> 1) then polling
    t = [0.0]
    def clock(): t[0] += 1.0; return t[0]
    d = launcher.decide_start(tmp_path, 8765, probe=lambda p: next(answers), port_free=lambda p: False, pid_alive=lambda pid: True,
                              sleep=lambda s: None, clock=clock, me=1)
    assert d.action == "reuse"


def test_decide_alive_but_busy_instance_is_reused_not_duplicated(tmp_path):
    (tmp_path / "instance.json").write_text(json.dumps({"url": "http://127.0.0.1:8765", "pid": 7}))
    t = [0.0]
    def clock(): t[0] += 20.0; return t[0]
    d = launcher.decide_start(tmp_path, 8765, probe=lambda p: False, port_free=lambda p: False, pid_alive=lambda pid: True,
                              sleep=lambda s: None, clock=clock, me=1)
    assert d.action == "reuse"


def test_decide_stale_instance_file_does_not_block_a_fresh_start(tmp_path):
    (tmp_path / "instance.json").write_text(json.dumps({"url": "http://127.0.0.1:8765", "pid": 7}))
    d = _decide(tmp_path)                                                         # pid 7 is dead, port free
    assert (d.action, d.port) == ("start", 8765)


def test_window_outcome_threshold():
    assert launcher.window_outcome(0.4) == "handed_off"
    assert launcher.window_outcome(3.5) == "handed_off"                           # the old 3 s rule would have called this "closed"
    assert launcher.window_outcome(9.9) == "handed_off"
    assert launcher.window_outcome(10.0) == "closed"
    assert launcher.window_outcome(600) == "closed"


class _Server:
    should_exit = False


class _Thread:
    def __init__(self, alive_polls): self.n = alive_polls
    def is_alive(self):
        self.n -= 1
        return self.n >= 0


class _Proc:
    def __init__(self, clock, lifetime): self.clock, self.lifetime = clock, lifetime
    def wait(self, timeout=None):
        if timeout is not None and timeout < self.lifetime:
            raise subprocess.TimeoutExpired("browser", timeout)
        self.clock.t += self.lifetime
        return 0


class _Clock:
    t = 100.0
    def __call__(self): return self.t


def test_quick_browser_exit_keeps_server_and_opens_default_browser_once(tmp_path):
    clock, opened, srv = _Clock(), [], _Server()
    rc = launcher.run_session("http://127.0.0.1:8765", tmp_path, srv, _Thread(3), opener=lambda u, d: _Proc(clock, 2.0),
                              browser_open=lambda u: opened.append(u) or True, clock=clock, sleep=lambda s: None)
    assert rc == 0
    assert srv.should_exit is False                                              # the server was NOT stopped
    assert opened == ["http://127.0.0.1:8765"]                                   # default browser opened exactly once


def test_window_closed_after_real_use_stops_server_and_does_not_open_browser(tmp_path):
    clock, opened, srv = _Clock(), [], _Server()
    rc = launcher.run_session("http://127.0.0.1:8765", tmp_path, srv, _Thread(3), opener=lambda u, d: _Proc(clock, 120.0),
                              browser_open=lambda u: opened.append(u) or True, clock=clock, sleep=lambda s: None)
    assert rc == 0 and srv.should_exit is True and opened == []


def test_no_window_process_keeps_serving_until_stopped(tmp_path):
    srv = _Server()
    rc = launcher.run_session("http://127.0.0.1:8765", tmp_path, srv, _Thread(2), opener=lambda u, d: None, sleep=lambda s: None)
    assert rc == 0 and srv.should_exit is False


def test_failed_default_browser_shows_coded_message_with_the_address(tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(launcher, "error_box", lambda msg, icon=0x10, block=True: shown.append(msg))
    assert launcher.open_default_browser("http://127.0.0.1:8765", lambda u: False) is False
    assert "DC-LAUNCH-04" in shown[0] and "http://127.0.0.1:8765" in shown[0] and "What to do" in shown[0]


def test_open_existing_instance_never_starts_or_stops_anything(tmp_path):
    clock, opened = _Clock(), []
    launcher.open_existing("http://127.0.0.1:8765", tmp_path, opener=lambda u, d: _Proc(clock, 1.0), browser_open=lambda u: opened.append(u) or True)
    assert opened == ["http://127.0.0.1:8765"]                                   # window process ended at once -> default browser
    opened.clear()
    launcher.open_existing("http://127.0.0.1:8765", tmp_path, opener=lambda u, d: _Proc(clock, 60.0), browser_open=lambda u: opened.append(u) or True, quick_s=2)
    assert opened == []                                                          # window is alive: nothing more to do


def test_failure_text_has_code_what_and_todo():
    t = launcher.failure_text("DC-LAUNCH-01", "x broke", "do y")
    assert "DC-LAUNCH-01" in t and "What happened: x broke" in t and "What to do: do y" in t


def test_second_launch_while_running_exits_0_without_a_second_server(tmp_path, monkeypatch):
    """main(): DroneCAD answers on the preferred port -> open the window, exit 0, never call start_server."""
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path)); monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setattr(launcher, "probe_dronecad", lambda port, **k: True)
    monkeypatch.setattr(launcher, "start_server", lambda *a, **k: pytest.fail("a second server was started"))
    opened = []
    monkeypatch.setattr(launcher, "open_window", lambda url, data: opened.append(url))
    assert launcher.main([]) == 0
    assert opened == ["http://127.0.0.1:8765"]


def test_start_failure_shows_coded_box_and_removes_instance_file(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path)); monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setattr(launcher, "probe_dronecad", lambda port, **k: False)
    monkeypatch.setattr(launcher, "port_is_free", lambda p: True)
    def boom(*a, **k): raise RuntimeError("kaputt")
    monkeypatch.setattr(launcher, "start_server", boom)
    shown = []
    monkeypatch.setattr(launcher, "error_box", lambda msg, icon=0x10, block=True: shown.append(msg))
    assert launcher.main([]) == 1
    assert "DC-LAUNCH-01" in shown[0] and "kaputt" in shown[0]
    assert not (tmp_path / "dronecad" / "instance.json").exists()
