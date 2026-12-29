// SPDX-License-Identifier: Apache-2.0
// Read-only evidence. Indices refer to this exact VRM, not to a Blender mesh.
import { focusIssue, landmarks, supportGap } from "./joint_checks.js";
import { weights } from "./motion_delta.js";
import { seamCandidates, screenMinMm } from "./strain_metrics.js";

const mm=x=>Math.round(x*1e6)/1000;
const distance=(a,b)=>Math.hypot(...a.map((v,i)=>v-b[i]));
const linkKey=(a,b)=>a+"/"+b;
const vertexKey=(part,i)=>part+"/"+i;

export function structureFrames(plan,mode,c,end) {
  const frames=new Set([0,end,c.frame]);
  for(const f of [c.frame-1,c.frame+1]) if(f>=0 && f<=end) frames.add(f);
  for(const p of landmarks(plan)) {
    if(p.mode===mode && p.zone===c.zone && p.side===c.side && p.source==="pose") frames.add(p.frame);
  }
  if(mode==="crouch") {
    const {down,up,peak,hold,late}=plan.phases;
    for(const f of [...down,...up,peak,hold,late]) frames.add(f);
  }
  return [...frames].sort((a,b)=>a-b);
}

// Only traverse actual triangle edges. Coincident vertices (UV splits,
// clothing, neighbouring parts) remain separate witnesses, never shortcuts.
export function neighbourhood(graph,seeds) {
  const ring=new Map(seeds.map(i=>[i,0]));
  for(const [i,d] of ring) {
    if(d===2) continue;
    for(const j of graph[i]) if(!ring.has(j)) ring.set(j,d+1);
  }
  return ring;
}

// Total variation, not a quality score. A sharp boundary can be intentional.
export function weightShift(a,b) {
  const delta=new Map(a);
  for(const [bone,value] of b) delta.set(bone,(delta.get(bone)||0)-value);
  return [...delta.values()].reduce((s,v)=>s+Math.abs(v),0)/2;
}

function influence(ref,roles,duplicates) {
  const list=[];
  for(const [bone,value] of weights(ref.part,ref.i)) {
    const role=roles.get(bone)??null;
    list.push({bone:bone?.name||null,role,value,...(duplicates.has(bone?.name)?{duplicate:true}:{})});
  }
  return list.sort((a,b)=>b.value-a.value);
}

function ambiguous(list) {
  return !list.length || list.some(w=>!w.bone || w.duplicate || !Number.isFinite(w.value) || w.value<0) ||
    new Set(list.map(w=>w.bone)).size!==list.length ||
    Math.abs(list.reduce((sum,w)=>sum+w.value,0)-1)>.0001;
}

function blend(a,b,t) {
  const result=new Map();
  for(const [list,f] of [[a,1-t],[b,t]]) for(const w of list) {
    const q=result.get(w.bone) || {...w,value:0};
    q.value+=f*w.value;
    result.set(w.bone,q);
  }
  return [...result.values()].filter(w=>w.value>0).sort((a,b)=>b.value-a.value);
}

export function structureIndex(patch,roles,tracker) {
  const {edges,refs}=patch;
  const expected=new Set([...(patch.allowed||[])].map(b=>roles.get(b)).filter(Boolean));
  const lookup=new Map(), graph=refs.map(()=>new Set());
  const rest=refs.map(r=>r.rest);
  const bind=refs.map(r=>tracker.bindPoint(r.part,r.i));
  const names=new Map(), duplicates=new Set();
  for(const rig of new Set(refs.map(r=>r.part.mesh.skeleton))) {
    for(const bone of rig.bones) {
      if(!bone?.name) continue;
      if(names.has(bone.name) && names.get(bone.name)!==bone) duplicates.add(bone.name);
      names.set(bone.name,bone);
    }
  }
  const rows=refs.map((r,i)=>{
    lookup.set(vertexKey(r.part.id,r.i),i);
    return {id:r.part.id,vertex:r.i,restM:rest[i].toArray(),bindM:bind[i].toArray(),weights:influence(r,roles,duplicates)};
  });
  for(let j=0;j<edges.length;j+=2) {
    const a=edges[j],b=edges[j+1];
    if(a!==b) {graph[a].add(b); graph[b].add(a);}
  }
  // Singleton buckets also detect coincident indices in one primitive.
  // A split may have opened already in the extended pose.
  const coincident=new Map();
  for(const space of [bind,rest]) {
    const pairs=seamCandidates(rows.map((_,i)=>({ids:[i],bind:space})));
    if(!pairs) return {rows,lookup,graph,expected,clipped:patch.clipped,pairs:null};
    for(const [a,b] of pairs) coincident.set(linkKey(a.vertex,b.vertex),[a.vertex,b.vertex]);
  }
  return {rows,lookup,graph,expected,clipped:patch.clipped,pairs:[...coincident.values()]};
}

