// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { angles, presets, resolveLighting } from "../web/lighting_settings.js";

test("original preserves the viewers' distinct lights and the neck inspection backdrop", () => {
  for (const [profile, direct, fill, rim, background] of [
    ["candidates", 1.1, 1.55, 0, 0xf1f3f9],
    ["groups", 1, 1.55, 0, 0xf1f3f9],
    ["assembly", 0.65, 1.85, 0.55, 0xe5e7ef],
    ["vrm", 1.35, 0.95, 0.35, 0xe5e7ef],
    ["weights", 1.45, 2.15, 0, 0xe6eaf3],
  ]) {
    const p = resolveLighting(profile, presets.original);
    assert.deepEqual([p.direct, p.fill, p.rim, p.background], [direct, fill, rim, background]);
  }
  assert.deepEqual(angles("assembly"), { Azimuth: 22, Elevation: 34 });
  assert.deepEqual(angles("weights"), { Azimuth: 0, Elevation: 31 });
  const neck = { gray: true, background: 0x246477 };
  const p = resolveLighting("assembly", presets.original, neck);
  assert.deepEqual([p.background, p.environment, p.exposure], [0x246477, 0.22, 0.8]);
  assert.equal(resolveLighting("assembly", presets.contour, neck).background, "#414658");
});

test("power scales ACES exposure or the lights exactly once", () => {
  const half = { ...presets.original, Power: 50 };
  const p = resolveLighting("assembly", half);
  assert.deepEqual([p.direct, p.fill, p.environment, p.exposure], [0.65, 1.85, 0.85, 0.525]);
  for (const profile of ["vrm", "groups", "candidates", "weights"]) {
    const full = resolveLighting(profile, presets.original);
    const dim = resolveLighting(profile, half);
    for (const key of ["direct", "fill", "rim", "environment"]) assert.equal(dim[key], full[key] / 2);
    assert.equal(dim.exposure, 1);
  }
});

test("semantic colors use white light without changing the shared preference", () => {
  const settings = Object.freeze({ ...presets.soft });
  assert.equal(resolveLighting("groups", settings, { neutral: true }).kelvin, 6500);
  assert.equal(resolveLighting("weights", settings).kelvin, 6500);
  assert.equal(resolveLighting("groups", settings).kelvin, 5500);
  const before = resolveLighting("vrm", settings);
  const contour = resolveLighting("vrm", presets.contour);
  assert.ok(contour.direct > before.direct && contour.fill < before.fill);
  assert.deepEqual(resolveLighting("vrm", settings), before);
});
