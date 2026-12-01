"""The technique-choice table. Registered on the shared metadata of app.db.Base; install_techniques() creates it (checkfirst)."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from dronecad.app.db import Base, now


class TechniqueChoice(Base):
    """A manufacturing technique a person chose for one assembly body (part_no) of an upload, or for a whole design (part_no '*').
    Append-only: the newest row per (target, part) is current; older rows are the history (who / when)."""
    __tablename__ = "technique_choices"
    id: Mapped[int] = mapped_column(primary_key=True)
    target_kind: Mapped[str] = mapped_column(String(10), index=True)        # upload | design
    target_id: Mapped[int] = mapped_column(Integer, index=True)
    part_no: Mapped[str] = mapped_column(String(60), index=True)            # '*' = the whole design
    technique_id: Mapped[str] = mapped_column(String(64))
    process_family: Mapped[str] = mapped_column(String(30))
    data: Mapped[dict] = mapped_column(JSON, default=dict)                  # rule id / version, previous process family, note, verdict snapshot
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
