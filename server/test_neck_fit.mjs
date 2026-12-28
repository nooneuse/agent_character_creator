// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../web/neck_fit.js", import.meta.url));
const { candidates, measure, compare } = await import("data:text/javascript;base64," + source.toString("base64"));
const pivot = [0, 1, 0];
const square = (y, r) => [[-r,y,-r], [r,y,-r], [r,y,r], [-r,y,r]];
const plane = y => ({ points: square(y, 0.1), triangles: [0,1,2, 0,3,2] });
function neck(top = 1, capped = false) {
  const points = [...square(top, 0.03), ...square(top - 0.25, 0.03)];
  const triangles = capped ? [0,1,2, 0,2,3] : [];
  for (let i = 0; i < 4; i++) {
    const j = (i + 1) % 4;
    triangles.push(i, j, i+4, j, j+4, i+4);
  }
  return { points, triangles };
}
function near(a, b) {
  assert.ok(Math.abs(a - b) < 1e-6, `${a} != ${b}`);
}

test("GLB seam duplicates don't break the neck loop or promote a lower collar", () => {
  const { points, triangles } = neck();
  const body = { name: "body", points: triangles.map(i => points[i]), triangles: triangles.map((_,i) => i) };
  const original = JSON.stringify(body);
  const face = { name: "face", group: "head", points: [...square(1,0.08), ...square(1.2,0.08)], triangles: [0,1,2] };
  const { rims, surfaces } = candidates([{ ...neck(0.95), name: "collar" }, body],
    [{ ...face, group: "hair", name: "hair" }, face], pivot, 0.2);
  assert.equal(rims[0].name, "body");
  assert.equal(rims[0].points.length, 4);
  assert.equal(rims[0].section, false);
  assert.ok(rims.some(r => r.name === "collar"));
  assert.equal(surfaces[0].name, "face");
  assert.equal(surfaces[1].plausible, false);
  assert.equal(JSON.stringify(body), original);
});

test("identical open-rim readings can hide a step in the nape below the rim", () => {
  const straight = neck();
  // Insert a row just below the rim, then indent only the two rear vertices.
  straight.points.splice(4, 0, ...square(0.98, 0.03));
  straight.triangles.push(...straight.triangles.map(i => i + 4));
  const stepped = structuredClone(straight);
  for (const i of [4, 5]) stepped.points[i][2] += 0.015;
  const readings = [straight, stepped].map(body => {
    const [rim] = candidates([body], [], pivot, 0.2).rims;
    assert.equal(rim.section, false);
    return measure(rim.points, plane(0.99));
  });
  assert.ok(readings[0].total > 0);
  assert.equal(readings[0].hits, readings[0].total);
  assert.equal(readings[0].gaps, 0);
  assert.deepEqual(readings[0], readings[1]);
});

test("capped neck uses the top of the mesh, not the lower sampling section", () => {
  const body = neck(1, true);
  const [rim] = candidates([body], [], pivot, 0.2).rims;
  assert.ok(rim.section);
  assert.ok(rim.points[0][1] < 1);
  const row = measure(rim.points, plane(0.991), body);
  assert.equal(row.total, row.hits);
  assert.equal(row.gaps, 0);
  near(row.maxMm, -9);
  near(row.samples[0].point[1], 1);
});

test("flipped faces and simultaneous separation and overlap on opposite sides", () => {
  const ring = square(1,0.03);
  const surface = plane(1);
  surface.points.forEach(p => { p[1] += p[0] * 0.2; });
  surface.points.push([0,1.2,0]); // keep the tilted underside below the head midpoint
  const row = measure(ring, surface);
  assert.equal(row.hits, row.total);
  assert.equal(row.gaps, row.total/2);
  near(row.samples[row.worst].mm, 6);
  near(row.minMm, -6);
  const next = measure(square(1.01,0.03), surface);
  near(compare(row, next).deltaMm, -10);
  near(next.maxMm, -4);
});

test("a hole below the scalp is unmeasured, never zero, even on a capped neck", () => {
  const surface = { ...plane(1.2), points: [...plane(1.2).points, [0,1,0]] };
  const ring = square(1,0.03);
  const miss = measure(ring, surface);
  assert.equal(miss.hits, 0);
  assert.equal(miss.worst, null);
  assert.equal(miss.maxMm, null);
  assert.equal(miss.minMm, null);
  assert.equal(compare(measure(ring, plane(1)), miss).deltaMm, null);
  assert.equal(measure(ring, plane(1), plane(0.9)).hits, 0);
});

test("partial comparison excludes the old maximum if it is no longer covered", () => {
  const before = plane(1), after = plane(1.002), ring = square(1,0.03);
  before.points.forEach(p => { p[1] += p[0] * 0.5; });
  before.points.push([0,1.2,0]);
  after.points.forEach(p => { p[0] = Math.min(0, p[0]); });
  const result = compare(measure(ring, before), measure(ring, after));
  assert.ok(result.shared > 0 && result.shared < 124);
  // With 31 samples per edge, the closest common X is -30/31 mm.
  near(result.beforeMm, -15/31);
  near(result.deltaMm, 2 + 15/31);
});

test("no plausible automatic selection for missing metrics, branching edges or distant parts", () => {
  assert.equal(candidates([neck()], [], pivot, null).rims.length, 0);
  const fork = { points: [...square(1,0.03), [-0.02,1,0.04]], triangles: [0,1,2, 0,3,4] };
  const { rims } = candidates([fork, neck(0.5)], [], pivot, 0.2);
  assert.equal(rims.length, 0);
});
