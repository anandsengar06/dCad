from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, ForeignKey, Integer, String, create_engine, event, select
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, relationship, sessionmaker, with_loader_criteria


def now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class SoftDelete:
    """Soft delete (docs/TRASH.md): a trashed row stays in the database, is hidden from every query (see the loader criteria at the
    end of this file) and can be restored. trash_batch ties a project and everything under it to the one 'Move to trash' action."""
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    deleted_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    deleted_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    trash_batch: Mapped[str | None] = mapped_column(String(60), nullable=True, index=True)


SOFT_DELETE_COLUMNS = {"deleted_at": "DATETIME", "deleted_by": "VARCHAR(100)", "deleted_reason": "VARCHAR(500)", "trash_batch": "VARCHAR(60)"}


class Project(SoftDelete, Base):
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
    # Built-in demo project (docs/DEMO_PROJECT.md): demo_key is set ONLY by dronecad.demo (no API field can set or clear it).
    demo_key: Mapped[str | None] = mapped_column(String(40), nullable=True, index=True)
    demo_state: Mapped[dict | None] = mapped_column(JSON, nullable=True)       # ids created so far (resume), completion flag
    # Optional expected monthly quantity {units_per_month, composite_units_per_month, set_by, set_at}; NULL = not set (every technique
    # choice behaves exactly as without the feature). docs/MONTHLY_QUANTITY.md
    monthly_quantity: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    uploads: Mapped[list["Upload"]] = relationship(back_populates="project", cascade="all, delete-orphan")


# Upload status machine: UPLOADED -> INGESTING -> AWAITING_CONFIRMATION -> PUBLISHING -> READY ; any -> FAILED
class Upload(SoftDelete, Base):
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


class Design(SoftDelete, Base):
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
    design_id: Mapped[int] = mapped_column(ForeignKey("designs.id"), index=True)     # every design view and balance count loads parts by design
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


class ShopFloorTick(Base):
    """Shop-floor checklist (docs/USER_GUIDE.md, Shop-floor mode): one row per tick or untick of one work-instruction step for one unit or
    batch. Append-only (UPDATE / DELETE refused by database triggers, shopfloor_service.py); the newest row per (unit, step) is the
    current state. `by` is the name the person typed; `account` the signed-in user (empty with no sign-in). Never changes the design."""
    __tablename__ = "shop_floor_ticks"
    id: Mapped[int] = mapped_column(primary_key=True)
    design_id: Mapped[int] = mapped_column(ForeignKey("designs.id"), index=True)
    unit: Mapped[str] = mapped_column(String(60), index=True)           # serial number or batch label typed by the person
    step_id: Mapped[str] = mapped_column(String(20))                    # work-instruction step id, e.g. WGR-03
    done: Mapped[bool] = mapped_column(Boolean)                         # True = ticked, False = unticked
    by: Mapped[str] = mapped_column(String(100))
    account: Mapped[str] = mapped_column(String(100), default="")
    note: Mapped[str] = mapped_column(String(500), default="")
    plan_sha: Mapped[str] = mapped_column(String(64))                   # the step list the tick was made against
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


def make_engine(url: str):
    kw = {"connect_args": {"check_same_thread": False, "timeout": 30}} if url.startswith("sqlite") else {}
    return create_engine(url, **kw)


def _migrate(engine) -> None:
    """Add columns introduced after a database was created (create_all never alters existing tables)."""
    from sqlalchemy import inspect, text
    cols = {c["name"] for c in inspect(engine).get_columns("projects")} if inspect(engine).has_table("projects") else None
    if cols is None:
        return
    adds = {"parent_id": "INTEGER", "kind": "VARCHAR(10) DEFAULT 'project'", "code": "VARCHAR(20) DEFAULT ''", "description": "VARCHAR(1000) DEFAULT ''",
            "cg_target": "JSON", "demo_key": "VARCHAR(40)", "demo_state": "JSON",
            "monthly_quantity": "JSON"}
    with engine.begin() as c:
        for name, ddl in adds.items():
            if name not in cols:
                c.execute(text(f"ALTER TABLE projects ADD COLUMN {name} {ddl}"))
    if inspect(engine).has_table("parts"):
        pcols = {c["name"] for c in inspect(engine).get_columns("parts")}
        with engine.begin() as c:
            if "process_family" not in pcols:
                c.execute(text("ALTER TABLE parts ADD COLUMN process_family VARCHAR(30)"))
    if inspect(engine).has_table("design_parts"):                       # index added with the balance counts on list views (one design's parts)
        with engine.begin() as c:
            c.execute(text("CREATE INDEX IF NOT EXISTS ix_design_parts_design_id ON design_parts (design_id)"))
    if inspect(engine).has_table("body_material_assignments"):           # MAT-AUTO: how an assignment was made (old rows are manual)
        bcols = {c["name"] for c in inspect(engine).get_columns("body_material_assignments")}
        with engine.begin() as c:
            if "basis" not in bcols:
                c.execute(text("ALTER TABLE body_material_assignments ADD COLUMN basis VARCHAR(10) NOT NULL DEFAULT 'manual'"))
            if "basis_rule_id" not in bcols:
                c.execute(text("ALTER TABLE body_material_assignments ADD COLUMN basis_rule_id VARCHAR(40)"))


