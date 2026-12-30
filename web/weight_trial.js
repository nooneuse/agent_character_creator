// SPDX-License-Identifier: Apache-2.0
import { casesFor, landmarks, supportGap } from "./joint_checks.js";
import { measureJobs } from "./joint_review.js";
import { inspectStructure } from "./joint_structure.js";
import { bindOnEdge } from "./joint_trace.js";
import { sectionEvidence } from "./joint_changes.js";
import { signals } from "./profile_metrics.js";
import { jointPatch, scanProfiles } from "./rig_profiles.js";
import { weightPlan } from "./weight_plan.js";
import { prepareTransfers, controls } from "./weight_patch.js";

const mm=n=>Math.round(n*1000)/1000;
function sample(q,i,anchor) {
  const now=q?.trace?.[i];
  if(!q?.reference || !now) return {missing:q?.missing||"patch"};
  return {worldM:now.worldM,restM:q.reference.worldM,visibility:q.visibility.status,
    ...(anchor && {fromBaselineMm:mm(anchor.reference.radiusMm-now.radiusMm)}),
    radiusMm:mm(now.radiusMm),inwardMm:mm(q.reference.radiusMm-now.radiusMm),contactMm:q.contactMm};
}

function observation(c,p,anchors,bind,matrix) {
  const {frame,priority,phase,flags,side,zone,scaleMm,ratios,seam,contact}=c;
  const at=c.history.findIndex(h=>h.frame===frame);
  const views=c.views.map(v=>{
    const {angle}=v.shot;
    const metrics=Object.fromEntries(Object.entries(v.values).map(([k,x])=>[k,x==null?null:mm(x*scaleMm)]));
    // Follow all support points on the original chord even if the
    // strongest current notch is no longer near the initial surface.
    const fixed=v.fromPeer[p.metric]?.map((q,k)=>sample(q,at,anchors[k]))||[];
    const envelope=v.readings[p.metric]?.points.map(q=>{
      const {part,edge,t}=q;
      return {part,edge,t,bindM:bind(q),...sample(q,at)};
    })||[];
    const separate=envelope.some(q=>q.missing) || envelope.some(q=>
      supportGap(envelope[p.index],q,scaleMm));
    // Every pose has its own extrema. The target's arc cannot stand in
    // for the supporting edges of a different pose or metric.
    const supports=matrix?Object.fromEntries(Object.entries(v.readings).map(([k,r])=>
      [k,r.points.map(q=>({part:q.part,edge:q.edge,t:q.t,bindM:bind(q),visibility:q.visibility.status}))])):null;
    return {angle,shot:v.shot,mmPerPixel:v.mmPerPixel,metrics,fixed,envelope,separate,
      ...(matrix?{supports,active:Object.keys(v.readings).filter(k=>v.values[k]>=signals[k].level)}:{})};
  });
  return {frame,side,zone,phase,priority,flags,views,ratios,
    seamMm:seam?.gapMm??null,contact:contact?.state??null,
    sections:sectionEvidence(c.cuts),selfIntersection:c.cuts.some(cut=>cut.selfIntersection)};
}

