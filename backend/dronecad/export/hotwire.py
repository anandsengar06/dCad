"""Hot-wire cut path files: CSV (synchronised point pairs) + generic 4-axis G-code + JSON metadata.
Kerf is ALREADY compensated in the points (wire centre line offset outward by kerf/2). Axis naming/feeds are machine
specific, so the G-code is a template: set feed and map X,Y / U,V to your towers."""
from __future__ import annotations

import csv
import json
from pathlib import Path


def write_hotwire(out: Path, path: dict, meta: dict) -> None:
    no = path["part_no"]
    with (out / f"{no}.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["i", "a_x_mm", "a_z_mm", "b_x_mm", "b_z_mm"])
        for i, r in enumerate(path["rows"]):
            w.writerow([i, *r])
    side = {k: v for k, v in path.items() if k != "rows"}
    side.update({"rule_set": meta["ruleset_id"], "state": "DRAFT - UNRELEASED", "points": len(path["rows"]),
                 "note": "kerf compensated; rows are lead-in, profile, lead-out; plane A = low-y end, plane B = high-y end"})
    (out / f"{no}.json").write_text(json.dumps(side, indent=1, sort_keys=True), encoding="utf-8")
    lines = [f"(DroneCAD hot-wire path {no} - DRAFT, rule set {meta['ruleset_id']})",
             "(Axes: X,Y = tower A horizontal,vertical; U,V = tower B horizontal,vertical. Adapt to your machine and set feed/wire temperature.)",
             f"(Tower A on plane y={path['plane_a_y_mm']} mm, tower B on plane y={path['plane_b_y_mm']} mm, wire span {path['wire_span_mm']} mm)",
             f"(Kerf {path['kerf_mm']} mm already compensated; block margin {path['margin_mm']} mm; block A {path['block_a_mm']} mm, block B {path['block_b_mm']} mm)",
             "G21", "G90"]
    lines += [f"G1 X{a:.3f} Y{b:.3f} U{c:.3f} V{d:.3f}" for a, b, c, d in path["rows"]]
    lines.append("M2")
    (out / f"{no}.gcode").write_text("\n".join(lines) + "\n", encoding="utf-8")
