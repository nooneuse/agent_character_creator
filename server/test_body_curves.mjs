// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { fields, guardChange, lowerArmShare, preferArc, preferField, refinements } from "../web/body_fields.js";
import { crestCurve, curveCues, curveChanges, firstPriority, replayPriority, traceCurve } from "../web/body_curves.js";

const path=(f,n=200)=>Array.from({length:n+1},(_,i)=>[i*40/n,f(i*40/n-20)]);
test("outward bow, local reversal and tangent concentration stay separate",()=>{
  const arc=traceCurve(path(x=>-x*x/80),40);
  const corner=traceCurve(path(x=>-Math.abs(x)*.25),40);
  const w=traceCurve(path(x=>-x*x/80-2*Math.exp(-x*x/10)),40);
  assert.ok(arc.bowMm>4 && arc.reversals===0 && arc.hollowMm===0);
  assert.ok(w.hollowMm>.8 && w.reversals===2 && w.bowMm>0);
  assert.ok(corner.jumpDeg>arc.jumpDeg*2 && corner.concentration>.6);
});
test("fixed physical window ignores density and translation but refuses holes",()=>{
  const f=x=>x*x/80, a=traceCurve(path(f),40);
  const b=traceCurve(path(f,80).map(([x,y])=>[x+30,y-15]),40);
  assert.ok(a.bowMm<0 && Math.abs(a.bowMm-b.bowMm)<.01);
  for (const rows of [[],path(f).slice(50),path(f).filter(([x])=>x<5||x>16),
    path(f).reverse(),path(f).map(([x,y])=>[x,x===5?NaN:y])]) assert.ok(traceCurve(rows,40).missing);
});

test("rest convexity governs the front panel, unmeasured roots stay explicit",()=>{
  const edges=Array.from({length:200},(_,i)=>[i,i+1]).flat();
  const x=path(x=>0).map(([x])=>x-20);
  const profile=f=>crestCurve(edges,x,x.map(f),32);
  const convex=profile(x=>-x*x/60), flat=profile(()=>0), pit=profile(x=>x*x/80);
  const flags=(region,reference)=>curveCues(region,{curves:[{...pit,reference}]}).flags;
  assert.deepEqual(flags("chest",flat),[]);
  assert.deepEqual(flags("leftHip",pit),[]);
  assert.deepEqual(flags("rightShoulder",convex),["外缘原凸弧反凹"]);
  assert.deepEqual(flags("chest",convex),["胸前原凸弧反凹"]);
  assert.deepEqual(flags("leftShoulder",undefined),["外缘弧线缺测"]);
});
test("crest sampling centres both half-arcs on the landmark and never borrows across a gap",()=>{
  const x=Array.from({length:441},(_,i)=>i/10-22);
  const edges=x.slice(1).map((_,i)=>[i,i+1]);
  const read=(centre,omit=Infinity)=>crestCurve(edges.filter(([i])=>Math.abs(x[i]-omit)>.3).flat(),
    x,x.map(v=>-.06*v*v-3*Math.max(0,1-Math.abs(v-centre)/3)),40);
  const a=read(-10), b=read(10);
  assert.ok(a.hollowMm>1 && Math.abs(a.hollowMm-b.hollowMm)<1e-8);
  assert.ok(Math.abs(a.entryDeg+b.exitDeg)<1e-8);
  for (const side of [-1,1]) {
    assert.ok(read(10,side*8).missing);
    assert.deepEqual(read(10,side*19),b);
  }
});

test("a bend retains its hinge and identifies a single reversed branch",()=>{
  const line=traceCurve(path(x=>x*2),40);
  const notch=traceCurve(path(x=>-4*Math.exp(-((x+1)**2)/5)),40);
  for (const region of ["leftKnee","rightElbow"]) {
    const curves=Array(4).fill(line);
    assert.deepEqual(curveCues(region,{curves}).flags,[]);
    curves[1]=notch;
    assert.ok(curveCues(region,{curves}).flags.includes("内远支线反折"));
  }
});


test("a second pass leaves the outer elbow and pure endpoints alone",()=>{
  for (const seed of fields.elbow) for (const f of refinements("elbow",seed)) {
    for (const w of [0,.3,.7,1]) assert.equal(lowerArmShare(w,-.1,0,f),lowerArmShare(w,-.1,0,seed));
    for (const w of [0,1]) assert.equal(lowerArmShare(w,.25,0,f),w);
  }
});

