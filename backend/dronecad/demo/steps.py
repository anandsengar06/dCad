"""The demo build: an ordered list of steps, each one a sequence of REAL API calls (see asgi_client.py).

Rules: every input typed here is ILLUSTRATIVE (labelled so), the real active rule set is used, nothing is written outside the API,
ids are recorded after each call (so a failed run resumes without duplicates) and nothing is ever submitted, approved or released."""
from __future__ import annotations

import os
import sys
from pathlib import Path
from typing import Callable

from dronecad import progress
from . import DEMO_CODE, DEMO_NAME, ILLUSTRATIVE, DemoError

ACTOR = "DEMO builder"
TAG = f"DEMO ({ILLUSTRATIVE})"
# Illustrative inputs. NONE of these is datasheet or measured data.
PACK = {"kind": "battery", "name": f"Illustrative pack ({ILLUSTRATIVE})", "length_mm": 70, "width_mm": 40, "height_mm": 30, "mass_g": 200, "cell_format": "pouch"}
STROBE = {"component_id": "strobe_light_led", "label": "Strobe", "span_frac": 0.22, "chord_frac": 0.55, "retention": "screws"}
SERVO_CHORD_FRAC = 0.37
AILERON = {"name": "Aileron", "span_from_frac": 0.60, "span_to_frac": 0.95, "hinge_chord_frac": 0.72}
BATTERY = {"component_id": "battery_4s_1500", "label": "Battery", "span_frac": 0.2, "chord_frac": 0.5}


def samples_dir() -> Path:
    for c in (os.environ.get("DRONECAD_SAMPLES_DIR"), Path(__file__).resolve().parents[3] / "samples" / "demo",
              Path(getattr(sys, "_MEIPASS", "/nonexistent")) / "samples" / "demo"):
        if c and (Path(c) / "wing_rough.step").exists():
            return Path(c)
    raise DemoError("DEMO_SAMPLES_MISSING", "The demo sample files (samples/demo) were not found.",
                    "Reinstall DroneCAD, or set DRONECAD_SAMPLES_DIR to the folder that holds wing_rough.step.", 500)


class Ctx:
    """Shared state of one build: the client, the persistent ids (resume) and helpers that fail loudly."""

    def __init__(self, client, ids: dict, save: Callable[[dict], None]):
        self.c, self.ids, self._save = client, ids, save
        self.dir = samples_dir()

    def rec(self, key, value):
        self.ids[key] = value
        self._save(self.ids)

    def ok(self, r, what: str):
        if not r.ok:
            raise DemoError("DEMO_STEP_FAILED", f"{what}: the server answered {r.status}: {r.detail()}",
                            "Fix the cause and press 'Create the demo project' again (it resumes), or use Reset the demo.", 500 if r.status >= 500 else r.status)
        return r.json()

    def upload(self, key: str, fname: str, part_class: str, hint: str = "auto") -> int:
        if key in self.ids:
            return self.ids[key]
        d = self.ok(self.c.post(f"/api/projects/{self.ids['project']}/uploads", files={"file": (fname, (self.dir / fname).read_bytes(), "application/octet-stream")},
                                fields={"part_hint": hint}), f"upload {fname}")
        self.rec(key, d["id"])
        up = self.wait_upload(d["id"])
        if up["status"] == "FAILED":
            raise DemoError("DEMO_STEP_FAILED", f"{fname} failed to ingest: {up['error']}", "Reset the demo.", 500)
        return d["id"]

    def wait_upload(self, uid: int, want=("AWAITING_CONFIRMATION", "READY", "FAILED"), timeout=900):
        import time
        t0 = time.time()
        while True:
            up = self.ok(self.c.get(f"/api/uploads/{uid}"), f"read upload {uid}")
            if up["status"] in want:
                return up
            if time.time() - t0 > timeout:
                raise DemoError("DEMO_TIMEOUT", f"upload {uid} did not finish ({up['status']}).", "Try again.", 504)
            time.sleep(0.5)

    def confirm(self, uid: int, part_class: str):
        up = self.wait_upload(uid)
        if up["status"] == "READY":
            return
        a = up["ingest"]["analysis"]
        self.ok(self.c.post(f"/api/uploads/{uid}/confirm", json={"part_class": part_class, "unit_scale": a["unit_scale"], "accept_unit_scale": True,
                                                                  "confirmed_by": ACTOR}), f"confirm upload {uid}")
        self.wait_upload(uid, ("READY", "FAILED"))

    def design(self, key: str, uid: int, **body) -> int:
        if key in self.ids:
            return self.ids[key]
        d = self.ok(self.c.post(f"/api/uploads/{uid}/designs", json={"created_by": ACTOR, **body}), f"generate design {key}")
        self.rec(key, d["id"])
        return self.wait_design(d["id"])

    def wait_design(self, did: int, timeout=1800) -> int:
        import time
        t0 = time.time()
        while True:
            d = self.ok(self.c.get(f"/api/designs/{did}"), f"read design {did}")
            if d["status"] == "READY":
                return did
            if d["status"] == "FAILED":
                e = d.get("error") or {}
                raise DemoError("DEMO_STEP_FAILED", f"design {did} failed: {e.get('code')}: {e.get('message')}", e.get("hint", "") or "Reset the demo.", 500)
            if time.time() - t0 > timeout:
                raise DemoError("DEMO_TIMEOUT", f"design {did} did not finish ({d['status']}).", "Try again.", 504)
            time.sleep(0.5)


