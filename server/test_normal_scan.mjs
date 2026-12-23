// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../web/normal_scan.js", import.meta.url));
const { scanNormals } = await import("data:text/javascript;base64," + source.toString("base64"));

const attr = array => ({
  count: array.length, getX: i => array[i][0], getY: i => array[i][1], getZ: i => array[i][2],
});
const points = [[0,0,0], [1,0,0], [0,1,0]];
const up = [0,0,1];

test("shared corners are counted per face and preserve imported winding", () => {
  const indices = [0,1,2, 2,1,0];
  const geometry = { attributes: { position: attr(points), normal: attr([up,up,up]) },
    index: { count: 6, getX: i => indices[i] } };
  const { flags, counts } = scanNormals(geometry);
  assert.deepEqual([...flags], [0,3]);
  assert.deepEqual(counts, { corners: 6, opposed: 3, grazing: 0, unknown: 0 });
  assert.deepEqual(indices, [0,1,2, 2,1,0]);
});

test("near-tangent corners are separate from opposed and strongest wins on split triangles", () => {
  const geometry = { attributes: { position: attr([...points, ...points]),
    normal: attr([[0,0,-2], [1,0,.1], [0,0,0], [3,0,1], [10,0,1], [0,0,2]]) } };
  const { flags, counts } = scanNormals(geometry);
  assert.deepEqual([...flags], [3,2]);
  assert.deepEqual(counts, { corners: 6, opposed: 1, grazing: 2, unknown: 1 });
});

test("unsupported poses, missing or invalid directions and degenerate geometry are unknown", () => {
  for (const [position, normal, posed] of [
    [points, null], [points, attr([up,up,up]), true], [points, attr([[Infinity,0,1],[0,0,0],[NaN,1,0]])],
    [[[0,0,0],[0,1,0],[0,2,0]], attr([up,up,up])],
  ]) {
    const { counts, flags } = scanNormals({ attributes: { position: attr(position), normal } }, posed);
    assert.deepEqual([...flags], [1]);
    assert.equal(counts.unknown, 3);
  }
});