test("a smoother crest cannot win by losing a control or a structural guard",()=>{
  const row=hollowMm=>({level:0,shape:{drift:.22,curves:[{spanMm:60,bowMm:9,hollowMm,
    jumpDeg:24,reference:{spanMm:60,bowMm:9}}]}});
  const trial=h=>({checks:[{target:true,shapeRequired:true,after:row(h)},
    {pinned:true,shapeRequired:true,after:row(0)}],contact:[{within:1},{within:1}],
    shapeRisks:[],risks:[],reasons:[]});
  const seed=trial(.8);
  assert.equal(preferArc(trial(.1),seed,seed),true);
  for (const change of [t=>t.checks[1].after=row(1),t=>t.checks[1].after.shape=null,
    t=>t.checks[1].after.level=1,t=>t.reasons.push("结构退步"),
    t=>t.shapeRisks.push({job:"run",frame:14,flags:["新凹陷"]})]) {
    const proposal=trial(.1);
    change(proposal);
    assert.equal(preferArc(proposal,seed,seed),false);
  }
});

function bendTrial(bow) {
  const curve=height=>traceCurve(path(x=>-height*(x/20)**2),40);
  const check=(target,heights)=>({region:"leftElbow",priority:target?"P0":"P00",
    pinned:true,target,shapeRequired:true,after:{level:0,shape:{inset:1,curves:heights.map(curve)}}});
  return {checks:[check(true,[bow,1,1,1]),check(false,[-1,.25,2,2])],
    contact:[{within:0,between:0},{within:106,between:6}],risks:[],shapeRisks:[],reasons:[]};
}

test("contact counts cannot veto better elbow support or rescue a worse bend",()=>{
  const seed=bendTrial(-1), next=bendTrial(.1);
  for (const counts of [{within:92,between:7},{within:107,between:5},{within:107,between:7}]) {
    next.contact[1]=counts;
    assert.ok(preferArc(next,seed,seed));
    assert.ok(!preferArc(seed,next,seed));
  }
  const collapsed=bendTrial(.1);
  collapsed.contact[1]={within:0,between:0};
  collapsed.checks[0].after.level=2;
  assert.ok(!preferArc(collapsed,seed,seed));
});

test("chest ranks hollow then tangent band then unrounded resting bow error, in any order",()=>{
  function panel(hollowMm,jumpDeg,bowMm) {
    const curve={spanMm:67,bowMm,hollowMm,jumpDeg,reference:{spanMm:67,bowMm:12.84}};
    const after={level:0,shape:{drift:.26,curves:[curve]}};
    return {checks:[{target:true,region:"chest",shapeRequired:true,after}],
      reasons:[],risks:[],shapeRisks:[]};
  }
  const seed=panel(.31,28.31,13.91);
  const smooth=panel(0,24.83,14.41);
  const closer=panel(0,25.62,13.96);
  const sameBand=panel(0,24.44,15.31);
  const hollow=panel(.12,22,12.84);
  const alternatives=[closer,sameBand,hollow];
  for (const other of alternatives) {
    assert.ok(preferArc(other,seed,seed));
    assert.ok(preferArc(smooth,other,seed));
    assert.ok(!preferArc(other,smooth,seed));
  }
  for (let i=0;i<=alternatives.length;i++) {
    const candidates=[...alternatives];
    candidates.splice(i,0,smooth);
    const pick=candidates.reduce((best,t)=>preferArc(t,best,seed)?t:best,seed);
    assert.equal(pick,smooth);
  }
});

test("protect each inner and outer branch before comparing the two worst inner readings",()=>{
  const seed=bendTrial(-1), next=bendTrial(.1);
  const branch=next.checks[1].after.shape.curves;
  branch[1]=traceCurve(path(x=>.32*(x/20)**2),40);
  assert.ok(!preferArc(next,seed,seed));
  for (const priority of ["P00","P0","P1","P2"]) {
    const proposal=bendTrial(.1), c=proposal.checks[1];
    seed.checks[1].priority=c.priority=priority;
    c.after.shape.curves[3].hollowMm=.18; // 0.45% of this branch
    assert.equal(preferArc(proposal,seed,seed),["P1","P2"].includes(priority));
    c.after.shape.curves[3].jumpDeg+=6;
    assert.ok(!preferArc(proposal,seed,seed));
  }
});

test("recovered, lost and doubly missing protected arcs are distinct from comparable readings",()=>{
  const arc=traceCurve(path(x=>-x*x/80),40);
  const ok={curves:[{...arc,reference:arc}]}, missing={curves:[{missing:"hole"}]};
  assert.deepEqual(curveChanges("chest",ok,ok,true),[]);
  for (const required of [false,true]) {
    assert.match(curveChanges("chest",missing,ok,required)[0],/胸前.*原稿缺测.*恢复可测/);
    assert.match(curveChanges("chest",ok,missing,required)[0],/胸前弧线缺测/);
    assert.equal(curveChanges("chest",missing,missing,required).length,Number(required));
  }
  assert.match(curveChanges("rightHip",{curves:[arc]},ok,true)[0],/外缘.*恢复可测/);
});

