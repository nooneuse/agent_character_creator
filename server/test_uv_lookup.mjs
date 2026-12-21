// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { imagePoint, interpolate, pixelAt, reverseFace } from "../web/uv_lookup.js";
import { comparisonName } from "../web/regression_view.js";

const repeat = ["repeat", "repeat"];
const clamp = ["clamp", "clamp"];
const face = [[0,0], [1,0], [0,1]];
const near = (a,b) => a.forEach((v,i) => assert.ok(Math.abs(v-b[i]) < 1e-8));

test("model to rectangular texture to triangle preserves a point between vertices", () => {
  const weights = [.3,.5,.2];
  const point = imagePoint(interpolate(face,weights), repeat);
  assert.deepEqual(pixelAt(point,[4096,2048]),[2048,409]);
  const hits = reverseFace(point,face,repeat);
  assert.equal(hits.length,1);
  near(hits[0].weights,weights);
});

test("all overlapping faces, mirrored winding and shared edges are returned", () => {
  const faces = [face,[...face].reverse(),[[1,1],[0,1],[1,0]]];
  assert.equal(faces.flatMap(f => reverseFace([.5,.5],f,clamp)).length,3);
  assert.equal(faces.flatMap(f => reverseFace([.3,.2],f,clamp)).length,2);
  assert.deepEqual(reverseFace([.9,.7],face,clamp),[]);
});

test("texture crossing a seam is interpolated before wrapping", () => {
  const tri = [[.9,0],[1.1,0],[1.1,.5]];
  const w = [.25,.5,.25];
  const p = interpolate(tri,w);
  near(imagePoint(p,repeat),[.05,.125]);
  near(reverseFace([.05,.125],tri,repeat)[0].weights,w);
  assert.deepEqual(reverseFace([.5,.125],tri,repeat),[]);
});

test("mirrored negative tiles, multiple hits on one triangle and clamped bounds", () => {
  const modes = ["mirror","clamp"];
  const tri = [[-1,0],[1,0],[0,1]];
  near(imagePoint([-.2,.3],modes),[.2,.3]);
  assert.equal(reverseFace([.2,.3],tri,modes).length,2);
  assert.equal(reverseFace([0,.3],tri,modes).length,1);
  assert.deepEqual(pixelAt(imagePoint([3,-1],clamp),[64,32]),[63,0]);
});

test("degenerate UVs do not select unrelated pixels and extreme tiling is bounded", () => {
  assert.deepEqual(reverseFace([0,0],[[0,0],[0,0],[0,0]],repeat),[]);
  assert.equal(reverseFace([0,0],[[0,0],[1e9,0],[1,1]],repeat),null);
});

test("comparison file name identifies picked side and pixel, including zero", () => {
  const name = comparisonName({ project:"demo",mode:"raise",frame:0,angle:0,
    sources:[{hidden:[]},{hidden:[]}], material:{uv:{side:1,pixel:[0,31]}} });
  assert.match(name, /uv-1-0-31/);
});