// This entry point accepts only the live case, never an imported edit list.
// Reconstruct the patch and verify its pose before allocating any trial.
async function runControls(sim,plan,result,i,signal,progress=()=>{},limit,mix,wide,partner,site={}) {
  const {take,report}=result,c=report.cases[i],{mode}=report;
  let structure=inspectStructure(sim,plan,result,i,jointPatch);
  if(c.structure && JSON.stringify(c.structure)!==JSON.stringify(structure))
    throw Error("结构已变化，请重新取景。");
  c.structure??=structure;
  structure=withPartner(structure,partner);
  const point=site.point??structure.points.findIndex(q=>q.focus);
  const p=structure.points[point];
  if(site.point!=null && !p) throw Error("指定的取样点不存在。");
  const out={schema:1,source:structure.source,point,site,controls:[],warnings:p?.warnings||[]};
  if(!p?.experiment) return {...out,blocked:p?.limits.length?p.limits:[structure.missing||"noSignal"]};
  if(!c.views[p.view].readings[p.metric].points.every(q=>q.reference))
    return {...out,blocked:["support"]};
  const tPose=mode==="raise"?take:sim.simulate("raise",false,true);
  try {
    sim.restore(tPose.frames[0][0]);
    const prepared=prepareTransfers(sim,structure,p,c.scaleMm,limit,mix,wide,site);
    if(prepared.blocked) return {...out,blocked:prepared.blocked};
    const {side,zone,frame}=c;
    const fixed=c.views[p.view].readings[p.metric].points;
    const parts=new Map(sim.tracker.parts.map(part=>[part.id,part]));
    const bind=q=>bindOnEdge(sim.tracker,parts.get(q.part),q).toArray();
    const requests=structure.poses.slice(1).concat(partner?.poses.slice(1)||[]).map(q=>({side,zone,mode,frame:q.frame,source:"control"}));
    const guards=[...landmarks(plan).filter(q=>q.side===side && q.zone===zone && q.source==="pose"),
      ...report.cases.filter(q=>q.side===side && q.zone===zone && q.sources.includes("manual"))
        .map(q=>({mode,side,zone,frame:q.frame,source:"manual"}))];
    const cameras=new Map();
    const key=(angle,f)=>angle+"/"+f;
    for(const v of c.views) cameras.set(key(v.shot.angle,frame),v);
    const peer={
      // A moving joint should not fit the guard camera to the target's
      // old world coordinates. Re-skin its material points in this pose.
      frame:(track,f)=>({originM:track.frames[f].originM,points:{[p.metric]:fixed}}),
      localAnchors:()=>!!mix,
      lock:(track,f)=>cameras.get(key(track.angle,f)),
      cameraFor:(f,shot)=>sim.frameCamera(take,f,0,shot).camera,
      match:({part,edge,t})=>({part,edge,t})
    };
    const rows=await controls(prepared,async (copy,name)=>{
      progress(name);
      // Reuse the exact same captured bones, never advance the solver.
      copy.simulate=action=>action===mode?take:tPose;
      const scan=await scanProfiles(copy,mode,plan.phases,signal,[zone],mix?[...requests,...guards]:null);
      const jobs=casesFor(scan.report,[...requests,...guards],false);
      const {report:data}=await measureJobs(copy,plan,scan,jobs,signal,()=>{},peer);
      if(data.missing.length || data.cases.length!==jobs.length) throw Error("试验选区缺失。");
      for(const item of data.cases) for(const v of item.views)
        cameras.set(key(v.shot.angle,item.frame),{shot:v.shot,framing:v.framing});
      const frames=data.cases.map(item=>observation(item,p,fixed,bind,mix));
      const target=frames.find(q=>q.frame===frame).views[p.view];
      if(name==="baseline") {
        const metric=c.views[p.view].readings[p.metric];
        if(target.metrics[p.metric]!==mm(metric.value*c.scaleMm) ||
          target.envelope.some((q,k)=>q.part!==fixed[k].part || q.t!==fixed[k].t ||
            q.edge.join()!==fixed[k].edge.join() || q.visibility!=="visible") ||
          target.fixed.some(q=>q.visibility!=="visible") ||
          !target.fixed[p.index]?.worldM.every((v,k)=>Math.abs(v-fixed[p.index].worldM[k])<1e-5))
          throw Error("未复现原边、可见性或基线读数。");
      }
      return {frames};
    },signal);
    return {...out,patch:prepared.patch,controls:rows,restored:true};
  } finally {
    sim.restore(take.frames[0][c.frame]);
  }
}


function withPartner(s,partner) {
  if(!partner) return s;
  if(["sha","mode","side","zone","fps","physics"].some(k=>s.source[k]!==partner.source[k]) ||
     s.source.frame===partner.source.frame) throw Error("两处取样需来自同版同一关节的不同帧。");
  const vertices={...s.vertices};
  for(const [i,row] of Object.entries(partner.vertices||{})) {
    if(vertices[i] && JSON.stringify(vertices[i])!==JSON.stringify(row)) throw Error("两处的选区不一致。");
    vertices[i]=row;
  }
  return {...s,vertices,partner};
}

export async function weightTrial(sim,plan,result,i,signal,options={}) {
  const {progress,limit=.02,mix,wide,partner,site={},sign}=options;
  const trial=await runControls(sim,plan,result,i,signal,progress,limit,mix,wide,partner,site);
  if(wide) trial.wide=true;
  if(mix) trial.mix=mix;
  trial.limit=limit;
  const {structure,scaleMm}=result.report.cases[i];
  return {...trial,plan:weightPlan({weightTrial:trial,structure:withPartner(structure,partner),scaleMm},sign)};
}
