// SPDX-License-Identifier: Apache-2.0
import {readViews} from "./comparison_core.js";
import {requireValue as check} from "./part_glb.mjs";
import {size} from "./observe_mesh.mjs";

const mid=(size-1)/2;
const distance=(p,q)=>Math.hypot(p[0]-q[0],p[1]-q[1]);
export function newView(camera, count, image=null) {
  return {camera:[...camera], image, marks:["A","B","C"].map(name=>({name,image:null,model:null})),
    axis:"x", at:mid, probe:mid, ends:[], qualitative:false, gray:false, opacity:0,
    parts:Array.from({length:count},()=>({selected:[],hidden:[]}))};
}

export function alignment({marks,qualitative}) {
  const [a,b,c]=marks;
  const result={origin:[mid,mid],baseline:null,transform:null,residual:null,quality:"未对齐"};
  if (!a.model || !b.model) return result;
  const length=distance(a.model,b.model);
  check(length>=1,"模型标志点 A、B 太近。");
  result.origin=a.model.map((n,k)=>(n+b.model[k])/2);
  result.baseline=length;
  if (!a.image || !b.image) return result;
  const [x,y]=a.image, dx=b.image[0]-x, dy=b.image[1]-y;
  const u=b.model[0]-a.model[0], v=b.model[1]-a.model[1], d=dx*dx+dy*dy;
  check(d>=1,"原图标志点 A、B 太近。");
  const s=(u*dx+v*dy)/d, t=(v*dx-u*dy)/d;
  const tx=a.model[0]-s*x+t*y, ty=a.model[1]-t*x-s*y;
  result.transform=[s,t,-t,s,tx,ty];
  if (c.image && c.model) {
    const [i,j]=c.image;
    result.residual=distance([s*i-t*j+tx,t*i+s*j+ty],c.model)/length;
  }
  result.quality=qualitative || result.residual>.05 ? "仅定性" :
    result.residual==null ? "未用第三点校验" : "已校验";
  return result;
}

export function validate(view,models,images) {
  check(Array.isArray(view.camera) && view.camera.length===7,"缺少机位。");
  readViews(JSON.stringify([view.camera]));
  const within=(n,limit)=>Number.isFinite(n) && n>=0 && n<limit;
  const {axis,at,probe,ends,opacity,marks,image,parts}=view;
  check(["x","y"].includes(axis) && [at,probe].every(n=>Number.isInteger(n) && within(n,size)) &&
    Array.isArray(ends) && ends.length<=2 && ends.every(n=>within(n,size)) &&
    (ends.length!==2 || ends[0]<ends[1]),"测线、取样点或端点无效。");
  check(typeof view.gray==="boolean" && typeof view.qualitative==="boolean" &&
    Number.isFinite(opacity) && opacity>=0 && opacity<=1,"显示选项无效。");
  check(image===null || (Number.isInteger(image) && images[image]),"参考图序号无效。");
  check(Array.isArray(marks) && marks.length===3,"需要三组标志点槽位。");
  const point=(p,w,h)=>Array.isArray(p) && p.length===2 && within(p[0],w) && within(p[1],h);
  for (const m of marks) {
    check(typeof m.name==="string" && m.name.trim() && m.name.length<=28 &&
      (m.model===null || point(m.model,size,size)) &&
      (m.image===null || (image!==null && point(m.image,images[image].width,images[image].height))),"标志点无效或超出画面。");
  }
  check(new Set(marks.map(m=>m.name)).size===3,"标志点名称不能重复。");
  const fit=alignment(view);
  check(!ends.length || fit.transform,"请先用两对点对齐原图。");
  for (const end of ends) {
    const p=sourcePoint(fit.transform,axis,at,end);
    check(point(p,images[image].width,images[image].height),"端点在原图之外，请重新选择。");
  }
  check(Array.isArray(parts) && parts.length===models.length,"模型数量不符。");
  models.forEach((model,i)=>{
    const valid=new Set(model.parts.map(p=>p.id));
    for (const list of [parts[i].selected,parts[i].hidden]) {
      check(Array.isArray(list) && list.length<=valid.size && list.every(id=>valid.has(id)) &&
        new Set(list).size===list.length,"部件编号无效或重复。");
    }
  });
}

export function restore(recipe,sources,models,images) {
  check(recipe?.version===1 && Array.isArray(recipe.sources) && recipe.sources.length===sources.length &&
    sources.every((s,i)=>s.sha256===recipe.sources[i]?.sha256 && s.type===recipe.sources[i].type &&
      s.width===recipe.sources[i].width && s.height===recipe.sources[i].height),
    "输入版本或顺序变化，请按原顺序选择文件。");
  check(Array.isArray(recipe.views) && recipe.views.length>0 && recipe.views.length<=16,"支持 1 到 16 个观察机位。");
  for (const v of recipe.views) validate(v,models,images);
  return structuredClone(recipe.views);
}

// Pixel centres are integer coordinates. Only a gap bounded on both sides by
// selected, visible geometry counts. Never substitute the nearest other gap.
export function scan(ids,parts,selected,axis,at,n=size) {
  const wanted=new Set(selected), active=[false,...parts.map(p=>wanted.has(p.id))];
  const coverage=[],gaps=[];
  let start=null;
  const id=k=>ids[axis==="x" ? at*n+k : k*n+at];
  const owner=k=>parts[id(k)-1].id;
  for (let k=0;k<=n;k++) {
    if (k<n && active[id(k)]) {
      if (start===null) start=k;
    } else if (start!==null) {
      const last=coverage.at(-1);
      if (last) gaps.push({pixels:[last.pixels[1],start-.5],parts:[last.parts[1],owner(start)]});
      coverage.push({pixels:[start-.5,k-.5],parts:[owner(start),owner(k-1)],clipped:start===0 || k===n});
      start=null;
    }
  }
  return {coverage,gaps};
}

function sourcePoint([s,t,,,x,y],axis,at,end) {
  const u=(axis==="x"?end:at)-x, v=(axis==="x"?at:end)-y;
  return [(s*u+t*v)/(s*s+t*t),(s*v-t*u)/(s*s+t*t)];
}

export function measure(view,models,frames) {
  const fit=alignment(view), {axis,at,probe,camera,ends}=view;
  const unit=camera[4]*1000/size, center=fit.origin[axis==="x"?0:1];
  function metrics({pixels,...meta}) {
    const [a,b]=pixels;
    return {...meta,pixels,startMm:(a-center)*unit,endMm:(b-center)*unit,widthMm:(b-a)*unit,
      ratio:fit.baseline ? (b-a)/fit.baseline : null};
  }
  const reference=ends.length===2 ? metrics({pixels:ends}) : null;
  if (reference) {
    reference.imagePixels=ends.map(e=>sourcePoint(fit.transform,axis,at,e));
  }
  const readings=models.map((m,i)=>{
    const {coverage,gaps}=scan(frames[i].ids,m.parts,view.parts[i].selected,axis,at);
    const spans=gaps.map(metrics);
    const focus=spans.find(({pixels:[a,b]})=>a<probe && probe<b) ?? null;
    return {coverage:coverage.map(metrics),gaps:spans,focus};
  });
  function diff(a,b) {
    if (!a || !b) return null;
    return {startMm:a.startMm-b.startMm,endMm:a.endMm-b.endMm,widthMm:a.widthMm-b.widthMm};
  }
  return {name:camera[0],axis,at,probe,mmPerPixel:unit,fit,reference,readings,
    modelMinusReference:readings.map(r=>fit.quality==="仅定性"?null:diff(r.focus,reference)),
    secondMinusFirst:diff(readings[1]?.focus,readings[0].focus)};
}
