// SPDX-License-Identifier: Apache-2.0
import { curveChanges } from "./body_curves.js";

// Trial fields in relative anatomical coordinates, for isolated copies
// only. The existing small, single-edge experiments remain independent.
export const trunkRoles=["hips","spine","chest","upperChest"];
const clamp=x=>Math.max(0,Math.min(1,x));
export function smooth(lo,hi,x) {
  const u=clamp((x-lo)/(hi-lo));
  return u*u*(3-2*u);
}

export const fields={
  elbow:[
    ...[.70,.78].map(strength=>({strength,outer:1.48,inner:1.95,bias:.15,wrap:true})),
    ...[.74,.81].flatMap(strength=>[.19,.26].map(bias=>({
      strength,outer:1.48,inner:2.25,bias,wrap:true,
    }))),
    ...[1.73,1.86,1.96].flatMap(outer=>[.28,.37].flatMap(bias=>[.26,.43].map(carry=>({
      strength:1,outer,inner:2.85,bias,carry,
    })))),
    // Two strengths of outside support with gentler inside transitions.
    // A widening section alone can come from overlapping sleeve panels.
    {strength:0.7,outer:1.5,inner:1.44,bias:0.27},
    {strength:1,outer:2.12,inner:1.58,bias:0.17},
    {strength:0.7,outer:1.45,inner:1.85,bias:0.16},
    {strength:0.76,outer:1.24,inner:1.37,bias:-0.2},
    {strength:0.8,outer:1.44,inner:1.45,bias:0.15},
    {strength:0.9,outer:1.56,inner:1.6,bias:0.16},
    {strength:0.9,outer:1.65,inner:2.65,bias:0.16},
    {strength:1,outer:2.14,inner:1.5,bias:0.18},
    {strength:1,outer:2.14,inner:1.68,bias:0.46},
    {strength:1,outer:1.7,inner:3.3,bias:0.16},
    {strength:1,outer:1.85,inner:3.8,bias:0.16},
  ],
  chest:[
    // Carry the anterior panel on adjacent rib bones, without making
    // the entire torso rigid or transferring shoulder influences.
    ...[1,.94].flatMap(strength=>[.45,.53].flatMap(finish=>[.04,.12].map(carry=>({
      strength,finish,carry,start:.06,anchor:true,
    })))),
    {strength:0.62,finish:0.56,carry:0.1,start:0.03},
    {strength:0.72,finish:0.54,carry:0.14,start:-0.15},
    {strength:0.72,finish:0.54,carry:0.14,start:-0.15,lumbar:0.20},
    {strength:0.78,finish:0.54,carry:0.14,start:-0.15,lumbar:0.18},
    {strength:0.84,finish:0.54,carry:0.14,start:-0.15,lumbar:0.24},
    {strength:0.76,finish:0.54,carry:0.14,start:0.105},
    {strength:0.85,finish:0.52,carry:0.2,start:0.05},
    {strength:1,finish:0.53,carry:0.16,start:-0.08},
  ],
};

