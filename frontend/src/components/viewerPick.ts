// Which part a click in the 3D viewer picks. Three.js ray-casts every mesh, visible or not, so a part that is hidden (eye toggle) or not in
// the current isolation could still be hit and selected through the parts in front of it. Only shown parts are pickable here.
import type * as THREE from "three";

/** Part number an object belongs to: the nearest ancestor (or itself) whose name is a known part ("__edges" overlays map to their part). */
export const partOf = (o: THREE.Object3D, known: Set<string>): string | null => {
  for (let n: THREE.Object3D | null = o; n; n = n.parent) {
    const nm = n.name.replace(/__edges$/, "");
    if (known.has(nm)) return nm;
  }
  return null;
};

/** True when the part is shown: not hidden and, while one part is isolated, that part. */
export const isShown = (part: string, hidden: Set<string>, isolated: string | null): boolean =>
  !hidden.has(part) && (isolated === null || isolated === part);

/** True when the object and every ancestor are visible (three.js does not skip invisible objects when ray-casting). */
export const visibleChain = (o: THREE.Object3D): boolean => {
  for (let n: THREE.Object3D | null = o; n; n = n.parent) if (!n.visible) return false;
  return true;
};

/** First shown part along the ray (intersections are nearest first), or null when every hit is a hidden / non-isolated part. */
export const pickPart = (hits: { object: THREE.Object3D }[], known: Set<string>, hidden: Set<string>, isolated: string | null): string | null => {
  for (const h of hits) {
    const part = partOf(h.object, known);
    if (part && isShown(part, hidden, isolated) && visibleChain(h.object)) return part;
  }
  return null;
};
