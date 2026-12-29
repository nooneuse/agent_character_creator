// SPDX-License-Identifier: Apache-2.0
import test from "node:test";
import assert from "node:assert/strict";
import {analyzeCage,bends} from "./hair_flow_geometry.mjs";
import {analyze,edgePoints,init} from "./hair_flow.mjs";
import {size,raster} from "../web/observe_mesh.mjs";
import {profile,project} from "./hair_profiles.mjs";

const sample=(n,fn)=>Array.from({length:n+1},(_,i)=>fn(i/n));
const along=(hints,k)=>hints.some(h=>h.channel===k && Math.abs(h.u-.5)<.06);
test("arc-length tests tolerate scale, irregular sampling, steady curvature and a smooth S",()=>{
  for (const n of [4,6,16,33,64,161]) for (const scale of [.001,1,100]) {
    const curve=f=>bends(sample(n,t=>f(t).map(v=>v*scale))).hints;
    assert.deepEqual(curve(t=>[0,t,0]),[]);
    assert.deepEqual(curve(t=>[Math.cos(2.8*t),Math.sin(2.8*t)]),[]);
    if (n>=16) assert.deepEqual(curve(t=>[t,.13*Math.sin(2*Math.PI*t)]),[]);
    const kink=curve(t=>[t,.45*Math.abs(t-.5)]);
    assert.equal(kink.length,1);
    assert.ok(Math.abs(kink[0].u-.5)<.03);
  }
  const kink=bends([[0,0],[.39,0],[.402,0],[.5,0],[.6,.11],[.9,.44]]);
  assert.equal(kink.hints.length,1);
  assert.ok(Math.abs(kink.hints[0].point[0]-.5)<.01);
  assert.throws(()=>bends([[0,0],[0,0],[1,1]]),/重合/);
});

function sheet(change=()=>{}) {
  return {form:"sheet",rows:sample(32,t=>{
    const row=sample(4,s=>[(s-.5)*.2,t,.032*Math.sin(s*Math.PI)]);
    change(row,t,Math.max(0,1-12*Math.abs(t-.5)));
    return row;
  })};
}

test("one edge, internal ridge, width, lock depth and a pinched sheet have independent witnesses",()=>{
  const hints=edit=>analyzeCage(sheet(edit)).hints;
  assert.deepEqual(hints(),[]);
  const left=hints((r,t,d)=>r[0][0]+=.06*d);
  assert.ok(along(left,"left") && along(left,"width"));
  assert.ok(!left.some(h=>h.channel==="right"));
  assert.ok(along(hints((r,t,d)=>r[2][2]+=.03*d),"ridge"));
  const inside=hints((r,t,d)=>r[1][2]+=.05*d);
  assert.ok(along(inside,"strip2"));
  assert.ok(inside.every(h=>h.channel.startsWith("strip")));
  const lock=sheet((r,t,d)=>r.push([0,t,-.03-.06*d]));
  lock.form="lock";
  assert.equal(analyzeCage(lock).axes.depth,"ridge_to_back_perpendicular_to_chord");
  assert.ok(along(analyzeCage(lock).hints,"depth"));
  assert.throws(()=>analyzeCage({...lock,form:"sheet"}),/截面/);
});

test("full perimeters follow the authored rails, shoulders, back and closing seam",()=>{
  for (const [profile,n] of [["fan",12],["offset",10],["dart",7],["slim",4],["fine",3],["custom",9]]) {
    for (const transition of [false,true]) {
      const count=n*(transition?2:1);
      const perimeter={count,left:Math.round(count/2),right:0,ridge:Math.round(count/4),back:Math.round(3*count/4)};
      const rows=sample(10,t=>sample(count-1,k=>{
        const a=2*Math.PI*k*(count-1)/count;
        return [.01*Math.cos(a),.1*t,.005*Math.sin(a)];
      }));
      const cage={form:"lock",profile,transition,perimeter,rows};
      assert.deepEqual(analyzeCage(cage).hints,[]);
      for (const [index,channel] of [[0,"right"],[perimeter.left,"left"],[perimeter.ridge,"ridge"],
                                     [count-1,"strip"+count],[perimeter.back,"strip"+(perimeter.back+1)]]) {
        const dent=structuredClone(cage);
        // A shift along the face can leave its normal unchanged. Bend the
        // requested strip out of its plane to exercise that specific check.
        const p=dent.rows[5][index],q=dent.rows[5][(index+1)%count];
        const dx=q[0]-p[0],dz=q[2]-p[2],scale=.012/Math.hypot(dx,dz);
        p[0]-=dz*scale;
        p[2]+=dx*scale;
        assert.ok(along(analyzeCage(dent).hints,channel),profile+" "+channel);
      }
    }
  }
});

