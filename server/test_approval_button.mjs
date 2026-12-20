// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

const source = await readFile(new URL("../web/approvals.js", import.meta.url));
const { setupApprovals, syncApprovalButton } = await import("data:text/javascript;base64," + source.toString("base64"));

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

test("first rig approval prepares locally, then reads the new input without granting", async () => {
  const controls = {};
  let plus;
  const element = () => ({
    showModal() {}, replaceChildren() {}, append() {}, classList: { toggle() {} },
    setAttribute(name, value) { if (value === "API · 绑骨增加一次") plus = this; },
    checkValidity: () => true, get valueAsNumber() { return Number(this.value); },
  });
  globalThis.Option = class {};
  globalThis.document = { getElementById: id => controls[id] ??= element(), createElement: element };
  const project = { id: "demo", revision: 9, tab: "rig" };
  const plan = { inputs: {}, routes: {}, preferred: "tripo_cn", can_prepare_rig: false };
  const actions = [];
  globalThis.fetch = async (url, init) => {
    assert.equal(url, "/api/projects/demo/approvals");
    actions.push(JSON.parse(init.body).action);
    return { ok: true, json: async () => ({ revision: 9, plan, grants: [] }) };
  };
  let result = null;
  setupApprovals(() => project, async context => {
    assert.deepEqual(context, project);
    assert.equal(controls.apPrepareRig.disabled, true);
    if (result) {
      plan.inputs.rig = { model: { path: result.path, sha256: "abc" } };
      plan.routes["rig.tripo_cn"] = { operation: "rig", label: "绑骨", provider: "tripo_cn", available: true };
    }
    return result;
  });

  await controls.apOpen.onclick();
  assert.equal(controls.apPrepareRig.hidden, true);
  assert.match(controls.apRigHint.textContent, /第 4 页/);
  plan.can_prepare_rig = true;
  await controls.apRefresh.onclick();
  assert.equal(controls.apPrepareRig.hidden, false);
  assert.equal(controls.apNew.hidden, true);
  assert.equal(controls.apGrant.hidden, true);
  await controls.apPrepareRig.onclick();
  assert.match(controls.apMessage.textContent, /取消/);
  assert.equal(controls.apPrepareRig.disabled, false);

  document.getElementById("apTargets").querySelectorAll = () => [{ value: "rig" }];
  result = { path: "work/rig_input_hairless.glb" };
  await controls.apPrepareRig.onclick();
  assert.deepEqual(actions, ["status", "status", "status"]);
  assert.equal(controls.apMessage.textContent, "");
  assert.equal(controls.apRigSetup.hidden, true);
  assert.equal(controls.apNew.hidden, false);
  assert.equal(controls.apGrant.hidden, false);
  assert.equal(controls.apGrant.disabled, true);
  plus.onclick();
  assert.equal(controls.apGrant.disabled, false);
  assert.match(controls.apTotal.textContent, /最多 1 次/);
  assert.equal(actions.includes("grant"), false);
});
