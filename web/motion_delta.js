// SPDX-License-Identifier: Apache-2.0
import { edgeSet, screenMinMm } from "./strain_metrics.js";
import { localOffset } from "./attachment_metrics.js";

// Indices are local to a file. Accept them only after checking the complete
// primitive, including triangle order (the order defines the surface frame).
function inventory(parts) {
  const map = new Map(), nodes = new Map();
  for (const p of parts) {
    const key = JSON.stringify([p.nodeName, p.primitive]);
    if (!nodes.has(p.nodeName)) nodes.set(p.nodeName, p.node);
    else if (nodes.get(p.nodeName) !== p.node) nodes.set(p.nodeName,null);
    map.set(key, map.has(key) ? null : p);
  }
  for (const [key,p] of map) if (p && nodes.get(p.nodeName) === null) map.set(key,null);
  return map;
}

function aligned(a, b) {
  const x = a.mesh.geometry, y = b.mesh.geometry;
  if (x.attributes.position.count !== y.attributes.position.count ||
      x.index?.count !== y.index?.count || !a.mesh.bindMatrix.equals(b.mesh.bindMatrix)) return false;
  for (let i = 0; i < x.index?.count; i++) if (x.index.getX(i) !== y.index.getX(i)) return false;
  for (let i = 0; i < x.attributes.position.count; i++) {
    for (let k = 0; k < 3; k++) {
      if (x.attributes.position.getComponent(i,k) !== y.attributes.position.getComponent(i,k)) return false;
    }
  }
  return true;
}

export function weights(part, i) {
  const { skinIndex, skinWeight } = part.mesh.geometry.attributes;
  const values = new Map();
  for (let k = 0; k < 4; k++) {
    const weight = skinWeight.getComponent(i,k);
    if (!weight) continue;
    const bone = part.mesh.skeleton.bones[skinIndex.getComponent(i,k)];
    values.set(bone, (values.get(bone) || 0) + weight);
  }
  return values;
}

export function changedParts(before, after) {
  const maps = [inventory(before), inventory(after)], matches = new Map(), missing = [];
  for (const key of new Set([...maps[0].keys(), ...maps[1].keys()])) {
    const [a,b] = maps.map(m => m.get(key));
    const [name, primitive] = JSON.parse(key);
    const skip = why => missing.push((name || "匿名网格")+" #"+primitive+" · "+why);
    if (!name || !a || !b) { skip("缺件或同名歧义"); continue; }
    if (!a.mesh.isSkinnedMesh || !b.mesh.isSkinnedMesh) { skip("非蒙皮网格"); continue; }
    if (!aligned(a,b)) { skip("顶点、拓扑或绑定空间不对应"); continue; }
    const bones = [a,b].map(p => p.mesh.skeleton.bones.map(bone => bone.name));
    if (bones.some(names => names.includes("") || new Set(names).size !== names.length)) {
      skip("骨名缺失或重复");
      continue;
    }
    const changed = new Set();
    for (let i = 0; i < a.mesh.geometry.attributes.position.count; i++) {
      const w = weights(a,i), other = new Map();
      for (const [bone,v] of weights(b,i)) other.set(bone.name, v);
      for (const [bone,v] of w) other.set(bone.name, (other.get(bone.name) || 0) - v);
      if ([...other.values()].some(v => Math.abs(v) > 1e-6)) changed.add(i);
    }
    matches.set(a.id, { parts:[a,b], changed });
  }
  return { matches, missing };
}

const endpoint = ({ parts }, vertex) => ({
  id: parts[0].id, copyId: parts[1].id, name: parts[0].name, vertex,
});

function testsFor(zones, matches) {
  const groups = [];
  for (const { label, region, angle, actions, parts, pairs } of zones) {
    const view = { label, region, angle, actions };
    const seams = [];
    for (const [u,v] of pairs || []) {
      const a = matches.get(u.part.id), b = matches.get(v.part.id);
      if (a && b && (a.changed.has(u.vertex) || b.changed.has(v.vertex))) {
        seams.push({ a: endpoint(a,u.vertex), b: endpoint(b,v.vertex) });
      }
    }
    if (seams.length) groups.push({ ...view, kind:"seam", tests:seams });
    for (const part of parts) {
      const match = matches.get(part.id);
      if (!match?.changed.size) continue;
      const tests = part.edges.filter(e => match.changed.has(e.a) || match.changed.has(e.b))
        .map(e => ({ a:endpoint(match,e.a), b:endpoint(match,e.b), restMm:e.length*1000 }));
      if (tests.length) groups.push({ ...view, kind:"stretch", tests });
    }
  }
  return groups;
}

