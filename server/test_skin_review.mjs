// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { enhanceLocal, sampleColors, drawSkinSheet } from "../web/skin_review.js";

function split(right) {
  const width = 64, height = 16, data = new Uint8ClampedArray(width * height * 4);
  for (let i = 0; i < width * height; i++) {
    data.set(i % width < 32 ? [220, 199, 202, 255] : right, i * 4);
  }
  return { data, width, height };
}

test("enhancement preserves flat color, alpha and strong edges, and reveals a small step", () => {
  const strong = split([33, 21, 28, 200]), old = strong.data.slice();
  enhanceLocal(strong);
  assert.deepEqual(strong.data, old);
  const small = split([220, 203, 204, 255]);
  enhanceLocal(small);
  assert.ok(small.data[4*31+1] < 199);
  assert.ok(small.data[4*32+1] > 203);
  assert.equal(small.data[4*32+3], 255);
  assert.equal(small.data[1], 199);
});

test("probe tolerates isolated pixels at image boundaries and doesn't subtract material labels", () => {
  const image = split([219, 204, 204, 255]);
  image.data[0] = 0;
  const points = [{ x: 0, y: 0 }, { x: 63, y: 15 }];
  assert.deepEqual(sampleColors(image, points).delta, [-1, 5, 2]);
  assert.equal(sampleColors(image, points.slice(0, 1)).delta, null);
  assert.equal(sampleColors(image, points, true).delta, null);
});

test("export uses original samples at all four matching cameras and accounts for zoom", () => {
  const modes = [];
  const ctx = { canvas: {}, fillRect() {}, fillText() {}, putImageData() {}, beginPath() {},
    arc() {}, stroke() {}, strokeText() {} };
  const capture = (weights, w, h, degrees, ref, iso, view) => {
    assert.deepEqual(weights, { aa: 1 });
    assert.equal(degrees, 35);
    modes.push(view.mode);
    return { getContext: () => ({ getImageData: () => split([219, 204, 204, 255]) }) };
  };
  const result = { region: "mouth", angle: 35, span: .096, crop: { zoom: 2 } };
  const points = [{ x: 28, y: 3 }, { x: 36, y: 3 }];
  const sheet = drawSkinSheet(ctx, capture, result, "", "A", { aa: 1 }, points, true);
  assert.deepEqual(modes, ["studio", "base", "clay", "material"]);
  assert.deepEqual(sheet.readings.base.delta, [-1, 5, 2]);
  assert.equal(sheet.distanceMm, .4);
});
