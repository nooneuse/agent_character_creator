// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const source = await readFile(new URL("../web/texture_check.js", import.meta.url));
const { detailEstimate } = await import("data:text/javascript;base64," + source.toString("base64"));

test("density uses real resolution when available and distinguishes area scenarios", () => {
  const part = { area_m2: .25, surface_share: .5 };
  const before = detailEstimate(part, 1, 1);
  assert.equal(before.density, 4.096 * Math.sqrt(.65 * .5 / .25));
  part.uv_area = .25;
  const unwrapped = detailEstimate(part, 1, 1);
  assert.equal(unwrapped.texture, 4.096);
  part.texels_per_mm = 2.048;
  const returned = detailEstimate(part, 2, 2);
  assert.equal(returned.texture, 4.096);
  assert.equal(returned.screen, before.screen);
  assert.equal(detailEstimate(part, 0, 1), null);
  assert.equal(detailEstimate({ ...part, area_m2: 0 }, 1, 1), null);
  assert.equal(detailEstimate({ ...part, texels_per_mm: 0 }, 1, 1).texture, 0);
});
