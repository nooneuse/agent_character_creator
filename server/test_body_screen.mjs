// SPDX-License-Identifier: Apache-2.0
import assert from "node:assert/strict";
import test from "node:test";
import { bodyOptions, parseClip } from "./body_screen.mjs";
import { scenarios } from "../web/skirt_motion.js";
import { library } from "../web/motion_library.js";
import { bodyCard, screeningPlan, compareValue, projectionChange, changeState,
  bodyHistory, clipFocus, postureChanges, samplePairs, coverageGaps, findings, shortlist, screenPages } from "../web/body_plan.js";

const clip={mode:"lift",start:150,frame:190,end:244,angle:90,physics:true,
  layer:"studio",region:"torso",xy:[.52,.52]};

test("all actions are screened and a delivery clip is added with its own physics and camera",()=>{
  const plan=screeningPlan(true,{clips:[parseClip(clip)]});
  const modes=plan.jobs.slice(1).map(j=>j.mode);
  assert.deepEqual(modes.slice().sort(),Object.keys(scenarios).sort());
  assert.equal(parseClip({...clip,region:""}).region,"");
  assert.equal(plan.jobs[0].physics,true);
  assert.equal(plan.jobs[0].end,244);
  assert.equal(plan.jobs[0].start,150);
  assert.ok(plan.jobs.slice(1).every(j=>!j.physics && j.start===0 && j.end===scenarios[j.mode][1]));
  const partial=screeningPlan(false);
  assert.equal(partial.missing.length,Object.keys(library).length);
  assert.ok(partial.jobs.every(j=>!(j.mode in library)));
  assert.throws(()=>screeningPlan(false,{modes:["lift"]}));
  const focus=screeningPlan(true,{modes:["pickup"]});
  assert.ok(focus.excluded.includes("lift"));
  assert.equal(focus.jobs.length,1);
});

test("a named elbow camera needs no extra click; a broad shot cannot guess a target",()=>{
  const local=parseClip({mode:"lift",frame:240,region:"leftElbow",angle:65,physics:true});
  assert.deepEqual(clipFocus(local,[]),[{region:"leftElbow",frame:240}]);
  assert.deepEqual(clipFocus({...local,region:"torso"},[]),[]);
  assert.deepEqual(clipFocus({...local,focus:"leftUpperArm"},[]),[{region:"leftUpperArm",frame:240}]);
  assert.deepEqual(clipFocus(clip,[{region:"chest"},{region:"chest"}]),[{region:"chest",frame:190}]);
  assert.deepEqual(clipFocus({...local,xy:[.5,.5]},[{missing:"未命中"}]),[]);
});

test("invalid shot, stale frame, mode, region, crop and partial diff stop before rendering",async()=>{
  for (const change of [{frame:-1},{mode:"constructor"},{end:600},{physics:1},{xy:[1,1.1]},
    {angle:Infinity},{tilt:-95},{focus:"toString"},{region:"userInput"},{layer:"other"},
    {start:225},{crop:{x:.8,y:0,zoom:2}}]) assert.throws(()=>parseClip({...clip,...change}));
  for (const args of [["--body-diff"],["--body","--mode","lift","--focus","run:chest:6"],
    ["--body","--mode","__proto__"],["--body","--focus","lift:leftElbow:-1"],
    ["--body","--focus","lift:head:190:ignored"],["--body","--bogus"]])
    await assert.rejects(bodyOptions(args));
  const {file,options}=await bodyOptions(["--body-diff","b.vrm","--focus","lift:leftElbow:190","--no-images"]);
  assert.equal(file,"b.vrm");
  assert.deepEqual(options.focus,[{mode:"lift",region:"leftElbow",frame:190}]);
  assert.equal(options.images,false);
});

test("prioritise independent structural cues without suppressing single frames",()=>{
  const job={id:"lift",mode:"lift",physics:false};
  const event=(frame,value,level=2)=>({start:frame,end:frame,peak:{frame,value,level}});
  const rows=findings({job,tracks:[
    {region:"chest",kind:"stretch",events:[event(10,50,1)]},
    {region:"chest",kind:"order",events:[event(30,-.2)]},
    {region:"leftElbow",kind:"width",events:[event(20,.55),event(25,.53)]},
  ]});
  assert.equal(rows.length,4);
  assert.deepEqual(shortlist(rows,2).map(r=>r.frame),[25,30]);
  const page=bodyCard({mode:"lift",region:"leftElbow",physics:true,frame:190},clip);
  assert.equal(page.cells[0].shot.region,"whole");
  assert.equal(page.cells[1].shot,clip);
  assert.equal(page.cells[6].shot.region,"rightElbow");
  assert.ok(page.cells.some(c=>c.shot.frame===189));
  assert.ok(page.cells.some(c=>c.shot.frame===191));
  const pages=screenPages({jobs:[job],reports:[{id:"lift",focus:[{frame:10,region:"chest"}]}],first:[rows,rows]});
  assert.equal(pages.length,4);
  assert.equal(pages[0].cells[0].shot.frame,10);
});

