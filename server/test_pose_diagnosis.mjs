// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { diagnose, guidance } from "../web/pose_diagnosis.js";

const s={source:{frame:10},points:[{focus:true,view:0,part:"top",edge:[1,2],metric:"fold",
  extremes:{transition:"a",shortestRatio:null}}],poses:[{frame:null},{frame:10}],
  links:{a:{a:0,b:1,weightShift:.32,lengthMm:[12,9],restMm:12}},vertices:[{vertex:1},{vertex:2}]};
function sample(before=false,shift=false) {
  const controls=[0,-1,1,0].map(sign=>({sign,frames:[{frame:11,views:[{envelope:[
    {part:"top",edge:[1,2],bindM:[0,0,sign===1 && shift ? .02 : 0]}
  ]}]}]}));
  const trial={source:s.source,point:0,controls,plan:{near:[{frame:11,probes:[{shifted:before}]}],responses:[{sign:1,checks:[]}]}};
  return {trials:[trial],readings:[{index:0,sign:1,warnings:[],changes:[]}]};
}

test("distinguish neighbouring changes in the input from a support change in either dose",()=>{
  for(const initial of [false,true]) for(const moved of [false,true]) {
    const m=sample(initial,moved);
    const saved=structuredClone(m);
    const d=diagnose(m,s,300);
    assert.equal(d.steps.includes("baseline"),initial);
    assert.equal(d.steps.includes("switch"),moved);
    if(moved || initial) assert.deepEqual(d.rows[0].support,[{frame:11,before:initial,shifted:moved?[1]:[]}]);
    assert.deepEqual(d.sites[0].edges.transition,{vertices:[1,2],shift:.32,restMm:12,posedMm:9});
    assert.deepEqual(m,saved);
  }
});

test("keep independent partner evidence, adverse changes and P00 risks without lowering priorities",()=>{
  const m=sample();
  const peer=sample(true,false);
  peer.readings[0].changes.push({frame:3,priority:"P0",reason:"increase",risk:true});
  peer.trials[0].plan.responses[0].checks=[{frame:8,priority:"P2",reason:"contact",risk:true}];
  m.paired=[{index:0,trial:peer.trials[0],readings:peer.readings}];
  const d=diagnose(m,s,300,s);
  assert.ok(d.rows[1].peer);
  assert.equal(d.rows[1].changes[0].priority,"P0");
  assert.equal(d.rows[1].risks[0].frame,8);
  assert.deepEqual(d.steps,["baseline","risk","conflict","wider"]);
  assert.ok(d.steps.every(k=>guidance[k]));
  assert.deepEqual(diagnose({...sample(),request:{mix:[1,0]}},s,300).steps,["verify"]);
});

test("ask for evidence on blocked cases, never prescribe a stronger dose",()=>{
  for(const [reason,step] of [["inner","contact"],["split","topology"],["identity","identity"],["unknown","reproduce"]])
    assert.deepEqual(diagnose({blocked:[reason]}, {points:[]}, 300).steps,[step]);
});

test("the other control's support switch stays off this row",()=>{
  const m=sample(false,true);
  m.readings.push({...m.readings[0],sign:-1});
  m.trials[0].plan.responses.push({sign:-1,checks:[]});
  assert.deepEqual(diagnose(m,s,300).rows.map(r=>r.support),[[{frame:11,before:false,shifted:[1]}],[]]);
});
