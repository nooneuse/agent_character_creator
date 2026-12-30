// SPDX-License-Identifier: Apache-2.0
import { signals } from "./profile_metrics.js";

// Cue changes are independent. In particular a stronger contact, a smaller
// notch or a better score on a different frame can never cancel a warning.
export const changes={
  added:"新增提示", stronger:"局部增大", retained:"两稿均提示", switched:"测量位置变化",
  unknown:"证据不足", weaker:"局部减小", absent:"本稿未再提示", fold:"保留内折复看", quiet:"常规复看"
};
export const concerns={loss:"持续内收",collapse:"截面与投影收窄",twoViews:"双机位台阶",seam:"同位点分离"};
export const structuralChanges={selfIntersection:"截面自交",section:"截面缺测",contact:"接触状态变化"};
export const locationLimitMm=scaleMm=>scaleMm*.02;
export const limitations={
  pose:"姿态或尺度不同", evidence:"单稿证据不足", reading:"缺测", topology:"网格不对应", patch:"离开采样区",
  reference:"参照帧待核", location:"测量位置变化", edge:"两点不在同边或邻边", visibility:"遮挡或可见性待核", sample:"缺少采样点",
  seamLimit:"接缝候选点对超限"
};
const priority=p=>({P00:0,P0:1,P1:2,P2:3})[p]??4;
const present=p=>p && !p.missing;
const seen=p=>present(p) && p.visibility.status==="visible";
const round=n=>Math.round(n*1000)/1000;
const transition=([a,b])=>a?(b?"retained":"absent"):(b?"added":"quiet");

function sample(p) {
  if(!present(p)) return {missing:p?.missing||"sample"};
  const {visibility,worldM,reference,trace,contactMm}=p;
  return {visibility,worldM,contactMm,restRadiusMm:reference?.radiusMm??null,
    inwardMm:trace.map(q=>q && reference?round(reference.radiusMm-q.radiusMm):null)};
}

// The two directions have DIFFERENT source anchors. Always store states
// and weights in baseline/candidate order, irrespective of the anchor.
function chord(views,key,source,map,frameIndex) {
  const points=views[source].readings[key]?.points;
  if(!points) return null;
  const other=views[1-source].fromPeer[key];
  return points.map((p,j)=>{
    const {part,edge,t,restM}=p;
    const states=[sample(p),sample(other?.[j])];
    if(source) states.reverse();
    const point={part,edge,t,restM,states,...map.influence(source,p)};
    if(frameIndex>=0 && states.every(s=>seen(s) && s.inwardMm[frameIndex]!=null))
      point.deltaInwardMm=round(states[1].inwardMm[frameIndex]-states[0].inwardMm[frameIndex]);
    return point;
  });
}

const keyOf=(c,f=c.frame)=>[c.side,c.zone,f].join("/");
const widthFrame={narrow:()=>0,jump:f=>f-1};

// Width change depends on TWO frames. Include the supporting widths
// without promoting those extra frames to independently selected cases.
export function widthJobs(scans,jobs) {
  const all=new Map(jobs.map(c=>[keyOf(c),c]));
  for(const {report} of scans) for(const track of report.tracks) {
    for(const c of jobs) {
      if(c.side!==track.side || c.zone!==track.zone) continue;
      for(const [metric,when] of Object.entries(widthFrame)) {
        const value=track.frames[c.frame].values[metric];
        if(!Number.isFinite(value) || (!c.manual && value<signals[metric].level)) continue;
        const frame=when(c.frame), key=keyOf(c,frame);
        if(frame>=0 && !all.has(key))
          all.set(key,{side:c.side,zone:c.zone,frame,events:[],sources:["width"],priority:""});
      }
    }
  }
  return [...all.values()].sort((a,b)=>a.frame-b.frame);
}

export function withWidths(measured,jobs) {
  const all=new Map(measured.map(c=>[keyOf(c),c]));
  return jobs.map(job=>{
    const c=all.get(keyOf(job));
    for(const view of c.views) {
      view.widths={};
      for(const [metric,when] of Object.entries(widthFrame)) {
        if(!view.readings[metric]) continue;
        const ref=all.get(keyOf(c,when(c.frame)));
        const v=ref?.views.find(v=>v.shot.angle===view.shot.angle);
        if(!v) continue;
        const {frame,history,phase,scaleMm}=ref;
        view.widths[metric]={frame,history,phase,scaleMm,shot:v.shot,widthMm:v.widthMm,
          points:(v.readings.narrow || v.readings.jump)?.points,
          other:v.fromPeer.narrow || v.fromPeer.jump};
      }
    }
    return c;
  });
}

function compareLocations(a,b,map,limit,reasons) {
  const locations=a.map((p,i)=>map.location(p,b[i]));
  for(const m of locations) {
    if(m.kind==="unmatched") reasons.add("topology");
    else if(m.kind==="part" || m.bindMm>limit) reasons.add("location");
    else if(!["edge","adjacent"].includes(m.kind)) reasons.add("edge");
  }
  return locations;
}

