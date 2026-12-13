import * as THREE from "three";

/** Edge overlay with fewer vertices: along each chain of connected segments, a point is dropped when it is closer than `minLen` to the last
 *  kept point, or when the next segment goes on in (almost) the direction of the run from the last kept point (within 1.5 degrees). Chain ends are always kept.
 *  Generated designs sample every curved B-rep edge at 40 points even when the edge is a fraction of a millimetre long, so a printed fuselage
 *  segment can carry 100 000 edge segments; at viewing scale the simplified lines look the same. Display only. */
const COS_TOL = Math.cos((1.5 * Math.PI) / 180);
export function simplifyEdges(geo: THREE.BufferGeometry, minLen: number): THREE.BufferGeometry | null {
  const pos = geo.getAttribute("position") as THREE.BufferAttribute | undefined;
  if (!pos) return null;
  const idx = geo.getIndex();
  const n = idx ? idx.count : pos.count;
  if (n < 2000) return null;                                    // small overlays are cheap already
  const at = (i: number) => (idx ? idx.getX(i) : i);
  const out: number[] = [];
  const read = (v: number, o: Float32Array) => { o[0] = pos.getX(v); o[1] = pos.getY(v); o[2] = pos.getZ(v); };
  const last = new Float32Array(3), a = new Float32Array(3), b = new Float32Array(3), end = new Float32Array(3);
  const min2 = minLen * minLen, c2 = COS_TOL * COS_TOL;
  let open = false;                                             // a chain is in progress: last .. end not yet written
  const flush = () => { if (open && (end[0] !== last[0] || end[1] !== last[1] || end[2] !== last[2])) out.push(last[0], last[1], last[2], end[0], end[1], end[2]); };
  for (let k = 0; k + 1 < n; k += 2) {
    read(at(k), a); read(at(k + 1), b);
    if (open && a[0] === end[0] && a[1] === end[1] && a[2] === end[2]) {
      // decide on the interior point `end` now that the next point `b` is known
      const ux = end[0] - last[0], uy = end[1] - last[1], uz = end[2] - last[2];
      const vx = b[0] - end[0], vy = b[1] - end[1], vz = b[2] - end[2];      // the next segment, compared with the run so far
      const u2 = ux * ux + uy * uy + uz * uz, v2 = vx * vx + vy * vy + vz * vz, dot = ux * vx + uy * vy + uz * vz;
      const straight = dot > 0 && dot * dot >= c2 * u2 * v2;
      if (u2 >= min2 && !straight) { out.push(last[0], last[1], last[2], end[0], end[1], end[2]); last.set(end); }
    } else {
      flush();
      last.set(a); open = true;
    }
    end.set(b);
  }
  flush();
  if (out.length / 3 > n * 0.8) return null;                      // not worth a copy
  const g = new THREE.BufferGeometry();
  g.setAttribute("position", new THREE.Float32BufferAttribute(out, 3));
  return g;
}

/** Corners of the shown meshes closer than this (m) share one normal: 0.1 mm, finer than any displayed feature. */
export const VIEWER_NORMAL_CELL_M = 1e-4;

/** Same result as three's BufferGeometryUtils.toCreasedNormals (same 1 cm position hash, same face-normal maths in double precision, same
 *  summation order, so the normals are bit-identical), written with flat typed arrays and one hash per corner instead of two string hashes
 *  and a Vector3 per face. On a 110 000-triangle printed part the three.js version blocked the page for about 0.7 s each time a viewer opened.
 *  Returns a non-indexed geometry with a `normal` attribute (an indexed input is not changed).
 *  cellSize (scene units, metres here): corners closer than this share a normal. Left out, it is three's 1 cm; the viewer passes
 *  VIEWER_NORMAL_CELL_M, because a 1 cm cell averages the normals of a small, finely meshed part (a wingtip) over 1 cm patches and the
 *  smooth surface shows blotches. */