// Hold the outside of the bend with the upper arm longer. On the
// compression side let the two bones carry distinct sides of the turn.
// Existing pure weights and points away from the pivot remain fixed.
export function lowerArmShare(w, radial, distance, field) {
  if (!(w>0 && w<1)) return w;
  const taper=(1-smooth(.24,.39,Math.abs(distance))) * smooth(0,field.carry ? .15 : .16,w)*smooth(0,.13,1-w);
  // Two overlapping lobes on the compression side. Keep the outside
  // support and the pure endpoints of the structural pass unchanged.
  const lobe=(c,width)=>Math.exp(-(((w-c)/width)**2));
  const shift=field.arc ? smooth(0,.26,radial)*(field.arc[0]*lobe(.32,.22)+field.arc[1]*lobe(.64,.18)) : 0;
  const logit=Math.log(w/(1-w))+shift;
  if (field.carry) {
    const bend=1/(1+Math.exp(-field.inner*(logit-field.bias)));
    const support=1/(1+Math.exp(-1.56*(logit-field.outer)));
    const front=smooth(-.24,.2,radial)*(1-(1-field.carry)*smooth(.43,.7,w));
    const back=1-smooth(-.39,.0,radial);
    return Math.max(.0002,Math.min(.9998,w+taper*((bend-w)*front+(support-w)*back)));
  }
  if (field.wrap) {
    const t=smooth(-.18,.27,radial);
    const slope=1.56+(field.inner-1.56)*t;
    const offset=field.outer+(field.bias-field.outer)*t;
    const goal=1/(1+Math.exp(-slope*(logit-offset)));
    return Math.max(.0002,Math.min(.9998,w+taper*field.strength*(goal-w)));
  }
  const upper=1/(1+Math.exp(-1.6*(logit-field.outer)));
  const lower=1/(1+Math.exp(-field.inner*(logit-field.bias)));
  const inner=smooth(-.04,.33,radial), outer=smooth(.0,.34,-radial);
  const desired=outer*(upper-w)+inner*(lower-w);
  return Math.max(.0002,Math.min(.9998,w+taper*field.strength*desired));
}

// The trunk mass may move along the four spine roles only. Never discard
// a protected shoulder, limb or accessory in order to fit a fifth slot.
export function editablePanel(before) {
  const fixed=Object.entries(before).filter(([role])=>!trunkRoles.includes(role));
  const mass=trunkRoles.reduce((s,b)=>s+(before[b]||0),0);
  // A trace from the thigh on a belly vertex must stay exactly fixed.
  // Freezing the entire vertex, while moving its neighbours, can produce
  // a spike. Substantial leg influence still belongs outside this trial.
  const keep=([b,w])=>/^(left|right)(Shoulder|UpperArm)$/.test(b) ||
    w<.005 && /^(left|right)UpperLeg$/.test(b);
  return mass>=.78 && fixed.length<=1 && fixed.every(keep);
}

export function chestShares(before,{x,h,z},clearance,field) {
  if (!editablePanel(before)) return before;
  const fixed=Object.entries(before).filter(([role])=>!trunkRoles.includes(role));
  const mass=trunkRoles.reduce((s,b)=>s+(before[b]||0),0);
  const panel=smooth(.0,.18,z)*(1-smooth(.82,1.34,Math.abs(x)));
  const boundary=smooth(.12,field.anchor ? .30 : .32,h)*(1-smooth(.68,.81,h));
  const front=smooth(.18,.35,z)*smooth(.30,.48,h)*(1-smooth(.64,.78,h));
  const lift=(field.lift || 0)*front;
  const k=(field.strength+(1-field.strength)*lift)*panel*boundary*clearance;
  if (k<1e-5) return before;
  const rib=smooth(field.start,field.finish-.035*lift,h);
  const spine=.54+.18*smooth(.15,.46,h);
  const rise=smooth(.16,field.anchor ? .74 : .70,h);
  const high=clamp(rise+(field.carry+.14*lift)*4*rise*(1-rise)*smooth(.34,.53,h));
  const spread=[(1-spine)*(1-rib),spine*(1-rib),rib*(1-high),rib*high];
  // Carry part of a compressed front panel with the pelvis, fading out
  // below the collar. Test this independently of the rib-only variants.
  if (field.lumbar) {
    const lumbar=field.lumbar*smooth(.18,.54,h)*(1-smooth(.50,.62,h));
    const shift=Math.min(lumbar,spread[2]);
    spread[0]+=shift;
    spread[2]-=shift;
  }
  const shifts=trunkRoles.map((role,i)=>mass*spread[i]-(before[role]||0));
  // Smoothly limit the upper-chest gain. Leave the remainder on chest.
  const onset=.47+.09*lift, range=.16-.09*lift;
  if (field.anchor && k*shifts[3]>onset) {
    const limited=(onset+range*Math.tanh((k*shifts[3]-onset)/range))/k;
    shifts[2]+=shifts[3]-limited;
    shifts[3]=limited;
  }
  const blend=Math.min(k,.63/Math.max(...shifts.map(Math.abs)));
  const slots=trunkRoles.map((role,i)=>[role,(before[role]||0)+blend*shifts[i]])
    .filter(([,w])=>w>.00016).sort((a,b)=>b[1]-a[1]).slice(0,4-fixed.length);
  const sum=slots.reduce((s,[,v])=>s+v,0);
  return Object.fromEntries([...fixed,...slots.map(([b,v])=>[b,mass*v/sum])]);
}