# ------------------------------------------------------------------------------------------------------------------ steps
def s_project(x: Ctx):
    if "project" not in x.ids:
        raise DemoError("DEMO_STEP_FAILED", "project not created", "")      # created by the service (it must exist before anything else)


def s_wing(x: Ctx):
    uid = x.upload("up_wing", "wing_rough.step", "wing")
    x.confirm(uid, "wing")


def s_fuselage_up(x: Ctx):
    uid = x.upload("up_fus", "fuselage_section_rough.step", "fuselage")
    x.confirm(uid, "fuselage")


def s_tail(x: Ctx):
    uid = x.upload("up_tail", "htail_rough.step", "horizontal_tail")
    x.confirm(uid, "horizontal_tail")


def s_assembly(x: Ctx):
    uid = x.upload("up_asm", "mini_uav_assembly.step", "wing")
    up = x.wait_upload(uid)
    if up["status"] == "AWAITING_CONFIRMATION":
        mats = [m["id"] for m in x.ok(x.c.get("/api/rules/active"), "rules")["materials"]]
        default = next((m for m in ("epo_30", "pla") if m in mats), mats[0])
        x.ok(x.c.put(f"/api/uploads/{uid}/bodies", json={"confirmed_by": ACTOR, "default_material_id": default, "bodies": []}), "confirm assembly bodies")
        x.wait_upload(uid, ("READY", "FAILED"))
    # read-only: what the auto-assign would do with the (empty) released library. Nothing is stored.
    x.ok(x.c.post(f"/api/uploads/{uid}/materials/auto-preview", json={}), "material auto-assign preview")


def s_mesh(x: Ctx):
    uid = x.upload("up_mesh", "bad_mesh_holes.stl", "component")
    x.confirm(uid, "component")
    x.ok(x.c.get(f"/api/uploads/{uid}/mesh-guard"), "mesh guard")


def s_wing_design(x: Ctx):
    x.design("des_wing_v1", x.ids["up_wing"], method="print", technique_id="3d_printed", components=[STROBE], quick_release=True)


def s_aileron(x: Ctx):
    """A printed control surface is added the way a person does it: a NEW design version (the strobe version stays for comparison)."""
    if "des_wing" in x.ids:
        return
    d = x.ok(x.c.post(f"/api/designs/{x.ids['des_wing_v1']}/control-surfaces", json={"control_surfaces": [AILERON], "created_by": ACTOR}), "add the aileron (new design version)")
    x.rec("des_wing", d["id"])
    x.wait_design(d["id"])


def s_fus_design(x: Ctx):
    x.design("des_fus", x.ids["up_fus"], method="print", technique_id="3d_printed", components=[BATTERY], quick_release=True,
             printer_id="bambu_a1", material_id="pla")


def s_balance(x: Ctx):
    did = x.ids["des_fus"]
    pm = [{"name": f"Flight controller ({TAG})", "mass_g": 30, "x_mm": 120, "y_mm": 0, "z_mm": 10, "box_mm": [36, 36, 8]}]
    x.ok(x.c.put(f"/api/designs/{did}/point-masses", json={"point_masses": pm, "updated_by": ACTOR}), "point masses")


