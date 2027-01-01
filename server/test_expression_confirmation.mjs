// SPDX-License-Identifier: Apache-2.0
// Exercise the Studio expression entry without HTTP, Blender or a DOM library.
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import test from "node:test";

import { createVrmPipelineController } from "../web/stage_vrm_pipeline.js";

const guard = await readFile(new URL("../web/impact.js", import.meta.url));
const { guardedFetch } = await import("data:text/javascript;base64," + guard.toString("base64"));

test("expression build only sends the confirmed operation, revision and preview token", async () => {
  let approve = false, asks = 0, needs = true;
  const requests = [];
  globalThis.fetch = async (url, init) => {
    requests.push([url, JSON.parse(init.body)]);
    return { ok: true, json: async () => ({ revision: 11, impact: { token: "abc", needs_confirmation: needs } }) };
  };
  const build = () => guardedFetch("/api/projects/demo/expressions/build", {
    method:"POST", body:JSON.stringify({expected_revision:9}),
  }, () => { asks++; return approve; });
  const preview = ["/api/projects/demo/impact", {
    action: "preview", expected_revision: 9, operation: "expressions/build", options: {},
  }];
  const submit = ["/api/projects/demo/expressions/build", { expected_revision: 9, impact_token: "abc" }];
  await build();
  assert.deepEqual(requests.splice(0), [preview]);
  approve = true;
  await build();
  assert.deepEqual(requests.splice(0), [preview, submit]);
  needs = false;
  await build();
  assert.deepEqual(requests, [preview, submit]);
  assert.equal(asks, 2);
});

test("Studio offers a single art-directed production path and keeps manual face trials", async () => {
  const html = await readFile(new URL("../web/index.html",import.meta.url),"utf8");
  for (const id of ["copyExpressionArt","exprAgentBundleBtn","frOpen"]) assert.ok(html.includes('id="'+id+'"'));
  assert.doesNotMatch(html,/exprBuildLocalBtn|frFirst/);
});

test("Stage 6 distinguishes unverified mouth coverage from sampled zero stretch", () => {
  const pills = {};
  globalThis.document = { getElementById: (id) => id === "exprStatusPills" ? pills : null };
  const controller = createVrmPipelineController({});
  function render(mouth_aa) {
    controller.loadProjectData({ project: { id: "demo" }, stage56_vrm: { vrm_check: { mouth_aa } } });
    return pills.innerHTML;
  }
  assert.doesNotMatch(render(undefined), /aa /);
  for (const status of ["inconclusive", "not_sampled"]) {
    assert.match(render({ status, sampled_faces: 0, stretched_faces: null }), /覆盖未确认/);
  }
  for (const count of [0, 2]) {
    const html = render({ status: "sampled", sampled_faces: 42, stretched_faces: count });
    assert.ok(html.includes(`aa 采样 42 面 · 疑似拉伸 ${count} 面`));
  }
});

test("directional bindings cannot fill a missing base expression", () => {
  const pills = {};
  globalThis.document = { getElementById: (id) => id === "exprStatusPills" ? pills : null };
  const controller = createVrmPipelineController({});
  const vrm_check = { bound_expression_count: 16, base_expression_count: 12 };
  controller.loadProjectData({ project: { id: "demo" }, stage56_vrm: { vrm_check } });
  assert.match(pills.innerHTML, /表情 12\/13/);
  assert.doesNotMatch(pills.innerHTML, /16\/13/);
});

test("a delayed expression brief cannot appear on the next project", async () => {
  let issue, finish;
  const elements = {
    exprAgentBundleBtn:{addEventListener(_,fn){ issue=fn; }},
    exprAgentBox:{classList:{add(){},remove(){},contains(){return true;}}},
    exprAgentNotesInput:{value:"",addEventListener(){}}, exprAgentOutput:{},
    exprCopyAgentBtn:{addEventListener(){}}, exprStatus:{},
  };
  globalThis.document = {getElementById:id=>elements[id]};
  globalThis.fetch = () => new Promise(resolve=>{finish=resolve;});
  const controller = createVrmPipelineController({getRevision:()=>5});
  controller.loadProjectData({project:{id:"first"}});
  const pending = issue();
  controller.loadProjectData({project:{id:"second"}});
  finish({ok:true,json:async()=>({revision:5,agent_instruction:"first"})});
  await pending;
  assert.equal(elements.exprAgentOutput.textContent,"");
  assert.equal(elements.exprCopyAgentBtn.disabled,true);
});

test("successful rebuild notifies only for actual checks and preserves the caller's response", async t => {
  const events = [];
  const old = { fetch: globalThis.fetch, document: globalThis.document, CustomEvent: globalThis.CustomEvent };
  t.after(() => Object.assign(globalThis, old));
  globalThis.CustomEvent = class { constructor(type, { detail }) { Object.assign(this, { type, detail }); } };
  globalThis.document = { dispatchEvent: e => events.push(e) };
  for (const count of [0, 2]) {
    const result = { revision: 7, rechecks: count ? { preview: { checks: [{}, {}] } } : {} };
    globalThis.fetch = async url => new Response(JSON.stringify(url.endsWith("/impact") ?
      { impact: { token: "sample", needs_confirmation: true, checks: [{}] } } : result));
    const response = await guardedFetch("/api/projects/demo/expressions/build",
      { body: JSON.stringify({ expected_revision: 6 }) }, () => true);
    assert.deepEqual(await response.json(), result);
  }
  assert.equal(events.length, 1);
  assert.equal(events[0].type, "studio-recheck");
  assert.deepEqual(events[0].detail, { id: "demo", count: 2 });
});

test("auto blink sends identical input across emotions and preserves winks", async () => {
  const source = await readFile(new URL("../web/vrm_preview.js",import.meta.url),"utf8");
  const apply = source.match(/  function applyExpressions\(dt\) \{[\s\S]*?\n  \}/)[0];
  const pulse = new Function("manualExprWeights", `
    const EXPR_PRESETS = ["blink"];
    const autoBlinkEnabled = true, autoTalkEnabled = false;
    let blinkProgress = 0, blinkCooldown = 0, result;
    const currentVrm = {expressionManager:{setValue(k,value){result=value;}}};
    ${apply}
    applyExpressions(.08);
    return result;
  `);
  for (const name of ["happy","relaxed","sad","angry","surprised"]) {
    for (const weight of [0,.34,.35,.36,.5,1]) {
      const pose = {happy:0,relaxed:0,blinkLeft:0,blinkRight:0,[name]:weight};
      assert.equal(pulse(pose),1);
      assert.equal(pulse({...pose,blinkLeft:1}),0);
      assert.equal(pulse({...pose,blinkRight:1}),0);
    }
  }
});
