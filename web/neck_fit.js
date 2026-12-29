// SPDX-License-Identifier: Apache-2.0
// Static preview coordinates are metres, +Y up, +Z towards the viewer.
// Match coincident GLB seam vertices only for edge counting, never edit the mesh.
function openRings(mesh, tolerance) {
  const ids = new Map(), edges = new Map(), adjacent = new Map();
  const indices = mesh.points.map((p, i) => {
    const key = p.map(v => Math.round(v / tolerance)).join(",");
    if (!ids.has(key)) ids.set(key, i);
    return ids.get(key);
  });
  const edge = (a, b) => {
    const key = Math.min(a, b) * indices.length + Math.max(a, b);
    edges.set(key, edges.has(key) ? null : [a, b]);
  };
  for (let i = 0; i < mesh.triangles.length; i += 3) {
    const a = indices[mesh.triangles[i]], b = indices[mesh.triangles[i+1]], c = indices[mesh.triangles[i+2]];
    if (a === b || a === c || b === c) continue;
    edge(a, b); edge(b, c); edge(c, a);
  }
  for (const pair of edges.values()) {
    if (!pair) continue;
    for (const i of pair) {
      if (!adjacent.has(i)) adjacent.set(i, []);
      adjacent.get(i).push(i === pair[0] ? pair[1] : pair[0]);
    }
  }
  return loops(adjacent);
}

function loops(adjacent) {
  const visited = new Set(), rings = [];
  for (const start of adjacent.keys()) {
    if (visited.has(start)) continue;
    const ring = [];
    let i = start;
    while (!visited.has(i)) {
      visited.add(i);
      const neighbours = adjacent.get(i);
      if (neighbours.length !== 2) break;
      const next = neighbours.find(v => v !== ring.at(-1));
      ring.push(i);
      i = next;
    }
    if (i === start && ring.length >= 3) rings.push(ring);
  }
  return rings;
}

function bounds(points) {
  const min = [Infinity, Infinity, Infinity], max = min.map(() => -Infinity);
  for (const p of points) for (let i = 0; i < 3; i++) {
    min[i] = Math.min(min[i], p[i]);
    max[i] = Math.max(max[i], p[i]);
  }
  return { min, max, center: min.map((v, i) => (max[i] + v) / 2), size: min.map((v, i) => max[i] - v) };
}

// On a capped neck there is no open rim. Use a horizontal contour near
// the top to choose X/Z samples, then project back onto the actual mesh.
export function sectionLoops(mesh, level, tolerance) {
  const adjacent = new Map(), points = [], ids = new Map();
  function crossing(a,b) {
    const t = (level-a[1])/(b[1]-a[1]);
    const p = a.map((v,k) => v + (b[k]-v)*t);
    const key = p.map(v => Math.round(v/tolerance)).join(",");
    if (!ids.has(key)) {
      ids.set(key, points.length);
      adjacent.set(points.length, new Set());
      points.push(p);
    }
    return ids.get(key);
  }
  for (let i = 0; i < mesh.triangles.length; i += 3) {
    const pair = [];
    for (let j = 0; j < 3; j++) {
      const a = mesh.points[mesh.triangles[i+j]], b = mesh.points[mesh.triangles[i+(j+1)%3]];
      if ((a[1] < level) !== (b[1] < level)) pair.push(crossing(a,b));
    }
    if (pair.length && pair[0] !== pair[1]) {
      adjacent.get(pair[0]).add(pair[1]);
      adjacent.get(pair[1]).add(pair[0]);
    }
  }
  const rings=loops(new Map([...adjacent].map(([k,v]) => [k,[...v]]))).map(r => r.map(i => points[i]));
  return {rings, open:[...adjacent.values()].some(neighbors=>neighbors.size!==2)};
}

