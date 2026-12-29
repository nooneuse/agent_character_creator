// SPDX-License-Identifier: Apache-2.0
import { crossing, visitPairs } from "./attachment_crossing.js";
import { sectionLoops } from "./neck_fit.js";

const sub=(a,b)=>[a[0]-b[0],a[1]-b[1],a[2]-b[2]];
const dot=(a,b)=>a[0]*b[0]+a[1]*b[1]+a[2]*b[2];
const add=(p,v,s)=>[p[0]+s*v[0],p[1]+s*v[1],p[2]+s*v[2]];
const cross=(a,b)=>[a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0]];
const clamp=t=>Math.max(0,Math.min(1,t));
function normal([a,b,c]) {
  const n=cross(sub(b,a),sub(c,a)), d=Math.sqrt(dot(n,n));
  return n.map(x=>x/d);
}

// For disjoint triangles a closest pair is vertex/face or edge/edge.
// Keep both witnesses, not just the distance. All lengths here are in bone units.
function closest(a,b,na,nb) {
  const hit=crossing(a,b);
  if(hit) return {p:hit,q:hit,d2:0,crossed:true};
  let best={d2:Infinity};
  function consider(p,q) {
    const r=sub(p,q),d2=dot(r,r);
    if(d2<best.d2) best={p,q,d2};
  }
  function project(p,tri,n,reverse) {
    const q=add(p,n,-dot(sub(p,tri[0]),n));
    for(let i=0;i<3;i++)
      if(dot(cross(sub(tri[(i+1)%3],tri[i]),sub(q,tri[i])),n)<0) return;
    if(reverse) consider(q,p);
    else consider(p,q);
  }
  for(let i=0;i<3;i++) {
    project(a[i],b,nb,false);
    project(b[i],a,na,true);
    const u=sub(a[(i+1)%3],a[i]), uu=dot(u,u);
    for(let j=0;j<3;j++) {
      const v=sub(b[(j+1)%3],b[j]),r=sub(a[i],b[j]);
      const vv=dot(v,v),uv=dot(u,v),ur=dot(u,r),vr=dot(v,r);
      const det=uu*vv-uv*uv;
      let s=det>1e-14*uu*vv?clamp((uv*vr-vv*ur)/det):0;
      const t=clamp((uv*s+vr)/vv);
      s=clamp((uv*t-ur)/uu);
      consider(add(a[i],u,s),add(b[j],v,t));
    }
  }
  return best;
}

// The two sets have a neutral-pose exclusion band around the seam. Nearby
// triangles can be on the same primitive, e.g. an uninterrupted bodysuit.
export function contactPatch(proximal,distal,scaleMm) {
  const range=.03, near=.012, witnesses=[];
  let best=null, crossings=0, opposed=0;
  const measured=visitPairs(proximal,distal,range,(a,b)=>{
    const na=a.normal??=normal(a.tri), nb=b.normal??=normal(b.tri);
    const pair=closest(a.tri,b.tri,na,nb);
    if(pair.d2>range*range) return;
    const cosine=dot(na,nb);
    if(!best || pair.d2<best.d2)
      best={...pair,cosine,faces:[a.index,b.index]};
    if(pair.crossed) crossings++;
    // Only a locally opposed pair can explain a nearby inner fold. A
    // crossing elsewhere on the patch is independent evidence.
    if(pair.d2<=near*near && cosine<-.25) {
      opposed++;
      witnesses.push(pair.q);
    }
  });
  if(!measured) return {report:null,witnesses};
  const state=crossings?"crossing":!best?"apart":best.d2<1e-12?"touching":
    best.d2<=near*near?"near":"apart";
  return {report:{state,crossings,opposed,rangeMm:range*scaleMm,
    distanceMm:best?Math.sqrt(best.d2)*scaleMm:null,
    closest:best && {proximal:best.p,distal:best.q,cosine:best.cosine,faces:best.faces}},witnesses};
}

// A topologically closed ring can still fold over itself. Signed area would
// subtract the overlapped region and manufacture an apparent loss of volume.
function intersects(line) {
  const side=([x,z],[u,v],[a,b])=>(u-x)*(b-z)-(v-z)*(a-x);
  for(let i=0;i<line.length;i++) {
    const a=line[i], b=line[(i+1)%line.length];
    for(let j=i+2;j<line.length;j++) {
      if(!i && j===line.length-1) continue;
      const c=line[j], d=line[(j+1)%line.length];
      if(Math.max(a[0],b[0])<Math.min(c[0],d[0]) || Math.min(a[0],b[0])>Math.max(c[0],d[0]) ||
         Math.max(a[1],b[1])<Math.min(c[1],d[1]) || Math.min(a[1],b[1])>Math.max(c[1],d[1])) continue;
      if(side(a,b,c)*side(a,b,d)<=0 && side(c,d,a)*side(c,d,b)<=0) return true;
    }
  }
  return false;
}

// Section coordinates are lateral, axial and forward in a frame attached to
// the bone. Never invent an area by closing an open or multiply layered cut.
export function sectionAt(mesh, station) {
  const {rings,open}=sectionLoops(mesh,station,1e-5);
  const result={station,open,rings:rings.length,area:null};
  if(open || rings.length!==1) return result;
  const line=rings[0].map(([x,,z])=>[x,z]);
  if(line.length>2048) return {...result,limited:true};
  if(intersects(line)) return {...result,selfIntersection:true};
  let twice=0, inside=false;
  for(let i=0;i<line.length;i++) {
    const [x,z]=line[i],[u,v]=line[(i+1)%line.length];
    twice+=x*v-z*u;
    if((z>0)!==(v>0) && x+(u-x)*z/(z-v)>0) inside=!inside;
  }
  if(!inside || Math.abs(twice)<1e-9) return result;
  const xs=line.map(v=>v[0]),zs=line.map(v=>v[1]);
  return {...result,line,area:Math.abs(twice)/2,
    width:Math.max(...xs)-Math.min(...xs),depth:Math.max(...zs)-Math.min(...zs)};
}
