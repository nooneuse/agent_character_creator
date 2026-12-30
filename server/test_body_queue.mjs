// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import test from "node:test";
import { coverageText, reviewRows } from "../web/body_queue.js";

const job={mode:"lift",id:"lift",physics:false};
function version(arm,torso) {
  const track=(region,kind,value)=>({region,kind,events:value==null?[]:[
    {start:5,end:10,peak:{frame:7,level:2,value}},
    {start:22,end:24,peak:{frame:23,level:1,value}}]});
  return {job,tracks:[track("leftElbow","width",arm),track("chest","order",torso)]};
}

test("keep the correct source for new, persistent and resolved cues and expose exact frames",()=>{
  const versions=[version(.64,-.1),version(null,-.2)];
  const results=[{job,versions,comparison:{entries:[
    {kind:"order",region:"chest",frame:7,state:"risk"},{kind:"width",region:"leftElbow",frame:7,state:"replay"}]}}];
  const first=reviewRows(results,[],"first");
  assert.equal(first.length,2);
  assert.equal(first[0].model,0);
  assert.equal(first[1].both,true);
  assert.equal(reviewRows(results,[],"risk")[0].region,"chest");
  assert.deepEqual(reviewRows(results,[],"all","leftElbow").map(x=>x.frame),[7,23]);
  assert.equal(reviewRows(results,[],"all","rightElbow").length,0);
  const shot={mode:"lift",frame:9,physics:true,angle:78};
  const [row]=reviewRows(results,[{regions:["chest"],shot}],"history");
  assert.equal(row.clip,shot);
  assert.equal(row.physics,true);
});

test("preserve phase windows and list missing regions and incomplete runs",()=>{
  const posture={mode:"crouch",outcome:"urgent",flags:["loss"],region:"rightHip",priority:"P0"};
  const rows=[{...posture,phase:"蹲底",frame:85},{...posture,phase:"蹲底",frame:100},
    {...posture,phase:"起身半程",frame:230}];
  const results=[{job:{mode:"crouch",id:"crouch"},versions:[{postures:{rows},tracks:[]}]}];
  assert.deepEqual(reviewRows(results,[],"first").map(r=>r.frame),[85,230]);
  assert.equal(reviewRows(results,[],"points").length,3);
  const text=coverageText({models:[{sha:"a",coverage:{head:{}},ignored:[],missing:["缺少头部"]}],
    counts:[{}],missing:["动作缺失"],excluded:["run"],jobs:[job],reports:[],history:[]});
  assert.match(text,/缺少头部/);
  assert.match(text,/还有 1/);
  assert.match(text,/run/);
});

test("surface a stretched neighbour even without a new intersection",()=>{
  const [row]=reviewRows([{job,versions:[],contact:[{region:"chest",frame:22,
    more:false,stretch:{count:1,worst:{gainMm:7.07}}}]}],[],"risk");
  assert.equal(row.kind,"transition");
  assert.equal(row.level,2);
  assert.match(row.check,/7.1 mm/);
});

test("the same gap frame in two versions keeps each file's own vertices",()=>{
  const versions=["A","B"].map(part=>({job,tracks:[{region:"head",kind:"gap",events:[
    {start:2,end:3,peak:{frame:3,level:2,value:1,points:[{part,vertex:3},{part:"anchor",vertex:0}]}}
  ]}]}));
  const rows=reviewRows([{job,versions}],[],"first");
  assert.equal(rows.length,2);
  assert.deepEqual(rows.map(r=>[r.model,r.points[0].part]),[[0,"A"],[1,"B"]]);
});
