// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { readCamera, cameraWarnings, optics } from "./expression_camera.mjs";
import { renderExpressions } from "./expression_frames.mjs";

const matrix = [1,0,0,0, 0,1,0,0, 0,0,1,0, 0,1.42,0,1];
const source = {camera:{optics,center:[0,1.44,.02],span:.319,light:{Power:100},
  projection:[...matrix],world:Object.fromEntries(optics.angles.map(yaw=>[yaw,matrix]))},
  rig:{head:[...matrix],hips:[...matrix.slice(0,13),.96,0,1]},sha256:"a".repeat(64)};

test("locked expression camera warns on rig changes without recentering", ()=>{
  const original = readCamera(source);
  const now = structuredClone(original);
  now.camera.projection[1] = -0;
  assert.deepEqual(cameraWarnings(original,now),[]);
  now.camera.projection[1] = 0;
  now.rig.head[12] += .01;
  now.rig.hips[13] += .02;
  now.rig.head[0] *= -1;
  assert.equal(cameraWarnings(original,now).length,3);
  assert.deepEqual(now.camera,source.camera);
  now.camera.light.Power = 50;
  assert.throws(()=>cameraWarnings(original,now),/灯光/);
});

test("expression camera rejects missing or incompatible reference metadata", async ()=>{
  for (const bad of [{world:{}},{projection:[]},{optics:null},{span:NaN},{span:-1},{center:[0,1]},{light:null}])
    assert.throws(()=>readCamera({...source,camera:{...source.camera,...bad}}),/机位/);
  assert.throws(()=>readCamera({...source,rig:null}),/机位/);
  await assert.rejects(renderExpressions(["a","b","--camera-from"]),/MODEL/);
  await assert.rejects(renderExpressions(["a","b","neutral","happy"]),/MODEL/);
});

test("neutral capture tolerates a missing manager but a requested preset must exist", async ()=>{
  const {prepareCapture} = await import("../web/expression_checks.js");
  for (const manager of [null,undefined,{getExpression:()=>null,resetValues(){},update(){}}]) {
    prepareCapture(manager,[])("neutral",0);
    assert.throws(()=>prepareCapture(manager,["happy"]),/缺少表情 happy/);
  }
  const calls = [];
  const pose = prepareCapture({getExpression:()=>({}),resetValues:()=>calls.push("reset"),
    setValue:(key,v)=>calls.push([key,v]),update:()=>calls.push("update")},["happy"]);
  pose("happy",.75);
  pose("neutral",0);
  assert.deepEqual(calls,["reset",["happy",.75],"update","reset","update"]);
});