export function deltaWeight(before,after) {
  return Math.max(...[...new Set([...Object.keys(before),...Object.keys(after)])]
    .map(k=>Math.abs((before[k]||0)-(after[k]||0))));
}

function sideRatios(r) {
  if (!(r?.restInsideMm>0 && r.restOutsideMm>0) ||
      ![r.restInsideMm,r.restOutsideMm,r.insideMm,r.outsideMm].every(Number.isFinite)) return;
  const ratios=[r.insideMm/r.restInsideMm,r.outsideMm/r.restOutsideMm];
  if (ratios.every(Number.isFinite)) return ratios;
}

// A previously healthy pinned frame can keep exactly the same total
// width while losing support on one side. Allow recovery of existing folds.
export function sideRegression(before,after) {
  const a=sideRatios(before), b=sideRatios(after);
  if (!a || !b) return "内外侧承托缺测";
  if (b.some((v,i)=>(v<.85 || v>1.15) && Math.abs(v-1)>Math.abs(a[i]-1)+.04))
    return "内外侧承托失衡";
}

// Each guard can veto independently. A larger gain on a second pose must
// never cancel a new structural loss. Unavailable controls stay explicit.
export function checkField(kind,checks) {
  const reasons=[];
  if (checks.filter(c=>c.target).length!==1) reasons.push("目标缺失或重复");
  for (const {before:a,after:b,region,mode,frame,target,pinned,missing} of checks) {
    const where=[mode,region,frame].join("/");
    if (missing) {reasons.push(where+" · "+missing);continue;}
    if (!a && !b && !target && !pinned) continue;
    if (![a,b].every(r=>r && Number.isFinite(r.value) && [0,1,2].includes(r.level) &&
        (kind!=="width" || [r.insideMm,r.outsideMm].every(Number.isFinite)))) {
      reasons.push(where+" · 取样不完整");continue;
    }
    if (pinned && kind==="width") {
      const issue=sideRegression(a,b);
      if (issue) reasons.push(where+" · "+issue);
    }
    if (target && a.level!==2) reasons.push(where+" · 原目标未复现");
    if (a.level===2 && b.level!==0) reasons.push(where+" · 同段结构提示尚未解除");
    if (target) {
      const min=kind==="width"?.89:.55, change=kind==="width"?.075:.2;
      if (b.value<min || b.value-a.value<change) reasons.push(where+" · 变化不足");
      if (kind==="width" && (b.insideMm<a.insideMm || b.outsideMm<a.outsideMm))
        reasons.push(where+" · 只改善一侧");
    }
    if (b.value<Math.min(a.value,.90)-.04 || b.level===2 && (target || a.level!==2))
      reasons.push(where+" · 仍有明显收窄或出现退步");
  }
  return reasons;
}

// A softer variant can clear the trigger but leave a narrow wrist-side
// transition or a new problem during a second motion. Prefer relief of
// remaining cues, then support on BOTH sides of the target. These bins
// break ties only. Neither a wider joint nor a rounder corner always wins.
function residual(result) {
  return result.checks.some(c=>c.after?.level);
}

// Do not fix just a single peak by moving pressure to a nearby frame.
// Check the requested poses and repeated losses on the original high
// priority interval. Two views of one frame are still one observation.
function imbalance(result) {
  const seen=new Map();
  for (const {mode,frame,before,after,target,pinned} of result.checks) {
    if (!target && !pinned && before?.level!==2) continue;
    if (!sideRatios(after)?.some(r=>r<.85 || r>1.15)) continue;
    if (target || pinned || (seen.has(mode) && seen.get(mode)!==frame)) return true;
    seen.set(mode,frame);
  }
  return false;
}