export function creasedNormals(geometry: THREE.BufferGeometry, creaseAngle: number, cellSize?: number): THREE.BufferGeometry {
  const creaseDot = Math.cos(creaseAngle);
  const mul = (1 + 1e-10) * (cellSize === undefined ? 1e2 : 1 / cellSize);
  const res = geometry.index ? geometry.toNonIndexed() : geometry;
  const pos = res.attributes.position as THREE.BufferAttribute;
  const count = pos.count, nTri = Math.floor(count / 3);
  const fn = new Float64Array(nTri * 3);
  for (let i = 0; i < nTri; i++) {
    const i3 = 3 * i;
    const ax = pos.getX(i3), ay = pos.getY(i3), az = pos.getZ(i3);
    const bx = pos.getX(i3 + 1), by = pos.getY(i3 + 1), bz = pos.getZ(i3 + 1);
    const cx = pos.getX(i3 + 2), cy = pos.getY(i3 + 2), cz = pos.getZ(i3 + 2);
    const ux = cx - bx, uy = cy - by, uz = cz - bz, vx = ax - bx, vy = ay - by, vz = az - bz;
    let nx = uy * vz - uz * vy, ny = uz * vx - ux * vz, nz = ux * vy - uy * vx;
    const inv = 1 / (Math.sqrt(nx * nx + ny * ny + nz * nz) || 1);   // Vector3.normalize() = multiplyScalar(1 / (length || 1))
    nx *= inv; ny *= inv; nz *= inv;
    fn[i3] = nx; fn[i3 + 1] = ny; fn[i3 + 2] = nz;
  }
  // cell of every corner (three's hashVertex), then the corners of each cell in corner order (CSR), as three's per-hash normal lists
  const nCorner = nTri * 3;
  const cellOf = new Int32Array(nCorner);
  const ids = new Map<number | string, number>();
  const H = 65536;                                                   // cells within +-655 m pack into one exact number key (3 x 17 bits)
  for (let k = 0; k < nCorner; k++) {
    const x = ~~(pos.getX(k) * mul), y = ~~(pos.getY(k) * mul), z = ~~(pos.getZ(k) * mul);
    const key = x > -H && x < H && y > -H && y < H && z > -H && z < H ? ((x + H) * 2 * H + (y + H)) * 2 * H + (z + H) : `${x},${y},${z}`;
    let id = ids.get(key);
    if (id === undefined) { id = ids.size; ids.set(key, id); }
    cellOf[k] = id;
  }
  const nCell = ids.size;
  const start = new Int32Array(nCell + 1);
  for (let k = 0; k < nCorner; k++) start[cellOf[k] + 1]++;
  for (let c = 0; c < nCell; c++) start[c + 1] += start[c];
  const fill = start.slice(0, nCell);
  const faces = new Int32Array(nCorner);
  for (let k = 0; k < nCorner; k++) faces[fill[cellOf[k]]++] = (k / 3) | 0;
  const out = new Float32Array(count * 3);
  const copy = (from: number, to: number) => { out[to * 3] = out[from * 3]; out[to * 3 + 1] = out[from * 3 + 1]; out[to * 3 + 2] = out[from * 3 + 2]; };
  for (let i = 0; i < nTri; i++) {
    const i3 = 3 * i, nx = fn[i3], ny = fn[i3 + 1], nz = fn[i3 + 2];
    for (let n = 0; n < 3; n++) {
      const c = cellOf[i3 + n];
      // two corners of one face in the same cell get the same sum: reuse it
      if (n > 0 && cellOf[i3 + n - 1] === c) { copy(i3 + n - 1, i3 + n); continue; }
      if (n === 2 && cellOf[i3] === c) { copy(i3, i3 + 2); continue; }
      let sx = 0, sy = 0, sz = 0;
      for (let j = start[c], e = start[c + 1]; j < e; j++) {
        const f = faces[j] * 3, ox = fn[f], oy = fn[f + 1], oz = fn[f + 2];
        if (nx * ox + ny * oy + nz * oz > creaseDot) { sx += ox; sy += oy; sz += oz; }
      }
      const il = 1 / (Math.sqrt(sx * sx + sy * sy + sz * sz) || 1);
      const q = (i3 + n) * 3;
      out[q] = sx * il; out[q + 1] = sy * il; out[q + 2] = sz * il;
    }
  }
  res.setAttribute("normal", new THREE.BufferAttribute(out, 3, false));
  return res;
}
