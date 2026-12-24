// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const source = await readFile(new URL("../web/strain_metrics.js", import.meta.url));
const { edgeSet, strainFrame, seamCandidates, seamPeak, seamRadius, motionPeaks, screenMotion } =
  await import("data:text/javascript;base64," + source.toString("base64"));

const point = x => ({ x, y: 0, z: 0, distanceTo: p => Math.abs(x - p.x) });

test("deduplicate index edges and reject short, degenerate or partly outside edges", () => {
  const indices = [0,1,2, 2,1,3, 0,4,4];
  const bind = [0,1,3,5,0];
  const edges = edgeSet(indices.length, i => indices[i], [1,1,1,0,1],
    (a,b) => bind[b]-bind[a], 1);
  assert.deepEqual(edges, [{ a:1, b:2, length:2 }, { a:0, b:2, length:3 }]);
});

test("measure even the initial stretch against bind, using the worst incident edge per vertex", () => {
  const part = { id:"3:0", edges:[{ a:0,b:1,length:2 }, { a:1,b:2,length:2 }],
    values:new Float32Array(4), positions:[0,3,7].map(point) };
  const { count, above, worst } = strainFrame([part], true);
  assert.equal(count, 2);
  assert.equal(above, 1);
  assert.deepEqual(worst, { id:"3:0", a:1, b:2, ratio:2, restMm:2000, currentMm:4000 });
  assert.deepEqual([...part.values], [1.5,2,2,-1]);
  part.positions[2] = point(4);
  assert.equal(strainFrame([part], true).above, 0);
  assert.deepEqual([...part.values], [1.5,1.5,.5,-1]);
});

test("pair only across primitives, including adjacent buckets and negative coordinates", () => {
  const a = { id:"1:0", ids:[0,1], bind:[0,0].map(point), positions:[0,.001].map(point) };
  const b = { id:"1:1", ids:[2,3], bind:[,,point(-seamRadius/2),point(3*seamRadius)],
    positions:[,,point(.022)] };
  assert.deepEqual(seamCandidates([a]), []);
  assert.equal(seamCandidates([a,b], 1), null);
  const pairs = seamCandidates([a,b]);
  assert.equal(pairs.length, 2);
  const result = seamPeak(pairs, 17, null);
  assert.deepEqual(result, { frame:17, gapMm:22, a:{ id:a.id, vertex:0 }, b:{ id:b.id, vertex:2 } });
  b.positions[2] = point(0);
  assert.equal(seamPeak(pairs, 18, result), result);
  assert.equal(seamPeak([], 0, null), null);
});

function samplePart(id) {
  const bind = [0, .002, .004].map(x => ({ ...point(x), toArray: () => [x,0,0] }));
  return { id, name: "shared name", bind, positions: [], edges: [
    { a: 0, b: 1, length: .002 }, { a: 1, b: 2, length: .002 },
  ] };
}

test("track each primitive even when a much larger edge dominates elsewhere", () => {
  const hand = samplePart("1:0"), button = samplePart("1:1");
  const peaks = motionPeaks([hand, button], null);
  const pose = f => {
    hand.positions = [0, f === 1 ? .004 : .002, .0065].map(point);
    button.positions = [0, .04, .041].map(point);
  };
  for (let f=0; f<=2; f++) { pose(f); peaks.sample(f); }
  const [a, b] = peaks.finish(2, pose);
  assert.equal(a.ratio, 2.25);
  assert.equal(a.a.id, "1:0");
  assert.deepEqual(a.a.bindPositionM, [.002, 0, 0]);
  assert.equal(b.ratio, 20);
  assert.equal(b.a.id, "1:1");
  assert.equal(b.frame, 0);
  assert.deepEqual(b.samples.map(s => s.frame), [0,1]);
  // At F1 a different edge leads. The neighbour still measures F0's winner.
  assert.deepEqual(a.samples.map(s => Number(s.distanceMm.toFixed(4))), [4.5, 2.5]);
});

test("seam peak and neighbours retain the same two endpoints across primitives", () => {
  const a = samplePart("2:0"), b = samplePart("3:0");
  const peaks = motionPeaks([a,b], [[{ part:a, vertex:0 }, { part:b, vertex:0 }]]);
  const pose = f => {
    a.positions = a.bind;
    b.positions = [0, .002, .004].map(x => point(x+[0,.102,.03][f]));
  };
  for (let f=0; f<=2; f++) { pose(f); peaks.sample(f); }
  const [seam] = peaks.finish(2, pose);
  assert.equal(seam.gapMm, 102);
  assert.equal(seam.frame, 1);
  assert.deepEqual(seam.samples.map(s => s.distanceMm), [0,102,30]);
  assert.equal(seam.b.id, "3:0");
});

test("ignore unmeasurable samples and stop at the final frame", () => {
  const p = samplePart("1:0"), peaks = motionPeaks([p], []);
  const pose = f => { p.positions = [0, .002, f ? .008 : .004].map(point); };
  pose(0);
  peaks.sample(0);
  pose(1);
  peaks.sample(1);
  assert.deepEqual(peaks.finish(1, pose)[0].samples.map(s => s.frame), [0,1]);
  const empty = motionPeaks([p], []);
  p.positions = [NaN,NaN,NaN].map(point);
  empty.sample(0);
  assert.deepEqual(empty.finish(0, pose), []);
});

test("screen available motions without physics and report gaps in coverage", async () => {
  const part = samplePart("3:0");
  let pose;
  part.ids = [0,1,2];
  part.mesh = { getVertexPosition(i) {
    return { applyMatrix4() { part.positions[i] = point(i === 2 ? pose : i*.002); } };
  } };
  const zone = { label:"掌缘", actions:["grasp","stride"], edges:2, parts:[part], pairs:[] };
  const sim = {
    sha256: "example", hasLibrary: false,
    screening: () => ({ zones:[zone], missing:["肩袖缺少定位骨骼"] }),
    simulate(action, attachments, offOnly) {
      assert.deepEqual([action, attachments, offOnly], ["grasp", false, true]);
      return { frames:[[.004, .012, .006]] };
    },
    restore(f) { pose = f; },
  };
  const report = await screenMotion(sim, new AbortController().signal, () => {});
  assert.equal(report.physics, false);
  assert.equal(report.sha256, sim.sha256);
  assert.deepEqual(report.missing, ["肩袖缺少定位骨骼", "自然行走未载入"]);
  assert.deepEqual(report.coverage, [{ label:"掌缘", action:"grasp", frames:3, edges:2, pairs:0 }]);
  assert.equal(report.results[0].ratio, 5);
  assert.equal(report.results[0].frame, 1);
  const controller = new AbortController();
  await assert.rejects(screenMotion(sim, controller.signal, () => controller.abort()), { name:"AbortError" });
});