function widthSupport(views,key,map,limit) {
  const refs=views.map(v=>v.widths?.[key]);
  if(!refs.every(r=>r?.points && r.other)) return {reasons:["reading"]};
  const [a,b]=refs, reasons=new Set();
  if(!samePose(refs) || JSON.stringify(a.shot)!==JSON.stringify(b.shot)) reasons.add("pose");
  if(!refs.every(r=>r.points.every(seen) && r.other.every(seen))) reasons.add("visibility");
  const locations=compareLocations(a.points,b.points,map,limit,reasons);
  // A larger width loss can be entirely due to a wider starting pose.
  // Report both spans, never clear a flag or infer unchanged anatomy.
  const widthsMm=[views,refs].map(pair=>pair.map(r=>r.widthMm??null));
  return {shot:a.shot,locations,reasons:[...reasons],widthsMm};
}

function projection(views,rigs,key,map,limitReason) {
  const values=views.map(v=>v.readings[key]);
  const mm=values.map((r,i)=>r?round(r.value*rigs[i].scaleMm):null);
  const active=values.map(r=>r?r.value>=signals[key].level:null);
  const at=limitReason?-1:rigs[0].history.findIndex(h=>h.frame===rigs[0].frame);
  const anchors=views.map((_,i)=>chord(views,key,i,map,at));
  const reasons=new Set(limitReason?[limitReason]:[]);
  const item={metric:key,mm,active,anchors,change:"unknown"};
  for(const group of anchors) {
    if(!group) { reasons.add("reading"); continue; }
    for(const p of group) for(const state of p.states)
      if(!seen(state)) reasons.add(state.missing || "visibility");
  }
  if(values.every(Boolean)) {
    // Same primitive alone is insufficient. Check both endpoints as well
    // as the centre against the undeformed surface, including thin layers.
    const limit=locationLimitMm(Math.min(...rigs.map(r=>r.scaleMm)));
    item.locations=compareLocations(values[0].points,values[1].points,map,limit,reasons);
    if(Object.hasOwn(widthFrame,key)) {
      item.reference=widthSupport(views,key,map,limit);
      if(item.reference.reasons.length) reasons.add("reference");
    }
    item.shifted=reasons.has("location");
    if(item.shifted) item.change="switched";
  }
  item.reasons=[...reasons];
  if(reasons.size) return item;
  item.deltaMm=round(mm[1]-mm[0]);
  const epsilon=Math.max(...views.map(v=>v.mmPerPixel))*.5;
  item.change=transition(active);
  if(item.change==="retained" && Math.abs(item.deltaMm)>epsilon)
    item.change=item.deltaMm>0?"stronger":"weaker";
  return item;
}

// Compare each station independently. A previously missing cut can start
// intersecting and a different station can fail while the count stays flat.
export function sectionEvidence(cuts=[]) {
  return {
    intersections:cuts.flatMap((cut,i)=>cut?.selfIntersection?[i]:[]),
    missing:cuts.flatMap((cut,i)=>cut?.area==null?[i]:[])
  };
}

export function structuralRisks(a,b) {
  const risks=[];
  const added=field=>(b.sections?.[field]||[]).filter(i=>!a.sections?.[field]?.includes(i));
  const intersections=added("intersections");
  if(intersections.length || (b.selfIntersection && !a.selfIntersection))
    risks.push({key:"selfIntersection",indices:intersections});
  const missing=new Set(added("missing"));
  a.ratios?.forEach((x,i)=>{ if(x!=null && b.ratios?.[i]==null) missing.add(i); });
  if(missing.size) risks.push({key:"section",indices:[...missing]});
  const state=r=>typeof r.contact==="string"?r.contact:r.contact?.state??null;
  const before=state(a),after=state(b);
  if(before!==after) risks.push({key:"contact",before,after});
  return risks;
}

function summary(c) {
  const {phase,priority,events,sources,outcome,flags,parts,scaleMm,issues,ratios,history,strain,seam,seamPairs}=c;
  const contact=c.contact && {state:c.contact.state,opposed:c.contact.opposed,crossings:c.contact.crossings,
    distanceMm:c.contact.distanceMm};
  return {phase,priority,events,sources,outcome,flags,parts,scaleMm,issues,ratios,history,strain,seam,seamPairs,contact,
    sections:sectionEvidence(c.cuts)};
}

function samePose(rigs) {
  const [a,b]=rigs;
  if(a.phase!==b.phase || Math.abs(a.scaleMm-b.scaleMm)>.001) return false;
  return a.history.length>0 && a.history.length===b.history.length && a.history.every((p,i)=>{
    const q=b.history[i];
    return p.frame===q.frame && p.angle!=null && q.angle!=null && Math.abs(p.angle-q.angle)<.01 &&
      p.axis?.length===3 && q.axis?.length===3 && p.axis.every((x,k)=>Math.abs(x-q.axis[k])<.0002);
  });
}

