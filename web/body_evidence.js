// SPDX-License-Identifier: Apache-2.0
// Explain measurements in their own units. A replay target can be
// derived from a verified role. A diagnosis or permission cannot.
import { regions } from "./body_regions.js";

const mm=n=>Number.isFinite(n)?n.toFixed(1):"待查";
const pct=n=>Math.round(100*n)+"%";

export function observation(kind,r) {
  if (![r.restMm,r.currentMm].every(Number.isFinite)) return;
  const span=mm(r.restMm)+" → "+mm(r.currentMm)+" mm";
  if (kind==="width") {
    const shift=r.restPoints && r.restPoints.some((p,i)=>p.part!==r.points[i].part);
    return [Math.round(r.angle)+"° 屈曲，内侧 "+mm(r.restInsideMm)+" → "+mm(r.insideMm)+
      " mm，外侧 "+mm(r.restOutsideMm)+" → "+mm(r.outsideMm)+" mm",
      shift && "静置和屈曲的边界分件不同，先查衣片遮挡"].filter(Boolean).join("。");
  }
  if (kind==="order") {
    const signal=r.value<0 && r.alternate<0?"两个方向都反序":
      r.value*r.alternate<0?"两轴方向不同，查投影":"查近邻与遮挡";
    return "上下投影 "+span+"，"+signal+"，相邻佐证列 "+r.confirmations;
  }
  if (kind==="gap") {
    const [a,b]=r.points;
    const roles=a.role && b.role && a.role!==b.role?"，主骨 "+a.role+" / "+b.role:"";
    return "同位点分开 "+mm(r.currentMm)+" mm"+roles+"。核实是否应共用挂点";
  }
  if (kind==="support") return "外缘投影 "+span+"，径向也收窄的采样点 "+r.confirmations;
  return "采样边 "+span+"，变为静置的 "+pct(r.value)+(r.secondary?"。另查附加骨和衣片运动":"");
}

export function nextCheck(job,region,kind,peak) {
  // An on-physics clip cannot silently become an off-physics repair.
  if (job.clip || job.physics || peak.level!==2) return;
  const {area,side}=regions[region];
  const id=[job.mode,region,peak.frame].join(":");
  if (area==="Elbow" && kind==="width" || area==="chest" && kind==="order")
    return "--body --try "+id;
  if (["Elbow","Hip","Shoulder","Knee"].includes(area))
    return "--structure "+[job.mode,side,area.toLowerCase(),peak.frame].join(":");
  return "--body --focus "+id;
}

// Reuse 跟随与接缝 on the original points, including their actual weights.
// Only run this on demand, after the motion scan has released the simulator.
// Never copy file-local node/vertex indices between the two avatars.
export function followGap(sim,shot,reading,load=()=>sim.simulate(shot.mode)) {
  const {frame,mode,physics}=shot;
  const anchors=reading.points?.map(({part,vertex})=>
    sim.tracker.anchor(sim.tracker.parts.find(p=>p.id===part),vertex));
  if (anchors?.length!==2 || !anchors.every(Boolean)) return {missing:"同位点不在当前稿的可见三角面上"};
  const take=load();
  if (take.report.action!==mode || take.report.sha256!==sim.sha256 ||
      !take.frames[0][frame] || !take.frames[1][frame]) return {missing:"挂点复测版本、动作或物理帧不符"};
  const {a,b,off,on,referenceFace}=sim.tracker.measure(take,...anchors);
  const sample=t=>({frame,...t.frames[frame],peakFrame:t.gapFrame,peakGapMm:t.maxGapMm});
  const result={sha:sim.sha256,mode,frame,physics,a,b,referenceFace,off:sample(off),on:sample(on)};
  const current=physics?result.on:result.off;
  if (!Number.isFinite(current.gapMm+reading.currentMm) || Math.abs(current.gapMm-reading.currentMm)>.1)
    return {...result,missing:"固定端点未复现原间距，检查物理重置与取景"};
  const label=t=>t.node+":"+t.primitive+" #"+t.vertex;
  result.note="跟随与接缝 A "+label(a)+"、B "+label(b)+"。本帧间距，物理关 "+
    mm(result.off.gapMm)+" mm，开 "+mm(result.on.gapMm)+" mm。先辨认固定根部和可摆动末端";
  return result;
}