test("the strongest history entry survives overlap with the target and neighbours",()=>{
  assert.equal(firstPriority("P0","P00","P2"),"P00");
  assert.equal(replayPriority("P00",true,true,true),"P00");
  assert.equal(replayPriority("P2",true,true,true),"P0");
  assert.equal(replayPriority(undefined,false,true,false),"P0");
  assert.equal(replayPriority(undefined,false,false,true),"P1");
  assert.equal(replayPriority(undefined,false,false,false),"P2");
});
test("new loss on one branch stays visible despite an improvement on another",()=>{
  const arc=traceCurve(path(x=>-x*x/80),40);
  const a={curves:[arc,arc,arc,{...arc,hollowMm:2}]};
  const b={curves:[arc,{...arc,hollowMm:1},{missing:"lost"},arc]};
  assert.deepEqual(curveChanges("leftElbow",a,b),["内远反凹加深","外近弧线缺测"]);
  assert.equal(curveChanges("chest",null,null,true).length,1);
  assert.deepEqual(curveChanges("chest",null,null),[]);
  const noRest={curves:[{...arc,reference:{missing:"lost"}}]};
  assert.deepEqual(curveChanges("leftShoulder",noRest,noRest),[]);
  assert.equal(curveChanges("leftShoulder",noRest,noRest,true).length,1);
});

test("a new outer turn survives falling concentration and a nearly unchanged short chord",()=>{
  const prev={spanMm:26.77,hollowMm:.041,jumpDeg:7.75,concentration:.812,reversals:0,bowMm:.65};
  const turn={...prev,hollowMm:.155,jumpDeg:20.84,concentration:.55,reversals:2};
  const before={curves:[prev,prev,prev,prev]}, after={curves:[prev,prev,prev,turn]};
  assert.deepEqual(curveCues("leftElbow",after).flags,["外远转折集中"]);
  assert.deepEqual(curveChanges("leftElbow",before,after,true),["外远转折集中"]);
  assert.deepEqual(curveChanges("leftElbow",after,after,true),[]);
  assert.deepEqual(curveChanges("leftElbow",after,before,true),[]);
});

test("a target gain cannot invert a shallow protected chest arc or deepen a negative P00 bow",()=>{
  const x=Array.from({length:501},(_,i)=>(i-250)/5), edges=x.slice(1).flatMap((_,i)=>[i,i+1]);
  const arc=h=>crestCurve(edges,x,x.map(t=>-h*(t/30)**2),60);
  const check=(target,h)=>({target,shapeRequired:true,priority:target?"P0":"P00",region:"chest",
    after:{level:0,shape:{drift:.12,curves:[{...arc(h),reference:arc(6)}]}}});
  const trial=(h,k)=>({risks:[],shapeRisks:[],reasons:[],checks:[check(true,h),check(false,k)]});
  const seed=trial(4,.3), next=trial(3,-.3);
  assert.ok(preferArc(trial(3,.3),seed,seed));
  assert.deepEqual(curveChanges("chest",seed.checks[1].after.shape,next.checks[1].after.shape),
    ["胸前原凸弧反凹"]);
  assert.ok(!preferArc(next,seed,seed));
  const negative=trial(4,-.1);
  assert.ok(!preferArc(next,negative,negative));
});

test("watch defaults survive weaker history without promoting unrelated history",async()=>{
  const {mergeHistoryFocus}=await import("../web/body_plan.js");
  const watch={mode:"lift",region:"leftElbow",frame:190};
  const entry=(region,priority)=>({regions:[region],priority,shot:watch,id:region+priority});
  const focus=[{...watch}];
  mergeHistoryFocus(focus,[entry("leftElbow","P2"),entry("rightElbow","P2")],"lift");
  assert.deepEqual(focus.map(f=>f.priority),["P0","P2"]);
  assert.ok(focus[1].historyOnly && !focus[0].historyOnly);
  mergeHistoryFocus(focus,[entry("leftElbow","P00"),entry("leftElbow","P1")],"lift");
  assert.equal(focus[0].priority,"P00");
  assert.equal(focus[0].history.length,3);
});

function guard(kind,currentMm,level=1,secondary=false) {
  const points=[{part:"3:0",vertex:253},{part:"3:0",vertex:274}];
  if (kind==="gap") points[1].part="9:0";
  return {region:"rightElbow",kind,value:currentMm/4.345,currentMm,level,secondary,points};
}

