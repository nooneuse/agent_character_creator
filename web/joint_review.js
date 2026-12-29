// SPDX-License-Identifier: Apache-2.0
import { scanProfiles, scans } from "./rig_profiles.js";
import { profileShot } from "./profile_metrics.js";
import { prepareJoint } from "./joint_patch.js";
import { posedSurfaces, fitJointShot, visibleSurface } from "./joint_view.js";
import { changeReport, widthJobs, withWidths } from "./joint_changes.js";
import { followChord } from "./joint_trace.js";
import { pairJobs } from "./joint_plan.js";
import { assessJoint, casesFor, reviewGroups } from "./joint_checks.js";

// The same entry point serves Studio, automatic review and manual frame probes.
// Keep only one motion and a three-frame neighbourhood per joint in memory.
export async function reviewJoints(sim,plan,mode,requests,peaks,signal,progress=()=>{}) {
  const targets=requests.filter(r=>r.mode===mode);
  const zones=[...new Set([...(peaks?scans[mode]||[]:[]),...targets.map(r=>r.zone)])];
  const {report,take}=await scanProfiles(sim,mode,plan.phases,signal,zones);
  const jobs=casesFor(report,targets,peaks);
  return measureJobs(sim,plan,{report,take},jobs,signal,progress);
}

// One profile pass per model. Reuse the simulated clips for all supplemental frames.
export async function scanPair(sims,plans,selection,mode,signal,progress=()=>{}) {
  const peakZones=scans[mode]||[];
  const targets=selection.poses.flat().concat(selection.extra).filter(t=>t.mode===mode);
  const zones=[...new Set([...peakZones,...targets.map(r=>r.zone)])];
  if(!zones.length) throw Error("该动作没有关节取样，请补充部位帧。");
  const scansByRig=[];
  for(const [i,sim] of sims.entries()) {
    signal.throwIfAborted();
    progress(i);
    const scan=await scanProfiles(sim,mode,plans[i].phases,signal,zones);
    if(scan.report.sha!==plans[i].sha || scan.report.fps!==plans[i].fps ||
       (i && scan.take.frames[0].length!==scansByRig[0].take.frames[0].length))
      throw Error("模型或动作已变化，请重新检查。");
    scansByRig.push(scan);
  }
  return {scansByRig,pinManual:selection.pinManual,...pairJobs(scansByRig.map(s=>s.report),selection,peakZones)};
}

// Fit once to BOTH sets of projected extrema. Use the first model's camera
// throughout, just like Studio's side-by-side player. Retain its crop even
// if one graph has no samples, and do not assume the rigs have equal scale.
export async function measurePair(sims,plans,pair,surfaces,signal,progress) {
  const {scansByRig,jobs}=pair;
  const cameraFor=(frame,shot)=>sims[0].frameCamera(scansByRig[0].take,frame,0,shot).camera;
  // For a fresh experiment, reproduce its exact source crop at explicit
  // frames. A point leaving that crop must remain unverified.
  const pose=(t,f)=>[t.zone,t.side,f].join("/");
  const manual=new Set(pair.pinManual?pair.rows.filter(c=>c.manual).map(c=>pose(c,c.frame)):[]);
  const locked=new Map();
  const results=[];
  for(const [i,sim] of sims.entries()) {
    const other=scansByRig[1-i].report.tracks;
    const peer={
      frame:(track,f)=>other.find(t=>t.zone===track.zone && t.side===track.side && t.angle===track.angle)?.frames[f],
      localAnchors:(t,f)=>manual.has(pose(t,f)),
      lock:(t,f)=>locked.get(pose(t,f)+"/"+t.angle),
      cameraFor,match:p=>surfaces.edgeAt(1-i,p)
    };
    const expanded=widthJobs(scansByRig,jobs[i]);
    const result=await measureJobs(sim,plans[i],scansByRig[i],expanded,signal,
      (done,count)=>progress?.(i,done,count),peer);
    result.report.cases=withWidths(result.report.cases,jobs[i]);
    result.report.groups=reviewGroups(result.report.cases);
    if(!i && pair.pinManual) for(const c of result.report.cases) {
      if(manual.has(pose(c,c.frame))) for(const v of c.views)
        locked.set(pose(c,c.frame)+"/"+v.shot.angle,{shot:v.shot,framing:v.framing});
    }
    results.push(result);
  }
  return results;
}

