// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import {join} from "node:path";
import {mkdtemp,readFile,rm,writeFile} from "node:fs/promises";
import {tmpdir} from "node:os";
import {plan,inspect,reserve,record} from "./rig_art.mjs";
import {sha} from "./studio_page.mjs";

const png=Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=","base64");
const extra={mode:"wave",frame:32,region:"rightArm",angle:45,zoom:1,reason:"袖口遮住手腕",focus:"腕口"};
test("six motion targets include fingertips and one continuous chest to waist view",()=>{
  const {shots,extraLimit}=plan();
  assert.equal(extraLimit,2);
  assert.deepEqual(shots.map(s=>[s.key,s.mode,s.frame,s.region,s.angle]),[
    ["shoulder","raise",84,"leftSleeve",14],["elbow","wave",58,"rightElbow",0],
    ["hip","squat",117,"leftHip",122],["knee","crouch",225,"leftLeg",90],
    ["hand","wrist",90,"leftHand",45],["torso","lift",126,"torso",74]
  ]);
  assert.deepEqual(shots.slice(4).map(s=>[s.zoom,s.x,s.y]),[[1.35,.03,.035],[1.54,0,0]]);
  assert.equal(plan({only:["hand"],overrides:{hand:{region:"rightHand"}}}).shots.length,1);
  assert.equal(plan({extraLimit:0}).shots.length,6);
  assert.equal(plan({extraLimit:5,extras:Array.from({length:5},(_,i)=>({...extra,frame:i}))}).shots.length,11);
  for(const config of [{only:["hand","hand"]},{only:["../a"]},{extraLimit:0,extras:[extra]},
    {extraLimit:1.1},{extras:[{...extra,reason:""}]},{extras:[extra,extra,extra]},
    {overrides:{hip:{key:"elbow"}}},{overrides:{hand:{region:"leftLeg"}}},
    {overrides:{torso:{mask:[[0,0],[1023,0],[0,1023]]}}}]) assert.throws(()=>plan(config));
});

async function fixture(t,mask) {
  const dir=await mkdtemp(join(tmpdir(),"motion-"));
  t.after(()=>rm(dir,{recursive:true,force:true}));
  const config={only:["torso"],overrides:{torso:mask?{mask}: {}}};
  const images={};
  for(const k of ["color","native","rigid",...(mask?["masked"]:[])]) {
    await writeFile(join(dir,"torso-"+k+".png"),png);
    images[k]=sha(png);
  }
  const rows=[{shot:plan(config).shots[0],images,guide:{bone:"chest"}}];
  await writeFile(join(dir,"source.json"),JSON.stringify({schema:1,config,rows}));
  return dir;
}

test("chest guidance stays local and the optional small mask consumes the same slot",async t=>{
  for(const mask of [undefined,[[10,20],[60,30],[25,35]]]) {
    const dir=await fixture(t,mask);
    const r=await reserve(dir,"torso");
    assert.deepEqual(r.inputs,[mask?"torso-masked.png":"torso-color.png","torso-rigid.png"]);
    assert.match(r.prompt,/胸廓.*勿照搬刚性腹部/);
    await assert.rejects(reserve(dir,"torso"),/已用/);
    assert.equal((await inspect(dir)).slots[0].state,"reserved");
    await assert.rejects(record(dir,"torso",join(dir,"source.json")),/PNG/);
    await record(dir,"torso",join(dir,"torso-color.png"));
    await assert.rejects(record(dir,"torso",join(dir,"torso-color.png")),/不得覆盖/);
    assert.equal((await inspect(dir)).slots[0].target,sha(png));
    await writeFile(join(dir,"torso-target.png"),Buffer.concat([png,png]));
    await assert.rejects(inspect(dir),/回执/);
  }
});

test("concurrent requests cannot reserve the same shot twice and drift invalidates the inputs",async t=>{
  const dir=await fixture(t);
  const result=await Promise.allSettled([reserve(dir,"torso"),reserve(dir,"torso")]);
  assert.equal(result.filter(r=>r.status==="fulfilled").length,1);
  const source=join(dir,"source.json");
  const old=JSON.parse(await readFile(source));
  await writeFile(source,JSON.stringify({...old,model:"new"}));
  await assert.rejects(inspect(dir),/预约/);
  await writeFile(source,JSON.stringify(old));
  await writeFile(join(dir,"torso-rigid.png"),"other");
  await assert.rejects(inspect(dir),/底图已变/);
});
