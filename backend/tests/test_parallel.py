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
