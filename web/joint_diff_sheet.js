// SPDX-License-Identifier: Apache-2.0
import { Vector2 } from "three";
import { lightingSnapshot } from "./preview_lighting.js";
import { scenarios } from "./skirt_motion.js";
import { signals } from "./profile_metrics.js";
import { focusIssue, outcomes } from "./joint_checks.js";
import { changes, concerns, limitations, structuralChanges } from "./joint_changes.js";

const ink="#edf5ff", muted="#b9cee7", a="#68e9ef", b="#f9bcfa", amber="#ffda96";
const body={hip:"髋",shoulder:"肩",elbow:"肘",knee:"膝"};
const status={visible:"可见",blocked:"被挡",unknown:"归属待查",outside:"画外"};
const top=118, stride=412, size=384;
const mm=n=>n==null?"缺测":n.toFixed(2);
const text=(ctx,x,y,s,color=ink,pt=20,w=412,bold=false)=>{
  ctx.font=(bold?"600 ":"")+pt+"px system-ui, sans-serif";
  ctx.fillStyle=color; ctx.fillText(s,x,y,w);
};
export const areaName=c=>(c.side==="left"?"左":"右")+body[c.zone];
export const signalText=c=>c.signals.map(s=>{
  const detail=s.reason?s.active.map((v,i)=>v===null?"AB"[i]:"").join("")+" "+limitations[s.reason]:"";
  return [concerns[s.key]||structuralChanges[s.key],changes[s.change],detail].filter(Boolean).join(" · ");
}).join("　");
export const rowAt=y=>y<top || (y-top)%stride>=size || y>=top+2*stride?null:Math.floor((y-top)/stride);

// Prefer the actual witness, which can be on a flank. The two colours
// always refer to the source of a point, even in the other model's view.
export function focusOf(c,v,key) {
  const issues=c.rigs.map(r=>r.issues.filter(q=>q.angle===v.shot.angle));
  const chosen=focusIssue(issues.flat());
  const metric=key?v.metrics.find(m=>m.metric===key):
    v.metrics.find(m=>m.change==="added") || v.metrics.find(m=>m.change==="stronger") ||
    v.metrics.find(m=>m.metric===chosen?.metric) || v.metrics[0];
  if(!metric) return {points:[]};
  const points=metric.anchors.map((group,i)=>{
    if(!group) return null;
    const loss=issues[i].find(q=>q.metric===metric.metric)?.lossPoint;
    const mid=group.length===3?1:0;
    const index=loss??mid;
    return {point:group[index],index,label:metric.metric==="drop"?"近端":index!==mid?"旁点":"采样点"};
  });
  return {metric,points};
}

function mark(ctx,x,y,p,n,i) {
  if(p?.visibility?.status!=="visible") return;
  const [u,v]=p.visibility.pixel.map(t=>(t+.5)*size/n);
  ctx.save();
  ctx.beginPath(); ctx.rect(x,y,size,size); ctx.clip();
  ctx.beginPath(); ctx.arc(x+u,y+v,i?6:11,0,Math.PI*2);
  ctx.lineWidth=5; ctx.strokeStyle="#101d2f"; ctx.stroke();
  ctx.lineWidth=2.5; ctx.strokeStyle=i?b:a; ctx.stroke();
  ctx.restore();
}