// Changes can be far from the predefined windows. Exercise the remaining
// weighted vertices during walking, including edges to unedited neighbours.
function walkingChecks(sim, changed, groups, missing) {
  const covered = new Map(changed.map(m => [m.parts[0].id,new Set()]));
  for (const group of groups) {
    for (const { a,b } of group.tests) {
      covered.get(a.id)?.add(a.vertex);
      covered.get(b.id)?.add(b.vertex);
    }
  }
  let budget = 20000;
  for (const match of changed) {
    const part = match.parts[0], seen = covered.get(part.id);
    const extra = i => match.changed.has(i) && !seen.has(i);
    if (![...match.changed].some(extra)) continue;
    const { index, attributes } = part.mesh.geometry, n = attributes.position.count;
    const bind = Array.from({ length:n }, (_,i) => sim.tracker.bindPoint(part,i));
    const edges = edgeSet(index?.count ?? n, i => index ? index.getX(i) : i, bind,
      (a,b) => extra(a) || extra(b) ? bind[a].distanceTo(bind[b]) : 0, screenMinMm/1000);
    if (edges.length > budget) {
      missing.push(part.name+" · 超出行走补查边数上限");
      continue;
    }
    if (!edges.length) continue;
    budget -= edges.length;
    const tests = edges.map(e => ({ a:endpoint(match,e.a), b:endpoint(match,e.b), restMm:e.length*1000 }));
    groups.push({ label:"其他改动", region:"", angle:45, actions:["stride"], kind:"stretch", tests });
  }
}

// Probe the top of a rigid hip attachment against a broad torso surface.
// Only the original is queried for a nearest triangle, even if the copy
// would pick a different surface. No object name or private topology needed.
function waistTests(sim, take, matches, missing) {
  const hips = sim.rawBone("hips");
  const spine = new Set(["spine","chest","upperChest"].map(sim.rawBone).filter(Boolean));
  if (!hips || !spine.size) return [];
  const anchors = [], surfaces = [];
  for (const part of sim.tracker.parts) {
    if (!part.mesh.isSkinnedMesh) continue;
    const match = matches.get(part.id);
    let rigid = true, top = -Infinity, vertex, high = -Infinity, low = Infinity;
    for (let i = 0; i < part.mesh.geometry.attributes.position.count; i++) {
      const w = weights(part,i);
      rigid &&= w.size === 1 && w.has(hips);
      let influence = 0;
      for (const [bone,v] of w) if (spine.has(bone)) influence += v;
      if (!rigid && influence < .5) continue;
      const y = sim.tracker.bindPoint(part,i).y;
      if (rigid && y > top) { top = y; vertex = i; }
      if (influence >= .5) {
        high = Math.max(high,y);
        low = Math.min(low,y);
      }
    }
    if (rigid && match) anchors.push({ match, vertex });
    if (high > low) surfaces.push({ match, height:high-low });
  }
  const surface = surfaces.sort((a,b) => b.height-a.height)[0];
  if (!surface?.match) return [];
  const groups = [];
  for (const { match, vertex } of anchors) {
    if (!match.changed.size && !surface.match.changed.size) continue;
    const a = sim.tracker.anchor(match.parts[0],vertex);
    const b = a && sim.tracker.nearest(take, a, surface.match.parts[0]);
    if (!b) { missing.push(match.parts[0].name+" · 缺少参考面"); continue; }
    const gap = sim.tracker.position(a).distanceTo(sim.tracker.position(b));
    if (gap > surface.height*.15) continue;
    const test = { a:endpoint(match,vertex), b:{ ...endpoint(surface.match), face:b.face, barycentric:b.barycentric } };
    groups.push({ label:"腰饰", region:"hips", angle:0, actions:["pickup"], kind:"drift", tests:[test] });
  }
  return groups;
}

function reader(sim, side, matches) {
  const points = new Map();
  function point(p) {
    const key = p.id+":"+p.vertex;
    if (!points.has(key)) {
      const part = matches.get(p.id).parts[side];
      points.set(key, sim.tracker.position({ part, vertex:p.vertex }));
    }
    return points.get(key);
  }
  function value(test) {
    const { a,b,restMm } = test;
    const p = point(a);
    if (!b.face) return p.distanceTo(point(b))*1000 / (restMm ?? 1);
    const face = b.face.map(vertex => point({ id:b.id, vertex }));
    const q = p.clone().set(0,0,0);
    face.forEach((corner,i) => q.addScaledVector(corner,b.barycentric[i]));
    const offset = localOffset(p.toArray(), q.toArray(), ...face.map(v => v.toArray()));
    if (!offset) return NaN;
    test.origins[side] ??= offset;
    return Math.hypot(...offset.map((v,i) => v-test.origins[side][i]))*1000;
  }
  return { value, pose(pose) { sim.restore(pose); points.clear(); } };
}