export async function measureJobs(sim,plan,{report,take},jobs,signal,progress=()=>{},peer) {
  const {mode}=report;
  const tPose=(mode==="raise"?take:sim.simulate("raise",false,true)).frames[0][0];
  const requested=({side,zone})=>jobs.some(j=>j.side===side && j.zone===zone);
  const missing=report.missing.filter(requested);
  const coverage=report.tracks.filter(requested).map(({zone,side,angle,coverage,frames})=>
    ({zone,side,angle,coverage,total:frames.length}));
  const joints=new Map(),references={},cases=[];
  for(const {zone,side} of jobs) {
    const key=side+":"+zone;
    if(joints.has(key) || missing.some(m=>m.side===side && m.zone===zone)) continue;
    sim.restore(tPose);
    const joint=prepareJoint(sim,side,zone);
    if(!joint) { missing.push({zone,side}); continue; }
    const {cuts,contact,angle}=joint.reference;
    references[key]={cuts,contact,angle};
    joints.set(key,{joint,cache:new Map(),tracks:report.tracks.filter(t=>t.zone===zone && t.side===side)});
  }
  const frames=take.frames[0];
  let current=-1, surfaces, owners;
  for(const [i,job] of jobs.entries()) {
    signal.throwIfAborted();
    const {zone,side,frame}=job,key=side+":"+zone;
    const match=joints.get(key);
    if(!match?.tracks.length) {
      cases.push({...job,outcome:"unknown",flags:["ambiguous"],views:[]});
      continue;
    }
    const {joint,cache,tracks}=match, {scaleMm,label,parts}=tracks[0];
    const neighbours=[];
    for(const f of cache.keys()) if(f<frame-1) cache.delete(f);
    for(let f=Math.max(0,frame-1);f<=Math.min(frame+1,frames.length-1);f++) {
      if(!cache.has(f)) {
        sim.restore(frames[f]);
        cache.set(f,joint.sample(f));
      }
      neighbours.push(f);
    }
    const {cuts,contact,strain,seam,seamPairs}=cache.get(frame);
    if(current!==frame) {
      sim.restore(frames[frame]);
      surfaces=posedSurfaces(sim.tracker);
      owners??=surfaces.map(({id,name,uncertain})=>({id,name,uncertain}));
      current=frame;
    }
    const views=tracks.map(track=>{
      const {originM,points,values}=track.frames[frame];
      const other=peer?.frame(track,frame);
      const targets=Object.values(points).flat().map(p=>p.worldM);
      if(other && !peer.localAnchors?.(track,frame)) targets.push(other.originM,...Object.values(other.points).flat().map(p=>p.worldM));
      const {shot,framing}=peer?.lock?.(track,frame)??fitJointShot(profileShot(mode,track,frame),originM,targets,
        s=>peer?peer.cameraFor(frame,s):sim.frameCamera(take,frame,0,s).camera);
      const screen=visibleSurface(surfaces,framing);
      const readings={};
      function sample(p) {
        const trace=neighbours.map(f=>cache.get(f).follow(p));
        const now=trace[neighbours.indexOf(frame)];
        const reference=joint.reference.follow(p);
        if(!p.worldM) {
          if(!now || !reference) return null;
          p={...p,worldM:now.worldM,restM:reference.worldM};
        }
        return {...p,visibility:screen.probe(p),reference,contactMm:now?.contactMm??null,trace};
      }
      for(const [metric,samples] of Object.entries(points)) {
        readings[metric]={value:values[metric],adjacent:neighbours.map(f=>track.frames[f].values[metric]),
          points:samples.map(sample)};
      }
      const {width}=track.frames[frame];
      const view={shot,framing,values,readings,n:screen.n,mmPerPixel:screen.mmPerPixel,
        widthMm:Number.isFinite(width)?Math.round(width*scaleMm*1000)/1000:null};
      if(peer) {
        view.fromPeer={};
        for(const [metric,chord] of Object.entries(other?.points||{}))
          view.fromPeer[metric]=followChord(chord,peer.match,sample);
      } else view.runs=screen.runs(new Set(parts.map(p=>p.id)));
      return view;
    });
    const {originM,phase}=tracks[0].frames[frame];
    const history=neighbours.map(f=>{
      const {contact,cuts,angle}=cache.get(f);
      return {frame:f,angle,...(peer?{axis:tracks[0].frames[f].axis}:{}),contact:contact?.state??null,
        area:cuts.map(c=>c.area)};
    });
    const sample={...job,label,phase,originM,scaleMm,parts,views,cuts,contact,history,seam,seamPairs,strain};
    cases.push({...sample,...assessJoint({...sample,reference:references[key]})});
    progress(i+1,jobs.length);
    await new Promise(resolve=>setTimeout(resolve,0));
  }
  signal.throwIfAborted();
  return {take,report:{schema:1,sha:sim.sha256,mode,fps:report.fps,physics:false,phases:plan.phases,
    missing,coverage,owners:owners||[],references,cases,groups:reviewGroups(cases),designIntent:null,
    status:"复看原动作、设计与历史参照。内折可以自然，接触不能排除外侧塌陷。"}};
}


// Analyse one action at a time. Keep the two takes for paired rendering only.
export async function compareJoints(sims,plans,selection,map,mode,signal,progress) {
  const pair=await scanPair(sims,plans,selection,mode,signal,progress);
  const results=await measurePair(sims,plans,pair,map,signal,progress);
  const report=changeReport(pair.rows,results.map(r=>r.report),map,selection.records);
  report.coverage.forEach((r,i)=>r.missingBones=plans[i].missing);
  return {report,takes:results.map(r=>r.take)};
}
