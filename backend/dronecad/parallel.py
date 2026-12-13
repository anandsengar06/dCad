"""Run independent, pure per-part work on several CPU cores (docs/PERFORMANCE.md, "Using all cores").

The CAD kernel (OpenCascade) and most numpy work hold Python's global lock, so threads do not run them side by side: separate
worker processes do. `pmap(fn, items)` returns exactly what `[fn(x) for x in items]` returns, in the same order, so a result never
depends on how many cores the PC has or which worker finished first.

* Workers are started once (spawn: the same on Windows and Linux) and reused; they only compute, they never touch the database,
  the progress registry or files the caller did not name.
* `fn` must be a top-level function and the items and results must pickle.
* Serial fallback, same results: one item, `DRONECAD_WORKERS=1`, inside a worker, or when the pool cannot be started / breaks
  (logged once). An exception raised by `fn` itself is re-raised in the caller, exactly as in the serial loop.
* `DRONECAD_WORKERS=<n>` sets the number of workers (default: CPU cores - 1, at most 6).
* A spawned worker imports the program's main script again: every script that ends up calling pmap (the desktop launcher,
  your own tools) must keep its work under `if __name__ == "__main__":`, or each worker runs the whole script again. The packaged
  desktop app also needs `multiprocessing.freeze_support()` there (desktop/launcher.py).
"""
from __future__ import annotations

import logging
import multiprocessing as mp
import os
import threading
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from typing import Callable, Iterable, Optional, TypeVar

log = logging.getLogger(__name__)
T = TypeVar("T")
R = TypeVar("R")

_lock = threading.Lock()
_pool: Optional[ProcessPoolExecutor] = None
_pool_size = 0
_disabled_reason: Optional[str] = None
_IN_WORKER = False


def _mark_worker() -> None:
    global _IN_WORKER
    _IN_WORKER = True
    os.environ["DRONECAD_WORKERS"] = "1"           # a worker never starts its own pool


def workers() -> int:
    """Number of worker processes pmap uses (1 = serial)."""
    if _IN_WORKER:
        return 1
    v = os.environ.get("DRONECAD_WORKERS", "").strip()
    if v:
        try:
            return max(1, int(v))
        except ValueError:
            log.warning("DRONECAD_WORKERS=%r is not a number; using the default", v)
    return max(1, min(6, (os.cpu_count() or 1) - 1))


def _get_pool(n: int) -> Optional[ProcessPoolExecutor]:
    global _pool, _pool_size, _disabled_reason
    with _lock:
        if _disabled_reason:
            return None
        if _pool is None or _pool_size != n:
            if _pool is not None:
                _pool.shutdown(wait=False, cancel_futures=True)
            try:
                _pool = ProcessPoolExecutor(max_workers=n, mp_context=mp.get_context("spawn"), initializer=_mark_worker)
                _pool_size = n
            except Exception as e:  # noqa: BLE001 - no pool means serial, never a failure
                _disabled_reason = f"{type(e).__name__}: {e}"
                log.warning("worker processes unavailable, running serially: %s", _disabled_reason)
                _pool = None
        return _pool


def _drop_pool(reason: str) -> None:
    global _pool, _disabled_reason
    with _lock:
        if _pool is not None:
            _pool.shutdown(wait=False, cancel_futures=True)
        _pool, _disabled_reason = None, reason
    log.warning("worker processes stopped, running serially from now on: %s", reason)


def pmap(fn: Callable[[T], R], items: Iterable[T], on_done: Optional[Callable[[int], None]] = None) -> list[R]:
    """[fn(x) for x in items], computed on several cores when that helps. on_done(k) is called in the caller's thread after each
    finished item (k = how many are done), for progress text."""
    items = list(items)
    n = min(workers(), len(items))
    pool = _get_pool(n) if n > 1 else None
    if pool is None:
        out = []
        for k, x in enumerate(items, 1):
            out.append(fn(x))
            if on_done:
                on_done(k)
        return out
    try:
        futs = [pool.submit(fn, x) for x in items]
        for k, f in enumerate(futs, 1):              # in input order: the k-th progress tick waits for the k-th item
            f.exception()
            if on_done:
                on_done(k)
        return [f.result() for f in futs]            # re-raises fn's own exception, like the serial loop
    except BrokenProcessPool as e:                   # a worker died (out of memory, killed): same answer, computed here
        _drop_pool(f"BrokenProcessPool: {e}")
        return pmap(fn, items, on_done)


def _square(x: int) -> int:
    return x * x


def self_check() -> str:
    """Start the worker processes and run a tiny job: used by the desktop self-test so a packaged build that cannot spawn
    workers is caught at release time. Returns a one-line report; raises if the answer is wrong."""
    n = workers()
    pool = _get_pool(max(2, n)) if n > 1 else None
    if pool is None:
        return f"worker processes: serial ({_disabled_reason or 'DRONECAD_WORKERS=1 or one core'})"
    got = list(pool.map(_square, range(8)))
    if got != [x * x for x in range(8)]:
        raise RuntimeError(f"worker processes returned {got}")
    return f"worker processes: OK ({_pool_size} workers)"
