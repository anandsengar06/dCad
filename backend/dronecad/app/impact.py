"""Rule-edit impact preview for stored designs, by TRACE (not regeneration).

Every part records the rule_ids that produced its features and its material rule; every design records its printer,
process and the rules behind each finding. A proposed edit therefore affects exactly the parts/designs whose recorded
rules changed. Mass is re-estimated where a material changed (mass is linear in density x (1 + allowance)).
Not detectable by trace: a NEW rule that the generator would now pick instead of an old one; regenerate to be sure.
"""
from __future__ import annotations

from .db import Design


def _mat_by_rule(rs, rule_id):
    return next((m for m in rs.materials.materials if m.rule_id == rule_id), None)


def trace_impact(sm, old_rs, new_rs, changes) -> dict:
    changed = {c.rule_id: c for c in changes}
    out, n = [], 0
    with sm() as s:
        for d in s.query(Design).filter(Design.status == "READY").order_by(Design.id):
            n += 1
            opts = d.options or {}
            design_rules = {f["rule_id"] for f in (d.findings or []) if f.get("rule_id")}
            try:
                design_rules.add(old_rs.printer(opts.get("printer_id")).rule_id)
                design_rules.add(old_rs.process("print").rule_id)
            except (StopIteration, KeyError):
                pass
            parts, part_rules = [], set()
            for p in d.parts:
                fp = {f["rule_id"] for f in p.features} | ({p.material_rule_id} if p.material_rule_id else set())
                part_rules |= fp
                hit = sorted(fp & set(changed))
                if not hit:
                    continue
                entry = {"part_no": p.part_no, "name": p.name, "rules": [{"rule_id": r, "change": changed[r].kind,
                                                                          "fields": sorted(changed[r].fields)} for r in hit],
                         "mass_g_before": None if p.mass_kg is None else round(p.mass_kg * 1000, 2), "mass_g_after_estimate": None,
                         "broken": [r for r in hit if changed[r].kind == "removed"]}
                mr = p.material_rule_id
                if mr in changed and changed[mr].kind == "changed" and p.mass_kg:
                    a, b = _mat_by_rule(old_rs, mr), _mat_by_rule(new_rs, mr)
                    if a and b:
                        ratio = (b.density_kg_m3 * (1 + b.mass_allowance_pct / 100)) / (a.density_kg_m3 * (1 + a.mass_allowance_pct / 100))
                        entry["mass_g_after_estimate"] = round(p.mass_kg * 1000 * ratio, 2)
                parts.append(entry)
            design_level = sorted((design_rules & set(changed)) - part_rules)
            if parts or design_level:
                out.append({"design_id": d.id, "project_id": d.project_id, "number": d.number, "affected_parts": parts,
                            "design_level_rules": [{"rule_id": r, "change": changed[r].kind} for r in design_level],
                            "mass_delta_g_estimate": round(sum((x["mass_g_after_estimate"] - x["mass_g_before"]) for x in parts
                                                              if x["mass_g_after_estimate"] is not None and x["mass_g_before"] is not None), 2),
                            "needs_regeneration": True})
    added = sorted(r for r, c in changed.items() if c.kind == "added")
    return {"method": "trace", "designs_checked": n, "designs_affected": out,
            "note": ("Trace-based: lists parts whose recorded rules changed. "
                     + (f"Added rules ({', '.join(added)}) cannot be traced until designs are regenerated. " if added else "")
                     + "Regenerate a design to apply the change; designs keep the rule set they were built with.")}
