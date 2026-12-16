"""dronecad/parallel.py: pmap returns exactly the serial results, in input order, on several worker processes; the serial fallback
(DRONECAD_WORKERS=1) gives the same; an error raised by the work function reaches the caller unchanged; progress ticks in order."""
import pytest

from dronecad import parallel


def _cube(x):
    return {"x": x, "v": x ** 3, "f": x / 7.0}


def _fail_on_three(x):
    if x == 3:
        raise ValueError("three is not allowed")
    return x


def test_pmap_matches_serial_in_order(monkeypatch):
    monkeypatch.setenv("DRONECAD_WORKERS", "3")
    items = list(range(25))
    ticks = []
    got = parallel.pmap(_cube, items, on_done=ticks.append)
    assert got == [_cube(x) for x in items]
    assert ticks == list(range(1, 26))
    assert "OK (3 workers)" in parallel.self_check() or "serial" in parallel.self_check()


def test_serial_fallback_is_identical(monkeypatch):
    monkeypatch.setenv("DRONECAD_WORKERS", "1")
    assert parallel.workers() == 1
    assert parallel.pmap(_cube, range(6)) == [_cube(x) for x in range(6)]


def test_errors_reach_the_caller(monkeypatch):
    for n in ("1", "2"):
        monkeypatch.setenv("DRONECAD_WORKERS", n)
        with pytest.raises(ValueError, match="three is not allowed"):
            parallel.pmap(_fail_on_three, range(6))


def test_bad_setting_uses_default(monkeypatch):
    monkeypatch.setenv("DRONECAD_WORKERS", "lots")
    assert parallel.workers() >= 1


def _worker_pid(_x):
    import os
    return os.getpid()


def _alive(pid: int) -> bool:
    import os
    if os.name == "nt":                               # os.kill(pid, 0) on Windows terminates the process: ask Windows instead
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)         # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        try:
            code = ctypes.c_ulong()
            return bool(k.GetExitCodeProcess(h, ctypes.byref(code))) and code.value == 259   # STILL_ACTIVE
        finally:
            k.CloseHandle(h)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    try:                                              # a zombie (exited, not yet reaped) counts as gone
        with open(f"/proc/{pid}/stat") as f:
            return f.read().split(")")[-1].split()[0] != "Z"
    except FileNotFoundError:
        return False


def test_idle_pool_is_closed(monkeypatch):
    import time
    monkeypatch.setenv("DRONECAD_WORKERS", "2")
    monkeypatch.setattr(parallel, "IDLE_S", 0.5)
    pids = set(parallel.pmap(_worker_pid, range(6)))
    assert parallel._pool is not None
    t = time.time()
    while parallel._pool is not None and time.time() - t < 10:
        time.sleep(0.1)
    assert parallel._pool is None, "an unused pool is closed"
    time.sleep(1.0)
    assert not [p for p in pids if _alive(p)], "its workers ended"
    assert parallel.pmap(_cube, range(4)) == [_cube(x) for x in range(4)], "the next call starts it again"


_KILLED_PARENT = """
import os, sys
sys.path.insert(0, sys.argv[1])
from dronecad import parallel
def pid(_x):
    return os.getpid()
if __name__ == "__main__":
    os.environ["DRONECAD_WORKERS"] = "2"
    print(" ".join(str(p) for p in set(parallel.pmap(pid, range(6)))), flush=True)
    os._exit(0)                                       # like a killed app: no clean shutdown of the pool
"""


def test_workers_end_when_the_app_is_killed(tmp_path):
    import subprocess
    import sys
    import time
    from pathlib import Path
    script = tmp_path / "killed_parent.py"
    script.write_text(_KILLED_PARENT)
    out = subprocess.run([sys.executable, str(script), str(Path(parallel.__file__).parents[1])], capture_output=True, text=True,
                         timeout=120)
    pids = [int(p) for p in out.stdout.split()]
    assert pids, out.stderr
    t = time.time()
    while [p for p in pids if _alive(p)] and time.time() - t < 15:
        time.sleep(0.2)
    assert not [p for p in pids if _alive(p)], "no worker is left running after its parent ended"