def _migrate_soft_delete(engine) -> None:
    """Add the soft-delete columns (deleted_at, deleted_by, deleted_reason, trash_batch) to databases created before the trash existed.
    Idempotent; existing rows get NULL (= not deleted), so no data changes."""
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    ts = DateTime(timezone=True).compile(dialect=engine.dialect)
    for table in ("projects", "uploads", "designs"):
        if not insp.has_table(table):
            continue
        have = {c["name"] for c in insp.get_columns(table)}
        with engine.begin() as c:
            for name, ddl in SOFT_DELETE_COLUMNS.items():
                if name not in have:
                    c.execute(text(f"ALTER TABLE {table} ADD COLUMN {name} {ts if name == 'deleted_at' else ddl}"))
            c.execute(text(f"CREATE INDEX IF NOT EXISTS ix_{table}_trash_batch ON {table} (trash_batch)"))


def make_sessionmaker(engine):
    _migrate(engine)
    _migrate_soft_delete(engine)
    Base.metadata.create_all(engine)
    return sessionmaker(engine, expire_on_commit=False)


# ---------------------------------------------------------------------------------------------------------------- trash visibility
# Every ORM SELECT silently excludes trashed rows (and rows that hang off a trashed one), so lists, totals, roll-ups, pickers and
# aggregations never see them. Code that must see them (the trash itself, number allocation) passes
# execution_options(include_trashed=True).
def _live_upload_ids():
    return select(Upload.id).where(Upload.deleted_at.is_(None))


def _live_design_ids():
    return select(Design.id).where(Design.deleted_at.is_(None))


HIDE_TRASHED: list = [
    with_loader_criteria(Project, lambda cls: cls.deleted_at.is_(None), include_aliases=True),
    with_loader_criteria(Upload, lambda cls: cls.deleted_at.is_(None), include_aliases=True),
    with_loader_criteria(Design, lambda cls: cls.deleted_at.is_(None), include_aliases=True),
    with_loader_criteria(Part, lambda cls: cls.upload_id.in_(_live_upload_ids()), include_aliases=True),
    with_loader_criteria(DesignPart, lambda cls: cls.design_id.in_(_live_design_ids()), include_aliases=True),
    # a change request is hidden while its base (or linked new) version is in the trash; it comes back with the version
    with_loader_criteria(ChangeRequest, lambda cls: cls.base_design_id.in_(_live_design_ids()) & (cls.new_design_id.is_(None) | cls.new_design_id.in_(_live_design_ids())),
                         include_aliases=True),
]


@event.listens_for(Session, "do_orm_execute")
def _hide_trashed(state):
    if state.is_select and not state.execution_options.get("include_trashed"):
        state.statement = state.statement.options(*HIDE_TRASHED)


def taken_part_codes(s, project_id: int, exclude_upload_id: int, code: str) -> set[str]:
    """Part-number serials already used under `code` in a project, trashed uploads included (a restore must never clash)."""
    q = (s.query(Part.part_no).join(Upload, Part.upload_id == Upload.id)
         .filter(Upload.project_id == project_id, Upload.id != exclude_upload_id, Part.part_no.like(code + "-%"))
         .execution_options(include_trashed=True))
    return {pn.split("-")[1] for (pn,) in q}


def next_design_number(s, project_id: int) -> int:
    """Next version number in a project: above every number ever used, trashed versions included (a restore must never clash)."""
    from sqlalchemy import func
    top = s.query(func.max(Design.number)).filter(Design.project_id == project_id).execution_options(include_trashed=True).scalar()
    return (top or 0) + 1
