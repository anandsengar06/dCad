"""Print orientation and DFM for a printed mount through the EXISTING path (generate/orientation + dfm/geometry + dfm/plan). Nothing new is invented here.

The mesh is the mount in its own local frame (the host face on the XY plane), so the orientation is relative to the mount, not to the aircraft.
A failure never hides: it is returned as {"computed": False, "error": {code, message, hint}}.
"""
from __future__ import annotations

from dronecad.dfm import geometry as dgeo
from dronecad.dfm.plan import PartIn, Volume, plan_part
from dronecad.generate import orientation as ori

from .inputs import r1

DEFAULT_VOLUME_PER_MONTH = 1000.0           # only used to rank processes when the user typed no volume; stated in the result


def run(built, rs, printer, proc, volume_per_month, part_no: str) -> dict:
    try:
        mesh = ori.tessellate(built.shape_local)
        o = ori.choose_orientation(mesh, printer, proc, structural=True)
        g = dgeo.analyse(mesh).to_dict()
        vol = volume_per_month or DEFAULT_VOLUME_PER_MONTH
        row = plan_part(PartIn(part_no, f"Mount {built.item['id']}", 1, built.item["material_id"], False, g, mesh.volume / 1000.0 if mesh.is_watertight else None,
                               [r1(v) for v in mesh.bounds.flatten()], "mount", []), rs.dfm, rs, Volume(vol), prefer="fdm_farm")
        chosen = next((x for x in row.get("options", []) if x["process"] == row.get("chosen_process")), None)
        unit = (chosen or {}).get("cost", {}).get("unit_eur") if chosen else None
        fnd = [{"check": f["check"], "status": f["status"], "rule_id": f.get("rule_id"), "message": f["message"], "suggested_fix": f.get("suggested_fix", ""), "process": f.get("process")}
               for f in row.get("findings", []) if f["status"] != "PASS" and f.get("process") in (None, row.get("chosen_process"))]
        return {"computed": True, "orientation": {k: o[k] for k in ("build_direction", "yaw_deg", "size_mm", "fits", "supports_needed", "overhang_area_mm2", "support_volume_mm3",
                                                                    "contact_area_mm2", "stable", "reason", "matrix")},
                "plan": {"make_buy": row.get("make_buy"), "chosen_process": row.get("chosen_process"), "ranking": row.get("ranking"), "reason": row.get("reason"),
                         "unit_eur": unit, "volume_per_month": vol, "volume_assumed": volume_per_month is None, "findings": fnd},
                "rule_ids": sorted({f["rule_id"] for f in fnd if f.get("rule_id")} | {x["rule_id"] for x in row.get("options", [])[:1] if x.get("rule_id")})}
    except Exception as e:                                       # noqa: BLE001 - reported, never hidden
        return {"computed": False, "error": {"code": "MOUNT_DFM_FAILED", "message": f"{type(e).__name__}: {e}", "hint": "The geometry is still valid; run the part through the Production tab."}}
