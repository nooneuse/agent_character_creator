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

// Track each primitive separately. A short webbing edge must not bury a
// different part's distortion. Revisit the winning pair for its neighbours.
export function motionPeaks(parts, pairs) {
  const peaks = new Map();
  function sample(frame) {
    if (pairs?.length) peaks.set("seam", seamPeak(pairs, frame, peaks.get("seam")));
    for (const part of parts) {
      const { worst } = strainFrame([part]);
      if (!worst || worst.ratio <= (peaks.get(part)?.ratio ?? 0)) continue;
      peaks.set(part, { frame, ratio: worst.ratio, restMm: worst.restMm,
        a: { id: part.id, vertex: worst.a }, b: { id: part.id, vertex: worst.b } });
    }
  }
  function finish(end, restore) {
    const byId = new Map(parts.map(p => [p.id, p]));
    const results = [];
    for (const peak of peaks.values()) {
      if (!peak) continue;
      const describe = ({ id, vertex }) => {
        const part = byId.get(id);
        return { id, name: part.name, vertex, bindPositionM: part.bind[vertex].toArray() };
      };
      const samples = [];
      for (let f = Math.max(0, peak.frame - 1); f <= Math.min(end, peak.frame + 1); f++) {
        restore(f, peak.a, peak.b);
        const point = p => byId.get(p.id).positions[p.vertex];
        const distanceMm = point(peak.a).distanceTo(point(peak.b)) * 1000;
        samples.push({ frame: f, distanceMm });
      }
      results.push({ ...peak, a: describe(peak.a), b: describe(peak.b), samples });
    }
    return results;
  }
  return { sample, finish };
}

export const screenMinMm = 1.2;
export async function screenMotion(sim, signal, progress) {
  signal.throwIfAborted();
  const { zones, missing } = sim.screening();
  const coverage = [], results = [];
  const next = async () => {
    await new Promise(resolve => setTimeout(resolve, 0));
    signal.throwIfAborted();
  };
  for (const action of ["raise", "grasp", "stride", "run"]) {
    const active = zones.filter(z => z.actions.includes(action));
    if (!active.length) continue;
    if (!sim.hasLibrary && ["stride", "run"].includes(action)) {
      missing.push((action === "stride" ? "自然行走" : "大步跑") + "未载入");
      continue;
    }
    progress(action);
    await next();
    const poses = sim.simulate(action, false, true).frames[0];
    const sample = (parts, f) => {
      sim.restore(poses[f]);
      for (const { mesh, ids, positions } of parts) {
        for (const i of ids) mesh.getVertexPosition(i, positions[i]).applyMatrix4(mesh.matrixWorld);
      }
    };
    for (const { label, region, angle, parts, pairs, edges } of active) {
      const peaks = motionPeaks(parts, pairs);
      for (let f = 0; f < poses.length; f++) {
        if (f % 12 === 0) await next();
        sample(parts, f);
        peaks.sample(f);
      }
      const hits = peaks.finish(poses.length-1, (f, ...endpoints) => {
        sim.restore(poses[f]);
        for (const { id, vertex } of endpoints) {
          const { mesh, positions } = parts.find(p => p.id === id);
          mesh.getVertexPosition(vertex, positions[vertex]).applyMatrix4(mesh.matrixWorld);
        }
      });
      coverage.push({ action, label, frames: poses.length, edges, pairs: pairs?.length ?? null });
      if (!hits.length) missing.push(label+"无有效测量");
      for (const hit of hits) results.push({ action, label, region, angle, ...hit });
    }
  }
  return { sha256: sim.sha256, physics: false, baseline: "bind", minEdgeMm: screenMinMm, seamRadiusMm: seamRadius*1000,
    coverage, missing, results, exclusions: "未测其他部位与动作、同分件裂缝、物理碰撞及遮挡可见性" };
}
