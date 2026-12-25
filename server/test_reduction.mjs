// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { estimate } from "../web/reduction.js";

const plan = { uv_target: 76000, uv_limit: 80000, total: 202512 };
const hair = { role: "head", triangles: 160022, parts: { bangs: 3418, curls: 156604 } };
const keep = new Set(["bangs"]);
test("preview counts protected pieces in the group and all other parts in the estimate", () => {
  assert.deepEqual(estimate(plan, hair, "target", 25000, keep), {target: 25000, total: 67490, reason: ""});
  assert.equal(estimate(plan, hair, "ratio", 70, keep).target, 112015);
  assert.equal(estimate(plan, hair, "uv", NaN, keep).target, 76000);
});
test("unreachable or ambiguous targets explain why", () => {
  assert.match(estimate(plan, hair, "target", 3000, keep).reason, /保护/);
  assert.match(estimate(plan, hair, "ratio", 100, keep).reason, /比例/);
  assert.match(estimate(plan, {...hair, triangles: 80000}, "uv", NaN, keep).reason, /无需/);
});
