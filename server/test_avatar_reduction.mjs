// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import {allocation, resultText, agentTask} from "../web/avatar_reduction.js";

const info = {total:401, parts:{
  skin:{triangles:100, morph:true, eligible:true, optimized:true, protected:"形态键"},
  brow:{triangles:41, morph:true, eligible:false, protected:"形态键"},
  coat:{triangles:150}, skirt:{triangles:110},
}};

test("default protects Stage 6 work and unknown morphs, explicit re-evaluation counts once", () => {
  const choices = new Map();
  const first = allocation(info,choices,"limit",300);
  assert.equal(first.minimum,165);
  assert.deepEqual(first.brief,{mode:"limit",target:300});
  choices.set("skin","priority");
  choices.set("brow","auto");
  choices.set("coat","keep");
  const next = allocation(info,choices,"limit",300);
  assert.deepEqual(next.brief,{mode:"limit",target:300,focus:["skin"],morphs:["skin"],locked:["coat"]});
  assert.equal(next.minimum,215);
  assert.equal(next.total,300);
});

test("exact parity, percentage rounding and lower bound do not silently change the target", () => {
  const plan = (mode,n) => allocation(info,new Map(),mode,n);
  assert.match(plan("exact",300).reason,/奇偶/);
  assert.equal(plan("percent",75).total,301);
  assert.ok(!plan("limit",300).reason);
  for (const value of [0, 1, 99, 402, 306.5, NaN]) assert.ok(plan("exact",value).reason);
});

test("retry keeps previous actual count and protection, ignores a stale input field", () => {
  const trial = {actual:301,plan:{brief:{mode:"limit",target:302,locked:["coat"],morphs:["skin"]}}};
  const {brief,minimum} = allocation(info,new Map([["skin","keep"],["skirt","priority"]]),"percent",54,trial);
  assert.deepEqual(brief,{mode:"exact",target:301,locked:["coat","skin"],focus:["skirt"],morphs:[]});
  assert.equal(minimum,303);
});

test("donor changes, net saving and original cap are separate from the achieved count", () => {
  const result = resultText({met:true,actual:301,missed:[],plan:{previous:"one",target:301,before:401,
    brief:{morphs:["skin"]},original_brief:{mode:"limit",target:302}},
    parts:{coat:{delta:-12},skin:{before:100,actual:88,delta:12}}});
  for (const text of ["比母版减少 100","余 1","较前稿恢复 12","形态键网格净减 12"]) assert.ok(result.includes(text));
});

test("agent handoff binds template and source, preserves the read-only workflow", () => {
  const text = agentTask({id:"demo",revision:9},{directory:"test-work",template:{token:"abc"},
    plan:{target:701},views:[],warning:"无采样"},"请保护发饰");
  for (const item of ["expected_revision 9","abc","701","无采样","不改母版","不派审","请保护发饰"]) assert.ok(text.includes(item));
});

test("automatic head locks reserve triangles even when marked priority", () => {
  const parts = {face:{protected:"面部",triangles:100}, hair:{protected:"头发",triangles:110}, bow:{triangles:40}};
  const plan = allocation({total:250,parts}, new Map([["face","priority"],["hair","auto"]]), "limit", 220);
  assert.equal(plan.minimum,222);
  assert.match(plan.reason,/222/);
});
