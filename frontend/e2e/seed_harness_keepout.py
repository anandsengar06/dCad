"""Seeds a fresh state dir with one fabricated READY design for e2e/harness_keepout.cjs (no CAD kernel needed).
Usage: DRONECAD_STATE_DIR=<dir> DRONECAD_AUTH=off python e2e/seed_harness_keepout.py   (prints the design id)"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "backend"))
from dronecad.app.db import Design, DesignPart, Part, Project, Upload  # noqa: E402
from dronecad.app.main import create_app  # noqa: E402
from dronecad.app.settings import Settings  # noqa: E402

app = create_app(Settings.from_env(job_backend="inline"))
rs = app.state.rules.active
with app.state.sm() as s:
    pr = Project(name="Harness and keep-out e2e"); s.add(pr); s.flush()
    up = Upload(project_id=pr.id, filename="fus.step", ext=".step", sha256="0" * 64, status="READY",
                ingest={"analysis": {"part_class": "fuselage", "unit_scale": 1.0, "flags": [], "params": {}}},
                confirm={"part_class": "fuselage", "unit_scale": 1.0, "apply_orientation": True, "confirmed_by": "e2e"})
    s.add(up); s.flush()
    s.add(Part(upload_id=up.id, part_no="FUS-001", name="Fuselage", part_class="fuselage"))
    d = Design(project_id=pr.id, upload_id=up.id, number=1, method="print", status="READY", ruleset_id=rs.ruleset_id,
               options={"point_masses": [{"name": "Main LiPo pack", "mass_g": 400, "x_mm": 120, "y_mm": 0, "z_mm": 0, "box_mm": [60, 30, 30]}]},
               summary={"kind": "fuselage", "mirror_factor": 1, "segments": 1, "plates": 1, "material_id": "pla", "printer_id": "bambu_x1", "panel_mass_kg": 1.1, "printed_mass_kg": 1.0,
                        "purchased_mass_kg": 0.1, "parts_count": 2, "findings": {"PASS": 0, "WARN": 0, "FAIL": 0}}, findings=[], created_by="e2e")
    s.add(d); s.flush()
    s.add(DesignPart(design_id=d.id, part_no="FUS-001-S01", name="Carbon spar", kind="spar_tube", material_id="cf_tube_pultruded", process="purchased", mass_kg=0.1, centroid_m=[0.17, 0, 0],
                     bbox_mm=[40, -5, -5, 300, 5, 5], features=[]))
    s.add(DesignPart(design_id=d.id, part_no="FUS-001-ESC", name="ESC", kind="component", material_id="component", process="purchased", mass_kg=0.03, centroid_m=[0.4, 0, 0],
                     bbox_mm=[380, -10, -5, 420, 10, 5], features=[{"kind": "component", "rule_id": "CMP-X", "rule_version": 1, "params": {"component": "esc_30a"}, "location_mm": None}]))
    s.commit()
    print(d.id)