function targets(c) {
  const result=[];
  const focus=focusIssue(c.issues);
  for(const [view,v] of c.views.entries()) {
    for(const [metric,r] of Object.entries(v.readings)) {
      const issue=c.issues.find(q=>q.angle===v.shot.angle && q.metric===metric);
      const selected=issue?.lossPoint??(r.points.length===3?1:0);
      // Loss attribution may stop at the first inward point. A trial needs
      // the entire chord, including non-inward supports and hollow readings.
      const gaps=[];
      for(const [index,p] of r.points.entries()) {
        if(index===selected) continue;
        const gap=supportGap(r.points[selected],p,c.scaleMm);
        if(gap) gaps.push({index,...gap});
      }
      for(const [index,p] of r.points.entries()) {
        const {part,edge,t,visibility}=p;
        result.push({view,metric,index,part,edge,t,visibility,
          issue:issue?.tag??null,separate:!!(gaps.length || issue?.separate?.length),
          ...(index===selected && gaps.length?{supportGaps:gaps}:{}),
          primary:index===selected,loss:issue?.lossPoint===index,
          focus:index===selected && (focus?issue===focus:metric===(v.readings.drop?"drop":"fold"))});
      }
    }
  }
  return result;
}

function localPoint(p,index,c,selfIntersection) {
  const {rows,graph,lookup,pairs}=index;
  const ids=p.edge.map(i=>lookup.get(vertexKey(p.part,i)));
  if(!graph[ids[0]]?.has(ids[1]) || !Number.isFinite(p.t) || p.t<0 || p.t>1)
    return {...p,limits:["edge"]};
  const ring=neighbourhood(graph,ids), limits=new Set();
  const nearby=pairs?.filter(([a,b])=>ring.has(a)||ring.has(b))??null;
  if(!nearby) limits.add("seams");
  if(p.visibility.status!=="visible") limits.add("visibility");
  if(c.outcome==="unknown" || c.flags.includes("layers")) limits.add("layers");
  if(selfIntersection) limits.add("selfIntersection");
  if(p.metric==="inner" || c.outcome==="fold") limits.add("inner");
  if(p.separate) limits.add("separate");
  if(p.metric==="jump" || p.metric==="narrow") limits.add("compound");
  if(p.issue && c.flags.includes("seam")) limits.add("jointSeam");
  if(c.views[p.view].readings[p.metric].points.some(q=>q.visibility.status!=="visible"))
    limits.add("support");
  const other=c.side==="left"?"right":"left";
  for(const i of ring.keys()) {
    if(index.clipped?.has(i)) limits.add("clipped");
    const list=rows[i].weights;
    if(ambiguous(list)) limits.add("weights");
    if(list.some(w=>!w.role)) limits.add("auxiliary");
    if(list.some(w=>w.role?.startsWith(other))) limits.add("opposite");
    if(index.expected.size && list.some(w=>w.role && !index.expected.has(w.role))) limits.add("external");
  }
  if(nearby?.length) limits.add("coincident");
  const [a,b]=ids.map(i=>rows[i].weights);
  const influences=ambiguous(a)||ambiguous(b)?null:blend(a,b,p.t);
  return {...p,ids,influences,rings:[0,1,2].map(n=>[...ring.keys()].filter(i=>ring.get(i)===n)),
    pairs:nearby,limits:[...limits]};
}

