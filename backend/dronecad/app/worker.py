"""Dramatiq worker entry:  dramatiq dronecad.app.worker   (needs REDIS_URL, DATABASE_URL, DRONECAD_* env).
The worker builds its own DB session factory and rule manager from the same environment as the API."""
from __future__ import annotations

import os

import dramatiq

from . import pipeline
from .settings import Settings

# Actors bind to the broker that is current when they are declared, so set it first.
# Tests set DRONECAD_NO_BROKER_INIT=1 and install a StubBroker themselves.
if not os.environ.get("DRONECAD_NO_BROKER_INIT"):
    from dramatiq.brokers.redis import RedisBroker
    dramatiq.set_broker(RedisBroker(url=os.environ.get("REDIS_URL", "redis://localhost:6379/0")))

_ctx: dict = {}


def _context():
    if not _ctx:
        from dronecad.rules import RuleSetManager
        from .db import make_engine, make_sessionmaker
        st = Settings.from_env()
        mgr = RuleSetManager(st.config_dir / "rules", st.config_dir / "schemas", st.state_dir / "rules_state")
        _ctx.update(sm=make_sessionmaker(make_engine(st.database_url)), state=st.state_dir, rules=lambda: mgr.active)
    return _ctx


@dramatiq.actor(max_retries=1, time_limit=10 * 60 * 1000)
def ingest_actor(upload_id: int):
    c = _context()
    pipeline.ingest_job(c["sm"], c["state"], c["rules"], upload_id)


@dramatiq.actor(max_retries=1, time_limit=10 * 60 * 1000)
def publish_actor(upload_id: int):
    c = _context()
    pipeline.publish_job(c["sm"], c["state"], c["rules"], upload_id)


@dramatiq.actor(max_retries=0, time_limit=30 * 60 * 1000)
def generate_actor(design_id: int):
    c = _context()
    pipeline.generate_job(c["sm"], c["state"], c["rules"], design_id)
