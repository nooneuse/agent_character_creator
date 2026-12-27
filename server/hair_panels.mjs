// SPDX-License-Identifier: Apache-2.0
// Only pixels and neutral labels cross the blind-review boundary.
import {createRequire} from "node:module";
import {framedCameras} from "./hair_views.mjs";
import {requireValue as check} from "../web/part_glb.mjs";
import {readViews,unmatchedFaces} from "../web/comparison_core.js";
import {size,raster} from "../web/observe_mesh.mjs";
import {paint} from "../web/observe_render.mjs";

function parts(model,name) {
  const result=model.parts.filter(p=>p.nodeName===name);
  check(result.length && new Set(result.map(p=>p.id.split("/")[0])).size===1,
    "找不到唯一的网格节点，请核对 GLB 节点名 · "+name);
  return result;
}

export function checkFace(models,name) {
  const [a,b]=models.map(m=>parts(m,name));
  if (!b) return;
  const geometry=p=>({positions:p.points,indices:p.idx});
  check(a.length===b.length && a.every((p,i)=>
    unmatchedFaces(geometry(p),geometry(b[i])).every(set=>set.size===0)),
  "两稿指定的脸部网格或位置不同，请先对齐、恢复被保护的脸。");
}

export function checkPlan(plan) {
  const string=s=>typeof s==="string" && s.trim() && s.length<=1200;
  check([plan?.goal,plan?.keep,plan?.risk,plan?.face].every(string),"需要目标 goal、保护项 keep、风险 risk、脸部节点名 face。");
  const {held,details=[],structures}=plan;
  check(plan.qualityReview===undefined || typeof plan.qualityReview==="boolean","qualityReview 请填布尔值。");
  check(!plan.qualityReview || structures!==undefined,"逐项造型评审需要 structures。");
  if (structures!==undefined) {
    check(Array.isArray(structures) && structures.length>=1 && structures.length<=4 &&
      structures.every(s=>string(s?.question)) &&
      new Set(structures.map(s=>s.question.trim())).size===structures.length,
      "请列出 1～4 项不同的结构问题及特写机位。");
    readViews(JSON.stringify(structures.map(s=>s.camera)));
  }
  check(Array.isArray(held) && held.length===2 && held.every(Number.isFinite) &&
    Math.abs(held[0])<=180 && Math.abs(held[1])<=89 && (held[0] || held[1]),"请指定正面以外的预留角度 held [水平角, 仰角]。");
  check(Array.isArray(details) && details.length<=10,"最多支持十个复核局部。");
  readViews(JSON.stringify(details.map(d=>d?.camera)));
  for (const {selected,lines=[]} of details) {
    check(selected===undefined || (Array.isArray(selected) && selected.length && selected.every(string)),
      "selected 应列出要分色的网格节点名。");
    check(Array.isArray(lines) && lines.length<=32 && (!lines.length || selected) &&
      lines.every(l=>Array.isArray(l) && l.length===3 && ["x","y"].includes(l[0]) &&
        l.slice(1).every(i=>Number.isInteger(i) && i>=0 && i<size)),
    "测线需要 selected 和 [x 或 y, 位置, 测点]，像素取 0～1200 的整数。");
  }
}

export function cameras(models,{held,face,structures=[]}) {
  // Long ponytails can reduce the face to a few pixels on a full-head sheet.
  // Frame the portraits from a verified shared mesh, never one crop per draft.
  const [full]=framedCameras(models,[["整头",0,0]]);
  const [[,x,y,z,span]]=framedCameras([{parts:parts(models[0],face)}],[["脸",0,0]]);
  const angles=[["预留",...held],["正面",0,0],["左侧",85,-5],["右侧",-85,-5],["前俯",0,59]];
  return [full,...angles.filter(([,x,y],i)=>angles.findIndex(([,a,b])=>a===x&&b===y)===i)
    .map(([title,yaw,pitch])=>[title,x,y+span*.15,z-span*.1,span*1.95,yaw,pitch]),
    ...structures.map(({camera},i)=>["结构 "+(i+1),...camera.slice(1)])];
}

export function selectedParts(model,names) {
  return names ? [...new Set(names.flatMap(name=>parts(model,name).map(p=>p.id)))] : model.parts.map(p=>p.id);
}

// Paired depth gradients cancel on a plane, even when it is sloped. Darken
// creases for readability without changing the silhouette or measurement IDs.
const radii=[2,6,15,30].map(r=>({r,offsets:[r,r*size,r*(size-1),r*(size+1)]}));
const slope=(h,r)=>Number.isFinite(h) ? h/(Math.abs(h)+r) : 0;
export function contactShade({shade,ids},depth) {
  for (let k=0;k<ids.length;k++) {
    if (!ids[k]) continue;
    const x=k%size,y=Math.floor(k/size), z=depth[k];
    let shadow=0;
    for (const {r,offsets} of radii) {
      if (x<r || x+r>=size || y<r || y+r>=size) continue;
      for (const offset of offsets) {
        const a=depth[k-offset]-z,b=depth[k+offset]-z;
        shadow+=Math.max(0,slope(a,r)+slope(b,r));
      }
    }
    shade[k]*=1-Math.min(.62,shadow/19);
  }
}

// Render the same full meshes in both columns. Keep the labels outside the
// image. No filenames, model extents, overlay lines or source metadata.
export function panel(models,camera,selected,{allowEmpty=false}={}) {
  let make;
  try { make=createRequire(import.meta.url)("@napi-rs/canvas").createCanvas; }
  catch { throw Error("盲选出图需要 @napi-rs/canvas，安装见 docs/model-observation.md。"); }
  const depth=new Float64Array(size*size);
  const frames=models.map((model,i)=>{
    const frame=raster(model,camera,[],size,null,depth);
    if (!selected) contactShade(frame,depth);
    frame.canvas=make(size,size);
    paint(frame.canvas,frame,model,selected?.[i]??[],!selected);
    return frame;
  });
  if (!allowEmpty) check(frames.every(f=>f.ids.some(Boolean)),"机位没有拍到模型，请调整取景。");
  const bar=68, gutter=6, out=make(size*2+gutter,size+bar), ctx=out.getContext("2d");
  ctx.fillStyle="#111421";
  ctx.fillRect(0,0,out.width,out.height);
  frames.forEach((frame,i)=>{
    const x=i*(size+gutter);
    ctx.drawImage(frame.canvas,x,bar);
    ctx.fillStyle="#eeeeff";
    ctx.font="bold 38px sans-serif";
    ctx.fillText(i?"B":"A",x+26,48);
    ctx.font="28px sans-serif";
    ctx.fillText(camera[5]+"°   /   "+camera[6]+"°",x+92,46);
  });
  return {png:out.toBuffer("image/png"),frames};
}