// Reduce only after comparing BOTH clips at every corresponding pair.
// Keep opposite changes in one mesh separate, even below the absolute screen threshold.
export function extrema(tests) {
  let up, down;
  for (const test of tests) {
    if (test.invalid) continue;
    const [a,b] = test.peaks;
    if (test.restMm && Math.max(a.value,b.value) <= 1) continue;
    const delta = b.value-a.value;
    if (delta > 0 && (!up || delta > up.delta)) up = { test, delta };
    if (delta < 0 && (!down || delta < down.delta)) down = { test, delta };
  }
  return [up,down].filter(Boolean);
}

export async function compareMotion(sims, signal, progress) {
  signal.throwIfAborted();
  const { matches, missing } = changedParts(...sims.map(s => s.tracker.parts));
  const changed = [...matches.values()].filter(m => m.changed.size);
  const { zones, missing: gaps } = sims[0].screening();
  missing.push(...gaps);
  const groups = testsFor(zones, matches);
  walkingChecks(sims[0],changed,groups,missing);
  const coverage = [], results = [], measured = new Set();
  const readers = sims.map((s,i) => reader(s,i,matches));
  const yieldToUI = async () => {
    await new Promise(resolve => setTimeout(resolve,0));
    signal.throwIfAborted();
  };
  for (const action of ["raise","pickup","grasp","stride","run"]) {
    const active = groups.filter(g => g.actions.includes(action));
    if (!active.length && !(action === "pickup" && changed.length)) continue;
    if (!["raise","grasp"].includes(action) && !sims.every(s => s.hasLibrary)) {
      missing.push(action+" · 动作未载入");
      continue;
    }
    progress(action);
    await yieldToUI();
    const takes = sims.map(sim => sim.simulate(action,false,true));
    if (action === "pickup") {
      active.push(...waistTests(sims[0],takes[0],matches,missing));
      if (!active.length) missing.push("未找到与改动关联的腰饰和躯干参考面");
    }
    const frames = takes[0].frames[0].length;
    if (!active.length) continue;
    if (takes[1].frames[0].length !== frames) { missing.push(action+" · 帧数不同"); continue; }
    const tests = active.flatMap(g => g.tests);
    for (const test of tests) {
      test.peaks = [{ value:-Infinity },{ value:-Infinity }];
      test.invalid = false;
      test.origins = [];
    }
    const pose = (side,f) => readers[side].pose(takes[side].frames[0][f]);
    for (let f=0; f<frames; f++) {
      if (!(f%12)) await yieldToUI();
      for (const [i,r] of readers.entries()) {
        pose(i,f);
        for (const test of tests) {
          const value = r.value(test);
          if (!Number.isFinite(value)) test.invalid = true;
          else if (value > test.peaks[i].value) test.peaks[i] = { value, frame:f };
        }
      }
    }
    for (const { label, region, angle, kind, tests } of active) {
      const valid = tests.filter(t => !t.invalid);
      if (valid.length < tests.length) missing.push(label+" · "+action+" · 退化或无效采样 "+(tests.length-valid.length)+" 处");
      for (const t of valid) { measured.add(t.a.id); measured.add(t.b.id); }
      coverage.push({ action,label,kind,frames,count:valid.length,part:tests[0].a.name });
      const regionPeaks = kind === "seam" ? [0,1].map(i =>
        valid.reduce((max,t) => Math.max(max,t.peaks[i].value),0)) : undefined;
      for (const { test,delta } of extrema(valid)) {
        const { a,b,restMm,peaks } = test;
        const frame = peaks[delta > 0 ? 1 : 0].frame;
        const samples = [];
        for (let f=Math.max(0,frame-1); f<=Math.min(frames-1,frame+1); f++) {
          const values = readers.map((r,i) => { pose(i,f); return r.value(test); });
          samples.push({ frame:f, values });
        }
        results.push({ label,region,angle,kind,action,a,b,restMm,peaks,regionPeaks,delta,frame,samples });
      }
    }
  }
  const changes = changed.map(m => ({ name:m.parts[0].name, id:m.parts[0].id, vertices:m.changed.size,
    sampled:measured.has(m.parts[0].id) }));
  return { sha256:sims.map(s => s.sha256), physics:false, changes, coverage, missing, results, minEdgeMm:screenMinMm,
    exclusions:"仅比较能逐点对应的蒙皮权重变化。未验证其他部位与动作、骨架改动、碰撞、遮挡和物理效果。" };
}
