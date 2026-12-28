// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import {checkPair} from "./avatar_pairs.mjs";
import {sheet} from "./avatar_views.mjs";

test("same-count comparisons require matching sources and protections", ()=>{
  const a={met:true,actual:20,plan:{source:{revision:1},brief:{},pins:{}}};
  checkPair(a,structuredClone(a));
  for(const change of [{met:false},{actual:22},{plan:{...a.plan,pins:{a:[1]}}},
    {plan:{...a.plan,brief:{locked:["a"]}}},{plan:{...a.plan,source:{revision:2}}}])
    assert.throws(()=>checkPair(a,{...a,...change}));
});

test("first-look tiles carry no version labels", ()=>{
  const tile={model:{parts:[]},camera:["hidden",0,0,0,1,0,0]};
  const png=sheet([tile,tile],16);
  assert.equal(png.readUInt32BE(16),32);
  assert.equal(png.readUInt32BE(20),16);
  assert(!png.includes("hidden"));
});
