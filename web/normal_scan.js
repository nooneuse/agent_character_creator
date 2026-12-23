// SPDX-License-Identifier: Apache-2.0
// Same categories as the candidate report. Count corners, colour triangles.
// Compare both directions in mesh space so preview rotation and mirror transforms
// cannot turn a correct normal into a locally reversed one.
export const categories = ["aligned", "unknown", "grazing", "opposed"];

export function scanNormals(geometry, unsupported = false) {
  const { position: p, normal: n } = geometry.attributes;
  const index = geometry.index;
  const count = Math.floor((index?.count ?? p.count) / 3);
  const flags = new Uint8Array(count);
  const counts = { corners: count * 3, unknown: 0, grazing: 0, opposed: 0 };
  if (!n || unsupported) {
    flags.fill(1);
    counts.unknown = counts.corners;
    return { flags, counts };
  }
  const vertex = i => index ? index.getX(i) : i;
  for (let face = 0; face < count; face++) {
    const a = vertex(3*face), b = vertex(3*face+1), c = vertex(3*face+2);
    const bx = p.getX(b)-p.getX(a), by = p.getY(b)-p.getY(a), bz = p.getZ(b)-p.getZ(a);
    const cx = p.getX(c)-p.getX(a), cy = p.getY(c)-p.getY(a), cz = p.getZ(c)-p.getZ(a);
    const x = by*cz-bz*cy, y = bz*cx-bx*cz, z = bx*cy-by*cx;
    const length = Math.hypot(x, y, z);
    for (let j = 0; j < 3; j++) {
      const i = vertex(3*face+j);
      const u = n.getX(i), v = n.getY(i), w = n.getZ(i);
      const dot = (x*u + y*v + z*w) / (length * Math.hypot(u, v, w));
      const flag = !Number.isFinite(dot) ? 1 : dot < 0 ? 3 : dot < .30 ? 2 : 0;
      if (flag) counts[categories[flag]]++;
      flags[face] = Math.max(flags[face], flag);
    }
  }
  return { counts, flags };
}
