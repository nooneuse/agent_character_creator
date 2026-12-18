// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../web/approvals.js", import.meta.url));
const { syncApprovalButton } = await import("data:text/javascript;base64," + source.toString("base64"));

test("read-only rework can open and switch VRM tabs after the toolbar is replaced", () => {
  globalThis.document = { getElementById: () => null };
  for (const tab of ["rig", "expressions", "rig"]) syncApprovalButton(tab);
});

test("the Studio toolbar only offers approvals on stages 1 to 5", () => {
  const button = {};
  globalThis.document = { getElementById: id => id === "apOpen" ? button : null };
  for (const tab of ["refs", "candidates", "groups", "proportion", "rig"]) {
    syncApprovalButton(tab);
    assert.equal(button.hidden, false, tab);
    syncApprovalButton("expressions");
    assert.equal(button.hidden, true);
  }
  syncApprovalButton("rig");
  syncApprovalButton("vrm");
  assert.equal(button.hidden, true);
});
