// SPDX-License-Identifier: Apache-2.0
// Explain each observed response. None of these hints may relax
// the experiment, change pose priority, or authorize a mesh/bone edit.
import { locationLimitMm } from "./joint_changes.js";
import { supportMoves } from "./weight_plan.js";

export const guidance={
  reproduce:"先复现同版、同姿态、同机位和原始读数，补齐缺测。",
  contact:"回看内折、接触、衣物层和遮挡。确认身体轮廓确实异常再动权重。",
  topology:"分开查同位点、接缝、支撑边和权重来源。先保留分件边界。",
  identity:"先核对部件、骨名、权重槽和可用余量。不要改动未确认的影响骨。",
  baseline:"原稿邻帧已换支撑。逐帧跟踪同一材料点，复核两机位的遮挡与接触。",
  switch:"试调后支撑位置变化。对照原点和新轮廓，缩小范围或步长后重新取样。",
  conflict:"同一组改动牵动了保护姿态。核对两处目标和原有缺陷，保持原优先级。",
  neighbours:"邻帧对方向或变化量不一致。分别复看入姿、出姿和另一机位。",
  risk:"其他姿态出现结构风险。先查对应帧的同位点、截面和接触。",
  local:"先核对两圈内的权重过渡和边长变化，再试相邻独立区域，勿把两稿相加。",
  wider:"若局部试调无法兼顾各姿态，复查原始动作、关节中心、影响骨和布线，再判断是否需要扩大修复范围。",
  verify:"仅供独立副本试做。回导复核全身、其他动作、反侧、遮挡和原有缺陷。"
};
const intersects=(codes,set)=>codes.some(k=>set.includes(k));
const unique=values=>[...new Set(values)];

// Check the neighbour's *own* baseline as well as the target anchor.
// A shifted anchor may predate the experiment. A second switch can occur
// on top of it and must remain observable even then.
function switches(trial,s,scaleMm,sign) {
  const {point,controls,plan}=trial;
  if(!plan.near || !s?.points[point]) return [];
  const {view}=s.points[point];
  return plan.near.flatMap(({frame,probes})=>{
    const before=!!probes[0].shifted;
    const edges=controls.slice(0,3).map(c=>c.frames.find(f=>f.frame===frame)?.views[view]?.envelope);
    const shifted=[];
    if(edges[0]?.length) {
      const i=sign>0?2:1;
      if(!edges[i]?.length || supportMoves(edges[0],edges[i],locationLimitMm(scaleMm))) shifted.push(controls[i].sign);
    }
    return before || shifted.length?[{frame,before,shifted}]:[];
  });
}

function site(s,index) {
  const p=index==null?s?.points.find(q=>q.focus):s?.points[index];
  if(!p?.extremes) return null;
  const at=s.poses.findIndex(q=>q.frame===s.source.frame);
  const edges={};
  for(const [name,key] of Object.entries(p.extremes)) {
    const e=s.links[key];
    if(!e) continue;
    edges[name]={vertices:[s.vertices[e.a].vertex,s.vertices[e.b].vertex],shift:e.weightShift,
      restMm:e.restMm,posedMm:e.lengthMm[at]};
  }
  return {frame:s.source.frame,part:p.part,edge:p.edge,metric:p.metric,edges,
    seamPairs:p.seams?.length??0,transfers:p.experiment?.transfers??[]};
}

export function diagnose(m,s,scaleMm,second) {
  const trial=m.trials?.[0];
  const steps=new Set(), sites=[site(s,trial?.point),site(second,trial?.site?.partnerPoint)].filter(Boolean);
  const rows=[];
  function add(index,t,d,structure,peer) {
    const codes=unique(d.warnings);
    const changes=d.changes.filter(c=>c.risk);
    const support=switches(t,structure,scaleMm,d.sign);
    const risks=t.plan.responses.find(q=>q.sign===d.sign).checks.filter(c=>c.risk);
    if(support.some(q=>q.before)) steps.add("baseline");
    if(support.some(q=>q.shifted.length) || intersects(codes,["support","projection"])) steps.add("switch");
    if(intersects(codes,["changed","coverage","missingGuard","visibility"])) steps.add("reproduce");
    if(risks.length || codes.includes("regression")) steps.add("risk");
    if(codes.includes("neighbours")) steps.add("neighbours");
    if(changes.some(q=>q.reason==="increase" || q.reason==="added")) steps.add("conflict");
    rows.push({index,sign:d.sign,peer,frame:t.source.frame,codes,support,risks,changes});
  }
  if(m.blocked) {
    const b=m.blocked;
    if(intersects(b,["inner","noSignal","layers","visibility","support","selfIntersection","separate"])) steps.add("contact");
    if(intersects(b,["split","shared","coincident","edge","seams","jointSeam","clipped","pair"])) steps.add("topology");
    if(intersects(b,["tiny","identity","auxiliary","external","weights","opposite","format"])) steps.add("identity");
    if(!steps.size) steps.add("reproduce");
  } else {
    for(const d of m.readings) {
      add(d.index,m.trials[d.index],d,s,false);
      const other=m.paired?.find(q=>q.index===d.index);
      if(other) add(d.index,other.trial,other.readings.find(q=>q.sign===d.sign),second,true);
    }
    if(m.request) steps.add("verify");
    else {
      if(!second) steps.add("local");
      steps.add("wider");
    }
  }
  return {sites,rows,steps:[...steps]};
}
