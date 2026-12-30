// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { traceCurve } from "../web/body_curves.js";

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
