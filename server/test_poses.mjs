// SPDX-License-Identifier: Apache-2.0
import { test } from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { readFileSync } from "node:fs";
import { describePose } from "../web/poses.js";
import { scenarios } from "../web/skirt_motion.js";
import { comparisonName, panelPoint, createVisibility } from "../web/regression_view.js";

test("looping a reference cannot shadow the attachment inspection range", () => {
  const html = readFileSync(new URL("../web/index.html", import.meta.url), "utf8");
  const ids = [...html.matchAll(/\bid="(rg\w+)"/g)].map(m => m[1]);
  assert.deepEqual(ids, [...new Set(ids)]);
  assert.match(html, /<select id="rgRange"[^>]*>.*value="all"/);
  assert.match(html, /<label id="rgPoseRange"[^>]*><input id="rgLoop"/);
});

test("stored frame bounds agree with the dynamic comparison menu", () => {
  const catalog = JSON.parse(execFileSync("python3", ["-c",
    "from server.services.poses import LAST; import json; print(json.dumps(LAST))"],
    {cwd:new URL("../",import.meta.url), encoding:"utf8"}));
  const hidden = ["Thumb", "Index", "Middle", "Ring", "Little", "wrist"];
  const menu = Object.entries(scenarios).filter(([id]) => !hidden.includes(id));
  assert.deepEqual(catalog, Object.fromEntries(menu.map(([id, s]) => [id, s[1]])));
});

test("scoped observations retain source, direction, warnings and unknowns", () => {
  const row = {area:"右髋", kind:"better", source:"user", priority:"P0",
    shot:{mode:"crouch",frame:236,angle:-135}, blocked:true};
  assert.match(describePose(row), /右髋.*深蹲起身 F236.*-135°.*用户.*相对改善.*结构问题待复查/);
  assert.match(describePose({...row, motion_stale:true}), /重新定位/);
  assert.match(describePose({...row, source:"agent", kind:"pending", shot:null}), /待定位.*Agent/);
  const verified = {...row, source:"agent", kind:"verified", blocked:false};
  assert.match(describePose({...verified, needs_verification:true}), /待补复验/);
  assert.match(describePose({...verified, verification:{angle:90, tilt:-10, start:233, end:239}}),
    /复验.*90°.*-10°.*F233–239/);
});

test("third pane picking, names and shared visibility work in comparison and solo mode", () => {
  const rect = {left:0,top:0,width:300,height:110};
  const event = {clientX:250,clientY:60};
  assert.equal(panelPoint(event,rect,100,10,[0,1,2]).side,2);
  assert.equal(panelPoint(event,rect,100,10,[2]).side,2);
  const trackers = [1,2,3].map(node => {
    const part = {node, nodeName:"coat", name:"外衣", mesh:{visible:true}};
    return {parts:[part], pick:()=>({part})};
  });
  const visibility = createVisibility(trackers);
  visibility.hide(2);
  const sources = trackers.map((_,i)=>({hidden:visibility.snapshot(i)}));
  assert.match(comparisonName({mode:"crouch", frame:236, sources}), /hidden-1-1-1/);
  visibility.restore();
  assert.ok(trackers.every(t => t.parts[0].mesh.visible));
});
