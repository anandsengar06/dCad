"""The guided tour: plain, short text per feature, a deep link to the page that shows the demo data and the rule ids involved."""
from __future__ import annotations

from . import ILLUSTRATIVE


def build_tour(pid: int, ids: dict, rs) -> dict:
    W, F, A = ids["des_wing"], ids["des_fus"], ids["up_asm"]
    S = ids.get("bayset")
    steps = [
        ("project", "The project page", "All the files, designs and checks of one aircraft in one place.", "You see everything that was made and how far it got.",
         "Projects page, then open 'DEMO - Mini UAV'.", f"/projects/{pid}", [],
         ["Each upload was read, then confirmed by a person-type step.", "Nothing here is released: the project stays DRAFT/READY.", "Rule values are placeholders until engineers release real ones."]),
        ("upload", "Upload and confirm geometry", "Rough wing, tail and fuselage section were uploaded and their roles confirmed.", "Nothing is used before a person confirms what the part is.",
         "Project page > the wing upload > Confirm.", f"/uploads/{ids['up_wing']}/confirm", ["ING-CLS-001"],
         ["The app proposes the part class and unit scale.", "You confirm or change them.", "Geometry is never changed silently."]),
        ("assembly", "Assembly import with materials", "A mini assembly (24 bodies) with roles and a default material per body.", "Real CAD comes as assemblies; each body needs a role and a material.",
         "Project page > the assembly upload > Assembly.", f"/uploads/{A}/assembly", ["ING-CLS-001"],
         ["Each body gets a proposed role with a reason.", "Materials come from the rule set (placeholder values).", "Auto-assign of library materials is a preview: no material is released in the demo."]),
        ("materials", "Library materials (your choice)", "The demo does NOT touch the company materials library.", "Demo materials must never be picked by real designs.",
         "Materials page. To try auto-assign, import samples/demo/EXAMPLE_materials.csv yourself and release it.", "/materials", ["MAT-AUTO-001"],
         ["Only RELEASED library materials are ever suggested.", f"The example file is labelled EXAMPLE ({ILLUSTRATIVE}).", "Importing it is your own decision."]),
        ("wing", "Printed wing design", "A 3D-printed wing (version 2) with a strobe hatch, an aileron with hinge and horn, and quick-release joints. Version 1 has no aileron.", "Shows geometry, parts, mass and rule findings from one click.",
         "Design page: Parts, Components and Control surfaces tabs.", f"/designs/{W}", ["TEC-SEL-001", "CMP-SRV-001", "STR-SPR-001"],
         ["The technique picker chose '3D printed' (rule TEC-SEL-001).", "Every part and finding names its rule id.", "Rule-checked is not structural analysis."]),
        ("viewer", "3D viewer", "The wing in 3D, with the part tree.", "Look at what the rules produced before printing.",
         "Design page > Open in 3D.", f"/designs/{W}/view", [], ["Orbit, pan and zoom.", "Click a part to see its material, mass and rule.", "Hide or isolate parts from the tree."]),
        ("fuselage", "Printed fuselage with battery", "A fuselage section with a battery pocket, hatch and a quick-release pin.", "Quick-release means tool-free segment joints.",
         "Design page of the fuselage.", f"/designs/{F}", ["RMN-FQR-001"],
         ["The pin hole and bulkhead edge distance are checked (RMN-FQR-001).", "A battery hatch cover is generated.", "A servo pocket is not shown here: it was refused by the generator on this sample."]),
        ("balance", "Balance and point masses", "Centre of gravity from parts, mounts, recovery hatch and a flight-controller point mass.", "Balance drives where heavy things may go.",
         "Design page > Balance tab.", f"/designs/{F}?tab=balance", ["BAL-TGT-001"],
         ["Point masses are your inputs (illustrative).", "Mounts and the recovery hatch add their masses.", "Applying them never moves geometry."]),
        ("bay", "Bay check, swappable bay, canopy", "A bay check for an illustrative 200 g pack, and a generated swappable bay with canopy.", "Shows whether a pack fits and how it swaps.",
         "Bay page for the fuselage design.", f"/bay/design/{F}", ["BGN-FLG-001"],
         ["The pack size is typed in and labelled illustrative.", "The generated set is DRAFT / UNRELEASED.", "Flags that always warn stay WARN."]),
        ("fitcheck", "Fit-check set and record", "A print set of gauges and an append-only record with DEMO entries.", "A fit-check proves a printed bay really fits.",
         "Fit-check page of the set.", f"/fit-check/{S}" if S else "/fit-check", ["FIT-REC-001"],
         ["The record is append-only.", "Entries here say DEMO: nothing was printed or tried.", "A demo entry never approves a real design."]),
        ("payload", "Payload swap what-if", "What happens to the balance when the payload is changed.", "Checks the whole payload range before you fly it.",
         "Payload swap page of the fuselage design.", f"/designs/{F}/payload", ["BAL-TGT-001"],
         ["Light and heavy camera options are illustrative.", "Nothing is moved by the check.", "The result is PASS / WARN / FAIL with rule ids."]),
        ("mounts", "Motor and landing-gear mounts, recovery hatch", "Mounts and a parachute hatch were applied to the fuselage design.", "Their masses move the balance.",
         "Design page: Mounts and Recovery tabs of the fuselage.", f"/designs/{F}?tab=mounts", ["MNT-ARM-001"],
         ["A screw that is too short is flagged (MNT-ARM-001).", "Always-WARN flags remind you what is not analysed.", "Applied masses are listed in the balance."]),
        ("harness", "Harness plan", "Battery to ESC power link with length and current.", "Wire length and gauge depend on the routing.",
         "Design page > Harness tab.", f"/designs/{F}?tab=harness", [], ["Nodes and links are illustrative.", "Lengths come from node positions.", "A harness plan is not an electrical design."]),
        ("keepout", "Antenna keep-out", "A GPS antenna placed near a carbon tube: the overlap is flagged.", "Carbon blocks radio signals near antennas.",
         "Design page > Antenna keep-out tab.", f"/designs/{F}?tab=keepout", ["KOZ-CHK-001", "KOZ-DST-001"],
         ["GPS needs clear space around it (KOZ-DST-001).", "The carbon tube is inside that space: WARN KOZ-CHK-001.", "It is a geometry check, not an RF analysis."]),
        ("checks", "Checks tools", "Mesh guard on the sample mesh, servo linkage and living-hinge what-ifs.", "Small calculators that need no design.",
         "Checks page.", "/remaining", ["RMN-LNK-001", "RMN-LHG-001"], ["Mesh guard flags sliver faces and thin walls.", "Linkage checks arm and pushrod angles.", "Nothing is stored by these tools."]),
        ("plans", "Production, moulding, CNC and quality plans", "The plans are computed from the designs automatically.", "A plan shows what you would need to make many aircraft.",
         "Design page > Production, Moulding, CNC, Quality tabs.", f"/designs/{W}", [], ["Assumptions (volume, process) are editable.", "Plans carry placeholder rule values.", "They are not a quote."]),
        ("release", "Release is disabled", "Every release button is off, with the reason.", "Real designs need a second person to review and approve.",
         "Release panel on any demo design.", f"/designs/{W}", ["REL-SOD-001"], ["The server refuses with DEMO_PROJECT_NOT_RELEASABLE.", "Demo files carry a DEMO notice.", "Demo numbers are left out of the real statistics."]),
        ("trash", "Delete or reset", "Delete the demo like any project, or reset it to rebuild.", "It never touches your other projects.",
         "Trash page, or the Reset button on the tour.", "/trash", [], ["Delete moves it to the Trash.", "Reset = Trash + rebuild.", "Delete forever is possible from the Trash."]),
    ]
    out = []
    for i, (k, title, what, why, where, link, rules, three) in enumerate(steps, 1):
        known = [r for r in rules if r in rs.rule_index]
        out.append({"id": k, "n": i, "title": title, "what": what, "why": why, "where": where, "link": link, "rule_ids": known, "explain": three})
    return {"project_id": pid, "steps": out, "not_done": [
        "It is not a structural analysis, not a flight-safety or airworthiness check.",
        "All rule values are PLACEHOLDERS until your engineers release real ones.",
        f"All sample sizes are illustrative ({ILLUSTRATIVE}).",
        "It does not approve or release anything; the demo can never be released.",
        "It does not order parts or know real suppliers or prices."]}
