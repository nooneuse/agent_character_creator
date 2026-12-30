// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { transferPatch } from "../web/weight_patch.js";
import { weightPlan, fixedNotch } from "../web/weight_plan.js";

function fixture(direction=1) {
  const roles=["leftUpperLeg","hips"],scaleMm=300;
  const p={primary:true,focus:true,issue:"support",part:"4:0",view:0,index:0,metric:"drop",limits:[],
    experiment:{seeds:[0,1],context:[],boundary:[],transfers:[{roles,maxSymmetricFraction:.2}]}};
  const vertices=[0,1].map(vertex=>({vertex,bindM:[0,vertex/100,0],
    weights:roles.map((role,i)=>({role,value:i?.2:.8}))}));
  const protocol={controls:["baseline","negative","positive","restore"]};
  const controls=protocol.controls.map((name,i)=>{
    const sign=[0,-1,1,0][i];
    const frames=[0,1,2,3].map(frame=>{
      const views=[135,110].map(angle=>{
        const depth=8-direction*2*sign;
        return {angle,shot:{mode:"crouch",angle,frame,physics:false},mmPerPixel:1,
          metrics:{drop:depth},separate:false,
          fixed:[{fromBaselineMm:depth,visibility:"visible"}],
          envelope:[{part:p.part,edge:[0,1],bindM:[0,0,0],visibility:"visible"}]};
      });
      return {frame,side:"left",zone:"hip",priority:frame===3?"P2":"P0",
        views,contact:"near",flags:[],ratios:[1,1]};
    });
    return {name,sign,frames};
  });
  const source={side:"left",zone:"hip",frame:1,physics:false,mode:"crouch",
    shots:controls[0].frames[1].views.map(v=>v.shot)};
  const structure={points:[p],source,protocol,poses:[null,0,1,2,3].map(frame=>({frame})),
    vertices,parts:{[p.part]:{name:"thigh"}}};
  return {structure,scaleMm,weightTrial:{point:0,restored:true,source:structuredClone(source),controls,
    patch:transferPatch(structure,p,scaleMm)}};
}

test("follow a moved, uneven chord in either limb axis without extrapolating through a reversal",()=>{
  const pts=world=>world.map(worldM=>({worldM}));
  const leg=pts([[0,0,.01],[0,.01,.01],[0,.04,.02]]);
  assert.equal(fixedNotch(leg,90,"left","hip"),2.5);
  assert.equal(fixedNotch(leg,90,"right","knee"),-2.5);
  assert.equal(fixedNotch(leg.toReversed(),90,"left","hip"),null);
  assert.equal(fixedNotch(pts([[0,0,0],[.01,-.003,0],[.02,0,0]]),0,"left","shoulder"),3);
  assert.equal(fixedNotch([{},...leg.slice(1)],90,"left","hip"),null);
});

test("both trial directions require local bind positions even on a shared or identical edge",()=>{
  for(const control of [1,2]) for(const edge of [[0,1],[1,2]]) {
    const c=fixture(),point=c.weightTrial.controls[control].frames[1].views[0].envelope[0];
    point.edge=edge;
    point.bindM=[.006,0,0];
    assert.deepEqual(weightPlan(c).responses[1].reasons,[]);
    point.bindM=[.0061,0,0];
    const plan=weightPlan(c);
    assert.ok(plan.responses[control-1].reasons.includes("support") && !plan.proposal);
    delete point.bindM;
    assert.equal(weightPlan(c).status,"review");
  }
});

test("neither adjacent frame may hide a changed or worsening support behind the other one",()=>{
  for(const f of [0,2]) for(const change of [
    v=>v.fixed[0].visibility="blocked", v=>v.envelope[0].edge=[7,8],
    v=>v.envelope[0].bindM=[0,.011,0], v=>v.separate=true,
    v=>v.metrics.drop=12, v=>v.metrics.drop=null, v=>v.fixed[0].fromBaselineMm=-1,
  ]) {
    const c=fixture();
    change(c.weightTrial.controls[2].frames[f].views[0]);
    const plan=weightPlan(c);
    assert.ok(plan.responses[1].reasons.includes("neighbours") && !plan.proposal);
  }
});

test("compare each neighbour to the original region and accept a single real neighbour at clip boundaries",()=>{
  for(const f of [0,3]) {
    const c=fixture(),t=c.weightTrial;
    const shots=t.controls[0].frames[f].views.map(v=>v.shot);
    c.structure.source=t.source={...t.source,frame:f,shots};
    assert.deepEqual(weightPlan(c).responses[1].reasons,[]);
    // All controls agree locally, but the neighbouring peak is elsewhere.
    for(const row of t.controls) row.frames[f===0?1:2].views[0].envelope[0].bindM=[.05,0,0];
    const plan=weightPlan(c);
    assert.ok(plan.responses[1].reasons.includes("neighbours") && !plan.proposal);
  }
});