// Record the exact baseline and controls for a later, single-variable
// experiment. Do not infer a direction, mutate a buffer or issue a plan.
export function experimentFor(p,rows) {
  if(!p.ids || !p.primary || !p.issue || p.limits.length) return null;
  const [a,b]=p.ids.map(i=>rows[i].weights);
  const common=a.filter(x=>b.some(y=>y.bone===x.bone && y.role===x.role));
  const transfers=[];
  for(const [i,x] of common.entries()) for(const y of common.slice(i+1)) {
    const roles=[x.role,y.role];
    const cap=Math.min(...[...a,...b].filter(w=>roles.includes(w.role)).map(w=>w.value));
    if(cap>0) transfers.push({roles,maxSymmetricFraction:cap});
  }
  return transfers.length?{transfers,seeds:p.ids,context:p.rings[1],boundary:p.rings[2]}:null;
}

export function structureCase(c,index,frames,referenceCuts=[]) {
  const {rows,graph}=index;
  const intersects=cut=>cut?.selfIntersection;
  const selfIntersection=c.cuts?.some(intersects) || referenceCuts.some(intersects);
  const points=targets(c).map(p=>localPoint(p,index,c,selfIntersection));
  const used=new Set(), links=new Map(), seams=new Map();
  const named=i=>rows[i].weights.map(w=>[w.bone,w.value]);
  function link(a,b,group) {
    const key=linkKey(a,b);
    if(!group.has(key)) {
      const gap=distance(rows[a].restM,rows[b].restM);
      const uncertain=ambiguous(rows[a].weights)||ambiguous(rows[b].weights);
      const bindMm=mm(distance(rows[a].bindM,rows[b].bindM));
      group.set(key,{a,b,restMm:mm(gap),bindMm,weightShift:uncertain?null:weightShift(named(a),named(b)),lengthMm:[]});
    }
    return key;
  }
  for(const p of points) {
    if(!p.ids) continue;
    const region=new Set(p.rings.flat());
    p.links=[];
    for(const i of region) {
      used.add(i);
      for(const j of graph[i]) if(i<j && region.has(j)) p.links.push(link(i,j,links));
    }
    p.seams=p.pairs?.map(([a,b])=>{used.add(a); used.add(b); return link(a,b,seams);})??null;
    delete p.pairs;
    p.experiment=experimentFor(p,rows);
  }
  // Preserve the joint-wide seam witness separately. It may be on a
  // different surface from every profile sample, or the only active cue.
  let jointSeam=null;
  if(c.seam) {
    const ids=[c.seam.a,c.seam.b].map(q=>index.lookup.get(vertexKey(q.id,q.vertex)));
    if(ids.every(k=>k!=null)) {
      for(const k of ids) used.add(k);
      jointSeam=link(Math.min(...ids),Math.max(...ids),seams);
    }
  }
  const poses=[], reference=new Map();
  const edges=[...links.values(),...seams.values()];
  for(const {frame,originM,axis,at} of frames) {
    poses.push({frame,originM,axis});
    for(const e of edges) e.lengthMm.push(mm(distance(at(e.a),at(e.b))));
    for(const p of points) {
      if(!p.ids) continue;
      const [a,b]=p.ids.map(at);
      const worldM=a.map((v,i)=>v+(b[i]-v)*p.t);
      const d=worldM.map((v,i)=>v-originM[i]);
      const station=d.reduce((s,v,i)=>s+v*axis[i],0);
      const radius=Math.hypot(...d.map((v,i)=>v-station*axis[i]));
      if(frame===null) reference.set(p,radius);
      (p.trace??=[]).push({worldM,radiusMm:mm(radius),inwardMm:mm(reference.get(p)-radius)});
    }
  }
  const current=poses.findIndex(p=>p.frame===c.frame);
  for(const p of points) {
    if(!p.ids) continue;
    const local=p.links.map(k=>links.get(k));
    // Retain both extremes. A strong transition may sit on a flank or
    // beside the seed. Compare only nondegenerate lengths on real edges.
    const byShift=local.filter(e=>e.weightShift!=null).sort((a,b)=>b.weightShift-a.weightShift);
    const ratio=e=>e.lengthMm[current]/e.restMm;
    const byLength=local.filter(e=>e.restMm>screenMinMm).sort((a,b)=>ratio(a)-ratio(b));
    const key=e=>e?linkKey(e.a,e.b):null;
    p.extremes={transition:key(byShift[0]),shortestRatio:key(byLength[0]),longestRatio:key(byLength.at(-1))};
  }
  return {points,poses,jointSeam,vertices:Object.fromEntries([...used].map(i=>[i,rows[i]])),
    links:Object.fromEntries(links),seams:Object.fromEntries(seams)};
}

