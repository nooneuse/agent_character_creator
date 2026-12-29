// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import { visibleSurface, viewAt, posedSurfaces, fitJointShot } from "../web/joint_view.js";
import { applyCrop, cropAt } from "../web/regression_view.js";
import { posed } from "../web/attachment_crossing.js";

const framing={view:["hip",0,0,0,.101,0,0],clipM:[-1,1]};
function sheet(id,z,half=.03) {
  return {id,points:[-half,-half,z,half,-half,z,-half,half,z,half,half,z],idx:[0,1,2,2,1,3],winding:1};
}
const target={part:"leg",worldM:[0,0,0],edge:[1,2]};
const leg=sheet("leg",0);
test("visible coverage excludes a narrow occluder and resolves face, owner and signed depth",()=>{
  const block=sheet("sleeve",.007,.005);
  const view=visibleSurface([leg,block],framing,101);
  const hit=view.probe(target);
  assert.equal(hit.status,"blocked");
  assert.equal(hit.owner,"sleeve");
  assert.equal(hit.face,0);
  assert.ok(Math.abs(hit.depthDeltaMm-7)<1e-8);
  assert.deepEqual(view.runs(new Set(["leg"])).filter(([y])=>y===50),
    [[50,19.5,44.5,"leg"],[50,55.5,80.5,"leg"]]);
  for(const alt of [sheet("sleeve",-.01),{...block,winding:-1},sheet("sleeve",2)]) {
    assert.equal(visibleSurface([leg,alt],framing,101).probe(target).status,"visible");
  }
  assert.equal(visibleSurface([leg,{...block,uncertain:true}],framing,101).probe(target).status,"unknown");
  assert.equal(view.probe({...target,worldM:[.1,0,0]}).status,"outside");
});
test("folded mesh can hide its own edge and a neighbouring visible pixel cannot establish visibility",()=>{
  const part={...leg,points:leg.points.concat(sheet("leg",.03).points),idx:leg.idx.concat(leg.idx.map(i=>i+4))};
  assert.equal(visibleSurface([part],framing,101).probe(target).status,"blocked");
  const view=visibleSurface([leg],framing,101);
  assert.equal(view.probe({part:"leg",edge:[1,3],worldM:[.03,0,0]}).status,"visible");
  assert.equal(view.probe({part:"leg",edge:[1,3],worldM:[.0306,0,0]}).status,"unknown");
  assert.equal(view.probe({...target,worldM:[.04,0,0]}).status,"unknown");
});

test("a subpixel occluder can cover the actual sample but no pixel centres",()=>{
  const blade=sheet("blade",.004,.00008);
  const screen=visibleSurface([leg,blade],framing,100);
  assert.equal(screen.ids.includes(2),false);
  const sample={...target,t:.5,worldM:[.0000004,0,0]};
  assert.equal(screen.probe(sample).status,"blocked");
  assert.equal(screen.probe(sample).owner,"blade");
  assert.equal(screen.probe({...sample,t:.51}).status,"visible");
});

test("a translated and cropped side camera uses the same pixel centres as the shot",()=>{
  const camera={isOrthographicCamera:true,zoom:1,left:0,right:1,top:.25,bottom:-.75,
    near:.01,far:10,position:{toArray:()=>[5,2,3]}};
  const frame=viewAt(camera,{region:"leg",angle:90,tilt:0},[1,2,3]);
  const v=visibleSurface([],frame,101);
  assert.deepEqual(v.project([1,1.75,2.5]).map(Math.round),[50,50,0]);
  assert.throws(()=>viewAt({...camera,zoom:2},{},[]),/正交/);
});

test("joint framing keeps the default shot or fits every endpoint in the replay crop",()=>{
  const shot={region:"rightSleeve",angle:0,tilt:0,crop:cropAt(1),frame:96,start:93,end:99};
  const origin=[-.08,0,0];
  function cameraFor({region,crop}) {
    const local=region===shot.region, half=local ? .15 : region==="whole" ? 1.5 : .7;
    const camera={isOrthographicCamera:true,zoom:1,left:-half,right:half,top:half,bottom:-half,
      near:.01,far:12,position:{toArray:()=>local?[-.08,-.065,4]:[0,0,4]},updateProjectionMatrix(){}};
    applyCrop(camera,crop);
    return camera;
  }
  assert.deepEqual(fitJointShot(shot,origin,[[-.07,.04,0]],cameraFor).shot,shot);
  for(const [end,region] of [[.15,"shoulders"],[.8,"whole"]]) {
    const points=[[-.08,.05,0],[-.06,end,0],[-.1,-.08,0]];
    const fit=fitJointShot(shot,origin,points,cameraFor);
    assert.equal(fit.shot.region,region);
    assert.equal(fit.shot.frame,96);
    const replay=viewAt(cameraFor(fit.shot),fit.shot,origin);
    assert.deepEqual(fit.framing,replay);
    const screen=visibleSurface([],replay);
    for(const p of [origin,...points])
      assert.ok(screen.project(p).slice(0,2).every(x=>x>18 && x<365));
  }
});

test("animated vertices use the same world transform as intersection checks, hidden parents stay hidden",()=>{
  const mesh={visible:true,material:{visible:true,side:0,depthWrite:true,depthTest:true},
    matrixWorld:{determinant:()=>-1},geometry:{attributes:{position:{count:3}}},
    position:{clone:()=>({applyMatrix4(){this.x+=2;return this;},toArray(a=[],i=0){
      a[i]=this.x; a[i+1]=this.y; a[i+2]=this.z; return a;
    }})},getVertexPosition(i,p){return Object.assign(p,{x:i,y:2-i,z:0});}};
  const parts=[{mesh,id:"a"},{mesh:{...mesh,parent:{visible:false}},id:"b"}];
  const surfaces=posedSurfaces({parts});
  assert.equal(surfaces.length,1);
  assert.equal(surfaces[0].winding,-1);
  assert.deepEqual([...surfaces[0].points],posed(mesh).points.flat());
});

test("a steep visible edge is not a hidden point just because a neighbouring pixel is nearer",()=>{
  const slant={id:"leg",points:[0,-.03,0,.005,0,.08,0,.03,0],winding:1};
  const hit=visibleSurface([slant],framing,100).probe({...target,edge:[0,2]});
  assert.equal(hit.status,"visible");
  assert.equal(hit.depthDeltaMm,undefined);
});