def s_mounts(x: Ctx):
    did = x.ids["des_fus"]
    motor = {"id": "M1", "kind": "motor", "label": f"Motor mount ({TAG})", "position_mm": [0, 0, 0], "arm_dir": [-1, 0, 0],
             "motor": {"can_diameter_mm": 50, "can_height_mm": 25, "shaft_diameter_mm": 6, "bolt_pattern": {"type": "circle", "pcd_mm": 30, "count": 4}, "screw": "m3", "thread_depth_mm": 6, "mass_g": 180},
             "prop": {"diameter_in": 15, "mass_g": 25, "plane_height_mm": 35}, "attach": {"type": "tube_clamp", "tube_od_mm": 25}}
    gear = {"id": "G1", "kind": "gear", "label": f"Landing-gear mount ({TAG})", "position_mm": [150, 60, -50], "leg": {"od_mm": 12, "mass_g": 40}, "wheel": {"radius_mm": 50, "mass_g": 60},
            "contact_below_pad_mm": 120.0, "compression_mm": 0.0, "host_pattern": {"type": "rect", "a_mm": 30, "b_mm": 20}, "host_screw": "m3", "host_thickness_mm": 3}
    x.ok(x.c.put(f"/api/designs/{did}/mounts", json={"request": {"items": [motor, gear], "use_design_parts": False, "dfm": False}, "updated_by": ACTOR,
                                                     "accept_failures": True}), "apply mounts")


def s_recovery(x: Ctx):
    did = x.ids["des_fus"]
    rec = {"position_mm": [200, 0, 40], "direction": "up", "parachute": {"canopy_diameter_mm": 1500, "packed_diameter_mm": 60, "packed_length_mm": 100, "mass_g": 150},
           "use_design_parts": False, "dfm": False, "latch_type": "screws"}
    x.ok(x.c.put(f"/api/designs/{did}/recovery", json={"request": rec, "updated_by": ACTOR, "accept_failures": True}), "apply recovery hatch")


def s_harness(x: Ctx):
    did = x.ids["des_fus"]
    h = {"settings": {"nominal_voltage_v": 14.8},
         "nodes": [{"id": "bat", "name": f"Battery ({TAG})", "kind": "battery", "position_mm": [60, 0, 0], "connectors": [{"id": "main", "connector_id": "xt60"}]},
                   {"id": "esc", "name": f"ESC ({TAG})", "kind": "esc", "position_mm": [230, 0, 0], "connectors": [{"id": "in"}]}],
         "links": [{"id": "p1", "name": "Main power", "kind": "power", "from": {"node": "bat", "connector": "main"}, "to": {"node": "esc", "connector": "in"}, "current_a": 20.0}]}
    x.ok(x.c.put(f"/api/designs/{did}/harness", json={"harness": h, "updated_by": ACTOR}), "harness plan")


def s_keepout(x: Ctx):
    did = x.ids["des_fus"]
    k = {"antennas": [{"id": "gps1", "name": f"GPS antenna ({TAG})", "kind": "gps", "center_mm": [150, 0, 55], "size_mm": [20, 20, 6]}],
         "sources": [{"id": "cf_tube", "name": f"Carbon tube ({TAG})", "kind": "carbon", "center_mm": [150, 0, 30], "size_mm": [100, 10, 10]}]}
    x.ok(x.c.put(f"/api/designs/{did}/keepout", json={"keepout": k, "updated_by": ACTOR}), "antenna keep-out")


def s_bay(x: Ctx):
    did = x.ids["des_fus"]
    chk = {"custom": PACK, "position_mm": [100, 0, 0], "connector_footprint_mm": [25, 12, 9]}
    x.ok(x.c.post(f"/api/designs/{did}/bay/check", json=chk), "bay check")
    if "bayset" not in x.ids:
        body = {"check": {**chk, "swappable": True, "retention": "latch"}, "bay": {"mount": "flange"},
                "canopy": {"swap_direction": "top", "opening_length_mm": 110, "opening_width_mm": 80, "latch_type": "magnet_pin", "opening_style": "hinged", "sealing": "drip_lip"},
                "fitcheck": True, "label": f"DEMO bay set ({ILLUSTRATIVE})"}
        x.rec("bayset", x.ok(x.c.post(f"/api/designs/{did}/bay-sets", json=body), "bay + canopy + fit-check set")["id"])


def s_fitcheck(x: Ctx):
    sid = x.ids["bayset"]
    if "fitcheck_print" not in x.ids:
        x.ok(x.c.post(f"/api/bay-sets/{sid}/fitcheck/print", json={"printed_by": f"{TAG} - nothing was really printed", "created_by": ACTOR}), "fit-check print record")
        x.rec("fitcheck_print", True)
    if "fitcheck_event" not in x.ids:
        x.ok(x.c.post(f"/api/bay-sets/{sid}/fitcheck/events", json={"item": "battery_go", "status": "PASS", "created_by": ACTOR,
             "note": "DEMO record: illustrative entry made by the demo builder. No gauge was printed or tried. Not a real fit-check, not an approval."}), "fit-check DEMO event")
        x.rec("fitcheck_event", True)


