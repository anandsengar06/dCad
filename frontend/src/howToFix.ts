// "How to fix" guidance: plain steps for what to change in YOUR CAD for a finding that DroneCAD cannot (or must not) change itself.
// Static and deterministic: the numbers always come from the finding's own message; no values are invented here. Every step is about
// geometry or settings the person owns; nothing is changed automatically.
export interface HowTo { title: string; steps: string[]; after: string }

const AFTER = "Then upload the changed file as a new version. DroneCAD runs every check again; your current version stays unchanged.";

const MAP: Record<string, HowTo> = {
  "mould.foam_wall": { title: "Make the foam wall thicker", steps: [
    "Compare the wall thickness in the message with the minimum the rule asks for (rule id shown).",
    "In your CAD, thicken the wing skin or section there, for example by raising the airfoil thickness or shelling less deeply, until the thinnest spot reaches the minimum.",
    "If the shape cannot get thicker, choose another build method for this part (printed or composite) instead of EPP."], after: AFTER },
  "mould.wall_thin": { title: "Make the thin wall thicker", steps: [
    "Find the thin place named in the message (Show in 3D marks it).",
    "Thicken that wall in your CAD to at least the minimum the rule asks for.",
    "If it must stay thin, pick a material or method that can fill thin walls."], after: AFTER },
  "mould.wall_thick": { title: "Take material out of the thick section", steps: [
    "Core out or shell the thick area, or add ribs instead of solid material.",
    "Keep the wall near the value the rule allows so it fuses and cools evenly."], after: AFTER },
  "mould.foam_fusion": { title: "Thin the foam section", steps: [
    "Reduce the thick foam section, for example with a core pocket or a lightening cut.",
    "Aim for the maximum section the rule allows."], after: AFTER },
  "mould.foam_uniformity": { title: "Even out the wall thickness", steps: [
    "Look where the wall changes a lot (Show in 3D) and blend the change over a longer distance.",
    "Aim for a similar thickness all round so density and shrink stay even."], after: AFTER },
  "mould.wall_uniformity": { title: "Even out the wall thickness", steps: [
    "Blend thick and thin areas gradually instead of stepping.",
    "Keep the spread of thickness within what the rule allows."], after: AFTER },
  "mould.draft": { title: "Add taper (draft) to the faces", steps: [
    "Select the faces named in the message and add the draft angle the rule asks for, measured from the mould pull direction.",
    "Draft faces that run parallel to the pull direction first.",
    "Or accept the automatic draft-corrected copy where DroneCAD offers it; it is a separate file and never replaces your shape."], after: AFTER },
  "mould.undercut": { title: "Remove the locked-in shape", steps: [
    "Reshape the area so it can leave the mould along the pull direction, or split the part there.",
    "If it must stay, plan a sliding core with the toolmaker (extra tool cost)."], after: AFTER },
  "mould.shut_off": { title: "Give the mould halves more taper where they meet", steps: [
    "Increase the taper on the hole or step edge named in the message.",
    "Or move the split line so no thin steel is left there."], after: AFTER },
  "mould.parting": { title: "Make the split line flat", steps: [
    "Reshape the part so one flat split line works, or accept a stepped split with the toolmaker."], after: AFTER },
  "mould.mesh": { title: "Close the surface", steps: [
    "Re-export the model from CAD as a closed solid with no gaps, open edges or duplicate faces.",
    "If it is a mesh, repair it first (the mesh repair step in DroneCAD)."], after: AFTER },
};

export function howToFor(check: string): HowTo | null { return MAP[check] ?? null; }

/** Guidance for any finding: the specific steps when known, else the finding's own suggested fix. Null when there is nothing to add. */
export function howToFix(check: string, suggested?: string): HowTo | null {
  const h = howToFor(check);
  if (h) return h;
  if (suggested) return { title: "What to change", steps: [suggested], after: AFTER };
  return null;
}