test("cross-part separation and secondary signals stay reviewable without ranking either pass",()=>{
  const seed={...bendTrial(-1),maxStep:.6};
  for (const [kind,secondary] of [["gap",true],["gap",false],["stretch",true],["squeeze",false]]) {
    const change=guardChange(guard(kind,1,0,secondary),guard(kind,.2,2,secondary));
    const proposal={...bendTrial(.1),maxStep:.4,risks:[change],guardChanges:[change]};
    const review=kind==="gap" || secondary;
    assert.equal(change.reviewOnly,review);
    assert.equal(preferField(proposal,seed),review);
    assert.equal(preferArc(proposal,seed,seed),review);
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
  const seed=bendTrial(-1), gain=bendTrial(.1);
  gain.risks=[guardChange(source,next)];
  gain.guardChanges=[];
  assert.ok(preferArc(gain,seed,seed));
  gain.guardChanges.push(walk);
  assert.ok(!preferArc(gain,seed,seed));
});

test("an improvement on one control cannot offset a regression on another",()=>{
  const seed=bendTrial(-1), gain=bendTrial(.1);
  const old={job:"walk",mode:"walk",frame:33,physics:false};
  const low=guard("squeeze",1.7,0), high=guard("squeeze",1.5,1);
  seed.risks=[{...old,...guardChange(low,high)}];
  for (const delta of [{mode:"wide"},{job:"clip-1"},{frame:34},{physics:true},
    {region:"leftElbow"},{kind:"stretch"}]) {
    const control={...old,...delta};
    const change=guardChange({...low,...delta},{...high,...delta});
    gain.risks=[{...control,...change}];
    gain.guardChanges=[{...control,...change}];
    assert.equal(gain.risks.length,seed.risks.length);
    assert.ok(!preferArc(gain,seed,seed));
  }
});

test("a known warning can worsen on its own branch, but different points cannot be subtracted",()=>{
  const seed=bendTrial(-1), gain=bendTrial(.1);
  seed.risks=gain.risks=[{after:guard("order",.2)}];
  for (const [kind,a,b] of [["order",.2,-.1],["order",12.52,11.45],
      ["squeeze",1.2,.4],["stretch",10,11]]) {
    const base=guard(kind,a), next=guard(kind,b);
    const change=guardChange(base,next);
    assert.equal(change.reviewOnly,false);
    gain.guardChanges=[change];
    assert.ok(!preferArc(gain,seed,seed));
    for (const moved of [{part:"4:0"},{vertex:555}]) {
      const other=structuredClone(next);
      Object.assign(other.points[0],moved);
      const switched=guardChange(base,other);
      assert.equal(switched.samePoints,false);
      assert.equal(switched.reviewOnly,true);
      gain.guardChanges=[switched];
      assert.ok(preferArc(gain,seed,seed));
    }
  }
});

test("an arm zoning cut must not turn a continuous sleeve into a shoulder step",async()=>{
  const {rootEdges}=await import("../web/body_curves.js");
  const part={}, root={id:"leftShoulder",points:[],edges:[]}, arm={id:"leftUpperArm",edges:[]};
  const points=[];
  function add(x,y,zone,mesh=part) {
    const p={x,y,region:zone.id,part:mesh,i:points.length};
    points.push(p);
    if (zone===root) root.points.push(p);
    return p;
  }
  const a=add(-25,11,root), b=add(7,11,root), c=add(12,11,arm), d=add(25,11,arm);
  const bridge={a:b,b:c};
  root.edges=[{a,b},bridge,{a:add(-25,0,root),b:add(25,0,root)}];
  const other={};
  arm.edges=[bridge,{a:c,b:d},{a:add(-20,22,arm,other),b:add(20,22,arm,other)},
    {a:d,b:add(55,22,arm)}];
  const measure=edges=>crestCurve(edges.flatMap(e=>[e.a.i,e.b.i]),
    points.map(p=>p.x),points.map(p=>p.y),28);
  assert.ok(measure(root.edges.filter(e=>e!==bridge)).missing);
  const connected=()=>rootEdges(root,arm,p=>p.x<30,p=>Math.abs(p.x),p=>!p.secondary);
  const edges=connected();
  assert.equal(edges.length,3);
  assert.equal(measure(edges).bowMm,0);
  // The upper arm and a disconnected island overlap the original zone
  // in projection. The island cannot stand in for a missing bridge.
  const island={a:add(5,11,arm),b:add(25,11,arm)};
  arm.edges.push(island);
  assert.ok(!connected().includes(island));
  root.edges=root.edges.filter(e=>e!==bridge);
  assert.ok(!measure([root.edges[0],island]).missing);
  assert.ok(measure(connected()).missing);
  const mid=add(9,11,arm);
  mid.secondary=true;
  root.edges.push({a:b,b:mid});
  arm.edges.push({a:mid,b:c});
  assert.ok(measure(connected()).missing);
  mid.secondary=false;
  assert.equal(measure(connected()).bowMm,0);
});
