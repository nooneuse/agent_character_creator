// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { transfers } from "../web/weight_plan.js";
import { controls, prepareTransfers, transferPatch } from "../web/weight_patch.js";
import { renderRig, trialOptions } from "./rig_views.mjs";

function fixture() {
  const bones=["A","B","C"].map(name=>({name})), roles=["leftUpperLeg","hips","spine"];
  const values=[.75,.25,0,0, .7,.25,.05,0, .995,.005,0,0, .6,.4,0,0, 1,0,0,0, .6,.4,0,0];
  const skinWeight={array:Float32Array.from(values),itemSize:4,clone(){return {...this,array:this.array.slice()}}};
  const attributes={position:{count:6},skinIndex:{itemSize:4,getComponent:(_,i)=>i},skinWeight};
  const geometry={attributes};
  const part={id:"3:0",nodeName:"test",node:3,mesh:{geometry,isSkinnedMesh:true,skeleton:{bones}}};
  const vertices=[0,1,2,3,4,5].map(vertex=>({
    id:part.id,vertex,bindM:[vertex*.005,0,0],restM:[vertex*.005,.2,0],
    weights:roles.map((role,i)=>({role,bone:bones[i].name,value:skinWeight.array[4*vertex+i]})).filter(w=>w.value)
  }));
  const p={primary:true,issue:"support",limits:[],part:part.id,
    experiment:{seeds:[0,1],context:[2,4],boundary:[3,5],transfers:[{roles:roles.slice(0,2),maxSymmetricFraction:.25}]}};
  const sim={tracker:{parts:[part],bindPoint:(_,i)=>({toArray:()=>vertices[i].bindM}),
    position:({vertex})=>({toArray:()=>vertices[vertex].restM})},
    boneRoles:new Map(bones.map((b,i)=>[b,roles[i]]))};
  const s={vertices};
  return {s,p,sim,part,skinWeight,prepare:()=>prepareTransfers(sim,s,p,300)};
}

test("symmetric transfers only change existing slots, taper on ring one and keep the boundary frozen",async()=>{
  const {prepare,skinWeight}=fixture(), old=skinWeight.array.slice(), prep=prepare();
  assert.deepEqual(prep.patch.edits.map(q=>q.vertex),[0,1,2]);
  assert.ok(prep.patch.edits[2].fraction<.005);
  const rows=await controls(prep,async sim=>{
    const a=sim.tracker.parts[0].mesh.geometry.attributes.skinWeight.array;
    assert.notEqual(a.buffer,old.buffer);
    for(let i=0;i<a.length;i+=4) {
      assert.ok(Math.abs(a[i]+a[i+1]-old[i]-old[i+1])<1e-6);
      assert.deepEqual(a.slice(i+2,i+4),old.slice(i+2,i+4));
    }
    assert.deepEqual(a.slice(12),old.slice(12));
    assert.deepEqual(skinWeight.array,old);
    return {frames:[a[0]]};
  },new AbortController().signal);
  assert.deepEqual(rows.map(q=>q.frames[0].toFixed(2)),["0.75","0.73","0.77","0.75"]);
  assert.deepEqual(skinWeight.array,old);
});

test("include off-patch and same-primitive splits, skip unreferenced vertices, reject shared weights",()=>{
  for(const key of ["bindM","restM"]) {
    const f=fixture();
    f.s.vertices[5][key]=f.s.vertices[2][key];
    assert.deepEqual(f.prepare().blocked,["split"]);
    f.part.mesh.geometry.index={count:3,getX:i=>i};
    assert.ok(f.prepare().patch);
  }
  const f=fixture();
  f.sim.tracker.parts.push({...f.part,id:"3:1"});
  assert.deepEqual(f.prepare().blocked,["shared"]);
});

test("unsafe or stale rows do not become experiments",async()=>{
  for(const change of [
    f=>f.s.vertices[1].weights[0].value=.5,
    f=>f.skinWeight.normalized=true,
    f=>f.skinWeight.array[0]=NaN,
    f=>f.p.limits.push("clipped"),
    f=>f.p.experiment.transfers[0].maxSymmetricFraction=.00001,
    f=>f.part.mesh.geometry.attributes.weights_1={},
    f=>f.part.nodeName=null
  ]) {
    const f=fixture(); change(f);
    assert.ok(f.prepare().blocked);
  }
  assert.ok(transferPatch({},null,300).blocked);
  await assert.rejects(renderRig(["model","new","--weight-trial"]),/指定动作/);
  await assert.rejects(renderRig(["model","new","--weight-trial","raise:left:elbow:NaN"]),/关节取景/);
});

test("cancelled, failed and non-reproducible runs cannot report a result or touch source weights",async()=>{
  const {prepare,skinWeight}=fixture(), initial=skinWeight.array.slice();
  for(const reason of ["abort","error","drift"]) {
    const token=new AbortController();
    await assert.rejects(controls(prepare(),async (copy,name)=>{
      if(name==="positive") {
        copy.tracker.parts[0].mesh.geometry.attributes.skinWeight.array.fill(0);
        if(reason==="abort") token.abort();
        if(reason==="error") throw Error("intentional");
      }
      return {frames:[name==="restore"?2:1]};
    },token.signal),/abort|intentional|还原/i);
    assert.deepEqual(initial,skinWeight.array);
  }
});

