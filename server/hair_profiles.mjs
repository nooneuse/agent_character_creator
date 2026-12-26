// SPDX-License-Identifier: Apache-2.0
import {size,axes,raster} from "../web/observe_mesh.mjs";
import {scan} from "../web/observation.mjs";
import {requireValue as check} from "../web/part_glb.mjs";
import {bends} from "./hair_flow_geometry.mjs";

const within=i=>Number.isInteger(i) && i>=0 && i<size;
const range=a=>Array.isArray(a) && a.length===2 && a.every(within) && a[0]<=a[1];

// Compare world-space hints with the whole exported mesh. "same part" is
// deliberately weaker than "visible": a centreline lies inside its own lock.
export function project(model,camera,{ids,depth},point,target) {
  const scale=size/camera[4],mid=(size-1)/2;
  const [x,y,z]=axes(camera).map((axis,i)=>
    axis.reduce((s,n,j)=>s+scale*n*(point[j]-camera[j+1]),i===2?0:mid));
  const pixel=[x,y].map(Math.round);
  if (!pixel.every(within)) return {pixel,state:"outside"};
  const k=pixel[0]+size*pixel[1], id=model.parts[ids[k]-1]?.id;
  if (!id) return {pixel,state:"background"};
  const aheadPx=depth[k]-z;
  const state=target.includes(id)?"same-part":aheadPx>1?"occluded":"unresolved";
  return {pixel,state,frontPart:id,aheadPx};
}

// Trace one edge of a visible run. Compare with isolated geometry to tell a
// neighbouring surface from a foreground occluder. Never bridge a missed row.
export function profile(model,camera,{ids,depth},spec) {
  const {selected,axis,rows,window,edge,minRun=1,probe}=spec;
  const valid=new Set(model.parts.map(p=>p.id));
  check(Array.isArray(selected) && selected.length && selected.every(p=>valid.has(p)) &&
    ["x","y"].includes(axis) && range(rows) && range(window) && ["min","max"].includes(edge) &&
    Number.isInteger(minRun) && minRun>0 && minRun<=size && (probe===undefined || within(probe)),
  "可见边需要有效的 selected、axis、rows、window、edge 及画布内像素。");
  const hidden=model.parts.filter(p=>!selected.includes(p.id)).map(p=>p.id);
  const alone=new Float64Array(size*size);
  raster(model,camera,hidden,size,null,alone);
  const low=edge==="min", end=low?0:1, samples=[],turns=[],breaks=[],sweeps=[];
  const [start,stop]=window;
  let points=[],last=null;
  function flush() {
    if (points.length>=3) {
      for (const h of bends(points,6).hints) turns.push({...h,owner:last.owner,blockedBy:last.blockedBy});
      // A broad hook can be smooth. Report its excursion separately, without
      // calling it a corner. Require a displacement in both directions.
      const k=axis==="x"?0:1;
      for (const sign of [-1,1]) {
        const p=points.reduce((a,b)=>sign*a[k]>sign*b[k]?a:b);
        const reach=[points[0],points.at(-1)].map(q=>sign*(p[k]-q[k]));
        if (Math.min(...reach)>=6) sweeps.push({point:p,reach,owner:last.owner,blockedBy:last.blockedBy});
      }
    }
    points=[];
  }
  for (let at=rows[0];at<=rows[1];at++) {
    const {coverage,gaps}=scan(ids,model.parts,selected,axis,at);
    const runs=coverage.filter(({pixels:[a,b]})=>b>start && a<stop && b-a>=minRun);
    const hit=low?runs[0]:runs.at(-1);
    const focus=probe===undefined ? undefined : gaps.find(({pixels:[a,b]})=>a<probe && probe<b)??null;
    const seen=runs.reduce((n,{pixels:[a,b]})=>n+Math.min(b,stop+.5)-Math.max(a,start-.5),0);
    if (!hit) {
      samples.push({at,seen,pixels:null,focus});
      if (last) breaks.push({at,reason:"lost",previous:last.owner});
      flush();
      last=null;
      continue;
    }
    const {pixels,parts}=hit, pos=pixels[end],owner=parts[end];
    const outside=pos+(low?-.5:.5), k=axis==="x"?at*size+outside:outside*size+at;
    const neighbor=within(outside)?model.parts[ids[k]-1]?.id??null:null;
    // The far temple can belong to this very same mesh. Its silhouette
    // continuing hundreds of pixels behind the face is not an occlusion
    // of the near edge. Compare the neighbouring depth with the local slope.
    const step=(low?1:-1)*(axis==="x"?1:size), z=depth[k+step];
    const slope=Math.abs(depth[k+2*step]-z);
    const tolerance=Math.min(24,4+2*slope);
    const blockedBy=neighbor && Math.abs(alone[k]-z)<=tolerance ? neighbor : null;
    const item={at,seen,pixels,parts,owner,neighbor,blockedBy,focus};
    samples.push(item);
    // Sampling another lock can look just like a kink. Even on merged meshes a
    // large discontinuity needs a separate look, not a fabricated connecting edge.
    if (last && (owner!==last.owner || blockedBy!==last.blockedBy || Math.abs(pos-last.pixels[end])>8)) {
      const reason=owner!==last.owner?"owner":blockedBy!==last.blockedBy?"occlusion":"jump";
      breaks.push({at,reason,previous:last.owner,owner,blockedBy,previousBlocker:last.blockedBy});
      flush();
    }
    if (!last) breaks.push({at,reason:"appeared",owner,blockedBy});
    points.push(axis==="x"?[pos,at]:[at,pos]);
    last=item;
  }
  flush();
  return {spec,samples,turns,sweeps,breaks};
}
