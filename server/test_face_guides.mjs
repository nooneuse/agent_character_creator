// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import test from "node:test";
import { faceSteps, distances, eyeBand, mouthBand, sampleFace, drawFaceGuides } from "../web/face_guides.js";
import { cellAt } from "../web/expression_checks.js";

test("neutral stays first and each vowel includes the auto-talk peak", () => {
  assert.deepEqual(faceSteps("pair"), [{}, { blink: 1 }, { happy: 1 }]);
  assert.deepEqual(faceSteps("sad"), [{}, { sad: .5 }, { sad: 1 }]);
  for (const name of ["aa", "ih", "ou", "ee", "oh"]) {
    assert.deepEqual(faceSteps(name), [{}, ...[.3, .5, .7, .85, 1].map(v => ({ [name]: v }))]);
  }
});

test("signed heights share the neutral frame, invalid points stay unavailable", () => {
  const refs = { nose: 120, seam: 150, upper: 40, lower: 80 };
  assert.deepEqual(distances(70, refs, .25), { fromNoseMm: 12.5, fromSeamMm: 20, fromEyeMidMm: -2.5 });
  assert.equal(distances(160, refs, .25).fromSeamMm, -2.5);
  assert.deepEqual(distances(20, { upper: 50, lower: 45 }, 1),
    { fromEyeMidMm: null, fromNoseMm: null, fromSeamMm: null });
});

function pixels(width = 400, height = 240) {
  const data = new Uint8ClampedArray(width*height*4).fill(218);
  function paint(x1, x2, y1, y2, amount = 70) {
    for (let i = y1; i <= y2; i++) data.fill(amount, (i*width+x1)*4, (i*width+x2)*4);
  }
  return { data, width, height, paint };
}

test("open-eye guides require broad evidence on both sides", () => {
  const a = pixels(), b = pixels();
  a.paint(80, 150, 57, 98);
  assert.equal(eyeBand(a, b, 75), null);
  a.paint(250, 320, 59, 98);
  assert.deepEqual(eyeBand(a, b, 75), { upper: 58, lower: 98 });
  assert.equal(eyeBand(a, a, 75), null);
});

test("central dark band ignores isolated noise and rejects a split or clipped opening", () => {
  const a = pixels();
  a.paint(200, 201, 160, 200);
  a.paint(165, 230, 172, 188, 200);
  assert.equal(mouthBand(a, 180), null);
  a.paint(165, 230, 172, 188);
  assert.deepEqual(mouthBand(a, 180), { top: 172, bottom: 188, middle: 180 });
  a.paint(165, 230, 181, 185, 218);
  assert.equal(mouthBand(a, 180), null);
  assert.equal(mouthBand(a, 2), null);
});

test("a high eye crop still gives paired samples, manual edits affect distances only", () => {
  const frame = { center: { y: 0 }, span: .21 };
  let renders = 0;
  function capture(pose, w, h, angle, original, mesh, view) {
    assert.equal(view.frame, frame);
    assert.equal(angle, 0);
    renders++;
    return { getContext: () => ({ getImageData: (x, y, width, height) => {
      const a = pixels(width, height);
      const top = 117 + (pose.blink || 0)*80 + (pose.happy || 0)*46 - y;
      a.paint(0, w, top, top+12);
      return a;
    } }) };
  }
  const info = { blink: { binds: 1 }, happy: { binds: 1 } };
  const sample = sampleFace({ capture, frame, eyesY: .032, nose: { y: 0 }, poses: faceSteps("pair"), info });
  assert.equal(renders, 5);
  const ctx = { canvas: {}, fillRect() {}, fillText() {}, drawImage() {} };
  const draw = edits => drawFaceGuides(ctx, sample, { title: "", edits, labelsByName: {}, guides: false });
  const original = draw({}), adjusted = draw({ nose: 298 });
  assert.equal(original.automatic.nose, 278);
  assert.equal(adjusted.automatic.nose, 278);
  assert.equal(draw({ nose: null }).readings[1].lashes[0].fromNoseMm, null);
  for (const [i, entry] of original.readings.entries()) {
    assert.equal(entry.lashes.length, 2);
    assert.equal(adjusted.readings[i].lashes[0].fromNoseMm - entry.lashes[0].fromNoseMm, 5);
  }
  assert.equal(renders, 5);
});

test("missing bindings give no inferred features and vowel gutters cannot be picked", () => {
  const capture = () => ({ getContext: () => ({ getImageData: () => pixels() }) });
  const { automatic, readings, layout } = sampleFace({ capture, frame: { center: { y: 0 }, span: .2 },
    poses: faceSteps("aa"), info: { blink: { binds: 0 }, aa: { binds: 0 } } });
  assert.deepEqual(automatic, { upper: null, lower: null, seam: null, nose: null });
  assert.ok(readings.slice(1).every(r => r.missing));
  const x = layout.left+layout.w+layout.gap+1, y = layout.top+layout.h;
  assert.equal(cellAt(x, y+1, layout, 2), null);
  assert.equal(cellAt(x, y+layout.gap+1, layout, 2).row, 1);
});
