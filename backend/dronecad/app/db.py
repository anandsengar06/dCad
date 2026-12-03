from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker


def now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Project(Base):
    __tablename__ = "projects"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    # Master/sub-project hierarchy: a master (e.g. a complete UAV) holds sub-projects (wing, fuselage, tail ...) to any depth.
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("projects.id"), nullable=True, index=True)
    kind: Mapped[str] = mapped_column(String(10), default="project")     # project | master
    code: Mapped[str] = mapped_column(String(20), default="")            # short system code used in folders / nomenclature, e.g. WNG
    description: Mapped[str] = mapped_column(String(1000), default="")
    # Optional design CG target {mode: x_mm|pct_mac, value, tolerance, source}; NULL = skipped (balance behaves as without the feature).
    cg_target: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    uploads: Mapped[list["Upload"]] = relationship(back_populates="project", cascade="all, delete-orphan")


# Upload status machine: UPLOADED -> INGESTING -> AWAITING_CONFIRMATION -> PUBLISHING -> READY ; any -> FAILED
class Upload(Base):
    __tablename__ = "uploads"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    filename: Mapped[str] = mapped_column(String(300))
    ext: Mapped[str] = mapped_column(String(10))
    sha256: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(30), default="UPLOADED")
    part_hint: Mapped[str] = mapped_column(String(30), default="auto")
    error: Mapped[dict | None] = mapped_column(JSON, nullable=True)       # {code,message,hint}
    ingest: Mapped[dict | None] = mapped_column(JSON, nullable=True)      # changes, warnings, analysis
    confirm: Mapped[dict | None] = mapped_column(JSON, nullable=True)     # what the user confirmed, by whom, when
    ruleset_id: Mapped[str | None] = mapped_column(String(30), nullable=True)   # rule set used at publish
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    project: Mapped[Project] = relationship(back_populates="uploads")
    parts: Mapped[list["Part"]] = relationship(back_populates="upload", cascade="all, delete-orphan",
                                               order_by="Part.id")


class Part(Base):
    __tablename__ = "parts"
    id: Mapped[int] = mapped_column(primary_key=True)
    upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"))
    part_no: Mapped[str] = mapped_column(String(40), index=True)
    name: Mapped[str] = mapped_column(String(300))
    part_class: Mapped[str] = mapped_column(String(30))
    material_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    volume_m3: Mapped[float | None] = mapped_column(Float, nullable=True)
    centroid_m: Mapped[list | None] = mapped_column(JSON, nullable=True)
    bbox_mm: Mapped[list | None] = mapped_column(JSON, nullable=True)
    volume_trusted: Mapped[bool] = mapped_column(Boolean, default=True)
    mesh_derived: Mapped[bool] = mapped_column(Boolean, default=False)
    # free production tag set on the assembly confirm page (foam_moulded | injection_moulded | composite | purchased | plate_cut);
    # read by later manufacturing (DFM) steps, decides nothing here
    process_family: Mapped[str | None] = mapped_column(String(30), nullable=True)
    upload: Mapped[Upload] = relationship(back_populates="parts")


class Design(Base):
    """One generated manufacturing design (a version). Records the exact rule set used."""
    __tablename__ = "designs"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"))
    upload_id: Mapped[int] = mapped_column(ForeignKey("uploads.id"))
    number: Mapped[int] = mapped_column(Integer)                       # version number within the project
    method: Mapped[str] = mapped_column(String(20))
    status: Mapped[str] = mapped_column(String(20), default="QUEUED")  # QUEUED GENERATING READY FAILED
    state: Mapped[str] = mapped_column(String(20), default="DRAFT")    # DRAFT -> CHECKED -> IN_REVIEW -> APPROVED -> RELEASED
    options: Mapped[dict] = mapped_column(JSON, default=dict)
    ruleset_id: Mapped[str | None] = mapped_column(String(30), nullable=True)
    kernel: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    summary: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    findings: Mapped[list | None] = mapped_column(JSON, nullable=True)
    notes: Mapped[list | None] = mapped_column(JSON, nullable=True)
    plates: Mapped[list | None] = mapped_column(JSON, nullable=True)
    error: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    created_by: Mapped[str] = mapped_column(String(100), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    parts: Mapped[list["DesignPart"]] = relationship(cascade="all, delete-orphan", order_by="DesignPart.id")


class DesignPart(Base):
    __tablename__ = "design_parts"
    id: Mapped[int] = mapped_column(primary_key=True)
    design_id: Mapped[int] = mapped_column(ForeignKey("designs.id"))
    part_no: Mapped[str] = mapped_column(String(60), index=True)
    name: Mapped[str] = mapped_column(String(300))
    kind: Mapped[str] = mapped_column(String(30))
    material_id: Mapped[str] = mapped_column(String(64))
    material_rule_id: Mapped[str | None] = mapped_column(String(40), nullable=True)
    process: Mapped[str] = mapped_column(String(20))
    standard: Mapped[bool] = mapped_column(Boolean, default=False)
    qty: Mapped[int] = mapped_column(Integer, default=1)
    mass_kg: Mapped[float | None] = mapped_column(Float, nullable=True)
    mass_note: Mapped[str] = mapped_column(String(500), default="")
    volume_m3: Mapped[float | None] = mapped_column(Float, nullable=True)
    centroid_m: Mapped[list | None] = mapped_column(JSON, nullable=True)
    bbox_mm: Mapped[list | None] = mapped_column(JSON, nullable=True)
    features: Mapped[list] = mapped_column(JSON, default=list)
    orientation: Mapped[dict | None] = mapped_column(JSON, nullable=True)



class ProductionAssumption(Base):
    """Production-plan assumptions chosen by a user (volume, preferred process, material, pull axis) for an upload or a design.
    Append-only: the newest row for a target is the current one; older rows are the history (who / when)."""
    __tablename__ = "production_assumptions"
    id: Mapped[int] = mapped_column(primary_key=True)
    target_kind: Mapped[str] = mapped_column(String(10), index=True)        # upload | design
    target_id: Mapped[int] = mapped_column(Integer, index=True)
    data: Mapped[dict] = mapped_column(JSON, default=dict)
    created_by: Mapped[str] = mapped_column(String(100))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)



