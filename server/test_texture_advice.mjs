// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { readPlan } from "../web/texture_batches.js";

const context = {project:"demo",revision:4,group:"upper_body"};
const rows = [{name:"上衣",parts:["shirt"]},{name:"双手",parts:["left","right"]}];
const parse = text => readPlan(text,"demo",4,"upper_body",["left","right","shirt"]);
const format = (batches,extra) => JSON.stringify({...context,batches,...extra});

test("plain or fenced Agent drafts support whole pieces and explicit reset", () => {
  assert.deepEqual(parse(format(rows)),rows);
  assert.deepEqual(parse("```json\n"+format(rows)+"\n```"),rows);
  assert.deepEqual(parse(format([])),[]);
});

test("drafts cannot cross project, group or revision boundaries", () => {
  for (const extra of [{project:"other"},{revision:"4"},{revision:2},{group:"lower_body"}])
    assert.throws(()=>parse(format(rows,extra)),/不一致/);
});

test("reject partial or ambiguous drafts before the editor changes", () => {
  for (const invalid of [null,{},[rows[0]], [rows[0],null],
    [rows[0],{...rows[1],parts:[]}], [rows[0],{...rows[1],parts:["left"]}],
    [rows[0],{...rows[1],parts:["right","left","shirt"]}],
    [rows[0],{...rows[1],parts:["left","hand"]}], [rows[0],{...rows[1],name:" 上衣 "}]])
    assert.throws(()=>parse(format(invalid)));
  assert.throws(()=>parse("incomplete"));
});