def s_payload(x: Ctx):
    did, pid = x.ids["des_fus"], x.ids["project"]
    iface = {"name": f"Payload mount ({TAG})", "mounting_pattern": {"kind": "bolt_plate", "face": "-z"}, "mount_position_mm": [150, 0, -20],
             "connector_slots": [{"slot_id": "pwr", "connector_id": "molex_microfit_3", "role": "power", "current_a": 3}],
             "aircraft_connector_slots": [{"slot_id": "ac", "connector_id": "molex_microfit_3", "role": "power"}], "mass_range_kg": [0.05, 0.25]}
    x.ok(x.c.put(f"/api/projects/{pid}/payload-interface", json=iface), "payload interface")
    x.ok(x.c.put(f"/api/projects/{pid}/payload-options", json={"options": [{"name": "Light camera (example)", "mass_kg": 0.08}, {"name": "Heavy camera (example)", "mass_kg": 0.22}]}), "payload options")
    x.ok(x.c.post(f"/api/designs/{did}/payload/swap-check", json={}), "payload swap check")


def s_plans(x: Ctx):
    did = x.ids["des_wing"]
    for path in (f"/api/designs/{did}/production", f"/api/designs/{did}/moulding", f"/api/designs/{did}/cnc", f"/api/designs/{did}/quality"):
        x.ok(x.c.get(path), f"plan {path.rsplit('/', 1)[-1]}")
    x.ok(x.c.post("/api/remaining/linkage/check", json={"horn_radius_mm": 12, "servo_distance_mm": 60, "arm_length_mm": 12, "deflection_deg": 20}), "servo linkage check")


# ---------------------------------------------------------------------------------- steps added later: servo wing, tail, variants, change request
SERVO = {"component_id": "servo_micro_9g", "label": f"Aileron servo ({TAG})", "span_frac": 0.10, "chord_frac": SERVO_CHORD_FRAC}


def s_servo_wing(x: Ctx):
    """A thicker, rougher wing sample (samples/demo/make_fit_samples.py): the pocket and the spar clearance now pass the real generator, but it still
    REFUSES with COMPONENT_MOUNT_OUTSIDE_POCKET, because the placeholder servo file puts its mounting holes (+-14 mm) outside its own 26 mm hatch
    opening. Nothing is forced or edited: the refusal is kept as a FAILED design with its code and text, and the tour explains it."""
    import time
    uid = x.upload("up_wing_servo", "wing_servo_rough.step", "wing")
    x.confirm(uid, "wing")
    if "des_wing_servo" not in x.ids:
        d = x.ok(x.c.post(f"/api/uploads/{uid}/designs", json={"created_by": ACTOR, "method": "print", "technique_id": "3d_printed", "components": [SERVO]}), "servo wing design")
        x.rec("des_wing_servo", d["id"])
    t0 = time.time()
    while True:
        d = x.ok(x.c.get(f"/api/designs/{x.ids['des_wing_servo']}"), "read servo wing design")
        if d["status"] in ("READY", "FAILED"):
            break
        if time.time() - t0 > 1800:
            raise DemoError("DEMO_TIMEOUT", "the servo wing design did not finish.", "Try again.", 504)
        time.sleep(0.5)
    e = d.get("error") or {}
    x.rec("servo_result", {"status": d["status"], "code": e.get("code"), "message": e.get("message"), "hint": e.get("hint")})


def s_tail_design(x: Ctx):
    """The tail sample of the first steps is too thin for a spar; this one is thick enough, so the printed tail is a real result."""
    uid = x.upload("up_tail_thick", "htail_thick_rough.step", "horizontal_tail")
    x.confirm(uid, "horizontal_tail")
    x.design("des_tail", uid, method="print", technique_id="3d_printed")


