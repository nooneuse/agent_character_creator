// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import test from "node:test";
import { fields, refinements, lowerArmShare, chestShares, deltaWeight, checkField, preferField, sideRegression, withField } from "../web/body_fields.js";
import { changeState } from "../web/body_plan.js";
import { bodyOptions } from "./body_screen.mjs";

test("trial requests go to one supported region in a single version",async()=>{
  const {options}=await bodyOptions(["--body","--try","lift:leftElbow:190","--focus","grasp:leftElbow:32"]);
  assert.equal(options.trial.frame,190);
  assert.equal(options.focus.length,2);
  for (const a of [["--body","--try","lift:waist:1"],["--body-diff","v","--try","lift:chest:1"],
       ["--body","--try","lift:chest:1","--try","wave:rightElbow:2"]]) await assert.rejects(bodyOptions(a));
});

test("preserve both ends, separate inside contact and outside support",()=>{
  for (const f of fields.elbow) {
    for (const side of [-1,1]) {
      for (const w of [0,1]) assert.equal(lowerArmShare(w,side,0,f),w);
      assert.equal(lowerArmShare(.5,side,-.41,f),.5);
      assert.equal(lowerArmShare(.5,side,.41,f),.5);
    }
    assert.ok(lowerArmShare(.5,-.5,0,f)<.5);
    assert.ok(lowerArmShare(.82,.5,0,f)>.82);
    assert.ok(lowerArmShare(.22,.5,0,f)<.22);
    assert.equal(lowerArmShare(.5,-.1,0,f)>lowerArmShare(.5,-.5,0,f),true);
  }
});

test("chest trial preserves total mass and shoulder influence and fades away at boundaries",()=>{
  const before={hips:.1,chest:.4,upperChest:.4,leftShoulder:.1},p={x:.5,z:.2,h:.42};
  for (const f of fields.chest.flatMap(seed=>[seed,...refinements("chest",seed)])) {
    const apply=(m,b=before)=>chestShares(b,{...p,...m},1,f);
    const after=apply({});
    assert.ok(deltaWeight(before,after)>0);
    assert.ok(Math.abs(Object.values(after).reduce((a,b)=>a+b,0)-1)<1e-7);
    assert.equal(after.leftShoulder,.1);
    assert.ok(Object.keys(after).length<=4);
    assert.deepEqual(apply({x:-.5}),after);
    for (const position of [{z:-.1},{x:1.5},{h:.1},{h:.82}]) assert.equal(apply(position),before);
    assert.equal(chestShares(before,p,0,f),before);
    for (const bad of [{hips:.94,collar:.06},{spine:.75,leftShoulder:.25},
      {spine:.9,rightShoulder:.05,leftShoulder:.05}]) assert.equal(apply({},bad),bad);
  }
});

test("a trace of leg influence on the lower front panel stays locked without pinning the whole vertex",()=>{
  const pos={x:-.2,z:.26,h:.22};
  for (const field of fields.chest) {
    const run=offset=>{
      const before={spine:.58,hips:.42-offset,rightUpperLeg:offset};
      const after=chestShares(before,pos,1,field);
      assert.equal(after.rightUpperLeg,offset);
      assert.ok(Object.keys(after).length<=4);
      assert.ok(Math.abs(Object.values(after).reduce((a,b)=>a+b,0)-1)<1e-7);
      return deltaWeight(before,after);
    };
    assert.ok(run(.00025)>.001);
    assert.equal(run(.005),0);
    assert.equal(run(.35),0);
  }
});

test("relief of a peak cannot outweigh damage elsewhere, one-sided relief or a nearly invisible change",()=>{
  const a={value:.72,level:2,insideMm:18,outsideMm:19};
  const b={value:.97,level:0,insideMm:24,outsideMm:23};
  const target={target:true,mode:"lift",frame:190,region:"leftElbow",before:a,after:b};
  assert.deepEqual(checkField("width",[target]),[]);
  for (const [before,after] of [[a,{...b,level:1}],[b,a],[b,null],[null,b]])
    assert.ok(checkField("width",[target,{before,after}]).length);
  for (const after of [{...b,value:NaN},{...b,insideMm:null},{...b,insideMm:17},{...b,outsideMm:18},{...b,value:.74}])
    assert.ok(checkField("width",[{...target,after}]).length);
  assert.ok(checkField("order",[{...target,after:{value:.47}}]).length);
  assert.ok(checkField("order",[]).length);
});

