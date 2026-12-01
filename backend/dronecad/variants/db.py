"""The variant-set table. Registered on the shared metadata of app.db.Base; install_variants() creates it (checkfirst) so no
other module has to import it before make_sessionmaker()."""
from __future__ import annotations

from datetime import datetime

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from dronecad.app.db import Base, now


class VariantSet(Base):
    """One named set of build variants made from ONE source upload (never modified). Variant designs are ordinary design
    versions; they carry options.variant = {set_id, variant_id, part_suffix}, which new versions inherit, so the current version
    of each variant is the newest design with that tag. `record` is the append-only propagation / divergence record."""
    __tablename__ = "variant_sets"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"), index=True)
    name: Mapped[str] = mapped_column(String(200))
    source_kind: Mapped[str] = mapped_column(String(20))                  # design (single-part upload) | assembly
    source: Mapped[dict] = mapped_column(JSON, default=dict)              # upload filename, sha256, confirm time, base design id
    reference_variant: Mapped[str] = mapped_column(String(64))
    variants: Mapped[list] = mapped_column(JSON, default=list)            # [{id, method, part_suffix, rule_id, diverged, diverged_fields, ...}]
    shared_inputs: Mapped[dict] = mapped_column(JSON, default=dict)       # current shared input values of the set
    record: Mapped[list] = mapped_column(JSON, default=list)              # append-only propagation record
    ruleset_id: Mapped[str] = mapped_column(String(30))
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    version: Mapped[int] = mapped_column(Integer, default=1)              # bumped on every change of the set