def s_variants(x: Ctx):
    """Foam + plastic (EPP) and composite variants of the SAME confirmed wing, made by the variants service with the existing generators."""
    if "varset" not in x.ids:
        body = {"variants": ["foam_plastic", "composite"], "created_by": ACTOR, "name": f"DEMO wing variants ({ILLUSTRATIVE})",
                "shared_inputs": {"point_masses": [{"name": f"Battery ({TAG})", "mass_g": 250, "x_mm": 60, "y_mm": 0, "z_mm": 0}]}}
        r = x.ok(x.c.post(f"/api/uploads/{x.ids['up_wing']}/variants", json=body), "foam and composite variants of the wing")
        x.rec("varset", r["id"])
        x.rec("var_designs", {d["variant"]: d["design_id"] for d in r["designs"]})
    for did in x.ids["var_designs"].values():
        x.wait_design(did)
    x.ok(x.c.get(f"/api/variant-sets/{x.ids['varset']}", query={"dfm": "false"}), "variant comparison")


def s_change_request(x: Ctx):
    """A change request on the fuselage: new version, the requested change made with the usual route, then the version comparison."""
    if "cr" not in x.ids:
        body = {"title": f"Larger battery ({ILLUSTRATIVE})", "requested_by": ACTOR,
                "reason": "DEMO change request: a longer flight time needs a heavier battery. Illustrative request made by the demo builder; no real aircraft is changed.",
                "patch": {"battery": "4S1500 -> 4S2200 (illustrative)", "extra_mass_g": 120}}
        x.rec("cr", x.ok(x.c.post(f"/api/designs/{x.ids['des_fus']}/change-requests", json=body), "create the change request")["id"])
    if "cr_design" not in x.ids:
        r = x.ok(x.c.post(f"/api/change-requests/{x.ids['cr']}/new-version", json={"created_by": ACTOR}), "new version for the change request")
        x.rec("cr_design", r["design"]["id"])
    x.wait_design(x.ids["cr_design"])
    if "cr_change" not in x.ids:
        pm = [{"name": f"Flight controller ({TAG})", "mass_g": 30, "x_mm": 120, "y_mm": 0, "z_mm": 10, "box_mm": [36, 36, 8]},
              {"name": f"Larger battery, extra mass ({TAG})", "mass_g": 120, "x_mm": 60, "y_mm": 0, "z_mm": 0}]
        x.ok(x.c.put(f"/api/designs/{x.ids['cr_design']}/point-masses", json={"point_masses": pm, "updated_by": ACTOR}), "make the requested change")
        x.rec("cr_change", True)
    if "cr_compared" not in x.ids:
        x.ok(x.c.post(f"/api/change-requests/{x.ids['cr']}/compare", json={"updated_by": ACTOR}), "compare the versions")
        x.rec("cr_compared", True)
    if "cr_closed" not in x.ids:      # an OPEN change request blocks deleting a project (DELETE_BLOCKED_CHANGE_REQUEST); the closed record and its comparison stay
        x.ok(x.c.patch(f"/api/change-requests/{x.ids['cr']}", json={"status": "closed", "updated_by": ACTOR,
                                                                      "note": "DEMO: closed by the demo builder so that the demo project can be deleted or reset. Nothing was approved."}), "close the change request")
        x.rec("cr_closed", True)


STEPS: list[tuple[str, Callable]] = [
    ("Creating the demo project", s_project),
    ("Uploading and confirming the rough wing", s_wing),
    ("Uploading and confirming the fuselage section", s_fuselage_up),
    ("Uploading and confirming the horizontal tail", s_tail),
    ("Importing the mini assembly and confirming its bodies", s_assembly),
    ("Checking the sample mesh (mesh guard)", s_mesh),
    ("Generating the printed wing (strobe hatch, quick-release)", s_wing_design),
    ("Adding the aileron with hinge and horn (new design version)", s_aileron),
    ("Generating the printed fuselage (battery, quick-release)", s_fus_design),
    ("Adding the flight controller point mass (balance)", s_balance),
    ("Applying motor and landing-gear mounts", s_mounts),
    ("Applying the recovery hatch", s_recovery),
    ("Entering the harness plan", s_harness),
    ("Placing the antenna keep-out (GPS vs carbon)", s_keepout),
    ("Bay check, swappable bay, canopy and fit-check set", s_bay),
    ("Recording the DEMO fit-check entries", s_fitcheck),
    ("Payload swap what-if", s_payload),
    ("Production, moulding, CNC, quality plans and linkage check", s_plans),
    ("Printed wing with an aileron servo pocket (thicker sample wing)", s_servo_wing),
    ("Printed tail with a spar (thicker sample tail)", s_tail_design),
    ("Foam (EPP) and composite variants of the wing, compared", s_variants),
    ("Change request: larger battery, new version, comparison", s_change_request),
]
