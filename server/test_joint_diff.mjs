// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import { diffOptions, imagePicks, readPoses } from "./joint_diff.mjs";
import { poseInputs, checkPoses } from "../web/joint_plan.js";
import { listPoses } from "../web/poses.js";

test("project observations require a revision and keep private notes and file paths out of a comparison",async t=>{
  for(const opts of [["--project","id"],["--expected-revision","1"],["--project","../test","--expected-revision","1"],
    ["--project","test","--expected-revision","-1"],["--project","test","--expected-revision","1","--project","other"]])
    assert.throws(()=>diffOptions(["model",...opts]),/指定/);
  const {session}=diffOptions(["model","--expected-revision","7","--project","test"]);
  assert.deepEqual(session,{id:"test",revision:7});
  assert.deepEqual(await readPoses(null),[]);
  const entry={id:"first",kind:"defect",source:"user",priority:"P00",note:"private",evidence:"local/path"};
  const data={revision:7,entries:[entry,{id:"old",archived:true}],current:{path:"local/file"}};
  const request=t.mock.method(globalThis,"fetch",async()=>({ok:true,json:async()=>data}));
  const items=poseInputs(await listPoses(session),session.revision);
  assert.equal(request.mock.calls.length,1);
  const [url,req]=request.mock.calls[0].arguments;
  assert.equal(url,"/api/projects/test/poses");
  assert.deepEqual(JSON.parse(req.body),{action:"list",expected_revision:7,data:{}});
  assert.equal(items.length,1);
  assert.equal(items[0].priority,"P00");
  assert.doesNotMatch(JSON.stringify(items),/private|local/);
  assert.throws(()=>poseInputs(data,8),/版本/);
  checkPoses(items,poseInputs(data,7));
  assert.throws(()=>checkPoses(items,[]),/记录变化/);
  entry.blocked=true;
  assert.throws(()=>checkPoses(items,poseInputs(data,7)),/记录变化/);
});

test("export preserves both sides, requested frames and the centre of every historical interval",()=>{
  const row={side:"left",zone:"hip",entries:[],views:[{},{}]};
  const cases=[row,{...row,side:"right"},{...row,entries:["e"]},{...row,entries:["e"]},
    {...row,manual:true},{...row,zone:"knee",views:[]},{...row,zone:"knee"}].map((r,frame)=>({...r,frame}));
  const records=[{id:"e",target:{zone:"hip"},shot:{frame:3}},{id:"unlocated",skip:"待定位"}];
  assert.deepEqual(imagePicks({order:cases.map(c=>c.frame),cases,records}),[0,1,3,4,6]);
});

test("paired review controls exist only once and the read-only viewer serves all required modules",async()=>{
  const load=file=>readFile(new URL(file,import.meta.url),"utf8");
  const [html,view,handler]=await Promise.all([load("../web/index.html"),load("../web/joint_diff_view.js"),load("http_api/handler.py")]);
  for(const [,name] of view.matchAll(/\bel\("(\w*)"\)/g))
    assert.equal(html.split('id="rgDiff'+name+'"').length,2,name);
  for(const name of ["plan","trace","changes","diff_view","diff_sheet"])
    assert.ok(handler.includes('"/joint_'+name+'.js"'));
});

test("candidate evidence adds adverse frames without changing the default image list",()=>{
  const cases=[[],["stronger"],["added","switched"],["absent"]]
    .map(tags=>({tags,side:"left",zone:"hip",entries:[],views:[{},{}]}));
  const report={order:[0,1,2,3],cases,records:[]};
  assert.deepEqual(imagePicks(report),[0]);
  assert.deepEqual(imagePicks(report,diffOptions(["b","--risk-images"]).riskImages),[0,1,2]);
});

test("pinning the source crop is opt-in and limited to explicit frames",()=>{
  assert.throws(()=>diffOptions(["after","--pin-manual"]),/指定复查帧/);
  const target="crouch:left:hip:236";
  assert.equal(diffOptions(["after",target]).options.pinManual,undefined);
  const {options}=diffOptions(["after",target,"--pin-manual"]);
  assert.equal(options.pinManual,true);
  assert.equal(options.manual[0].frame,236);
});
