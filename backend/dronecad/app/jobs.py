"""Job runner abstraction: inline (tests), thread pool (default dev), dramatiq (Compose/production).
Every backend runs the same functions from pipeline.py."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Callable

from . import pipeline

_JOBS = {"ingest": pipeline.ingest_job, "publish": pipeline.publish_job, "generate": pipeline.generate_job}


class JobRunner:
    def __init__(self, backend: str, sm, state_dir: Path, rules_getter: Callable, redis_url: str = ""):
        self.backend, self.sm, self.state_dir, self.rules_getter = backend, sm, state_dir, rules_getter
        self._pool = ThreadPoolExecutor(max_workers=2) if backend == "thread" else None
        if backend == "dramatiq":
            from . import worker
            self._actors = {"ingest": worker.ingest_actor, "publish": worker.publish_actor, "generate": worker.generate_actor}

    def enqueue(self, name: str, upload_id: int):
        if self.backend == "inline":
            _JOBS[name](self.sm, self.state_dir, self.rules_getter, upload_id)
        elif self.backend == "thread":
            self._pool.submit(_JOBS[name], self.sm, self.state_dir, self.rules_getter, upload_id)
        else:
            self._actors[name].send(upload_id)
