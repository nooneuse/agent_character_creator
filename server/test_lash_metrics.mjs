// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { lashCourse, measureLashes } from "../web/lash_metrics.js";
import { drawLashSheet } from "../web/expression_details.js";
import { cellAt } from "../web/expression_checks.js";

function frame(y, thickness, { hide = () => false, ink = 40, slope = 0, crease = false } = {}) {
  const width = 640, height = 280;
  const data = new Uint8ClampedArray(width * height * 4).fill(225);
  for (let x = 0; x < width; x++) {
    const paint = (top, n, color) => {
      for (let i = top; i < top + n; i++) {
        const p = (i * width + x) * 4;
        data.fill(color, p, p + 3);
      }
    };
    paint(49, 5, 15); // A darker stationary eyebrow.
    if (hide(x)) { paint(30, 210, 25); continue; }
    const top = Math.round(y + slope * (Math.abs(x - 320) - 130));
    if (crease) paint(top - 9, 3, 20);
    paint(top, thickness, ink);
  }
  return { data, width, height };
}

const frames = options => [frame(92, 18, options), frame(140, 13, options), frame(188, 8, options),
  frame(125, 14, options), frame(158, 10, options)];

test("measures matched columns through blink and smile and skips darker parallel creases", () => {
  const { left, right } = measureLashes(frames({ crease: true }));
  for (const { widths, samples } of [left, right]) {
    assert.ok(samples.length >= 15);
    assert.deepEqual(widths.map(Math.ceil), [18, 13, 8, 14, 10]);
    assert.ok(samples.every(s => s.points.length === 5));
  }
});

test("projects onto the stroke normal and pairs only visible samples", () => {
  const input = frames({ slope: .5 });
  input[2] = frame(188, 8, { slope: .5, hide: x => x < 185 });
  const { left } = measureLashes(input);
  assert.ok(Math.abs(left.widths[0] - 17.48 / Math.hypot(1, .5)) < .5);
  assert.ok(left.samples.every(s => s.x >= 185 && s.x < 320));
});

test("one obscured eye and a missing smile do not invalidate the other blink", () => {
  const input = frames({ hide: x => x < 320 });
  input[4] = frame(150, 0);
  const { left, right } = measureLashes(input);
  assert.equal(left.widths, null);
  assert.match(left.reason, /采样不足/);
  assert.equal(right.widths.length, 3);
  assert.match(right.reason, /开心/);
});

test("declines static features, sparse coverage, low contrast and unresolved strokes", () => {
  const rest = frame(92, 18);
  for (const input of [[rest, rest, rest], frames({ ink: 195 }), frames({ hide: x => x < 480 }),
    [rest, rest, frame(188, 1)], [frame(92, 50), rest, frame(188, 9)]]) {
    assert.equal(measureLashes(input).right.widths, null);
  }
});

test("the exported sheet prompts about large changes without grading or inventing missing bindings", () => {
  const ctx = { canvas: {}, fillRect() {}, fillText() {}, drawImage() {} };
  function sheet(input, blink, happy) {
    const capture = () => ({ getContext: () => ({ getImageData: () => input.shift() }) });
    return drawLashSheet(ctx, "test", capture, { blink: { binds: blink }, happy: { binds: happy } }, false).measurement;
  }
  const report = sheet(frames(), 1, 1);
  assert.match(report.note, /角色设计需要/);
  assert.equal(report.alerts.length, 4);
  assert.ok(report.alerts.every(a => a.delta < 0 && a.weight === 1));
  const missing = sheet(frames(), 1, 0);
  assert.match(missing.note, /缺少开心/);
  assert.ok(missing.alerts.every(a => a.name === "blink"));
  assert.deepEqual(sheet(frames(), 0, 1).eyes, {});
  const steady = sheet([92, 140, 188, 125, 158].map(y => frame(y, 15)), 1, 1);
  assert.equal(steady.note, "");
  assert.equal(steady.eyes.right.widths.length, 5);
});

test("the last profile angle is zoomable while the standard heat map stays excluded", () => {
  const layout = { left: 10, top: 10, gap: 5, w: 100, h: 100 };
  assert.equal(cellAt(375, 165, layout, 2), null);
  assert.deepEqual(cellAt(375, 165, layout, 2, 4), { col: 3, row: 1, x: 0, y: 0 });
});

test("course compares identical columns, not stroke thickness, on both screen sides", () => {
  const input = frames({ crease: true, slope: .12 });
  for (const eye of Object.values(measureLashes(input))) {
    const { blink, happy, happyRiseMm } = lashCourse(eye, input, .16);
    assert.equal(blink.points.length, eye.samples.length);
    assert.ok(Math.abs(happyRiseMm - 7.25) < .03);
    assert.ok(Math.abs(blink.archMm) < .25);
    assert.ok(blink.outerRiseMm < -2);
    assert.ok(happy.foldGapMm > 1 && happy.foldGapMm < 3);
    assert.ok(happy.fold.length >= 8);
  }
});

test("missing endpoints, faint folds and an absent smile stay unmeasured", () => {
  const input = frames({ hide: x => x > 470 });
  const eye = measureLashes(input.slice(0, 3)).right;
  const course = lashCourse(eye, input, .16);
  assert.equal(course.happy, null);
  assert.equal(course.happyRiseMm, null);
  assert.equal(course.blink.foldGapMm, null);
  assert.equal(course.blink.archMm, null);
  assert.equal(course.blink.outer, null);
  assert.equal(lashCourse(null, input, .16), null);
});
