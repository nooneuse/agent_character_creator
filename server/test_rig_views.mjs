// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtemp,readFile,writeFile,rm,readdir } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { bendSample, squatPhases, poseSheets } from "../web/rig_poses.js";
import { renderRig } from "./rig_views.mjs";
import { scenarios } from "../web/skirt_motion.js";

function sample(amount) {
  return [{hip:95*amount,knee:120*amount},{hip:90*amount,knee:100*amount}];
}
function cycle(start,low,high,end) {
  return Array.from({length:300},(_,i)=>sample(Math.max(0,Math.min(1,(i-start)/(low-start),(end-i)/(end-high)))));
}

test("bilateral angles follow the actual trunk and knees independent of model size and position",()=>{
  const bones = {hips:[0,1,0],spine:[0,2,0],
    leftUpperLeg:[1,1,0],leftLowerLeg:[1,1,1],leftFoot:[1,0,1],
    rightUpperLeg:[-1,1,0],rightLowerLeg:[-1,0,0],rightFoot:[-1,-1,0]};
  const result = bendSample(name=>bones[name].map(x=>4*x+7));
  assert.deepEqual(result,[{hip:90,knee:90},{hip:0,knee:0}]);
  assert.throws(()=>bendSample(()=>[1,1,1]),/骨段/);
});

test("phase selection moves with the action, includes late hold and rejects incomplete motion",()=>{
  const a = squatPhases(cycle(10,110,150,270)), b = squatPhases(cycle(30,90,130,210));
  assert.equal(a.down[2],60);
  assert.equal(a.up[2],210);
  assert.equal(b.up[2],170);
  assert.ok(a.hold<a.late && a.late<a.last);
  assert.throws(()=>squatPhases(Array.from({length:300},()=>sample(0))),/无法辨认下蹲与起身/);
  assert.throws(()=>squatPhases(cycle(1,100,150,200).slice(0,130)),/无法辨认下蹲与起身/);
  assert.throws(()=>squatPhases([sample(0),sample(1),sample(0)]),/不完整/);
});

const phase = squatPhases(cycle(10,110,150,270));
const pages = poseSheets(phase);
const all = pages.flatMap(p=>p.cells);
const byId = id => pages.find(p=>p.id===id).cells;

test("full outfit first, both sides, contact layers, physics and temporal evidence stay distinct",()=>{
  assert.equal(pages[0].id,"body");
  assert.ok(pages[0].cells.every(c=>c.layer==="studio" && c.shot.region==="whole"));
  assert.equal(new Set(pages.map(p=>p.id)).size,15);
  for (const side of ["left","right"]) {
    for (const part of ["Elbow","Hand","Sleeve","Leg","Foot","Hip"])
      assert.ok(all.some(c=>c.shot.region===side+part));
    const cells = byId(side);
    assert.deepEqual(cells.filter(c=>c.priority==="P1").map(c=>c.shot.frame),
      [...phase.down,...phase.up].filter((_,i)=>i!==2 && i!==7));
    for (const f of [0,phase.down[2],phase.hold,phase.late,phase.up[2],phase.end])
      assert.ok(cells.some(c=>c.shot.frame===f && c.priority==="P0"));
    assert.deepEqual(byId(side+"-strip").map(c=>c.shot.frame),
      [phase.late,phase.up[2],phase.up[4]].flatMap(f=>Array.from({length:7},(_,i)=>f+i-3)));
    assert.deepEqual(byId("sleeve").filter(c=>c.shot.region===side+"Sleeve").slice(0,3).map(c=>c.layer),
      ["studio","base","clay"]);
  }
  const contact = byId("contact");
  for (let i=0;i<contact.length;i+=4) {
    assert.deepEqual(contact.slice(i,i+4).map(c=>c.layer),["studio","clay","ink","studio"]);
    for (let j=0;j<4;j++) assert.deepEqual(contact[i+j].shot,{...contact[i].shot,physics:j===3});
  }
  for (const mode of ["quickLook","drag","brake","stop"]) {
    const group = byId("motion").filter(c=>c.shot.mode===mode);
    const frames = value=>group.filter(c=>c.shot.physics===value).map(c=>c.shot.frame);
    assert.deepEqual(frames(true),frames(false));
    assert.ok(frames(true).length);
  }
});

test("all shots are accepted by the pose library and reachable in Studio, without ID collisions",async()=>{
  const html = await readFile(new URL("../web/index.html",import.meta.url),"utf8");
  const ids = [...html.matchAll(/\bid="(rg\w+)"/g)].map(m=>m[1]);
  assert.equal(new Set(ids).size,ids.length);
  assert.ok(ids.includes("rgPoseBook") && ids.includes("rgAtlas"));
  const regions = html.split('id="rgRegion"')[1].split("</select>")[0];
  for (const {shot} of all) {
    assert.ok(regions.includes('value="'+shot.region+'"'));
    assert.ok(shot.start<=shot.frame && shot.frame<=shot.end && shot.end<=scenarios[shot.mode][1]);
  }
  execFileSync("python3",["-c", "import json,sys; from server.services.poses import _shot; [ _shot(row['shot']) for row in json.load(sys.stdin)]"],
    {input:JSON.stringify(all),cwd:new URL("../",import.meta.url)});
});

test("invalid input leaves existing files untouched",async t=>{
  const dir = await mkdtemp(join(tmpdir(),"rig-views-"));
  t.after(()=>rm(dir,{recursive:true,force:true}));
  const path = join(dir,"test.vrm");
  await writeFile(path,"invalid");
  await assert.rejects(renderRig([path,dir]),/VRM 1.0/);
  assert.deepEqual(await readdir(dir),["test.vrm"]);
});
