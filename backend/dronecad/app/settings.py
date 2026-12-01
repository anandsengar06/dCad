from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]


@dataclass(frozen=True)
class Settings:
    config_dir: Path
    state_dir: Path
    database_url: str
    job_backend: str            # inline | thread | dramatiq
    redis_url: str
    max_upload_mb: int = 200

    @staticmethod
    def from_env(**over) -> "Settings":
        state = Path(over.get("state_dir") or os.environ.get("DRONECAD_STATE_DIR", "state")).resolve()
        s = Settings(
            config_dir=Path(over.get("config_dir") or os.environ.get("DRONECAD_CONFIG_DIR", ROOT / "config")),
            state_dir=state,
            database_url=over.get("database_url") or os.environ.get("DATABASE_URL", f"sqlite:///{state}/dronecad.db"),
            job_backend=over.get("job_backend") or os.environ.get("JOB_BACKEND", "thread"),
            redis_url=os.environ.get("REDIS_URL", "redis://localhost:6379/0"),
        )
        state.mkdir(parents=True, exist_ok=True)
        return s
