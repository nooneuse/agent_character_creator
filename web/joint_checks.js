// SPDX-License-Identifier: Apache-2.0
import { signals } from "./profile_metrics.js";
import { scenarios } from "./skirt_motion.js";

const sides=["left","right"], legs=["hip","knee"], arms=["shoulder","elbow"];
export const zones=[...legs,...arms];

export function parseJoint(value) {
  const [mode,side,zone,index,...rest]=value.split(":");
  if(rest.length || !Object.hasOwn(scenarios,mode) || !sides.includes(side) || !zones.includes(zone) ||
     !/^(0|[1-9]\d*)$/.test(index) || Number(index)>scenarios[mode][1])
    throw Error("关节取景需指定 动作:left或right:hip、knee、shoulder或elbow:有效帧号。");
  return {mode,side,zone,frame:Number(index),source:"manual"};
}

// Read the first-pass landmarks from the current rig. A quiet scan must
// never suppress a key pose. Key poses supplement the full clip scans.
export function landmarks(plan) {
  const list=[];
  for(const {id,cells} of plan.sheets) for(const {shot,priority} of cells) {
    const {mode,frame}=shot;
    if(id==="left-strip" || id==="right-strip") {
      list.push({mode,frame,side:id.split("-")[0],zone:"hip",priority,source:"strip"});
      continue;
    }
    let target;
    if(["hip","left","right","knee","feet"].includes(id)) target=legs;
    if(id==="shoulder" || id==="sleeve") target=["shoulder"];
    if(id==="elbow") target=["elbow"];
    if(id==="body" && ["idle","squat","run","stride","pickup"].includes(mode)) target=legs;
    if(!target) continue;
    for(const zone of target) for(const side of sides)
      list.push({mode,frame,side,zone,priority,source:"pose"});
  }
  return list;
}

export function casesFor(report,requests,includePeaks) {
  const jobs=new Map();
  function add({side,zone,frame,source,priority},event) {
    const key=[side,zone,frame].join(":");
    if(!jobs.has(key)) jobs.set(key,{side,zone,frame,sources:[],events:[],priority:""});
    const item=jobs.get(key);
    if(!item.sources.includes(source)) item.sources.push(source);
    if(event) item.events.push(event);
    if(priority==="P0" || (priority==="P1" && item.priority!=="P0")) item.priority=priority;
  }
  for(const item of requests) if(item.mode===report.mode) add(item);
  if(includePeaks) for(const {side,zone,angle,events} of report.tracks) {
    for(const {start,end,peak,metric} of events)
      add({side,zone,frame:peak,source:"peak"},{start,end,angle,metric});
  }
  const {phases:p,mode}=report;
  for(const item of jobs.values()) {
    if(mode!=="crouch") continue;
    const f=item.frame;
    const atHalf=[p.up[2],p.down[2]].some(i=>Math.abs(f-i)<=3);
    if((f>=p.first && f<=p.last) || atHalf || f===0 || f===p.end) item.priority="P0";
    else if(!item.priority) item.priority=[...p.down,...p.up].some(i=>Math.abs(f-i)<=3)?"P1":"P2";
  }
  return [...jobs.values()].sort((a,b)=>a.frame-b.frame);
}

export const labels={
  loss:"同一点连续三帧比平举时更靠近骨轴",
  twoViews:"两个角度都有折点，复看伸直过渡",
  support:"近端下沉，沿大腿核对外侧支撑",
  step:"伸直时仍有局部折点，检查台阶",
  turn:"外缘转折，检查轮廓和饰边",
  shoulder:"肩部转折，分看肩峰、腋下和领口",
  hollow:"宽凹陷，核对截面和衣物",
  inner:"内缘转折，核对屈曲与接触",
  close:"转折附近有相对的接触面，保留合理挤压",
  remote:"接触样点偏离此处，单查外侧支撑",
  jump:"投影变化，复查换边与遮挡",
  thin:"投影变薄，换角度复查",
  collapse:"截面与投影同时收窄，优先检查异常挤扁",
  seam:"同位点分离，核实是否应缝合",
  hidden:"取样受挡，换机位检查",
  incomplete:"截面不完整或归属不明",
  layers:"无法分清肢体与覆盖层，先查分件",
  ambiguous:"部分点未确认可见，复核原动作",
  calm:"未见组合信号，仍需目视",
};

