// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { pairJobs, pairPlan, referenceFrames } from "../web/joint_plan.js";
import { parseJoint } from "../web/joint_checks.js";
import { poseSheets } from "../web/rig_poses.js";

const phases={down:[49,60,63,68,79],up:[221,232,237,240,251],first:85,last:215,peak:112,hold:150,late:183,end:299};
const plans=[phases,{...phases,peak:118,late:187}].map(p=>({fps:60,sheets:poseSheets(p)}));
const report=(peak,side="right")=>({mode:"crouch",fps:60,physics:false,phases,
  tracks:[{side,zone:"hip",angle:-135,events:[{start:peak,end:peak,peak,metric:"fold"}]}]});
const record={area:"右髋",kind:"worse",source:"user",priority:"P00",id:"known",reference:null,
  shot:{mode:"crouch",start:232,end:237,frame:236,region:"hips",physics:true,angle:-135}};
const scans={crouch:["hip","knee"],raise:["shoulder"],pickup:["elbow"]};

test("union preserves old-only and new-only peaks, strips, independent extrema and all held frames",()=>{
  const plan=pairPlan(plans,scans,{manual:[parseJoint("crouch:right:hip:236")],entries:[record]});
  const {rows,jobs}=pairJobs([report(65),report(83)],plan,scans.crouch);
  assert.equal(plan.modes.length,10);
  const find=(f,side="right")=>rows.findIndex(c=>c.frame===f && c.side===side && c.zone==="hip");
  assert.deepEqual(rows[find(65)].selected,[true,false]);
  assert.deepEqual(rows[find(83)].selected,[false,true]);
  assert.deepEqual(rows[find(118)].selected,[false,true]);
  assert.deepEqual(rows[find(112)].selected,[true,false]);
  assert.equal(rows[find(236)].manual,true);
  for(const list of jobs) assert.equal(list[find(236)].manual,true);
  for(let f=232;f<=237;f++) {
    assert.deepEqual(rows[find(f)].entries,["known"]);
    assert.equal(rows[find(f)].priority,"P00");
    assert.notEqual(rows[find(f,"left")]?.priority,"P00");
  }
  assert.equal(rows[find(236,"left")].priority,"P0");
  assert.equal(jobs[0][find(236)].priority,"P0");
  assert.deepEqual(jobs[1][find(65)].sources,["supplement"]);
  assert.equal(jobs[0][find(65)].events.length,1);
  assert.deepEqual(jobs[1][find(65)].events,[]);
  const keys=cases=>cases.map(c=>[c.zone,c.side,c.frame].join("/"));
  assert.equal(new Set(keys(rows)).size,rows.length);
  for(const list of jobs) assert.deepEqual(keys(list),keys(rows));
});

test("history covers both sides, warns about camera guesses, and never silently replays stale or unlocated notes",()=>{
  const entries=[{...record,area:"双膝"},{...record,area:"衣身",shot:{...record.shot,region:"leftSleeve"}},
    {...record,area:"左腋下",blocked:true,reference:"blocked"},{...record,motion_stale:true},
    {...record,kind:"pending",shot:null},{...record,area:"手腕"},{...record,archived:true},
    {...record,shot:{...record.shot,mode:"raise"}},{...record,shot:{...record.shot,end:301}}];
  const {frames,records}=referenceFrames(entries,"crouch");
  assert.equal(records.length,8);
  assert.equal(frames.filter(f=>f.zone==="knee").length,12);
  assert.ok(frames.filter(f=>f.zone==="shoulder").every(f=>f.side==="left"));
  assert.ok(records[1].target.byCamera);
  assert.equal(records[2].reference,null);
  assert.equal(records[0].shot.physics,true);
  assert.deepEqual(records.slice(3).map(r=>r.skip),["动作库变化，需重新定位","待定位","部位待核对","本次未选该动作","无法复现动作或帧段"]);
});

test("recognise anatomical aliases and preserve explicit and bilateral sides across a history interval",()=>{
  for(const [area,zone,sides] of [
    ["左侧髋部","hip",["left"]],["左髋关节","hip",["left"]],["右髋上缘","hip",["right"]],
    ["左侧膝窝","knee",["left"]],["双侧膝盖","knee",["left","right"]],
    ["左右肩关节","shoulder",["left","right"]],["肘关节外侧","elbow",["left","right"]]
  ]) {
    const {records,frames}=referenceFrames([{...record,area}]);
    assert.deepEqual(records[0].target,{zone,sides},area);
    assert.equal(frames.length,6*sides.length);
    assert.ok(frames.every(f=>f.priority==="P00" && sides.includes(f.side) && f.zone===zone));
  }
});

test("local camera cannot reassign a conflicting P00 or guess over an unresolved side",()=>{
  const shot={...record.shot,region:"rightLeg"};
  const entries=["左侧髋部","左髋关节","右髋上缘","左膝","右膝后方","手腕","髋膝交界"]
    .map((area,i)=>({...record,area,id:String(i),shot}));
  const plan=pairPlan(plans,scans,{entries});
  assert.deepEqual(plan.extra,[]);
  assert.ok(plan.records.every(r=>r.skip && r.priority==="P00" && !r.target));
  assert.match(plan.records[0].skip,/冲突/);
  const cross=referenceFrames([{...record,area:"左肩",shot:{...shot,region:"rightArm"}}]);
  assert.match(cross.records[0].skip,/冲突/);
  const {rows}=pairJobs([report(236),report(236)],plan,scans.crouch);
  assert.ok(rows.every(c=>!c.entries.length && c.priority!=="P00"));
  const {frames}=referenceFrames([{...record,area:"双侧膝盖",shot}]);
  assert.deepEqual([...new Set(frames.map(f=>f.side))],["left","right"]);
});

test("an explicit probe adds a frame without manufacturing standalone peaks in a supplemental zone",()=>{
  const plan=pairPlan(plans,scans,{manual:[parseJoint("crouch:right:elbow:110")]});
  const r=report(248);
  r.tracks.push({...r.tracks[0],zone:"elbow"});
  const {rows}=pairJobs([r,r],plan,scans.crouch);
  assert.deepEqual(rows.filter(c=>c.zone==="elbow").map(c=>[c.frame,c.selected]),[[110,[false,false]]]);
  assert.throws(()=>pairPlan(plans,scans,{mode:"raise",manual:plan.extra}),/不一致/);
  assert.throws(()=>pairPlan(plans,scans,{mode:"__proto__"}),/动作/);
  for(const change of [{physics:true},{fps:30},{mode:"raise"}])
    assert.throws(()=>pairJobs([r,{...r,...change}],plan,scans.crouch),/不一致/);
});

test("retain every standalone peak in landmark zones even outside the three overview scans",()=>{
  const plan=pairPlan(plans,scans,{manual:[parseJoint("run:left:shoulder:61")]});
  const run=(peak)=>({...report(peak),mode:"run",tracks:[
    {...report(peak).tracks[0],zone:"knee"},{...report(peak).tracks[0],zone:"shoulder"}]});
  const {rows}=pairJobs([run(12),run(15)],plan,[]);
  for(const [frame,sel] of [[12,[true,false]],[15,[false,true]]])
    assert.deepEqual(rows.find(c=>c.frame===frame && c.zone==="knee" && c.side==="right").selected,sel);
  assert.deepEqual(rows.filter(c=>c.zone==="shoulder").map(c=>c.frame),[61]);
});