// Location and evidence describe every retained measurement, even below
// the warning threshold. Only active measurements contribute shape cues.
export function changeTags({limitReason,signals,views,rigs}) {
  const tags=new Set();
  if(limitReason) tags.add("unknown");
  for(const signal of signals) tags.add(signal.change);
  for(const view of views) for(const item of view.metrics) {
    if(item.shifted || item.reference?.reasons.includes("location")) tags.add("switched");
    if(item.reasons.some(reason=>reason!=="location")) tags.add("unknown");
    if(!item.active.some(Boolean)) continue;
    if(item.metric==="inner" && rigs.every(c=>c.outcome==="fold")) tags.add("fold");
    else if(!limitReason) tags.add(item.change);
  }
  return tags.size?[...tags]:["quiet"];
}

export function jointChange(row,rigs,map) {
  const result={...row,rigs:rigs.map(summary),views:[],signals:[]};
  const available=rigs.every(c=>c.views.length===2);
  const compatible=available && samePose(rigs);
  result.samePose=compatible;
  const limitReason=!available?"reading":!compatible?"pose":rigs.some(c=>c.outcome==="unknown")?"evidence":null;
  result.limitReason=limitReason;
  for(const key of Object.keys(concerns)) {
    // Zero pairs is a completed search. Null means the search hit its
    // pair limit and says nothing about separation or the other metrics.
    const active=rigs.map(c=>key==="seam" && c.seamPairs===null?null:c.flags.includes(key));
    if(active.includes(null)) {
      result.signals.push({key,active,change:"unknown",reason:"seamLimit"});
      continue;
    }
    if(!active.some(Boolean)) continue;
    const change=limitReason?"unknown":transition(active);
    result.signals.push({key,active,change});
  }
  // A failed cut can itself make the projection inconclusive. Preserve
  // observed changes on compatible poses even when the contour is unknown.
  if(compatible) for(const risk of structuralRisks(...result.rigs))
    result.signals.push({...risk,active:[false,true],change:"added"});
  if(available) for(let i=0;i<2;i++) {
    const views=rigs.map(c=>c.views[i]);
    const {shot,framing,n,mmPerPixel}=views[0];
    if(JSON.stringify(shot)!==JSON.stringify(views[1].shot) || n!==views[1].n ||
       mmPerPixel!==views[1].mmPerPixel) throw Error("关节复查机位不一致。");
    const metrics=[];
    for(const key of Object.keys(signals)) {
      const active=views.some(v=>v.readings[key]?.value>=signals[key].level);
      // An explicit trial may use a quiet flank. Retain both sets of anchors.
      if(!row.manual && !active && key!=="fold" && key!=="drop") continue;
      if(!views.some(v=>v.readings[key])) continue;
      metrics.push(projection(views,rigs,key,map,limitReason));
    }
    // A weight trial guards even sub-threshold readings. Retain the raw
    // values for explicit frames without creating extra diagnostic cues.
    const readingsMm=row.manual && views.every(v=>v.values)?views.map((v,j)=>
      Object.fromEntries(Object.entries(v.values).map(([k,x])=>[k,x==null?null:round(x*rigs[j].scaleMm)]))):null;
    result.views.push({shot,framing,n,mmPerPixel,metrics,...(readingsMm?{readingsMm}:{})});
  }
  result.tags=changeTags(result);
  return result;
}

// Group only for navigation. Exact rows and distinct P00s stay accessible.
// One occurrence can appear under multiple filters, never merge adjacent sides.
export function orderChanges(rows) {
  const urgent=c=>c.rigs.some(r=>r.outcome==="urgent");
  const rank=c=>Object.keys(changes).findIndex(k=>c.tags.includes(k));
  return rows.map((_,i)=>i).sort((i,j)=>{
    const a=rows[i], b=rows[j];
    return Number(b.priority==="P00")-Number(a.priority==="P00") || Number(urgent(b))-Number(urgent(a)) ||
      priority(a.priority)-priority(b.priority) || Number(b.manual)-Number(a.manual) ||
      Number(!!b.entries.length)-Number(!!a.entries.length) || rank(a)-rank(b) || i-j;
  });
}

export function changeReport(rows,reports,map,records) {
  const [{mode,fps},other]=reports;
  if(other.mode!==mode || other.fps!==fps || reports.some(r=>r.physics!==false || r.cases.length!==rows.length))
    throw Error("对照报告不完整。");
  const cases=rows.map((row,i)=>{
    const rigs=reports.map(r=>r.cases[i]);
    if(rigs.some(c=>c.side!==row.side || c.zone!==row.zone || c.frame!==row.frame))
      throw Error("两稿关节或帧号不一致。");
    return jointChange(row,rigs,map);
  });
  const coverage=reports.map(({sha,phases,missing,coverage},i)=>({
    sha,phases,missing,coverage,selected:rows.filter(r=>r.selected[i]).length,
    supplemented:rows.filter(r=>!r.selected[i]).length,
  }));
  return {schema:1,mode,fps,physics:false,coverage,correspondence:{parts:map.parts,missing:map.missing},
    records,cases,order:orderChanges(cases),
    status:"按基线、本稿排列。提示变化供复核，不能抵消结构问题。需另看历史机位、物理开启及完整动作。"};
}
