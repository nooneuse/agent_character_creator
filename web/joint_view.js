// SPDX-License-Identifier: Apache-2.0
import { axes, raster } from "./observe_mesh.mjs";
import { worldVertices } from "./attachment_crossing.js";
import { cropAt } from "./regression_view.js";

// Occluders include the opposite limbs, static accessories and loose clothes.
// Use primitive IDs from the current tracker only. Never infer skin from color.
export function posedSurfaces(tracker) {
  const parts=[];
  for (const {mesh,id,name} of tracker.parts) {
    let visible=true;
    for(let p=mesh;p;p=p.parent) if(!p.visible) visible=false;
    if(!visible) continue;
    const materials=[mesh.material].flat().filter(m=>m?.visible && !m.isOutline);
    if(!materials.length) continue;
    const material=materials[0];
    const mirror=mesh.matrixWorld.determinant()<0?-1:1;
    const winding=material.side===2?0:material.side===1?-mirror:mirror;
    const uncertain=materials.length>1 || material.transparent || material.alphaTest>0 ||
      !material.depthTest || !material.depthWrite || mesh.isInstancedMesh;
    const {index,attributes}=mesh.geometry;
    const points=new Float64Array(3*attributes.position.count);
    worldVertices(mesh,(p,i)=>p.toArray(points,3*i));
    parts.push({id,name,points,idx:index?.array,winding,uncertain});
  }
  if(parts.length>65535) throw Error("分件太多，无法区分遮挡。");
  return parts;
}

// Preserve the exact orthographic crop and clip planes used by frameCamera.
// Put depth zero through the tracked joint. Larger values are closer.
export function viewAt(camera,shot,originM) {
  const {left,right,top,bottom,near,far}=camera;
  if(!camera.isOrthographicCamera || camera.zoom!==1 || Math.abs(right-left-top+bottom)>1e-7)
    throw Error("关节取景需要方形正交机位。");
  const view=[shot.region,0,0,0,right-left,shot.angle,shot.tilt];
  const [u,v,w]=axes(view), eye=camera.position.toArray();
  const distance=w.reduce((d,x,i)=>d+x*(eye[i]-originM[i]),0);
  for(let i=0;i<3;i++)
    view[i+1]=eye[i]+u[i]*(left+right)/2-v[i]*(top+bottom)/2-w[i]*distance;
  return {view,clipM:[distance-far,distance-near]};
}

// Keep the original limb camera whenever possible. Otherwise fit the joint
// and all chord endpoints in a standard, replayable Studio region and crop.
export function fitJointShot(shot,originM,points,cameraFor) {
  const bounds=view=>{
    const [u,v]=axes(view);
    return [u,v.map(x=>-x)].map(axis=>{
      const offsets=[originM,...points].map(p=>axis.reduce((s,x,i)=>s+x*(p[i]-view[i+1]),0)*2/view[4]);
      return [Math.min(...offsets),Math.max(...offsets)];
    });
  };
  const fits=(box,{x,y,zoom})=>box.every(([lo,hi],i)=>{
    const center=i?y:x;
    return Math.max(center-lo,hi-center)*zoom<=.9;
  });
  const frame=s=>viewAt(cameraFor(s),s,originM);
  const framing=frame(shot);
  if(fits(bounds(framing.view),shot.crop)) return {shot,framing};
  const upper=/Sleeve|Elbow/.test(shot.region);
  for(const region of [upper?"shoulders":"hips","whole"]) {
    const wide={...shot,region,crop:cropAt(1)};
    const {view}=frame(wide), box=bounds(view);
    const center=box.map(([lo,hi])=>(lo+hi)/2);
    for(const zoom of [8,4,2,1]) {
      if(view[4]/zoom<framing.view[4]) continue;
      const crop=cropAt(zoom,...center);
      if(!fits(box,crop) && !(region==="whole" && zoom===1)) continue;
      const adjusted={...wide,crop};
      return {shot:adjusted,framing:frame(adjusted)};
    }
  }
  return {shot,framing};
}

