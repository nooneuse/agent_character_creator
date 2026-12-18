// SPDX-License-Identifier: Apache-2.0
// Distinct index pairs per primitive. Do not weld seams or count shared
// triangle edges twice. The sampling window stays fixed throughout playback.
export function edgeSet(count, indexAt, included, restLength, minimum) {
  const edges = [], seen = new Set();
  const add = (i, j) => {
    const a = Math.min(i, j), b = Math.max(i, j);
    if (a === b || !included[a] || !included[b]) return;
    const key = a * included.length + b;
    if (seen.has(key)) return;
    seen.add(key);
    const length = restLength(a, b);
    if (Number.isFinite(length) && length > minimum) edges.push({ a, b, length });
  };
  for (let i = 0; i + 2 < count; i += 3) {
    const a = indexAt(i), b = indexAt(i+1), c = indexAt(i+2);
    add(a, b);
    add(b, c);
    add(a, c);
  }
  return edges;
}

// Nearby bind positions are candidates, not proof of a shared seam. Prefer
// different primitives so ordinary UV splits do not swamp the inspection.
export const seamRadius = .00001;
export function seamCandidates(parts, limit = 20000) {
  const buckets = new Map(), pairs = [];
  const key = (x,y,z) => x + ":" + y + ":" + z;
  for (const part of parts) {
    const pending = [];
    for (const vertex of part.ids) {
      const v = part.bind[vertex];
      const x = Math.floor(v.x/seamRadius), y = Math.floor(v.y/seamRadius), z = Math.floor(v.z/seamRadius);
      for (let i=x-1; i<=x+1; i++) for (let j=y-1; j<=y+1; j++) for (let k=z-1; k<=z+1; k++) {
        const group = buckets.get(key(i,j,k));
        if (!group) continue;
        for (const other of group) {
          if (v.distanceTo(other.part.bind[other.vertex]) > seamRadius) continue;
          if (pairs.length >= limit) return null;
          pairs.push([other, { part, vertex }]);
        }
      }
      pending.push([key(x,y,z), vertex]);
    }
    for (const [id, vertex] of pending) {
      if (!buckets.has(id)) buckets.set(id, []);
      buckets.get(id).push({ part, vertex });
    }
  }
  return pairs;
}

export function seamPeak(pairs, frame, peak) {
  for (const [a,b] of pairs) {
    const gapMm = a.part.positions[a.vertex].distanceTo(b.part.positions[b.vertex])*1000;
    if (Number.isFinite(gapMm) && (!peak || gapMm > peak.gapMm)) {
      peak = { frame, gapMm, a: { id: a.part.id, vertex: a.vertex }, b: { id: b.part.id, vertex: b.vertex } };
    }
  }
  return peak;
}

export function strainFrame(parts, maxima = false) {
  let worst = null, above = 0, count = 0;
  for (const { edges, positions, values, id } of parts) {
    if (maxima) values.fill(-1);
    for (const { a, b, length } of edges) {
      const current = positions[a].distanceTo(positions[b]);
      const ratio = current / length;
      if (!Number.isFinite(ratio)) continue;
      count++;
      if (ratio > 1.5) above++;
      if (!worst || ratio > worst.ratio) {
        worst = { id, a, b, ratio, restMm: length * 1000, currentMm: current * 1000 };
      }
      if (maxima) {
        values[a] = Math.max(values[a], ratio);
        values[b] = Math.max(values[b], ratio);
      }
    }
  }
  return { count, above, worst };
}
