// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { readViews, framing, unmatchedFaces, cameraRect } from "../web/comparison_core.js";

test("custom cameras use bounded inert data and survive URL round trips", () => {
  const v = [["耳后 & #1", 0, 1.35, 0, 0.15, -110, 20], ["侧面", 0, 1, 0, 1, 90, 0]];
  const hash = new URLSearchParams({ views: JSON.stringify(v) });
  assert.deepEqual(readViews(new URLSearchParams(hash.toString()).get("views")), v);
  for (const invalid of [{}, [1], Array(17).fill(v[0]), [["", 1, 1, 1, 1, 0, 0]],
    [["a", "0", 1, 0, 1, 0, 0]], [["a", 0, 1, 0, -1, 0, 0]], [["a", 0, 1, 0, 1, 0, 90]]]) {
    assert.throws(() => readViews(JSON.stringify(invalid)));
  }
});

test("shared orthographic framing keeps both models in view across aspect ratios", () => {
  const frames = framing([-1, 0, -0.2], [1, 1.7, 0.1], [0, 1.3, 0]);
  assert.deepEqual(frames.neck.slice(1, 4), [0, 1.3, 0]);
  assert.ok(frames.head[2] > frames.upper[2] && frames.upper[2] > frames.lower[2]);
  for (const [w,h] of [[320, 800], [960, 480]]) {
    const { x,y,unit } = cameraRect(w, h, frames.full[4]);
    assert.ok(x >= 1 && y >= 1);
    assert.equal(unit, 2 * y / h);
  }
  assert.throws(() => framing([0,0,0], [0,0,0]));
});

test("local triangle counts ignore reindexing but retain duplicate and added faces", () => {
  const positions = [0,0,0, 1,0,0, 0,1,0, 0,0,1];
  const a = { positions, indices: [0,1,2, 0,2,1] };
  const b = { positions, indices: [1,2,0, 1,2,3] };
  assert.deepEqual(unmatchedFaces(a, b), [new Set([0]), new Set([1])]);
  assert.deepEqual(unmatchedFaces({ positions: positions.slice(0,9) }, b), [new Set(), new Set([1])]);
  assert.deepEqual(unmatchedFaces(b, { positions: [] }), [new Set([0,1]), new Set()]);
});
