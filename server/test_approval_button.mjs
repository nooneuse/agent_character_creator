// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";
import { setupApprovals, studioOrder } from "../web/approvals.js";

test("usage is under production status and works without a toolbar in rework", async () => {
  const html = await readFile(new URL("../web/index.html", import.meta.url), "utf8");
  assert.ok(!html.slice(0, html.indexOf("</header>")).includes('id="apOpen"'));
  assert.match(html, /<dialog id="impactDialog"[^]*?id="apOpen"[^>]*>授权与用量/);
  globalThis.document = { getElementById: () => null };
  setupApprovals(() => null);
});

function fixture() {
  const controls = {}, requests = [];
  const element = () => ({
    children: [], replaceChildren(...items) { this.children = items; }, append(...items) { this.children.push(...items); },
    showModal() {}, setAttribute() {},
  });
  globalThis.document = { getElementById: id => controls[id] ??= element(), createElement: element };
  const permission = { stage: "project", id: "p1", provider: "tripo_web_cn", limit: 2, total: 2, remaining: 1,
    operations: ["candidate", "segment"], targets: [], events: [{ status: "pending", request_id: "batch",
      stage: "candidates", target: "head", route: "candidate.tripo_web_cn", tasks: 1 }] };
  globalThis.fetch = async (url, init) => {
    assert.equal(url, "/api/projects/demo/approvals");
    requests.push(JSON.parse(init.body));
    return { ok: true, json: async () => ({ revision: 8, permissions: [permission], legacy: [] }) };
  };
  setupApprovals(() => ({ id: "demo", revision: 8, tab: "expressions" }));
  return { controls, requests, permission };
}

test("inspect, adjust and stop a project grant from another stage", async () => {
  const { controls, requests } = fixture();
  await controls.apOpen.onclick();
  assert.equal(requests.length, 1);
  assert.equal(requests[0].action, "list");
  const [row, details] = controls.apHistory.children[0].children;
  assert.match(row.children[0].children[0].textContent, /整个角色/);
  assert.equal(details.open, true);
  globalThis.confirm = () => false;
  await row.children[2].onclick();
  assert.equal(requests.length, 1);
  globalThis.confirm = () => true;
  globalThis.window = { prompt: () => "-1" };
  await row.children[1].onclick();
  assert.equal(requests[1].delta, -1);
  await row.children[2].onclick();
  assert.equal(requests[3].action, "stop");
  assert.equal(requests[3].grant_id, "p1");
  assert.equal(requests[3].stage, "project");
  assert.equal(requests[3].confirmed, true);
  assert.notEqual(requests[1].request_id, requests[3].request_id);
});

test("pending web receipts can be reconciled after stopping", async () => {
  const { controls, requests, permission } = fixture();
  permission.closed = "now";
  await controls.apOpen.onclick();
  const answers = ["checked history", "id-1"];
  globalThis.window = { prompt: () => answers.shift() };
  const details = controls.apHistory.children[0].children[1];
  await details.children[1].children[1].onclick();
  assert.deepEqual(requests[1], { action: "settle", expected_revision: 8, stage: "project",
    grant_id: "p1", request_id: "batch", task_ids: ["id-1"], evidence: "checked history" });
});

test("an explicit exception preserves the first request ID and is never automatic", async () => {
  const calls = [];
  globalThis.fetch = async (_, init) => {
    calls.push(init);
    return init.headers["X-Studio-Approval"] === "once" ? Response.json({}) :
      Response.json({ need: "tasks", item: "uv.hair", provider: "tripo_cn" }, { status: 400 });
  };
  const init = { body: JSON.stringify({ expected_revision: 2, confirmed: true }) };
  globalThis.confirm = () => false;
  assert.equal((await studioOrder("/test", init)).status, 400);
  assert.equal(calls.length, 1);
  globalThis.confirm = () => true;
  assert.equal((await studioOrder("/test", init)).status, 200);
  assert.equal(calls.length, 3);
  assert.equal(calls[1].body, calls[2].body);
  assert.equal(calls[2].headers["X-Studio-Approval"], "once");
});

test("never replay a lost submission or a billing error", async () => {
  let count = 0;
  const init = { body: JSON.stringify({ confirmed: true }) };
  globalThis.fetch = async () => { count++; throw new Error("timeout"); };
  await assert.rejects(studioOrder("/test", init), /timeout/);
  assert.equal(count, 1);
  globalThis.fetch = async () => { count++; return Response.json({error:"budget"}, {status:400}); };
  assert.equal((await studioOrder("/test", init)).status, 400);
  assert.equal(count, 2);
});

test("partially reconcile a web batch using cumulative counts and preserve the unresolved remainder", async () => {
  const { controls, requests, permission } = fixture();
  Object.assign(permission.events[0], { tasks: 4, outputs: 4, task_ids: ["first"], no_order_tasks: 1, pending_tasks: 2 });
  await controls.apOpen.onclick();
  const details = controls.apHistory.children[0].children[1];
  assert.match(details.children[0].textContent, /2 笔待核实/);
  const detail = details.children[1];
  assert.match(detail.children[0].textContent, /已提交 1 笔，已退回 1 次，待核实 2 笔/);
  const answers = ["checked", "first，second", "2"];
  globalThis.window = { prompt: () => answers.shift() };
  globalThis.confirm = text => /已提交 2 笔，累计退回 2 次，仍待核实 0 笔/.test(text);
  await detail.children[1].onclick();
  assert.deepEqual(requests[1], { action: "settle", expected_revision: 8, stage: "project",
    grant_id: "p1", request_id: "batch", task_ids: ["first", "second"], no_order_tasks: 2,
    no_charge: true, evidence: "checked" });
});

test("batch dialog never submits a cancelled or contradictory receipt", async () => {
  const { controls, requests, permission } = fixture();
  Object.assign(permission.events[0], { tasks: 4, task_ids: ["first"], no_order_tasks: 1 });
  await controls.apOpen.onclick();
  const settle = controls.apHistory.children[0].children[1].children[1].children[1];
  globalThis.confirm = () => true;
  for (const answers of [["bill", "", "4"], ["bill", "first", "0"], ["bill", "first", "4"],
                         ["bill", "first,first", "1"], ["bill", "first", null]]) {
    globalThis.window = { prompt: () => answers.shift() };
    await settle.onclick();
  }
  assert.equal(requests.length, 1);
});
