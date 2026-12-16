"""The guided tour: plain, short text per feature, a deep link to the page that shows the demo data and the rule ids involved."""
from __future__ import annotations

from . import ILLUSTRATIVE


def build_tour(pid: int, ids: dict, rs) -> dict:
    W, F, A = ids["des_wing"], ids["des_fus"], ids["up_asm"]
    S = ids.get("bayset")
    V = ids.get("var_designs", {})
    sr = ids.get("servo_result") or {}
    if sr.get("status") == "READY":
        servo_title, servo_what = "Printed wing with an aileron servo pocket", "A thicker sample wing with the micro servo from the component library in a pocket under a hatch."
        servo_third = "The pocket, hatch and screw holes all passed the generator."
    else:
        servo_title = "Servo pocket: refused, on purpose left visible"
        servo_what = (f"A thicker sample wing with the micro servo: the generator REFUSED it ({sr.get('code')}). {sr.get('message') or ''} "
                      "Nothing is forced or edited. To get a pocket, an engineer fixes the component file (mounting holes inside the keep-out opening) and releases it.")
        servo_third = "A refusal is a result, not a crash: the design is kept as FAILED with the code and the fix."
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
        ("wing", "Printed wing design", "A 3D-printed wing (version 2) with a strobe hatch, an aileron with a pin hinge and a separate printed control horn bonded under it, and quick-release joints. Version 1 has no aileron.", "Shows geometry, parts, mass and rule findings from one click.",
         "Design page: Parts, Components and Control surfaces tabs.", f"/designs/{W}", ["TEC-SEL-001", "CMP-SRV-001", "STR-SPR-001"],
         ["The technique picker chose '3D printed' (rule TEC-SEL-001).", "Every part and finding names its rule id.", "Rule-checked is not structural analysis."]),
        ("servo_wing", servo_title, servo_what, "Shows what the generator checks before it makes a pocket: space between the skins, clearance to the spar, and the screws.",
         "Design page of the servo wing: the refusal text with its code.", f"/designs/{ids['des_wing_servo']}", ["CMP-SRV-001", "STR-SPR-001"],
         ["The first (thin) wing sample was refused with COMPONENT_DOES_NOT_FIT: no room between the skins.", "This thicker sample passes that and the spar clearance.", servo_third]),
        ("tail", "Printed tail with a spar", "A thicker sample tail with a spar channel: the printed tail comes out as real parts.", "The thin first tail sample was refused (SPAR_DOES_NOT_FIT); this one fits honestly.",
         "Design page of the tail.", f"/designs/{ids['des_tail']}", ["STR-SPR-001"],
         ["Same generator, same rules as the wing.", "The spar tube diameter is a rule value (placeholder).", "A refusal on thin geometry is a feature, not a bug."]),
        ("variants", "Product variants: foam, composite", "One confirmed wing, built twice with the existing generators: foam + plastic (EPP) and composite, with a side-by-side comparison.", "Lets you compare mass, cost range and parts of two ways to build one wing.",
         "Variant set page.", f"/variant-sets/{ids['varset']}", ["VAR-DEF-FOAM", "VAR-DEF-COMP", "VAR-IFC-001", "VAR-IFC-002", "VAR-IFC-003"],
         ["Interfaces (root joint, spar) must stay identical across variants (VAR-IFC-*).", "Costs are ranges from placeholder rule data.", "The source upload is never changed."]),
        ("foam_wing", "EPP foam wing", "The foam + plastic variant: a foam core wing from the foam_plastic generator (EPP, material from the rule files).", "Foam wings are the volume way to build.",
         "Design page of the foam variant.", f"/designs/{V.get('foam_plastic')}", ["EPP-SHL-001", "EPP-SPR-001", "VAR-DEF-FOAM"],
         ["Material and density come from the rule set (placeholder).", "Spar channel and skin come from EPP rules.", f"Inputs are illustrative ({ILLUSTRATIVE})."]),
        ("composite_wing", "Composite wing", "The composite variant: skins and ribs from the composite generator over the same outer shape.", "Composite is the premium way to build.",
         "Design page of the composite variant.", f"/designs/{V.get('composite')}", ["VAR-DEF-COMP", "STR-SPR-001"],
         ["Layers and materials come from the rule set (placeholder).", "Not a structural analysis: no laminate calculation.", f"Inputs are illustrative ({ILLUSTRATIVE})."]),
        ("compare", "Version comparison", "Wing version 1 (strobe hatch) next to version 2 (aileron, hinge pin and control horn part added): added parts, mass and balance changes, which documents are now out of date, with a hash of what was compared.", "Shows what a change did, before anyone signs it off.",
         "Changes page: the comparison opens straight away.", f"/change-requests?project={pid}&a={ids['compare']['a']}&b={ids['compare']['b']}", ["CHG-TOL-001", "CHG-DOC-001"],
         ["Parts are matched by part number; new parts are listed as added.", "Mass and CG deltas and the out-of-date documents come from the changereq rules (placeholder).", "A real change request is the same page with a record (why, who, status); the demo makes none because change history is kept forever and would stop the demo from being deleted for good."]),
        ("wingtip", "Blended winglet", "Wing version 2 with a blended winglet made from the wing's own tip: its own design version, with the 3D preview and the cruise estimate.", "Shows how a tip is chosen, built and compared.",
         "Design page > Wingtip tab.", f"/designs/{ids.get('des_wing_tip', W)}?tab=wingtip", ["WGL-SEL-001", "WGL-BLD-001", "WGL-AERO-001"],
         ["The tip continues the wing airfoil as one smooth surface.", "The drag saving is an estimate (vortex lattice), not CFD or a flight test.", f"Tip values are PLACEHOLDER ({ILLUSTRATIVE})."]),
        ("wire_channel", "Wire channel to the root", "The strobe on the printed wing has a straight cable channel cut from the strobe to the wing root, through every rib segment it crosses.", "Wires need a planned way out of the wing.",
         "Design page > Parts tab: the cable channel is a feature of the wing segments; the Validation tab lists component.cable_channel.", f"/designs/{W}", ["CMP-SRV-001", "STR-SPR-001"],
         ["The channel runs from the connector exit to the root.", "It is refused (COMPONENT_CABLE_HITS_SPAR) if it would hit the spar.", "Servos get the same channel; the demo servo is refused for another reason (see the servo wing step)."]),
        ("plastic_hinges", "EPP wing with plastic hinges", "The wing as an EPP moulded design with an aileron on plastic leaf hinges in moulded pockets, bought as parts.", "Plastic hinges are the strong hinge for foam.",
         "Design page > Control surfaces tab.", f"/designs/{ids.get('des_epp_hinge', W)}?tab=cs", ["EPP-HNG-001", "WI-JOIN-PLHINGE"],
         ["Hinge count and pitch come from the rule.", "The hinge parts are purchased catalogue parts.", "Hinge strength is NOT assessed: no strength data exists."]),
        ("part_count", "Part count and two-cavity moulds", "The part-count report on the EPP wing, and its Moulding tab with left+right two-cavity moulds.", "Fewer part numbers and one shot for both sides.",
         "Design page > Part count tab, then the Moulding tab.", f"/designs/{ids.get('des_epp_hinge', W)}?tab=partcount", ["RMN-PCT-001", "WI-HAND-001", "MLD-FOAM-001"],
         ["The report only advises: nothing is merged for you.", "A left/right part that is symmetric could use one mould.", "The Moulding tab lists one family mould per left/right pair."]),
        ("viewer", "3D viewer", "The wing in 3D, with the part tree.", "Look at what the rules produced before printing.",
         "Design page > Open in 3D.", f"/designs/{W}/view", [], ["Orbit, pan and zoom.", "Click a part to see its material, mass and rule.", "Hide or isolate parts from the tree."]),
        ("fuselage", "Printed fuselage with battery", "A fuselage section with a battery pocket, hatch and a quick-release pin.", "Quick-release means tool-free segment joints.",
         "Design page of the fuselage.", f"/designs/{F}", ["RMN-FQR-001"],
         ["The pin hole and bulkhead edge distance are checked (RMN-FQR-001).", "A battery hatch cover is generated.", "The first wing sample is too thin for a servo; a thicker sample wing has one (next steps)."]),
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
         "Release panel on any demo design.", f"/designs/{W}", ["REL-SOD-001"], ["The server refuses with DEMO_PROJECT_NOT_RELEASABLE.", "Every file downloaded from the demo carries a DEMO notice.", "Demo numbers are left out of the real statistics."]),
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
