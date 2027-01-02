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

test("a recorded image survives interruption before its receipt without another generation",async t=>{
  const dir=await fixture(t);
  await reserve(dir,"torso");
  const path=join(dir,"torso-target.png");
  await writeFile(path,png);
  assert.equal((await inspect(dir)).slots[0].state,"pendingReceipt");
  await assert.rejects(reserve(dir,"torso"),/已用/);
  const other=join(dir,"different.png");
  await writeFile(other,Buffer.concat([png,png]));
  await assert.rejects(record(dir,"torso",other),/不符/);
  assert.deepEqual(await readFile(path),png);
  await record(dir,"torso",path);
  assert.equal((await inspect(dir)).slots[0].state,"recorded");
});

test("wrist instructions match the motion frame, including previously captured views",async t=>{
  const dir=await fixture(t);
  const config={only:["hand"]};
  const shot=plan(config).shots[0];
  assert.match(shot.focus,/伸腕/);
  assert.match(plan({...config,overrides:{hand:{frame:60}}}).shots[0].focus,/屈腕/);
  shot.focus=shot.focus.replace("伸腕","屈腕");
  const images={native:sha(png),color:sha(png)};
  for(const k of Object.keys(images)) await writeFile(join(dir,"hand-"+k+".png"),png);
  await writeFile(join(dir,"source.json"),JSON.stringify({schema:1,config,rows:[{shot,images}]}));
  assert.match((await reserve(dir,"hand")).prompt,/伸腕/);
});

test("workspace reservations read the current cap and the repair baseline, including zero",async t=>{
  const {mkdir}=await import("node:fs/promises");
  const owner=join(await fixture(t),".rework","test");
  const dir=join(owner,"scratch","motion-in");
  await mkdir(dir,{recursive:true});
  const config={only:[],extras:[extra,{...extra,frame:34}]};
  const images={color:sha(png),native:sha(png)};
  const rows=plan(config).shots.map(shot=>({shot,images}));
  for(const {shot} of rows) for(const k of Object.keys(images))
    await writeFile(join(dir,shot.key+"-"+k+".png"),png);
  await writeFile(join(dir,"source.json"),JSON.stringify({schema:1,model:"base",config,rows}));
  const snap=id=>({files:{"exports/avatar_preview.vrm":id}});
  const set=(extraLimit,base="base")=>writeFile(join(owner,"task.json"),JSON.stringify({
    task:{origin:snap("other"),repair:snap(base),review:{rigArt:{extraLimit}}}
  }));
  await set(2,"incorrect");
  await assert.rejects(reserve(dir,"extra1"),/改前/);
  await set(0);
  assert.equal((await inspect(dir)).extraLimit,0);
  await assert.rejects(reserve(dir,"extra1"),/上限/);
  await set(1);
  await reserve(dir,"extra1");
  await assert.rejects(reserve(dir,"extra2"),/上限/);
  await set(2);
  await reserve(dir,"extra2");
});