export function focusIssue(issues) {
  return issues.find(i=>i.lossPoint!=null) || issues.find(i=>i.tag==="step") ||
    issues.find(i=>i.metric!=="inner") || issues[0];
}

export const outcomes={urgent:"优先排查",check:"待复核",fold:"保留内折复看",unknown:"证据不足",observe:"常规复看"};
export const reasonOrder=["layers","collapse","loss","twoViews","seam","support","step","shoulder","turn",
  "hollow","thin","jump","close","inner","hidden","ambiguous","incomplete","calm"];

// A hold can have dozens of separate peaks. Index their exact frames
// without claiming an uninterrupted defect or discarding a short event.
export function reviewGroups(cases) {
  const priority=c=>({P0:0,P1:1,P2:2})[c.priority]??3;
  const groups=new Map();
  cases.forEach((c,index)=>{
    const {side,zone,phase,outcome}=c;
    const reason=reasonOrder.find(f=>c.flags.includes(f));
    const key=[side,zone,phase,outcome,reason].join("/");
    if(!groups.has(key)) groups.set(key,{side,zone,phase,outcome,reason,index,frames:[]});
    const group=groups.get(key);
    group.frames.push(c.frame);
    const prev=cases[group.index];
    if(priority(c)<priority(prev) || (priority(c)===priority(prev) && c.events.length && !prev.events.length))
      group.index=index;
  });
  const order=["urgent","check","unknown","fold","observe"];
  return [...groups.values()].sort((a,b)=>order.indexOf(a.outcome)-order.indexOf(b.outcome) ||
    priority(cases[a.index])-priority(cases[b.index]) || a.index-b.index);
}

// Use the same distance bounds for loss attribution and structural trials.
export function supportGap(point,p,scaleMm) {
  const distanceMm=(a,b)=>1000*Math.hypot(...a.map((x,j)=>x-b[j]));
  const worldMm=distanceMm(p.worldM,point.worldM), restMm=distanceMm(p.restM,point.restM);
  const otherPart=p.part!==point.part;
  if(otherPart || !(worldMm<=.2*scaleMm && restMm<=.3*scaleMm)) return {worldMm,restMm,otherPart};
  return null;
}

// Each observation belongs to its own surface, view and frame. A contact
// elsewhere cannot explain away lost support. Never issue a pass or score.
function evidence(metric,r,scaleMm) {
  const point=r.points[r.points.length===3?1:0];
  const seen=p=>p.visibility.status==="visible";
  const sustained=r.adjacent.length===3 && r.adjacent.every(v=>v!=null && v>=signals[metric].level);
  // Check the same material point against the extended pose across the
  // neighbourhood. The projected extremum can change identity each frame.
  const candidates=metric==="drop"?[0]:metric==="fold"?[1,0,2]:[];
  const separate=[];
  const inwardAt=candidates.find(i=>{
    const p=r.points[i];
    if(!seen(p) || !(p.reference?.station>0) || p.trace.length!==3 ||
       !p.trace.every(q=>q && p.reference.radiusMm-q.radiusMm>signals.drop.level*scaleMm)) return false;
    // Adjacent scanlines can switch from a garment to a limb, or across a
    // single folded mesh. Keep these traces without attributing them to the notch.
    if(p!==point) {
      const gap=supportGap(point,p,scaleMm);
      if(gap) {
        separate.push({index:i,...gap});
        return false;
      }
    }
    return true;
  });
  const stable=point.reference && point.trace.length===3 && point.trace.every(q=>q &&
    Math.abs(q.radiusMm-point.reference.radiusMm)<signals.inner.level*scaleMm);
  return {point,seen:seen(point),nearby:r.points.some(seen),sustained,inwardAt,stable,separate};
}

