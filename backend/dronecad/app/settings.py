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
    job_backend: str            # inline | thread | process (designs in worker processes, the default) | dramatiq
    redis_url: str
    max_upload_mb: int = 200
    auth: str = "on"              # on (accounts + login) | local (desktop: single owner, no login; named users for sign-off) | off (dev/tests)
    local_user: str = ""          # local mode: display name recorded as the owner (created_by) in audit entries
    trusted_origins: tuple = ()    # extra browser origins allowed to send cookie-authenticated writes (e.g. the vite dev server)

    @staticmethod
    def from_env(**over) -> "Settings":
        state = Path(over.get("state_dir") or os.environ.get("DRONECAD_STATE_DIR", "state")).resolve()
        s = Settings(
            config_dir=Path(over.get("config_dir") or os.environ.get("DRONECAD_CONFIG_DIR", ROOT / "config")),
            state_dir=state,
            database_url=over.get("database_url") or os.environ.get("DATABASE_URL", f"sqlite:///{state}/dronecad.db"),
            job_backend=over.get("job_backend") or os.environ.get("JOB_BACKEND", "process"),
            redis_url=os.environ.get("REDIS_URL", "redis://localhost:6379/0"),
            auth=_auth_mode(over.get("auth") or os.environ.get("DRONECAD_AUTH", "on")),
            local_user=(over.get("local_user") or os.environ.get("DRONECAD_LOCAL_USER") or _os_user()).strip()[:100],
            trusted_origins=tuple(o.strip().rstrip("/") for o in (over.get("trusted_origins") or os.environ.get("DRONECAD_TRUSTED_ORIGINS", "")).split(",") if o.strip()),
        )
        state.mkdir(parents=True, exist_ok=True)
        return s


def _auth_mode(v: str) -> str:
    v = (v or "").strip().lower()
    if v not in ("on", "off", "local"):
        raise ValueError(f"AUTH_MODE_INVALID: DRONECAD_AUTH='{v}' is not one of on, local, off. Hint: servers use 'on'; the desktop "
                         "launcher sets 'local'; 'off' is for development and tests only.")
    return v


def _os_user() -> str:
    try:
        import getpass
        return getpass.getuser() or "local user"
    except Exception:                                   # noqa: BLE001 - no login name (service accounts, containers)
        return "local user"