test("reindexing a rectangular section cannot turn a depth pinch into a width alert",()=>{
  for (let start=0;start<4;start++) {
    const at=i=>(i+4-start)%4;
    const perimeter={count:4,left:at(3),right:at(0),ridge:at(2),back:at(3),
      ties:{left:at(2),right:at(1),ridge:at(1),back:at(0)}};
    const rows=sample(20,t=>{
      const d=t===.5?.003:.008;
      const row=[[.01,t,-d],[.01,t,d],[-.01,t,d],[-.01,t,-d]];
      return row.slice(start).concat(row.slice(0,start));
    });
    const {hints}=analyzeCage({form:"lock",profile:"custom",transition:false,perimeter,rows});
    assert.ok(!hints.some(h=>["width","center","twist"].includes(h.channel)));
    const pinch=hints.find(h=>h.channel==="depth" && Math.abs(h.u-.5)<1e-6);
    assert.ok(pinch && Math.abs(pinch.before-.016)<1e-8 && Math.abs(pinch.at-.006)<1e-8);
  }
});

test("slanted custom loops can share width and depth extrema without hiding a pinch",()=>{
  const perimeter={count:4,left:2,right:0,ridge:0,back:2};
  const rows=sample(32,t=>{
    const d=t===.5?.003:.016;
    return [[.025,t,.025],[-d,t,d],[-.025,t,-.025],[d,t,-d]];
  });
  const {axes,hints}=analyzeCage({form:"lock",profile:"custom",transition:false,perimeter,rows});
  assert.deepEqual(axes,{width:"edge_chord",depth:"ring_span_perpendicular_to_chord"});
  assert.ok(along(hints,"depth"));
  assert.ok(!hints.some(h=>h.channel==="width"));
});

test("bad perimeter metadata cannot fall back to a legacy sample",()=>{
  const perimeter={count:3,left:2,right:0,ridge:1,back:0};
  const cage={form:"lock",profile:"fine",perimeter,transition:false,
    rows:sample(5,t=>[[1,t,0],[0,t,1],[-1,t,0]])};
  for (const change of [{transition:true},{form:"sheet"},{profile:"bevel"},{perimeter:null},
    {perimeter:undefined},{perimeter:{...perimeter,ridge:3}},{perimeter:{...perimeter,left:0}},
    {perimeter:{...perimeter,back:1}},{perimeter:{...perimeter,count:4}},{mirror:"yes"},
    {preserve_size:true},{preserve_size:1},
    {perimeter:{...perimeter,ties:{left:0}}},{perimeter:{...perimeter,ties:{ridge:3}}}])
    assert.throws(()=>analyzeCage({...cage,...change}),/截面/);
});

test("ten-point bevel catches shoulder dents and checks the closing strip",()=>{
  // 20 × 10 mm, in trace order from the left edge across the crest and back.
  const section=[[-10,-.9],[-7.5,1.65],[-2.3,4.6],[0,5.2],[2.3,4.6],
    [7.5,1.65],[10,-.9],[7.6,-3.6],[0,-4.8],[-7.6,-3.6]];
  const rows=sample(10,t=>section.map(([x,y])=>[x/1000,t*.1,-y/1000]));
  const cage={form:"lock",profile:"bevel",rows};
  assert.deepEqual(analyzeCage(cage).hints,[]);
  for (const [rail,strip] of [[2,"strip3"],[4,"strip4"],[7,"strip8"],[9,"strip9"],[0,"strip10"]]) {
    const dent=structuredClone(cage);
    dent.rows[5][rail][2]+=.004;
    const {hints}=analyzeCage(dent);
    assert.ok(along(hints,strip),strip);
    if (rail===4) assert.ok(hints.every(h=>h.channel.startsWith("strip")));
  }
  assert.throws(()=>analyzeCage({...cage,form:"sheet"}),/截面/);
  assert.throws(()=>analyzeCage({...cage,rows:rows.map(r=>r.slice(0,6))}),/截面/);
});

