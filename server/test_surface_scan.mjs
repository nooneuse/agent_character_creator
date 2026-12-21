// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { scanSurface, surfaceShots, flexionShots } from "../web/surface_scan.js";
import { scenarios } from "../web/skirt_motion.js";
import { comparisonName } from "../web/regression_view.js";

function image(fn) {
  const data = new Uint8ClampedArray(256 * 256 * 4);
  for (let y = 0; y < 256; y++) for (let x = 0; x < 256; x++) {
    data.set([fn(x, y), 120, 120, 255], 4 * (y*256 + x));
  }
  return { data, width: 256, height: 256 };
}

const mask = image(() => 5);
test("both sides use published keyframes, including opposite strides", () => {
  assert.equal(surfaceShots.length, 10);
  for (const [i, s] of surfaceShots.entries()) {
    assert.ok(scenarios[s.mode][2][s.frame]);
    assert.equal(s.angle, -surfaceShots[i ^ 1].angle);
    assert.ok(s.region.startsWith(i % 2 ? "right" : "left"));
  }
  for (const shot of flexionShots) assert.ok(scenarios[shot.mode][2][shot.frame]);
  assert.notEqual(surfaceShots[8].frame, surfaceShots[9].frame);
});

test("find a narrow band, ignore a smooth gradient, a hue change and distinct part", () => {
  const band = image(x => Math.abs(x - 128) < 6 ? 150 : 120);
  const before = band.data.slice();
  const hits = scanSurface(band, mask, true);
  assert.ok(hits.length && hits.every(p => Math.abs(p.x - 128) < 6));
  assert.deepEqual(band.data, before);
  assert.deepEqual(scanSurface(image(x => x), mask), []);
  assert.deepEqual(scanSurface(image(x => x < 128 ? 200 : 30), mask), []);
  assert.deepEqual(scanSurface(band, band), []);
});

test("flat shading steps are distinct from a gradual change or a part boundary", () => {
  const step = image(x => x < 128 ? 230 : 188);
  for (let i = 0; i < step.data.length; i += 4) {
    step.data[i+1] = step.data[i] - 30;
    step.data[i+2] = step.data[i] - 32;
  }
  const hits = scanSurface(step, mask, true);
  assert.ok(hits.length && hits.every(p => Math.abs(p.x - 128) <= 4));
  assert.deepEqual(scanSurface(step, step), []);
});

test("focused scan excludes peripheral trim, full scan limits crowded results", () => {
  const edge = image(x => x >= 25 && x < 35 ? 200 : 120);
  assert.deepEqual(scanSurface(edge, mask, true), []);
  assert.ok(scanSurface(edge, mask).length);
  assert.equal(scanSurface(image(x => x % 30 < 8 ? 200 : 120), mask).length, 3);
});

test("exports distinguish surface channel, tilt and enhanced view", () => {
  const name = comparisonName({ project:"p", mode:"wide", frame:119, angle:-90, tilt:-20,
    surface:"base", material:{ enhanced:true }, sources:[{hidden:[]}] });
  assert.match(name, /base-tilt-20-boost/);
});
