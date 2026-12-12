/** Part colours shared by the 3D viewer, the part previews and the lists. Kept in their own module (no three.js import) so pages that only
 *  need a colour do not pull the 3D viewer into their bundle chunk. */
export const GOLD = "#f5b82e";
export const CLASS_COLOR: Record<string, string> = {
  wing: "#4f8cff", horizontal_tail: "#35b37e", vertical_tail: "#9b6bff", control_surface: "#ff8f3d",
  fuselage: "#e0b341", component: "#e5534b", unknown: "#9aa4b2",
  print_segment: "#5b8cff", spar_tube: "#2b2f3a", dowel_pin: "#ff8a3d", fastener: "#9aa4b2", spar_sleeve: "#c9b037",
  foam_core: "#e8dcc4", skin: "#7fb2ff", spar_cap: "#2b2f3a", spar_web: "#5a6b8f", rib: "#35b37e",
  rib_plate: "#35b37e", core: "#e8dcc4", hardware: "#ff8a3d", block: "#c9b037", complex: "#e5534b", control_horn: "#e8663a",
};
