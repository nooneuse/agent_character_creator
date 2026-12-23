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

test("segmentation form survives revoking a different stage without sharing its pending order", async () => {
  const controls = {}, requests = [];
  const element = () => ({
    children: [], replaceChildren(...items) { this.children = items; }, append(...items) { this.children.push(...items); },
    showModal() {}, setAttribute() {}, classList: { toggle() {} },
    querySelectorAll: () => [{ value: "head" }], checkValidity: () => true,
    get valueAsNumber() { return Number(this.value); },
  });
  globalThis.Option = class {};
  globalThis.document = { getElementById: id => controls[id] ??= element(), createElement: element };
  const project = { id: "demo", revision: 3, tab: "groups" };
  const plan = { inputs: { head: {} }, preferred: "tripo_cn", token: "unchanged",
    routes: { "segment.tripo_cn": { operation: "segment", provider: "tripo_cn", label: "拆件", available: true } } };
  const other = { id: "first", stage: "candidates", pending: true,
    routes: [{ label: "生成候选", provider: "tripo_web_cn", web: true, remaining: 2 }] };
  globalThis.fetch = async (_, init) => {
    const body = JSON.parse(init.body);
    requests.push(body);
    if (body.action === "revoke") other.routes = [];
    return { ok: true, json: async () => ({ revision: 3, plan, grants: [], other_stages: [other] }) };
  };
  setupApprovals(() => project);
  await controls.apOpen.onclick();
  assert.equal(controls.apNew.hidden, false);
  assert.equal(controls.apOthers.open, false);
  assert.equal(controls.apMessage.textContent, "");
  const step = controls.apRoutes.children[0].children[2];
  step.children[2].onclick();
  const end = controls.apOthersList.children[0].children[1];
  assert.equal(end.textContent, "结束选模授权");
  globalThis.confirm = () => false;
  await end.onclick();
  assert.equal(requests.length, 1);
  globalThis.confirm = () => true;
  await end.onclick();
  assert.deepEqual(requests[1], { action: "revoke", expected_revision: 3, stage: "candidates", grant_id: "first" });
  assert.equal(requests[2].stage, "groups");
  assert.equal(controls.apOthersList.children[0].children.length, 1);
  assert.equal(controls.apGrant.disabled, false);
  await controls.apGrant.onclick();
  assert.equal(requests[3].stage, "groups");
  assert.deepEqual(requests[3].rules, { "segment.tripo_cn": { limit: 1 } });
});