// Rank once in assembly space, so moving the head cannot switch the measured pair.
export function candidates(body, head, pivot, height) {
  const rims = [], surfaces = [];
  if (!(height > 0) || !Number.isFinite(height)) return { rims, surfaces };
  for (const mesh of body) {
    if (!mesh.points.length) continue;
    const box = bounds(mesh.points), tolerance = height * 1e-6;
    if (box.max[1] < pivot[1] - height * 0.65) continue;
    function add(points, section) {
      const { center, size: [w, h, d] } = bounds(points);
      const dist = Math.hypot(...center.map((v, i) => v - pivot[i])) / height;
      if (dist > 0.7 || Math.min(w,d) < height * 0.03) return;
      const radius = (w + d) / (4 * height);
      const score = dist + h / height + Math.abs(radius - 0.15) * 0.6 + Math.abs(w-d) / height * 0.15;
      const plausible = dist < 0.32 && radius > 0.055 && radius < 0.36 && h < Math.min(w,d);
      rims.push({ index: mesh.index, name: mesh.name, points, center, score, plausible, section });
    }
    for (const ring of openRings(mesh, tolerance)) add(ring.map(i => mesh.points[i]), false);
    if (Math.abs(box.max[1]-pivot[1]) < 0.3*height) {
      for (const line of sectionLoops(mesh, box.max[1]-0.08*height, tolerance).rings) add(line, true);
    }
  }
  for (const mesh of head) {
    if (!mesh.points.length || !mesh.triangles.length) continue;
    const { center, min, size: [w,h,d] } = bounds(mesh.points);
    const score = (mesh.group === "head" ? 0 : 1) + Math.hypot(center[0]-pivot[0],center[2]-pivot[2]) / height
      + Math.abs(min[1]-pivot[1]) / height - Math.min(1,Math.min(w,h,d)/height);
    const plausible = mesh.group !== "hair" && h > 0.32*height && Math.min(w,d) > 0.26*height &&
      Math.abs(min[1]-pivot[1]) < 0.55*height;
    surfaces.push({ index: mesh.index, name: mesh.name, score, plausible });
  }
  const byConfidence = (a, b) => Number(b.plausible) - Number(a.plausible);
  rims.sort((a, b) => byConfidence(a, b) || Number(a.section) - Number(b.section) || a.score - b.score);
  surfaces.sort((a, b) => byConfidence(a, b) || a.score - b.score);
  return { rims, surfaces };
}

// First hit from below, regardless of winding. A hit only on the scalp
// cannot establish a contact with the lower surface.
function verticalHit(surface, top = false) {
  const { points, triangles } = surface;
  const ceiling = bounds(points).center[1], projected = [];
  for (let i = 0; i < triangles.length; i += 3) {
    const a = points[triangles[i]], b = points[triangles[i+1]], c = points[triangles[i+2]];
    if (!top && Math.min(a[1],b[1],c[1]) > ceiling) continue;
    const bx = b[0]-a[0], bz = b[2]-a[2], cx = c[0]-a[0], cz = c[2]-a[2];
    const det = bx*cz - cx*bz;
    if (Math.abs(det) < 1e-15) continue;
    projected.push({ a,b,c,bx,bz,cx,cz,det, minX:Math.min(a[0],b[0],c[0]), maxX:Math.max(a[0],b[0],c[0]) });
  }
  return ([x,,z]) => {
    let y = top ? -Infinity : Infinity;
    for (const t of projected) {
      if (x < t.minX || x > t.maxX) continue;
      const dx = x-t.a[0], dz = z-t.a[2];
      const u = (dx*t.cz - dz*t.cx)/t.det, v = (dz*t.bx - dx*t.bz)/t.det;
      if (u < -1e-8 || v < -1e-8 || u+v > 1+1e-8) continue;
      const height = t.a[1] + u*(t.b[1]-t.a[1]) + v*(t.c[1]-t.a[1]);
      y = top ? Math.max(y,height) : Math.min(y,height);
    }
    return Number.isFinite(y) && (top || y <= ceiling) ? y : null;
  };
}

export function measure(ring, surface, cappedBody = null) {
  const hit = verticalHit(surface), top = cappedBody && verticalHit(cappedBody, true), samples = [];
  const total = Math.min(1024, ring.length * 31);
  let worst = null, lowest = null, hits = 0, gaps = 0;
  for (let i = 0; i < total; i++) {
    const f = i * ring.length / total, j = Math.floor(f);
    const a = ring[j], b = ring[(j+1)%ring.length];
    const point = a.map((v,k) => v + (b[k]-v)*(f-j));
    const cap = top ? top(point) : point[1];
    const y = cap == null || cap < point[1]-1e-6 ? null : hit(point);
    if (y != null) point[1] = cap;
    const mm = y == null ? null : (y - point[1])*1000;
    samples.push({ point, mm });
    if (mm == null) continue;
    hits++;
    if (mm > 0) gaps++;
    if (worst == null || mm > samples[worst].mm) worst = i;
    if (lowest == null || mm < lowest) lowest = mm;
  }
  return { samples, hits, gaps, total, worst, minMm: lowest, maxMm: worst == null ? null : samples[worst].mm };
}

export function compare(before, after) {
  let shared = 0, first = -Infinity, second = -Infinity;
  before.samples.forEach(({mm}, i) => {
    const next = after.samples[i].mm;
    if (mm == null || next == null) return;
    shared++;
    first = Math.max(first, mm);
    second = Math.max(second, next);
  });
  return { shared, beforeMm: shared ? first : null, afterMm: shared ? second : null,
    deltaMm: shared ? second - first : null };
}