export function preferField(proposal,incumbent) {
  if (proposal.reasons.length) return false;
  if (!incumbent) return true;
  const newDent=r=>r.shapeRisks?.some(c=>c.target && c.flags.length) ?? false;
  const panel=r=>r.checks.some(c=>c.target && c.after?.shape?.drift>.28);
  const bothBranches=r=>r.checks.some(c=>c.target && c.after?.shape?.branches?.filter(
    b=>b.dentMm>.02*c.after.restMm).length>1);
  const contour=r=>r.shapeRisks?.some(c=>c.flags.some(f=>f!=="形态缺测")) ?? false;
  const risk=r=>r.risks.some(bodyGuard);
  // Contact counts include clothing. Report them separately in both passes
  // so garment clearance cannot decide the body's shape.
  for (const worse of [residual,newDent,bothBranches,contour,imbalance,risk,panel]) {
    if (worse(proposal)!==worse(incumbent)) return !worse(proposal);
  }
  return proposal.maxStep<incumbent.maxStep;
}

// Only CPU attributes on this private simulation are swapped. All original
// references are restored, including on exceptions and cancellation.
export function withField(sim,proposal,measure) {
  const originals=new Map();
  try {
    for (const {part,edits} of proposal.parts) {
      const {mesh}=sim.tracker.parts.find(p=>p.node===part.node && p.primitive===part.primitive);
      const g=mesh.geometry;
      if (sim.tracker.parts.filter(p=>p.mesh.geometry===g).length!==1)
        throw Error("共享蒙皮网格，无法独立试调。");
      const {skinWeight,skinIndex}=g.attributes;
      if (skinWeight.isInterleavedBufferAttribute || skinIndex.isInterleavedBufferAttribute ||
          !(skinWeight.array instanceof Float32Array)) throw Error("试调需要独立浮点蒙皮通道。");
      originals.set(g,{skinWeight,skinIndex});
      const w=skinWeight.clone(), idx=skinIndex.clone();
      const roles=mesh.skeleton.bones.map(b=>sim.boneRoles.get(b));
      for (const {vertex,after} of edits) {
        const entries=Object.entries(after);
        for (let i=0;i<4;i++) {
          const item=entries[i], index=item ? roles.indexOf(item[0]) : 0;
          if (index<0) throw Error("分件缺少试验骨");
          idx.setComponent(vertex,i,index);
          if (idx.getComponent(vertex,i)!==index) throw Error("骨骼索引溢出");
          w.setComponent(vertex,i,item?.[1] || 0);
        }
      }
      g.setAttribute("skinWeight",w);
      g.setAttribute("skinIndex",idx);
    }
    return measure();
  } finally {
    for (const [g,attrs] of originals) for (const [key,attr] of Object.entries(attrs)) g.setAttribute(key,attr);
  }
}

// Always derive from the source weights. Probe both sides of the chosen
// field without accumulating edits or changing the protected bone set.
export function refinements(pattern,seed) {
  if (pattern==="chest") return [.6,1,1.5].flatMap(spread=>
    [0,.4,.8].flatMap(lift=>[-.04,0].map(d=>({...seed,spread,lift,carry:seed.carry+d}))));
  return [-.28,-.22,-.16,.10,.14,.20].flatMap(a=>[.14,.16,.18].map(b=>({...seed,arc:[a,b]})));
}

export function arcReadings(shape) {
  const curves=shape?.curves;
  if (!curves?.length || curves.some(c=>c.missing)) return null;
  if (curves.length===1) {
    const c=curves[0], ref=c.reference;
    if (!ref || ref.missing || ref.bowMm<.03*ref.spanMm) return null;
    return [c.hollowMm/c.spanMm, c.jumpDeg, Math.abs(c.bowMm-ref.bowMm)/c.spanMm];
  }
  if (curves.length!==4) return null;
  const [a,b]=curves;
  return [Math.max(0,-a.bowMm/a.spanMm,-b.bowMm/b.spanMm),
    Math.max(a.hollowMm/a.spanMm,b.hollowMm/b.spanMm),
    Math.max(a.jumpDeg,b.jumpDeg)];
}

