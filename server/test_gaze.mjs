// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../web/gaze.js", import.meta.url));
const { createGazePanel, gazeSupport } = await import("data:text/javascript;base64," + source.toString("base64"));

const bone = { type: "bone" };
const expression = { type: "expression" };

test("missing config, shared eyes and empty presets cannot advertise gaze", () => {
  const vrm = { lookAt: {}, humanoid: { getRawBoneNode: () => null } };
  assert.deepEqual(gazeSupport(vrm).available, []);
  assert.deepEqual(gazeSupport(vrm, bone).available, []);
  const shared = {};
  vrm.humanoid.getRawBoneNode = () => shared;
  assert.deepEqual(gazeSupport(vrm, bone).available, []);
  vrm.humanoid.getRawBoneNode = name => ({ name });
  assert.equal(gazeSupport(vrm, bone).available.length, 4);
  assert.deepEqual(gazeSupport(vrm, expression).available, []);
  vrm.expressionManager = { getExpression: key => ({ binds: [{ weight: key === "lookLeft" ? 1 : 0 }] }) };
  assert.deepEqual(gazeSupport(vrm, expression).available, ["lookLeft"]);
  assert.deepEqual(gazeSupport(vrm, { ...expression, rangeMapHorizontalOuter: { outputScale: 0 } }).available, []);
});

function control(dataset = {}) {
  return {
    dataset,
    addEventListener(key, fn) { this[key] = fn; },
    setAttribute() {},
  };
}

test("manual, scan and pointer respect ranges and release control on reset or model change", () => {
  const lookAt = {
    applier: { rangeMapHorizontalOuter: { inputMaxValue: 35 }, rangeMapVerticalUp: { inputMaxValue: 14 },
               rangeMapVerticalDown: { inputMaxValue: 21 } },
    update() {},
  };
  const vrm = { lookAt, humanoid: { getRawBoneNode: name => ({ name }) } };
  const canvas = { ...control(), getBoundingClientRect: () => ({ left: 0, top: 0, width: 200, height: 100 }) };
  const pad = control({ gaze: "100,100" });
  const modes = ["scan", "pointer"].map(gazeMode => control({ gazeMode }));
  const elements = { fieldset: {}, "[role=status]": {}, "[data-gaze]": [pad], "[data-gaze-mode]": modes,
                     input: [control(), control()], output: [{}, {}] };
  const find = key => elements[key];
  const panel = createGazePanel({ querySelector: find, querySelectorAll: find }, canvas);
  panel.load(vrm, bone);
  pad.click();
  panel.update(0);
  assert.deepEqual([lookAt.yaw, lookAt.pitch], [35, -14]);
  modes[0].click();
  panel.update(0.45);
  assert.ok(lookAt.yaw > 0 && lookAt.yaw < 35);
  modes[1].click();
  canvas.pointermove({ clientX: 0, clientY: 100 });
  panel.update(0);
  assert.deepEqual([lookAt.yaw, lookAt.pitch], [-35, 21]);
  panel.reset();
  assert.deepEqual([lookAt.yaw, lookAt.pitch], [0, 0]);
  lookAt.yaw = 16;
  panel.update(1);
  assert.equal(lookAt.yaw, 16); // external animation owns the idle channel
  pad.click();
  panel.update(0);
  panel.load(null);
  assert.equal(lookAt.yaw, 0);
  assert.equal(elements.fieldset.disabled, true);
});
