// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import test from "node:test";
import { fields, refinements, lowerArmShare, chestShares, deltaWeight, checkField, fieldRecipes, guardChange, sideRegression, withField } from "../web/body_fields.js";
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

test("structural and refinement requests are explicit, scoped to a parent and never ranked",async()=>{
  for (const pattern of ["chest","elbow"]) {
    const initial=fieldRecipes(pattern);
    assert.equal(initial.selected,null);
    assert.equal(initial.rows.length,fields[pattern].length);
    for (const seed of [0,fields[pattern].length-1]) {
      const survey=fieldRecipes(pattern,{seed});
      assert.equal(survey.selected,null);
      assert.deepEqual(survey.rows.slice(0,initial.rows.length),initial.rows);
      const children=survey.rows.slice(initial.rows.length);
      assert.equal(children.length,18);
      assert.ok(children.every((r,i)=>r.parent===seed && r.id===seed+":"+i));
      for (const variant of [String(seed),seed+":0",seed+":17"]) {
        const {rows,selected}=fieldRecipes(pattern,{variant});
        assert.equal(rows[selected].id,variant);
      }
    }
  }
  for (const args of [["--seed","-1"],["--variant","1:18"],["--variant","-1"],["--variant","01"],
    ["--seed","4","--variant","4:3"],["--variant","100"]])
    await assert.rejects(bodyOptions(["--body","--try","lift:chest:2",...args]));
});

test("a previously healthy pinned elbow cannot trade inside support for outside width",()=>{
  const arm=(insideMm,outsideMm)=>({level:0,value:1,insideMm,outsideMm,restInsideMm:20,restOutsideMm:20});
  const target={mode:"lift",region:"leftElbow",frame:197,target:true,
    before:{...arm(14,14),level:2,value:.7},after:arm(20,20)};
  const watch={...target,frame:190,target:false,pinned:true,before:arm(20,20),after:arm(14,26)};
  const healthy={...watch,after:arm(20,20)};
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

test("a second pass leaves the outer elbow and pure endpoints alone",()=>{
  for (const seed of fields.elbow) for (const f of refinements("elbow",seed)) {
    for (const w of [0,.3,.7,1]) assert.equal(lowerArmShare(w,-.1,0,f),lowerArmShare(w,-.1,0,seed));
    for (const w of [0,1]) assert.equal(lowerArmShare(w,.25,0,f),w);
  }
});

function guard(kind,currentMm,level=1,secondary=false) {
  const points=[{part:"3:0",vertex:253},{part:"3:0",vertex:274}];
  if (kind==="gap") points[1].part="9:0";
  return {region:"rightElbow",kind,value:currentMm/4.345,currentMm,level,secondary,points};
}

test("cross-part separation and secondary signals stay reviewable without ranking either pass",()=>{
  for (const [kind,secondary] of [["gap",true],["gap",false],["stretch",true],["squeeze",false]]) {
    const change=guardChange(guard(kind,1,0,secondary),guard(kind,.2,2,secondary));
    const review=kind==="gap" || secondary;
    assert.equal(change.reviewOnly,review);
    assert.equal(change.after.points[1].part,kind==="gap"?"9:0":"3:0");
  }
  assert.equal(guardChange(guard("gap",1),guard("gap",NaN)).reviewOnly,true);
  assert.equal(guardChange(guard("order",1),guard("order",NaN)).reviewOnly,false);
});

test("right elbow F148 compares the same edge to the structural pass, not source warning sets",()=>{
  const source=guard("squeeze",.772), base=guard("squeeze",.564), next=guard("squeeze",.254);
  assert.ok(guardChange(source,next));
  assert.equal(guardChange(source,base),undefined);
  assert.equal(guardChange(base,next),undefined);
  const walk=guardChange(guard("squeeze",1.747,0),guard("squeeze",1.523));
  assert.equal(walk.reviewOnly,false);
});

test("a known warning can worsen on its own branch, but different points cannot be subtracted",()=>{
  for (const [kind,a,b] of [["order",.2,-.1],["order",12.52,11.45],
      ["squeeze",1.2,.4],["stretch",10,11]]) {
    const base=guard(kind,a), next=guard(kind,b);
    const change=guardChange(base,next);
    assert.equal(change.reviewOnly,false);
    for (const moved of [{part:"4:0"},{vertex:555}]) {
      const other=structuredClone(next);
      Object.assign(other.points[0],moved);
      const switched=guardChange(base,other);
      assert.equal(switched.samePoints,false);
      assert.equal(switched.reviewOnly,true);
    }
  }
});
