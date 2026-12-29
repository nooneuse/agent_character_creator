// SPDX-License-Identifier: Apache-2.0
// Follow the actual surface under a click in BOTH directions. Picking the
// same screen pixel twice can select different triangles or another sleeve.
const id=p=>p.node+":"+p.primitive;

export function pairedPicks(located,pair) {
  if (!pair || !located.length || pair.missing.length) return [];
  return located.map((p,i)=>{
    if (p.missing || !p.face || !p.barycentric) return null;
    const match=(i?pair.reverse:pair.matches).get(id(p));
    if (!match) return null;
    return {source:i,parts:match.parts,face:p.face,barycentric:p.barycentric,region:p.region};
  });
}

export function followPicks(sim,screen,matches,index) {
  return matches.map(p=>{
    if (!p) return null;
    const {face,barycentric,source,parts}=p, part=parts[index];
    const worldM=sim.tracker.position({part,face,barycentric}).toArray();
    const v=screen.probe({worldM,edge:face,part:part.id});
    return {source,part:part.id,triangle:face,barycentric,worldM,mmPerPixel:screen.mmPerPixel,...v};
  });
}

export function pickChange(region,located,a,b,aligned) {
  if (!aligned || a.length!==2 || b.length!==2 ||
      located.length!==2 || located.some(p=>!p.region || p.missing)) return {status:"unknown"};
  if (located.some(p=>p.region!==region) || located[0].name!==located[1].name ||
      located[0].primitive!==located[1].primitive) return {status:"foreground"};
  const changes=[];
  for (let i=0;i<2;i++) {
    const p=a[i], q=b[i];
    if (!p || !q || p.source!==i || q.source!==i) return {status:"unknown"};
    const states=[p.status,q.status];
    if (states.includes("blocked")) return {status:"occluded"};
    if (states.includes("outside")) return {status:"boundary"};
    if (!states.every(s=>s==="visible")) return {status:"unknown"};
    const motionMm=Math.hypot(p.pixel[0]-q.pixel[0],p.pixel[1]-q.pixel[1])*p.mmPerPixel;
    if (!Number.isFinite(motionMm)) return {status:"unknown"};
    changes.push(motionMm);
  }
  const status=changes.every(v=>v<.5)?"negligible":changes.every(v=>v>=.5)?"changed":"mixed";
  return {status,motionMm:changes};
}