// Material points follow deformed edge endpoints. An averaged weight vector
// describes influences only and must not be used to reconstruct the position.
export function inspectStructure(sim,plan,{report,take},i,makePatch) {
  const c=report.cases[i], {sha,mode,fps}=report;
  if(!c || !sha || sha!==sim.sha256 || plan.sha!==sha || plan.fps!==fps || take.report.sha256!==sha ||
    mode!==take.report.action || report.physics!==false || fps!==take.report.fps ||
    !take.frames[0][c.frame] || c.views.some(v=>v.shot.frame!==c.frame ||
      v.shot.physics!==false || v.shot.mode!==mode)) throw Error("模型、动作或帧号不一致。");
  const source={sha,mode,fps,physics:false,frame:c.frame,side:c.side,zone:c.zone,
    motion:take.report.motion??null,shots:c.views.map(v=>v.shot)};
  const header={schema:1,source,reference:{mode:"raise",frame:0},trial:"notRun",
    protocol:{controls:["baseline","negative","positive","restore"],unit:"fraction",track:["fixedPoint","envelope"]}};
  if(!c.views.length) return {...header,missing:"patch",points:[]};
  try {
    sim.restore(sim.simulate("raise",false,true).frames[0][0]);
    const patch=makePatch(sim,c.side,c.zone,{section:true});
    if(!patch) return {...header,missing:"patch",points:[]};
    const index=structureIndex(patch,sim.boneRoles,sim.tracker);
    const parts={};
    for(const {part} of patch.refs) {
      if(parts[part.id]) continue;
      const {id,node,meshIndex,primitive,name,materialIndex}=part;
      parts[id]={node,meshIndex,primitive,name,materialIndex};
    }
    function* frames() {
      const selected=structureFrames(plan,mode,c,take.frames[0].length-1);
      for(const frame of [null,...selected]) {
        if(frame!==null) sim.restore(take.frames[0][frame]);
        const {origin,axis}=patch.update();
        if(!(axis.length()>1e-6)) throw Error("无法定位骨轴。");
        const at=k=>patch.positions[k].clone().multiplyScalar(patch.size).add(origin).toArray();
        const positions=new Map();
        yield {frame,originM:origin.toArray(),axis:axis.normalize().toArray(),at(k) {
          if(!positions.has(k)) positions.set(k,at(k));
          return positions.get(k);
        }};
      }
    }
    const data=structureCase(c,index,frames(),report.references?.[c.side+":"+c.zone]?.cuts);
    const expected=[...index.expected];
    const frame=data.poses.findIndex(q=>q.frame===c.frame);
    for(const p of data.points) {
      if(!p.ids) continue;
      const read=c.views[p.view].readings[p.metric].points[p.index];
      if(!(distance(p.trace[frame].worldM,read.worldM)<.00001) ||
         !(distance(p.trace[0].worldM,read.restM)<.00001))
        throw Error("原边或平举位置不一致，请重新复查。");
    }
    return {...header,parts,expected,...data,...(!data.points.length?{missing:"readings"}:{})};
  } finally {
    sim.restore(take.frames[0][c.frame]);
  }
}
