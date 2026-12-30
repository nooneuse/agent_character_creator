// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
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