class ChangeRequest(Base):
    """A change request on a design version (docs/CHANGE_REQUESTS.md, rules CHG-REC-001): why version N should change, what is asked
    (free-text patch), which version it is compared with. Never changes a design; the history is change_request_events (append-only)."""
    __tablename__ = "change_requests"
    id: Mapped[int] = mapped_column(primary_key=True)
    project_id: Mapped[int] = mapped_column(ForeignKey("projects.id"), index=True)
    base_design_id: Mapped[int] = mapped_column(ForeignKey("designs.id"), index=True)
    new_design_id: Mapped[int | None] = mapped_column(ForeignKey("designs.id"), nullable=True, index=True)
    title: Mapped[str] = mapped_column(String(200))
    reason: Mapped[str] = mapped_column(String(4000))
    requested_by: Mapped[str] = mapped_column(String(100))
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    status: Mapped[str] = mapped_column(String(30), default="open")
    patch: Mapped[dict] = mapped_column(JSON, default=dict)
    comparison_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)


class ChangeRequestEvent(Base):
    """Append-only history of a change request (who / what / when); UPDATE and DELETE are refused by database triggers."""
    __tablename__ = "change_request_events"
    id: Mapped[int] = mapped_column(primary_key=True)
    change_request_id: Mapped[int] = mapped_column(ForeignKey("change_requests.id"), index=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)
    actor: Mapped[str] = mapped_column(String(100), default="")
    kind: Mapped[str] = mapped_column(String(40))
    from_status: Mapped[str] = mapped_column(String(30), default="")
    to_status: Mapped[str] = mapped_column(String(30), default="")
    detail: Mapped[dict] = mapped_column(JSON, default=dict)


def make_engine(url: str):
    kw = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
    return create_engine(url, **kw)


def _migrate(engine) -> None:
    """Add columns introduced after a database was created (create_all never alters existing tables)."""
    from sqlalchemy import inspect, text
    cols = {c["name"] for c in inspect(engine).get_columns("projects")} if inspect(engine).has_table("projects") else None
    if cols is None:
        return
    adds = {"parent_id": "INTEGER", "kind": "VARCHAR(10) DEFAULT 'project'", "code": "VARCHAR(20) DEFAULT ''", "description": "VARCHAR(1000) DEFAULT ''",
            "cg_target": "JSON"}
    with engine.begin() as c:
        for name, ddl in adds.items():
            if name not in cols:
                c.execute(text(f"ALTER TABLE projects ADD COLUMN {name} {ddl}"))
    if inspect(engine).has_table("parts"):
        pcols = {c["name"] for c in inspect(engine).get_columns("parts")}
        with engine.begin() as c:
            if "process_family" not in pcols:
                c.execute(text("ALTER TABLE parts ADD COLUMN process_family VARCHAR(30)"))
    if inspect(engine).has_table("body_material_assignments"):           # MAT-AUTO: how an assignment was made (old rows are manual)
        bcols = {c["name"] for c in inspect(engine).get_columns("body_material_assignments")}
        with engine.begin() as c:
            if "basis" not in bcols:
                c.execute(text("ALTER TABLE body_material_assignments ADD COLUMN basis VARCHAR(10) NOT NULL DEFAULT 'manual'"))
            if "basis_rule_id" not in bcols:
                c.execute(text("ALTER TABLE body_material_assignments ADD COLUMN basis_rule_id VARCHAR(40)"))


def make_sessionmaker(engine):
    _migrate(engine)
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)