export function assessJoint({zone,views,cuts,reference,contact,seam,scaleMm,phase,history}) {
  const flags=new Set(), issues=[];
  const ratios=cuts.map((cut,i)=>cut.area && reference.cuts[i]?.area?cut.area/reference.cuts[i].area:null);
  const areas=ratios.filter(r=>r!=null);
  if(areas.length<3) flags.add("incomplete");
  if(!areas.length) flags.add("layers");
  const flexed=reference.angle!=null && history.length===3 && history.every(h=>h.angle!=null &&
    (zone==="shoulder"?h.angle<reference.angle-10:h.angle>reference.angle+10));
  let inner=false, unexplained=false, external=false, visible=false, narrowed=0;
  const steps=[];
  for(const {shot,readings} of views) {
    for(const [metric,r] of Object.entries(readings)) {
      const {point,seen,nearby,sustained,inwardAt,stable,separate}=evidence(metric,r,scaleMm);
      visible ||= seen;
      if(r.value<signals[metric].level) continue;
      const local=point.contactMm;
      const supported=contact?.opposed>0 && local!=null && local<=.1*scaleMm;
      const tag=metric==="drop"?"support":metric==="jump"?"jump":metric==="narrow"?"thin":
        metric==="inner"?(supported?"close":"inner"):metric==="hollow"?"hollow":
        zone==="hip" && phase==="近站立"?"step":zone==="shoulder"?"shoulder":"turn";
      flags.add(tag);
      if(!seen) flags.add(point.visibility.status==="blocked"?"hidden":"ambiguous");
      const loss=zone==="hip" && inwardAt!=null && r.value>=signals.drop.level && sustained;
      if(metric==="inner") {
        // Do not use inner contact to excuse an outer fold, even on the
        // same joint. An existing notch may also simply follow the design.
        if(seen) {
          inner=true;
          if(!stable && !(supported && sustained && flexed)) unexplained=true;
        }
      } else {
        external=true;
        if(local!=null && local>.1*scaleMm) flags.add("remote");
        if(loss) flags.add("loss");
      }
      if(metric==="narrow" && r.points.every(p=>p.visibility.status==="visible")) narrowed++;
      if(seen && tag==="step") steps.push({angle:shot.angle,point});
      issues.push({tag,metric,angle:shot.angle,mm:r.value*scaleMm,seen,nearby,sustained,
        ...(zone==="hip" && separate.length?{separate}:{}),
        lossPoint:loss?inwardAt:null,contactMm:local});
    }
  }
  // Corroboration changes review order only. There is no universal acceptable
  // cross-sectional area, nor can a quiet frame compensate for another one.
  if(areas.filter(r=>r<.7).length>=2 && narrowed>=2) flags.add("collapse");
  if(steps.some(a=>steps.some(b=>a.angle!==b.angle && a.point.part===b.point.part &&
     Math.hypot(...a.point.worldM.map((x,i)=>x-b.point.worldM[i]))*1000<.1*scaleMm))) flags.add("twoViews");
  if(seam && seam.gapMm>.005*scaleMm) flags.add("seam");
  const uncertain=!visible || (issues.length && !issues.some(i=>i.nearby));
  if(uncertain) flags.add("ambiguous");
  if(!flags.size) flags.add("calm");
  let outcome="observe";
  // A skirt and a leg may both follow the hip. Retain even large surface
  // changes, but do not attribute them to the limb with no usable section.
  if(flags.has("layers")) outcome="unknown";
  else if(flags.has("collapse") || flags.has("loss") || flags.has("twoViews")) outcome="urgent";
  else if(uncertain) outcome="unknown";
  else if(external || flags.has("seam")) outcome="check";
  else if(inner && !unexplained && areas.length>=2 && areas.every(r=>r>.8)) outcome="fold";
  else if(issues.length) outcome="unknown";
  return {outcome,flags:[...flags],ratios,issues};
}