test("a smaller upper limit restarts both directions and cannot enlarge the two-point budget",async()=>{
  const {s,p,sim}=fixture();
  const limited=prepareTransfers(sim,s,p,300,.005);
  assert.equal(limited.patch.edits[0].fraction,.005);
  assert.ok(limited.patch.edits[2].fraction<.005);
  assert.equal(prepareTransfers(sim,s,p,300).patch.edits[0].fraction,.02);
  for(const limit of [0,.0001,.0201,Infinity,NaN]) {
    assert.throws(()=>prepareTransfers(sim,s,p,300,limit),/上限/);
    await assert.rejects(renderRig(["a","new","--weight-trial","--max-step-pp",String(limit*100),"crouch:left:hip:1"]),/上限/);
  }
});

test("the second falloff stays inside the same footprint and respects the reserve in either direction",()=>{
  const {s,p,sim,skinWeight}=fixture();
  const old=skinWeight.array.slice();
  const uniform=prepareTransfers(sim,s,p,300,.02,[1,1]);
  const wide=prepareTransfers(sim,s,p,300,.02,[1,-1],true);
  assert.deepEqual(wide.patch.edits.map(r=>r.id),uniform.patch.edits.map(r=>r.id));
  const a=wide.fork(1).tracker.parts[0].mesh.geometry.attributes.skinWeight.array;
  assert.ok(a[0]>old[0] && a[4]<old[4] && a[8]<old[8]);
  assert.ok(Math.abs(wide.patch.edits[2].fraction)<=old[9]/2);
  assert.deepEqual(old,skinWeight.array);
});

test("explicit measured point and ordered roles are independent of alert and maximum room",()=>{
  const {s,p}=fixture();
  Object.assign(p,{primary:false,issue:null,focus:false,warnings:["inner"]});
  s.vertices[0].weights.push({role:"spine",value:.01});
  s.vertices[0].weights[0].value-=.01;
  p.experiment.transfers.push({roles:["hips","spine"],maxSymmetricFraction:.01});
  const args=["--pose-pair","--point","4","--partner-point","0","--bones","spine","hips",
    "--max-step-pp","1","crouch:right:hip:236"];
  const {site,limit}=trialOptions(args,true);
  assert.deepEqual(args,["--pose-pair","crouch:right:hip:236"]);
  assert.deepEqual(site,{point:4,partnerPoint:0,bones:["spine","hips"]});
  const patch=transferPatch(s,p,300,limit,undefined,false,site);
  assert.equal(patch.step,.005);
  assert.deepEqual(patch.roles,["spine","hips"]);
  assert.deepEqual(patch.edits.map(t=>t.id),[0,1]);
  assert.deepEqual(transferPatch(s,p,300,.02,null,false,{bones:["chest","hips"]}).blocked,["pair"]);
  for(const options of [["--bones","hips","hips"],["--point","-1"],["--point","1","--point","2"],
                       ["--partner-point","2"],["--point","0.5"]])
    assert.throws(()=>trialOptions(["--weight-trial",...options],false));
});

test("a survey has no edit and an execution request has no implicit point, pair or sign",()=>{
  const site=["--point","7","--bones","hips","spine"];
  const survey=trialOptions(["--weight-trial",...site],false);
  assert.equal(survey.sign,undefined);
  assert.equal(survey.request,undefined);
  for(const [name,sign] of [["positive",1],["negative",-1]]) {
    const r=trialOptions(["--weight-trial",...site,"--direction",name],false);
    assert.equal(r.sign,sign);
    assert.deepEqual(r.site,survey.site);
  }
  const pair=["--pose-pair",...site,"--mix","-.125",".45"];
  const explicit=trialOptions([...pair,"--partner-point","0"],true);
  assert.deepEqual(explicit.request,{mix:[-.125,.45],wide:false});
  assert.equal(explicit.site.partnerPoint,0);
  for(const args of [pair,["--weight-trial","--direction","positive"],
      ["--weight-trial","--point","0","--direction","positive"],
      ["--weight-trial",...site,"--direction","auto"],["--pose-search",...site,"--wide"],
      ["--pose-search",...site,"--mix","0","0"],["--pose-search",...site,"--mix","1.2","-1"],
      ["--pose-search","--bones","hips","spine","--mix","1","0"]])
    assert.throws(()=>trialOptions(args,args[0]==="--pose-pair"));
});

test("summarise signed transfers by actual changed vertices in both controls",()=>{
  for(const mix of [[1,1],[-1,-1],[1,-1],[1,0]]) {
    const {sim,s,p,skinWeight}=fixture();
    const prepared=prepareTransfers(sim,s,p,300,.02,mix);
    for(const sign of [-1,1]) {
      const actual=prepared.fork(sign).tracker.parts[0].mesh.geometry.attributes.skinWeight.array;
      const before=skinWeight.array;
      const expected=[];
      for(const [src,dst] of [[1,0],[0,1]]) {
        let vertices=0;
        for(let i=0;i<before.length;i+=4) {
          if(actual[i+src]<before[i+src] && actual[i+dst]>before[i+dst]) vertices++;
        }
        const [from,to]=[src,dst].map(i=>prepared.patch.roles[i]);
        if(vertices) expected.push({from,to,vertices});
      }
      assert.deepEqual(transfers(prepared.patch,sign),expected);
    }
  }
});