function facts(ctx,x,y,c,v,{metric,points}) {
  ctx.fillStyle="#1d3149"; ctx.fillRect(x-16,y,460,size);
  text(ctx,x,y+36,v.shot.angle+"°   /   "+(metric?signals[metric.metric].name:"缺少轮廓读数"),ink,22,420,true);
  if(!metric) return;
  text(ctx,x,y+73,"投影量  A  "+mm(metric.mm[0])+"    B  "+mm(metric.mm[1])+"  mm",ink);
  const why=metric.reasons.map(r=>r==="reference" && metric.reference.shot?
    "参照 F"+metric.reference.shot.frame+" 待核":limitations[r]).join("、");
  const change=metric.deltaMm==null?"不相减 · "+why:
    changes[metric.change]+"   B − A  "+(metric.deltaMm>0?"+":"")+mm(metric.deltaMm)+" mm";
  text(ctx,x,y+105,change,why?amber:muted,18,425);
  const loc=metric.locations;
  const gap=m=>m.bindMm!=null?mm(m.bindMm):m.kind==="part"?"跨件":"待查";
  const label=loc?.length===3?"绑定点距（旁 / 中 / 旁）":"绑定点距";
  text(ctx,x,y+137,loc?label+"  "+loc.map(gap).join(" / ")+" mm":"两点位置需分别核对",muted,18,425);
  const ref=metric.reference;
  if(ref?.widthsMm) {
    const spans=ref.widthsMm.map(([u,w])=>mm(u)+" → "+mm(w));
    text(ctx,x,y+164,"投影宽度 A → B（mm）  当前  "+spans[0],ink,16,425,true);
    text(ctx,x,y+188,"参照 F"+ref.shot.frame+"  "+spans[1]+"　下列为相对平举的内收",muted,16,425);
  } else {
    text(ctx,x,y+183,"相对各自平举姿态   /   内收为正，外移为负",ink,18,425,true);
  }
  for(const [i,q] of points.entries()) {
    const ty=y+220+i*78, label=(i?"B":"A")+(q?.label||"点");
    const point=q?.point;
    const state=point?.states.map((p,k)=>{
      if(!p.visibility) return limitations[p.missing]||"缺测";
      if(p.visibility.status!=="visible") return status[p.visibility.status];
      const at=c.rigs[k].history.findIndex(h=>h.frame===c.frame);
      const value=p.inwardMm[at];
      return value==null?"缺测":mm(value)+" mm";
    });
    text(ctx,x,ty,label+"　"+(point?state.join("  →  "):"缺测"),i?b:a,19,425,true);
    if(!point) continue;
    const edited=point.edited;
    const detail=edited?edited.length?"端点权重变化 × "+edited.length:"端点权重未变":"权重待核";
    text(ctx,x,ty+29,point.part+"   边 "+point.edge.join("–")+"    "+detail,muted,16,425);
  }
}

export function drawJointDiff(sims,renderer,{report,takes},index,{marks=false,metric}={}) {
  const c=report.cases[index], {mode,coverage}=report;
  if(c?.views.length!==2 || sims.length!==2 || report.physics!==false ||
     sims.some((s,i)=>s.sha256!==coverage[i].sha || takes[i].report.sha256!==s.sha256 ||
       takes[i].report.action!==mode || !takes[i].frames[0][c.frame])) throw Error("缺少同版双稿机位。");
  const canvas=document.createElement("canvas"), ctx=canvas.getContext("2d");
  canvas.width=1294; canvas.height=960;
  ctx.fillStyle="#101d2f"; ctx.fillRect(0,0,canvas.width,canvas.height);
  const light=lightingSnapshot();
  const title=[scenarios[mode][0],areaName(c),"F"+c.frame,c.priority,"物理关"].filter(Boolean).join("   ·   ");
  text(ctx,16,38,title,ink,26,680,true);
  text(ctx,718,36,signalText(c) || c.tags.map(k=>changes[k]).join(" · "),amber,19,555,true);
  for(const i of [0,1]) {
    const x=16+400*i;
    text(ctx,x,76,(i?"B   本稿":"A   基线")+"   /   "+outcomes[c.rigs[i].outcome],i?b:a,21,370,true);
    text(ctx,x,103,"SHA  "+coverage[i].sha.slice(0,12)+"   ·   "+(c.selected[i]?"自动选中":"补测"),muted,17);
  }
  text(ctx,814,76,"两列同机位   /   "+report.fps+" fps",ink,20,440,true);
  text(ctx,814,103,marks?"青圈为 A 点，粉圈为 B 点。仅标可见点。":"原材质无标记。追踪读数从 A 到 B。",muted,17,445);
  const original=renderer.getSize(new Vector2()), ratio=renderer.getPixelRatio();
  try {
    renderer.setDrawingBufferSize(size,size,1);
    for(const [j,view] of c.views.entries()) {
      const y=top+j*stride, {shot}=view, focus=focusOf(c,view,metric);
      const {camera}=sims[0].frameCamera(takes[0],c.frame,0,shot);
      for(const [i,sim] of sims.entries()) {
        const x=16+i*400;
        sim.draw(ctx,takes[i],c.frame,0,x,y,size,{...shot,surface:"studio",camera},renderer);
        if(renderer.getContext().isContextLost()) throw Error("渲染中断，请重新打开预览。");
        if(marks) focus.points.forEach((q,k)=>mark(ctx,x,y,q?.point.states[i],view.n,k));
      }
      facts(ctx,830,y,c,view,focus);
    }
  } finally {
    renderer.setDrawingBufferSize(original.x,original.y,ratio);
  }
  return {canvas,light};
}
