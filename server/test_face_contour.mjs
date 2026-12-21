// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { sliceProfiles, compareProfiles, profileReading } from "../web/face_contour.js";
import { drawDetailSheet } from "../web/expression_details.js";

const slice = (...parts) => sliceProfiles(parts, -.01, .01);
const compare = (a, b) => compareProfiles(a, b, -.01, .01);
const flat = {
  positions: [-.04, -.01, 0, .04, -.01, 0, .04, .01, 0, -.04, .01, 0],
  indices: [0, 1, 2, 0, 2, 3],
};

test("flipping the diagonal and splitting primitives preserves all neutral profiles", () => {
  const split = [[0, 1, 3], [1, 2, 3]].map(ids => ({
    positions: ids.flatMap(i => flat.positions.slice(3*i, 3*i+3)),
  }));
  const { scans } = compare(slice(flat), slice(...split));
  assert.equal(scans.length, 46);
  for (const s of scans) {
    assert.equal(s.valid, 161);
    assert.equal(s.peak.deltaMm, 0);
  }
});

test("outward peaks on either cheek have opposite screen directions and reverse on repair", () => {
  for (const side of [-1, 1]) {
    const x = side * .04;
    const bump = { positions: [x, -.01, 0, side * .042, 0, .001, x, .01, 0] };
    const a = slice(flat), b = slice(flat, bump);
    const { scans, peakAngle } = compare(a, b);
    assert.equal(peakAngle, -side * 28);
    const { peak, trace } = scans.find(s => s.angle === -side * 38);
    const rad = 38 * Math.PI / 180;
    assert.ok(Math.abs(peak.deltaMm - (2 * Math.cos(rad) + Math.sin(rad))) < 1e-9);
    assert.equal(peak.y, 0);
    assert.equal(Math.sign(peak.currentX - peak.originalX), side);
    assert.ok(Math.abs(trace[40].deltaMm - peak.deltaMm / 2) < 1e-9);
    assert.equal(scans.find(s => s.angle === side * 38).peak.deltaMm, 0);
    assert.equal(compare(b, a).scans.find(s => s.angle === -side * 38).peak.deltaMm, -peak.deltaMm);
  }
});

test("missing and isolated slices cannot be reported as a measured zero", () => {
  const fragment = { positions: [0, 0, 0, 0, .002, .01, .001, .002, 0] };
  for (const b of [slice(), slice(fragment)]) {
    const { scans, peakAngle } = compare(slice(flat), b);
    assert.equal(peakAngle, null);
    assert.ok(scans.every(s => !s.peak && s.trace[0] === null && s.valid < 20));
  }
});

test("alternating source images preserves the recorded difference", () => {
  const original = [0, 0, 0, 255], current = [90, 90, 90, 255];
  for (const third of ["original", "current", "difference"]) {
    const inputs = [original, current];
    let displayed;
    const ctx = {
      canvas: {}, fillRect() {}, fillText() {}, drawImage() {},
      getImageData: () => ({ data: inputs.shift() }),
      createImageData: () => ({ data: new Uint8ClampedArray(4) }),
      putImageData: image => { displayed = [...image.data]; },
    };
    const sheet = drawDetailSheet(ctx, {
      group: "compare", width: 1, height: 1, rows: [{}], cols: ["a", "b", "c"], third, render() {},
    });
    assert.equal(sheet.rows[0].changedPixels, 1);
    assert.deepEqual(displayed, third === "original" ? original : third === "current" ? current : [255, 71, 54, 255]);
  }
});

test("hover maps zoomed and panned image coordinates to model heights without substituting a peak", () => {
  const record = {
    band: [-.01, .01], width: 720, height: 540, crop: { y: -.003, zoom: 4 }, span: .064,
    trace: [null, { y: 0, deltaMm: -.1 }, { y: .01, deltaMm: 2 }],
    center: [0, 1.4, 0], peak: { y: .01, deltaMm: 2 },
  };
  assert.match(profileReading(record, null), /峰值.*1410.0 mm.*\+2.00 mm/);
  assert.match(profileReading(record, { y: .5 }), /指向.*1400.0 mm.*-0.10 mm/);
  assert.match(profileReading(record, { y: -.9 }), /没有共同采样/);
});
