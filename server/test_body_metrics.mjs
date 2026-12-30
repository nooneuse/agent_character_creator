// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { cueLevel, seamAnchor, sectionWidths, trunkPairs, trunkOrder, stream } from "../web/body_metrics.js";

function tube(radii) {
  const x=[],y=[],edges=[];
  for (const [i,r] of radii.entries()) for (let j=0;j<8;j++) {
    const n=x.length;
    x.push(Math.cos(j*Math.PI/4)*r);
    y.push((i-2)*.16);
    if (i>0) edges.push(n-8,n);
  }
  return [edges,x,y];
}

test("five transverse cuts catch a collapsed centre between intact sections",()=>{
  const reference=sectionWidths(...tube([1,1,1,1,1]))[0];
  const bins=sectionWidths(...tube([1,.7,.58,.7,1]),.16);
  assert.deepEqual(bins.map(b=>b.width),[2,1.4,1.16,1.4,2]);
  assert.equal(reference.width,2);
  assert.equal(cueLevel("leftElbow","width",bins[2].width/reference.width,3),2);
  assert.equal(cueLevel("rightElbow","width",1,0),0);
  assert.equal(sectionWidths(...tube([1,1,1,1,1]),.3),null);
  assert.equal(sectionWidths([],[],[]),null);
});

test("one narrow line at a normal fold stays distinct from broad loss",()=>{
  assert.equal(cueLevel("leftKnee","width",.64,1),1);
  assert.equal(cueLevel("leftKnee","width",.64,4),2);
  assert.equal(cueLevel("rightKnee","width",.4,1),2);
  assert.equal(cueLevel("chest","order",-.1,3),2);
  assert.equal(cueLevel("abdomen","order",-.1,0),1);
  assert.equal(cueLevel("chest","order",.81,0),0);
});

test("track anatomical panels on the same layer, not a foreground hand or another column",()=>{
  const part={id:"top"}, other={id:"hand"};
  const p=(i,h,x,z,owner=part)=>({part:owner,i,h,x,z});
  const pairs=trunkPairs([p(0,.54,.3,.24),p(1,.65,.31,.25),p(2,.65,-.3,.25),
    p(3,.54,-.3,.3,other),p(4,.54,.3,-.15),p(5,.65,.3,-.16),
    p(6,.14,-.94,0),p(7,.25,-.98,0)]);
  assert.deepEqual(pairs.map(q=>[q.region,q.a.i,q.b.i]),[["chest",0,1],["back",4,5],["rightFlank",6,7]]);
  assert.equal(trunkPairs([p(0,.54,.3,.21),p(1,.65,.3,.2,other)]).length,0);
});

test("a more extreme oblique column cannot hide a corroborated trunk reversal",()=>{
  const up={x:0,y:1,z:0};
  const line=(column,y,slope=0)=>({column,slope,panel:"front",upper:true,length:1,
    a:{now:{x:0,y:0,z:0}},b:{now:{x:0,y,z:0}}});
  const a=line(-.55,-.1), b=line(-.3,-.08), c=line(.55,-.3,.73);
  for (const lines of [[a,b,c],[c,b,a]]) {
    const r=trunkOrder(lines,up,up,1);
    assert.equal(r.pair,a);
    assert.equal(r.confirmations,2);
    assert.equal(cueLevel("chest","order",r.value,r.confirmations),2);
    assert.equal(r.extreme.pair,c);
    assert.equal(r.extreme.value,-.3);
  }
  const single=trunkOrder([a,a,c],up,up,1);
  assert.equal(single.pair,c);
  assert.equal(single.confirmations,0);
  assert.equal(cueLevel("chest","order",single.value,single.confirmations),1);
});

test("preserve one-frame losses, uncertainty gaps and separate activations",()=>{
  const list=[.99,.4,null,.61,.60,.8,.9,.52];
  const t=stream("rightElbow","width",()=>{
    const v=list.shift();
    return v==null?{reason:"边界缺失"}:{value:v,confirmations:4};
  });
  for (let i=12;i<20;i++) t.read(i);
  const r=t.report();
  assert.deepEqual(r.events.map(e=>[e.start,e.end,e.peak.frame]),[[13,13,13],[15,17,16],[19,19,19]]);
  assert.equal(r.measured,7);
  assert.equal(r.missing["边界缺失"],1);
  assert.equal(r.peak.frame,13);
});

test("a large displacement anywhere deserves review without promoting tiny slivers",()=>{
  assert.equal(cueLevel("neck","gap",.12,1),2);
  assert.equal(cueLevel("rightHand","stretch",7,2,.16),2);
  assert.equal(cueLevel("leftWrist","squeeze",.06,1,.25),2);
  assert.equal(cueLevel("leftFoot","stretch",70,1,.002),0);
  assert.equal(cueLevel("leftFoot","stretch",70,2,.012),1);
  assert.equal(cueLevel("leftFoot","stretch",1.08,1,.3),0);
});

test("independently moving layers do not define torso order",()=>{
  const part={id:"skirt"};
  const samples=[.56,.67].map((h,i)=>({i,h,x:.31,z:.22,part,secondary:.4}));
  assert.deepEqual(trunkPairs(samples),[]);
  assert.ok(trunkPairs(samples.map(p=>({...p,secondary:0}))).length>0);
});

test("duplicated UV vertices group only at the same physical attachment",()=>{
  const a={part:{id:"n"},rest:{x:.1,y:.6,z:.3},i:15};
  const b={...a,part:{id:"p"}};
  const twin={...a,i:16,rest:{...a.rest,y:.6000001}};
  assert.equal(seamAnchor(a,b),seamAnchor(b,twin));
  assert.notEqual(seamAnchor(a,b),seamAnchor(a,{...b,part:{id:"q"}}));
  assert.notEqual(seamAnchor(a,b),seamAnchor(a,{...b,rest:{...b.rest,y:.7}}));
  assert.equal(cueLevel("leftThigh","stretch",25,7,.32),2);
  assert.equal(cueLevel("leftThigh","layerStretch",25,7,.32),1);
});