test("distinguish rapid roll from an ordinary bend, steady roll and linear taper",()=>{
  const turn=fn=>analyzeCage(sheet((row,t)=>{
    const angle=fn(t),c=Math.cos(angle),s=Math.sin(angle);
    for (const p of row) [p[0],p[2]]=[c*p[0]-s*p[2],s*p[0]+c*p[2]];
  })).hints;
  assert.deepEqual(turn(t=>t*Math.PI/3),[]);
  assert.ok(along(turn(t=>Math.max(0,Math.min(1.3,(t-.5)*18))),"twist"));
  const arc=sheet((row,t)=>{
    for (const p of row) [p[0],p[1]]=[(1+p[0])*Math.sin(t*1.4),(1+p[0])*Math.cos(t*1.4)];
  });
  assert.deepEqual(analyzeCage(arc).hints,[]);
  assert.deepEqual(analyzeCage(sheet((row,t)=>row.forEach(p=>p[0]*=1-.95*t))).hints,[]);
});

const camera=["正面",0,0,0,1.201,0,0];
function strip(id,left,right,z,top=.22,bottom=-.22) {
  return {id,nodeName:"node"+id,idx:[0,1,2,2,1,3],
    points:[left,top,z,right,top,z,left,bottom,z,right,bottom,z]};
}
const spec={selected:["0"],axis:"x",rows:[430,770],window:[430,735],edge:"min",probe:600};
function full(model) {
  const depth=new Float64Array(size*size);
  return {...raster(model,camera,[],size,null,depth),depth};
}

test("split at a partial occluder instead of diagnosing a bend and never join through a lost span",()=>{
  const model={parts:[strip("0",-.1,.1,0),strip("1",-.2,0,.02,.1,-.1)]};
  const frame=full(model);
  const r=profile(model,camera,frame,spec);
  assert.deepEqual(r.turns,[]);
  assert.equal(r.breaks.filter(b=>b.reason==="occlusion").length,2);
  assert.equal(r.samples[170].blockedBy,"1");
  assert.equal(project(model,camera,frame,[-.05,0,0],["0"]).state,"occluded");
  assert.equal(project(model,camera,frame,[.09,0,0],["0"]).state,"same-part");
  assert.equal(project(model,camera,frame,[1,0,0],["0"]).state,"outside");
  const blocked=profile(model,camera,frame,{...spec,window:[510,560]});
  assert.ok(blocked.breaks.some(b=>b.reason==="lost"));
  assert.equal(blocked.samples[170].seen,0);
  assert.equal(blocked.samples[170].focus,null);
  assert.equal(blocked.samples[170].pixels,null);
});

test("an unrelated far layer in the selected set does not make a visible edge an occlusion",()=>{
  const model={parts:[strip("0",-.08,.1,.1),strip("1",-.13,.08,-.2),strip("2",-.2,.04,.01)]};
  const result=profile(model,camera,full(model),{...spec,selected:["0","1"]});
  assert.equal(result.samples[80].neighbor,"2");
  assert.equal(result.samples[80].blockedBy,null);
});

test("the same bend behind a clip still prompts review, with the camera and blocker attached",()=>{
  const camera=["正面",0,.5,0,1.2,0,0];
  const parts=[strip("0",-.1,.1,0,1,0),strip("1",-.2,.2,.2,.57,.43)];
  const cage={...sheet((row,t)=>row.forEach(p=>p[0]+=.45*Math.abs(t-.5))),node:"node0"};
  const controls={version:1,sha256:"head",cages:[cage]};
  const plan={version:1,sha256:"head",views:[{camera}]};
  const r=analyze({parts},"head",plan,controls);
  const id=r.traces[0].hints.find(h=>h.channel==="center").id;
  const event=r.views[0].locations.find(l=>l.id===id);
  assert.equal(event.state,"occluded");
  assert.equal(event.frontPart,"1");
  assert.equal(r.parts[1].nodeName,"node1");
  assert.equal(r.traces[0].rows,cage.rows.length);
  assert.deepEqual(r.traces[0].axes,{width:"edge_chord",depth:"ridge_height_perpendicular_to_chord"});
  assert.throws(()=>analyze({parts:parts.slice(1)},"head",plan,controls),/放样节点/);
});

