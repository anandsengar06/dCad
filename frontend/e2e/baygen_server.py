"""Test server for e2e/baygen.cjs: fabricates a READY fuselage design (shell 1000 g, box 0..600 x +-60 x +-50, CG target 300 +- 5 mm) and serves the app
and the built frontend. Usage: DRONECAD_STATE_DIR=<fresh dir> python e2e/baygen_server.py <port>   (run from the repository root with PYTHONPATH=backend)."""
import os
import sys
from pathlib import Path

import uvicorn

from dronecad.app.db import Design, DesignPart, Part, Project, Upload
from dronecad.app.main import create_app
from dronecad.app.settings import Settings

root = Path(__file__).resolve().parents[2]
st = Settings.from_env(state_dir=Path(os.environ["DRONECAD_STATE_DIR"]), config_dir=root / "config", job_backend="inline", database_url=f"sqlite:///{os.environ['DRONECAD_STATE_DIR']}/t.db", auth="off")
app = create_app(st)
rs = app.state.rules.active
with app.state.sm() as s:
    pr = Project(name="E2E bay", cg_target={"mode": "x_mm", "value": 300.0, "tolerance": 5.0, "source": "e2e"}); s.add(pr); s.flush()
    up = Upload(project_id=pr.id, filename="fus.step", ext=".step", sha256="0" * 64, status="READY",
                ingest={"analysis": {"part_class": "fuselage", "unit_scale": 1.0, "flags": [], "params": {}}},
                confirm={"part_class": "fuselage", "unit_scale": 1.0, "apply_orientation": True, "confirmed_by": "e2e"})
    s.add(up); s.flush()
    s.add(Part(upload_id=up.id, part_no="FUS-001", name="Fuselage", part_class="fuselage"))
    d = Design(project_id=pr.id, upload_id=up.id, number=1, method="print", status="READY", ruleset_id=rs.ruleset_id, options={},
               summary={"kind": "fuselage", "mirror_factor": 1, "findings": {"PASS": 0, "WARN": 0, "FAIL": 0}}, findings=[], created_by="e2e")
    s.add(d); s.flush()
    s.add(DesignPart(design_id=d.id, part_no="FUS-001-S01", name="Shell", kind="print_segment", material_id="pla", process="print", mass_kg=1.0, centroid_m=[0.3, 0.0, 0.0], bbox_mm=[0, -60, -50, 600, 60, 50]))
    s.commit()
    print("DESIGN", d.id, flush=True)
uvicorn.run(app, host="127.0.0.1", port=int(sys.argv[1]), log_level="warning")