// A bind-space coincidence across primitives does not identify a body
// seam. Primary contour edges (including fitted sleeves) remain protected.
function bodyGuard({before,after,reviewOnly}) {
  return !reviewOnly && after?.kind!=="gap" && !before?.secondary && !after?.secondary;
}

// Compare readings of the same probe on the same control pose. Its
// extremum may switch edges, so only subtract mm on the same point pair.
export function guardChange(before,after) {
  const pair={before,after};
  if (![before,after].every(r=>Number.isFinite(r.value) && Number.isFinite(r.currentMm)))
    return {...pair,issue:"保护项缺测",missing:true,reviewOnly:!bodyGuard(pair)};
  const same=before.points?.length===2 && after.points?.length===2 &&
    before.points.every((p,i)=>p.part===after.points[i].part && p.vertex===after.points[i].vertex);
  const order=after.kind==="order";
  let issue;
  if (after.level>before.level) issue="提示升级";
  else if (same && order && before.value>=0 && after.value<0) issue="上下次序反转";
  else if (after.level && !same) issue="取样点变化";
  else if (after.level && (after.kind==="stretch" || after.kind==="gap" ?
      after.currentMm-before.currentMm>.5 : before.currentMm-after.currentMm>.5))
    issue="同点退步超过 0.5 mm";
  if (issue) return {...pair,issue,samePoints:same,
    reviewOnly:!bodyGuard(pair) || (!same && after.level<=before.level)};
}

export function preferArc(next,current,seed) {
  if (next.reasons.length || next.risks.some(r=>bodyGuard(r) && r.after.level===2)) return false;
  if (next.guardChanges?.some(bodyGuard)) return false;
  // Keep the structural tier intact even if a finer curve could win.
  if (residual(next) && !residual(seed) || imbalance(next) && !imbalance(seed)) return false;
  if (next.shapeRisks.some(r=>!seed.shapeRisks.some(s=>s.job===r.job && s.frame===r.frame &&
      r.flags.every(f=>s.flags.includes(f))))) return false;
  const target=r=>r.checks.find(c=>c.target).after.shape;
  const a=arcReadings(target(current)), b=arcReadings(target(next));
  if (!a || !b) return false;
  for (const [i,c] of seed.checks.entries()) {
    const now=next.checks[i].after, base=c.after;
    if (now?.level>base?.level) return false;
    if (!c.shapeRequired) continue;
    if (c.region && curveChanges(c.region,base?.shape,now?.shape).length) return false;
    const tolerance=({P00:.001,P0:.004,P1:.005,P2:.006})[c.priority] ?? .004;
    const panel=base?.shape?.drift!=null;
    if (panel ? now?.shape?.drift>base.shape.drift+.035 :
        now?.shape?.inset>base?.shape?.inset+.07) return false;
    // Test each measurable branch against its own structural reading. The
    // worst inner branch is only a ranking metric after these guards pass.
    for (const [j,x] of (base?.shape?.curves || []).entries()) {
      if (x.missing) continue;
      const y=now?.shape?.curves?.[j];
      if (!y || y.missing || y.hollowMm/y.spanMm>x.hollowMm/x.spanMm+tolerance ||
          y.jumpDeg>x.jumpDeg+(panel?6:5)) return false;
      if (y.bowMm<0 && y.bowMm/y.spanMm<x.bowMm/x.spanMm-tolerance) return false;
    }
  }
  // On the chest, compare hollows and tangent jumps first. The distance
  // to resting bow breaks ties within those bands without a second cutoff.
  const panel=target(next).drift!=null;
  const bands=panel ? [[0,.001],[1,1]] : [[0,.002],[1,.001],[2,1]];
  for (const [i,step] of bands) {
    const x=Math.floor(a[i]/step), y=Math.floor(b[i]/step);
    if (x!==y) return y<x;
  }
  return panel && b[2]<a[2];
}