export function visibleSurface(parts, framing, n=384, picking=true) {
  const {view,clipM}=framing, scale=n/view[4], mid=(n-1)/2, basis=axes(view);
  const depth=new Float64Array(n*n), faces=new Int32Array(n*n);
  const project=world=>basis.map((axis,i)=>axis.reduce((d,x,k)=>d+x*(world[k]-view[k+1])*scale,i===2?0:mid));

  // Index projected triangles in small tiles, including slivers that miss
  // every pixel centre. Resolve occlusion at the actual edge, never by
  // comparing its depth with a neighbouring pixel on a steep slope.
  const tile=x=>Math.floor((x+.5)/16), stride=Math.ceil(n/16);
  const bins=new Map(), screens=[];
  let entries=0;
  function collect(part,face,screen,x0,x1,y0,y1) {
    screens[part]=screen;
    for(let b=Math.max(0,tile(y0));b<=Math.min(stride-1,tile(y1));b++)
      for(let a=Math.max(0,tile(x0));a<=Math.min(stride-1,tile(x1));a++) {
        if(++entries>2000000) throw Error("局部三角面过多，无法复核遮挡。");
        const key=b*stride+a;
        if(!bins.has(key)) bins.set(key,[]);
        bins.get(key).push(part,face);
      }
  }
  const [near,far]=clipM.map(v=>v*scale);
  const {ids,shade}=raster({parts},view,[],n,faces,depth,[near,far],picking?collect:null);

  function probe({worldM,part,edge,t}) {
    if(!picking) throw Error("未建立遮挡索引。");
    const src=screens[parts.findIndex(p=>p.id===part)];
    const xyz=project(worldM);
    // Recover the exact edge point before testing the two incident faces.
    // The portable report rounds world coordinates to one micrometre.
    if(src && edge && Number.isFinite(t)) {
      const [a,b]=edge.map(i=>3*i);
      for(let k=0;k<3;k++) xyz[k]=src[a+k]+t*(src[b+k]-src[a+k]);
    }
    const [x,y,z]=xyz;
    const result={pixel:[x,y],depthMm:z*1000/scale,status:"unknown"};
    if(x<-.5 || y<-.5 || x>=n-.5 || y>=n-.5 || z<near || z>far)
      return {...result,status:"outside"};
    const candidates=bins.get(tile(y)*stride+tile(x)) || [];
    const tolerance=scale*1e-5;
    let hit, blocker;
    for(let k=0;k<candidates.length;k+=2) {
      const index=candidates[k], face=candidates[k+1], owner=parts[index], s=screens[index];
      const at=i=>3*(owner.idx?.[i]??i);
      const a=at(face*3), b=at(face*3+1), c=at(face*3+2);
      const bx=s[b]-s[a], by=s[b+1]-s[a+1], cx=s[c]-s[a], cy=s[c+1]-s[a+1];
      const area=bx*cy-by*cx;
      const u=((x-s[a])*cy-(y-s[a+1])*cx)/area, v=((y-s[a+1])*bx-(x-s[a])*by)/area;
      if(u< -1e-9 || v< -1e-9 || u+v>1+1e-9) continue;
      const d=s[a+2]+u*(s[b+2]-s[a+2])+v*(s[c+2]-s[a+2]);
      if(d<near || d>far) continue;
      if(d-z>tolerance && (!blocker || d>blocker.depth))
        blocker={owner:owner.id,face,depth:d,uncertain:owner.uncertain};
      if(owner.id===part && Math.abs(d-z)<=tolerance && edge.every(i=>3*i===a || 3*i===b || 3*i===c))
        hit={owner:part,face,status:owner.uncertain?"unknown":"visible"};
    }
    if(!blocker) return {...result,...hit};
    const {uncertain,depth:d,...location}=blocker;
    return {...result,...location,status:uncertain?"unknown":"blocked",depthDeltaMm:(d-z)*1000/scale};
  }

  // Lossless visible mask for the selected primitives. Pixel centres are
  // integers. Store both half-pixel boundaries, keeping holes and clipped rows.
  function runs(selected) {
    const mask=parts.map(p=>selected.has(p.id)), rows=[];
    for(let y=0;y<n;y++) {
      let previous=0,start=0;
      for(let x=0;x<=n;x++) {
        const id=x<n?ids[y*n+x]:0;
        if(previous===id) continue;
        if(mask[previous-1]) rows.push([y,start-.5,x-.5,parts[previous-1].id]);
        previous=id;
        start=x;
      }
    }
    return rows;
  }
  return {n,mmPerPixel:1000/scale,ids,shade,depth,faces,probe,runs,project};
}