test("both signs are possible and a proposal preserves the exact tested deltas and original influences",()=>{
  for(const sign of [-1,1]) {
    const c=fixture(sign),survey=weightPlan(c),plan=weightPlan(c,sign);
    assert.equal(survey.status,"review");
    assert.deepEqual(survey.responses.map(q=>q.sign),[-1,1]);
    // A new advisory winner is a protocol change even under a different name.
    assert.deepEqual(Object.keys(survey).sort(),
      ["basis","near","point","reasons","responses","schema","source","status"]);
    for(const row of survey.responses) assert.deepEqual(Object.keys(row).sort(),["checks","from","reasons","sign","to"]);
    assert.deepEqual(plan.responses,survey.responses);
    assert.equal(plan.status,"candidate");
    assert.deepEqual(plan.direction,sign>0?{sign,from:"hips",to:"leftUpperLeg"}:
      {sign,from:"leftUpperLeg",to:"hips"});
    assert.equal(plan.proposal.part.name,"thigh");
    assert.deepEqual(plan.proposal.edits[0],{vertex:0,bindM:[0,0,0],fraction:.02,before:{leftUpperLeg:.8,hips:.2}});
  }
});

test("retain blocked and inconclusive evidence, refuse stale cameras, untested edits or failed restore",()=>{
  const c=fixture(0);
  assert.equal(weightPlan(c).status,"review");
  assert.ok(weightPlan(c).responses.every(q=>q.reasons.includes("unclear")));
  assert.throws(()=>weightPlan(c,0),/方向/);
  c.weightTrial.blocked=["inner"];
  assert.deepEqual(weightPlan(c).reasons,["inner"]);
  for(const change of [t=>t.restored=false,t=>t.source.side="right",t=>t.controls[1].sign=1,
    t=>t.controls[1].frames.pop(),t=>t.controls[1].frames[1].views[0].shot.angle++,
    t=>t.controls[3].frames[1].contact="apart",t=>t.patch.edits[1].fraction=.03]) {
    const c=fixture();
    change(c.weightTrial);
    assert.equal(weightPlan(c).status,"blocked");
  }
});

test("support, contrary contour, weak response and P00 risks stay visible on an explicit trial",()=>{
  for(const [reason,change] of [
    ["visibility",v=>v.fixed[0].visibility="blocked"],["support",v=>v.envelope[0].edge=[7,8]],
    ["projection",v=>v.metrics.drop=9],["weak",v=>v.metrics.drop=7.7],
    ["overshoot",v=>v.fixed[0].fromBaselineMm=-1],
    ["neighbours",(_,rows)=>rows[0].views[0].fixed[0].fromBaselineMm=9],
    ["regression",(_,rows)=>rows[3].flags.push("seam")],
    ["regression",(_,rows)=>rows[0].contact="apart"],
    ["regression",(_,rows)=>rows[3].selfIntersection=true],
    ["regression",(_,rows)=>rows[3].ratios[0]=null]
  ]) {
    const c=fixture(),frames=c.weightTrial.controls[2].frames;
    change(frames[1].views[0],frames);
    const plan=weightPlan(c);
    assert.equal(plan.status,"review");
    assert.ok(plan.responses[1].reasons.includes(reason));
    const specified=weightPlan(c,1);
    assert.ok(specified.reasons.includes(reason));
    assert.ok(specified.proposal);
    assert.ok(!plan.proposal);
  }
  const c=fixture();
  c.weightTrial.controls[2].frames[0].views[1].metrics.drop=12;
  assert.deepEqual(weightPlan(c,1).checks,[{reason:"increase",frame:0,angle:110,metric:"drop",
    priority:"P0",risk:false,beforeMm:8,afterMm:12}]);
});

test("blocking one control cannot change the opposite target or neighbour warnings",()=>{
  for(const sign of [-1,1]) {
    const c=fixture(sign), before=weightPlan(c,sign);
    const other=c.weightTrial.controls[sign>0?1:2];
    for(const f of other.frames) {
      const v=f.views[0];
      v.fixed[0].visibility="blocked";
      v.fixed[0].fromBaselineMm=6;
      v.separate=true;
      v.metrics.drop=5;
    }
    const after=weightPlan(c,sign);
    assert.deepEqual(after.reasons,before.reasons);
    assert.ok(after.near.every(n=>!n.sign));
    const bad=after.responses.find(r=>r.sign!==sign);
    for(const k of ["visibility","support","neighbours"]) assert.ok(bad.reasons.includes(k));
  }
});
