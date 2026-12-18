// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const source = await readFile(new URL("../web/strain_metrics.js", import.meta.url));
const { edgeSet, strainFrame, seamCandidates, seamPeak, seamRadius } =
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