test("compare both sets of peaks and do not promote numerical change into repair",()=>{
  const track=(...frames)=>({report:()=>({events:frames.map(frame=>({peak:{frame}}))})});
  assert.deepEqual([...samplePairs(track(3,7),track(5,7))],[[3,[0]],[7,[0,1]],[5,[1]]]);
  const first={currentMm:36,value:.65,confirmations:4};
  const weak={currentMm:36.04,value:.651,confirmations:4};
  const better={currentMm:51,value:.93,confirmations:4};
  const state=(before,after,aligned=true)=>{
    const delta=compareValue("width",before,after,aligned);
    return changeState({kind:"width",region:"leftElbow",delta,before,after});
  };
  assert.equal(compareValue("width",first,weak,true),"negligible");
  assert.equal(state(first,weak),"persists");
  assert.equal(state(first,better),"replay");
  assert.equal(state(better,first),"risk");
  assert.equal(state(first,null),"unknown");
  assert.equal(state(first,better,false),"unknown");
});

test("the original camera can be unchanged, blocked or clipped even when a central cut changes",()=>{
  const a={widthMm:39,visible:true};
  const check=(patch,aligned=true)=>projectionChange(a,{...a,...patch},aligned).status;
  assert.equal(check({widthMm:38.97}),"negligible");
  assert.equal(check({widthMm:51}),"changed");
  assert.equal(check({widthMm:51,visible:false}),"occluded");
  assert.equal(check({widthMm:51,clipped:true}),"boundary");
  assert.equal(check({},false),"unknown");
  assert.equal(check({widthMm:undefined}),"unknown");
  assert.equal(coverageGaps([{missing:["手骨"],coverage:{leftKnee:{sectionEdges:50}}}],[{}]).length,2);
});

test("pose protection is versioned, scoped and independent of informal feedback",async()=>{
  const args=["--body","--project","demo","--expected-revision","14"];
  assert.deepEqual((await bodyOptions(args)).session,{id:"demo",revision:14});
  for (const bad of [args.slice(0,3),["--body","--expected-revision","14"],[...args.slice(0,-1),"0x10"]])
    await assert.rejects(bodyOptions(bad));
  const item={shot:clip,id:"p",kind:"defect",area:"胸前",note:"not for reports"};
  const [chest,arm,elbow,stale,conflict]=bodyHistory([item,{...item,area:"手臂"},
    {...item,area:"左肘窝"},{...item,motion_stale:true},
    {...item,area:"右肘",shot:{...clip,region:"leftHip"}}],screeningPlan(true).jobs);
  assert.deepEqual(chest.regions,["chest"]);
  assert.equal("note" in chest,false);
  assert.ok(arm.missing);
  assert.deepEqual(elbow.regions,["leftElbow"]);
  assert.ok(stale.missing && conflict.missing);
  for (const shot of [{...clip,frame:5000},{...clip,region:"leftHip"}])
    assert.ok(bodyHistory([{...item,shot}],screeningPlan(true).jobs)[0].missing);
});

test("critical poses stay independent when the outcome of an adjacent transition changes",()=>{
  const make=(frame,outcome)=>({frame,command:"crouch:left:hip:"+frame,region:"leftHip",outcome,phase:"蹲底"});
  const a={rows:[make(2,"urgent"),make(3,"check")]},b={rows:[make(2,"check"),make(3,"urgent")]};
  assert.deepEqual(postureChanges(a,b).map(q=>q.state),["replay","risk"]);
  assert.equal(postureChanges({rows:[]},b).length,2);
  b.rows[0].command="another";
  b.rows[1].outcome="unknown";
  assert.deepEqual(postureChanges(a,b).map(q=>q.state),["unknown","unknown"]);
});

test("group the same seam across regions and actions, preserve other locations and all intervals",()=>{
  const points=[{part:"x",vertex:4},{part:"y",vertex:0}];
  const make=(mode,region,frame,pts)=>findings({job:{mode,id:mode},tracks:[
    {region,kind:"gap",events:[{start:frame,end:frame,peak:{frame,points:pts,value:.15,level:2}}]},
  ]})[0];
  const rows=[make("lift","head",15,points),make("lift","neck",15,[...points].reverse()),
    make("run","neck",2,points),make("lift","neck",4,[points[0],{part:"y",vertex:9}])];
  const picks=shortlist(rows);
  assert.equal(picks.length,2);
  assert.equal(picks[0].motions,2);
  assert.equal(picks[0].intervals,2);
  assert.deepEqual(picks[0].regions,["head","neck"]);
  assert.equal(rows.length,4);
  assert.equal(rows[0].motions,undefined);
  const wrist={region:"leftWrist",kind:"stretch",level:2,value:8};
  assert.equal(shortlist([...rows,wrist],2)[1].region,wrist.region);
});
