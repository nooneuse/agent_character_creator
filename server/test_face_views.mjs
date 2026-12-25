// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import {faceViews} from "./face_views.mjs";

test("face views use both selected regions without framing hair or relying on part IDs",()=>{
  const model=(name,x)=>({parts:[{id:"hair",nodeName:"Hair",points:[-100,-100,0]},
    {id:String(x),nodeName:name,points:[x,0,0,x+1,1,1]}]});
  const models=[model("Lid",1),model("head__Lid",2)];
  const views=faceViews(models,["head__Lid"]);
  assert.equal(views.length,8);
  assert.deepEqual(views[0].camera.slice(1,4),[2,.5,.5]);
  assert.deepEqual(views[1].parts.map(p=>p.selected),[["1"],["2"]]);
  assert.ok(views.some(v=>v.gray && v.camera[6]<0));
  assert.throws(()=>faceViews(models,["head__Lid","head__Unknown"]));
});