test("structural guards and risks outrank step size, contact counts do not",()=>{
  const a={within:7,between:3};
  const clean={reasons:[],risks:[],maxStep:.52,contact:[a,a],checks:[]};
  const blocked={...clean,reasons:["新结构风险"],maxStep:.01};
  assert.equal(preferField(blocked,null),false);
  assert.equal(preferField(clean,null),true);
  const warning={...clean,maxStep:.01,risks:[{}]};
  const level={level:1};
  const offset={level:0,restInsideMm:19,insideMm:27,restOutsideMm:23,outsideMm:15};
  for (const after of [level,offset]) {
    const thin={...clean,checks:[{target:true,after}],maxStep:.005};
    assert.equal(preferField(warning,thin),true);
    assert.equal(preferField(thin,warning),false);
  }
  for (const b of [{...a,within:8},{...a,between:4},{within:8,between:4}]) {
    const crossing={...clean,maxStep:.15,contact:[a,b]};
    assert.equal(preferField(clean,crossing),false);
    assert.equal(preferField(crossing,clean),true);
    assert.equal(preferField(crossing,warning),true);
    assert.equal(preferField(blocked,crossing),false);
  }
  assert.equal(preferField({...clean,maxStep:.25},clean),true);
  assert.equal(preferField(clean,clean),false);
});

test("protect the original shot and repeated side losses regardless of sleeve contact",()=>{
  const base={reasons:[],risks:[],checks:[],maxStep:.2,
    contact:[{within:1,between:0},{within:1,between:0}]};
  const arm={level:0,insideMm:22,outsideMm:20,restInsideMm:22,restOutsideMm:20};
  const frame={mode:"grasp",frame:3,before:{level:2},after:{...arm,insideMm:16}};
  const restore={...base,checks:[{target:true,after:arm}],maxStep:.4,
    contact:[base.contact[0],{within:2,between:1}]};
  const trial=extra=>({...base,checks:[...restore.checks,frame,extra]});
  assert.equal(preferField(trial({...frame,physics:true}),restore),true);
  assert.equal(preferField(trial({...frame,pinned:true}),restore),false);
  assert.equal(preferField(trial({...frame,frame:4}),restore),false);
  assert.equal(preferField(trial({...frame,mode:"wave",frame:4}),restore),true);
  const within={...restore,contact:[base.contact[0],{within:3,between:0}]};
  assert.equal(preferField(within,restore),false);
  assert.equal(preferField(restore,within),false);
});

test("a previously healthy pinned elbow cannot trade inside support for outside width",()=>{
  const arm=(insideMm,outsideMm)=>({level:0,value:1,insideMm,outsideMm,restInsideMm:20,restOutsideMm:20});
  const target={mode:"lift",region:"leftElbow",frame:197,target:true,
    before:{...arm(14,14),level:2,value:.7},after:arm(20,20)};
  const watch={...target,frame:190,target:false,pinned:true,before:arm(20,20),after:arm(14,26)};
  const option=(check,maxStep)=>({checks:[target,check],maxStep,risks:[],reasons:[],contact:[{},{}]});
  const healthy={...watch,after:arm(20,20)};
  assert.equal(preferField(option(watch,.30),option(healthy,.31)),false);
  assert.ok(checkField("width",[target,watch]).length);
  const sideIssue=sideRegression(watch.before,watch.after);
  assert.equal(changeState({...watch,kind:"width",delta:"negligible",sideIssue}),"risk");
  assert.deepEqual(checkField("width",[target,healthy]),[]);
  assert.deepEqual(checkField("width",[target,{...watch,before:arm(13,27)}]),[]);
  assert.ok(checkField("width",[target,{...watch,before:null,after:null}]).length);
});

test("CPU trial restores every original attribute reference on success, abort and partial failure",()=>{
  const attr=()=>({array:new Float32Array(4),clone:attr,
    setComponent(i,k,v){this.array[4*i+k]=v;},getComponent(i,k){return this.array[4*i+k];}});
  const make=()=>({attributes:{skinIndex:attr(),skinWeight:attr()},setAttribute(k,v){this.attributes[k]=v;}});
  const geos=[make(),make()], originals=geos.map(g=>({...g.attributes}));
  const sim={tracker:{parts:geos.map((geometry,node)=>({mesh:{geometry,skeleton:{bones:[1,2]}},node,primitive:0}))},
    boneRoles:new Map([[1,"a"],[2,"b"]])};
  const parts=geos.map((_,node)=>({part:{node,primitive:0},edits:[{vertex:0,after:{a:.75,b:.25}}]}));
  function verify() {
    for (const [i,g] of geos.entries()) for (const k in originals[i]) assert.equal(g.attributes[k],originals[i][k]);
  }
  assert.equal(withField(sim,{parts},()=>geos[0].attributes.skinWeight.array[1]),.25);
  verify();
  assert.throws(()=>withField(sim,{parts},()=>{throw Error("abort");}),/abort/);
  verify();
  parts[1].edits[0].after={c:1};
  assert.throws(()=>withField(sim,{parts},()=>{}));
  verify();
});