test("zero selected pixels, a real gap and a change of boundary owner stay distinct",()=>{
  const parts=[strip("0",-.1,-.02,0),strip("1",.02,.1,0),strip("2",-.12,-.01,.1,.2,.02)];
  const m={parts},frame=full(m);
  const r=profile(m,camera,frame,{...spec,selected:["0","1","2"],window:[595,605]});
  assert.equal(r.samples[100].seen,0);
  assert.deepEqual(r.samples[100].focus.parts,["2","1"]);
  assert.deepEqual(r.samples[200].focus.parts,["0","1"]);
  const wide=profile(m,camera,frame,{...spec,selected:["0","1","2"]});
  assert.ok(wide.breaks.some(b=>b.reason==="owner"));
  assert.deepEqual(wide.turns,[]);
});

test("a connected fork keeps separate trunk and tip locations on the same node",()=>{
  const mesh={parts:[strip("0",-.2,.2,0,1,0)]};
  const plan={version:1,sha256:"fork",views:[{camera}]};
  const cages=["trunk","first","second"].map(region=>({node:"node0",region,...sheet((row,t,d)=>{
    if (region==="second") row[0][0]+=.06*d;
  })}));
  const report=analyze(mesh,"fork",plan,{version:1,sha256:"fork",cages});
  assert.deepEqual(report.traces.map(t=>t.region),["trunk","first","second"]);
  assert.deepEqual(report.traces.filter(t=>t.hints.length).map(t=>t.region),["second"]);
  assert.ok(report.traces.every(t=>t.name==="node0" && t.target[0]==="0"));
  assert.deepEqual(report.views[0].locations.map(p=>p.id),report.traces[2].hints.map(h=>h.id));
});

test("profile localizes an angular edge and tracks an opening without silently picking the next one",()=>{
  const kink=strip("0",-.12,.1,0);
  kink.points.push(0,0,0);
  kink.idx=[0,1,4,4,1,3,4,3,2];
  const m={parts:[kink,strip("1",-.22,-.2,0)]};
  const frame=full(m);
  const result=profile(m,camera,frame,{...spec,selected:["0","1"],probe:460});
  assert.ok(result.turns.some(h=>Math.abs(h.point[1]-600)<5));
  assert.deepEqual(result.samples[170].focus.parts,["1","0"]);
  assert.ok(result.sweeps.some(h=>h.reach.every(r=>r>50)));
  assert.equal(profile(m,camera,frame,{...spec,selected:["0","1"]}).samples[170].focus,null);
});

test("validate explicit mesh edges, camera and geometry versions, then link hints to views",()=>{
  const mesh={parts:[strip("0",-.1,.1,0)]}, plan=init(mesh,"head");
  const edge={part:"0",vertices:[0,1,3]};
  assert.throws(()=>edgePoints(mesh,{...edge,vertices:[0,3,1]}),/没有网格边/);
  assert.throws(()=>edgePoints(mesh,{...edge,vertices:[0,1,0]}),/顶点号/);
  assert.throws(()=>analyze(mesh,"other",plan),/版本/);
  assert.throws(()=>analyze(mesh,"head",plan,{version:1,sha256:"edited",cages:[]}),/控制笼/);
  assert.throws(()=>analyze(mesh,"head",plan),/请提供/);
  plan.edges=[edge];
  plan.views=[{camera}];
  const before=structuredClone(mesh);
  const r=analyze(mesh,"head",plan);
  assert.equal(r.traces[0].hints.length,1);
  assert.equal(r.traces[0].axes,undefined);
  assert.equal(r.views[0].locations[0].id,r.traces[0].hints[0].id);
  assert.deepEqual(mesh,before);
  plan.views[0].profiles=[{...spec,selected:["missing"]}];
  assert.throws(()=>analyze(mesh,"head",plan),/可见边/);
});
