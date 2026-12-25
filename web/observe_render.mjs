// SPDX-License-Identifier: Apache-2.0
import {size,raster,loadModel} from "./observe_mesh.mjs";
import {measure,validate,restore,newView} from "./observation.mjs";
import {sha256} from "./part_fit.mjs";

export async function openSession(files,decode,recipe) {
  const models=[], images=[], sources=[];
  for (const {name,bytes} of files) {
    const type=/\.(glb|vrm)$/i.test(name) ? "model" : "image";
    const source={name,type,sha256:await sha256(bytes)};
    if (type==="model") {
      if (images.length || models.length>=2) throw Error("请先选一至两个模型，再选参考图。");
      models.push(loadModel(bytes));
    } else {
      const head=String.fromCharCode(...bytes.subarray(0,12));
      if (!(head.startsWith("\x89PNG\r\n\x1a\n") || head.startsWith("\xff\xd8\xff") ||
        (head.startsWith("RIFF") && head.slice(8)==="WEBP"))) throw Error("参考图支持 PNG、JPEG 和 WebP。");
      if (images.length>=16) throw Error("最多支持 16 张参考图。");
      const image=await decode(bytes);
      images.push(image);
      Object.assign(source,{width:image.width,height:image.height});
    }
    sources.push(source);
  }
  if (!models.length) throw Error("请选择一个 GLB 或 VRM 模型。");
  const views=recipe!==undefined ? restore(recipe,sources,models,images) :
    [newView(models[0].cameras.full,models.length,images.length?0:null)];
  return {models,images,sources,views};
}

export function report(session,results) {
  const {sources,views,models}=session;
  return {version:1,sources,views,projection:"orthographic",size,unit:"projected mm",
    convention:"pixel centres from top left; x right, y down; mm from AB midpoint or frame centre",
    parts:models.map(m=>m.parts.map(({id,name})=>({id,name}))),
    warnings:[...new Set(models.flatMap(m=>m.warnings))],results};
}

const colors=[[164,148,255],[96,208,221],[255,171,121],[131,224,174],[246,139,179],[151,188,255],[245,210,110]];
export const swatch=i=>"rgb("+colors[i%colors.length].join(",")+")";

export function paint(canvas,frame,model,selected,gray) {
  const ctx=canvas.getContext("2d"), data=ctx.createImageData(size,size);
  const chosen=new Set(selected);
  const palette=[[27,31,48],...model.parts.map(({id},i)=>gray?[208,212,226]:
    chosen.has(id)?colors[i%colors.length]:[150,162,187])];
  for (let k=0;k<frame.ids.length;k++) {
    const id=frame.ids[k], color=palette[id], f=id?frame.shade[k]/230:1;
    for (let c=0;c<3;c++) data.data[4*k+c]=color[c]*f;
    if (!gray && id && ((k%size && frame.ids[k-1]!==id) || (k>=size && frame.ids[k-size]!==id))) {
      for (let c=0;c<3;c++) data.data[4*k+c]*=.45;
    }
    data.data[4*k+3]=255;
  }
  ctx.putImageData(data,0,0);
}

export function capture(session,v,make,cache=[]) {
  const {models,images}=session;
  validate(v,models,images);
  const frames=models.map((model,i)=>{
    const {hidden,selected}=v.parts[i];
    const key=JSON.stringify([v.camera.slice(1),hidden]);
    if (cache[i]?.key!==key) {
      cache[i]={...raster(model,v.camera,hidden),key,canvas:make(size,size)};
    }
    const frame=cache[i], style=JSON.stringify([selected,v.gray]);
    if (style!==frame.style) {
      paint(frame.canvas,frame,model,selected,v.gray);
      frame.style=style;
    }
    return frame;
  });
  return {frames,result:measure(v,models,frames)};
}

export function imageMatrix(image,fit,raw) {
  if (!raw && fit.transform) return fit.transform;
  const s=size/Math.max(image.width,image.height);
  return [s,0,0,s,(size-image.width*s)/2,(size-image.height*s)/2];
}

export function drawPanel(canvas,session,v,shot,index,raw=false) {
  const ctx=canvas.getContext("2d"), {frames,result}=shot, {fit,readings}=result;
  const ref=index===-1, img=session.images[v.image], aligned=fit.transform && !raw;
  ctx.fillStyle="#1b1f30";
  ctx.fillRect(0,0,size,size);
  if (!ref) ctx.drawImage(frames[index].canvas,0,0);
  const matrix=img && imageMatrix(img,fit,raw);
  if (ref || (aligned && v.opacity)) {
    ctx.save();
    ctx.globalAlpha=ref?1:v.opacity;
    ctx.setTransform(...matrix);
    ctx.drawImage(img,0,0);
    ctx.restore();
  }
  const vertical=v.axis==="y";
  const xy=u=>vertical?[v.at,u]:[u,v.at];
  function line(a,b,color,width=5) {
    ctx.beginPath();
    ctx.moveTo(...xy(a));
    ctx.lineTo(...xy(b));
    ctx.strokeStyle=color;
    ctx.lineWidth=width;
    ctx.stroke();
  }
  function dot([x,y],color,text="") {
    ctx.beginPath();
    ctx.arc(x,y,text?16:10,0,2*Math.PI);
    ctx.fillStyle=color;
    ctx.fill();
    ctx.lineWidth=3;
    ctx.strokeStyle="#131929";
    ctx.stroke();
    ctx.font="bold 23px sans-serif";
    ctx.fillStyle="#131929";
    ctx.textAlign="center";
    ctx.fillText(text,x,y+8);
  }
  if (!ref || aligned) {
    line(0,size,"#151b35aa",6);
    line(0,size,"#ffffffcf",2);
    const reading=readings[index];
    for (const span of reading?.coverage ?? []) line(...span.pixels,"#ffa858",9);
    for (const gap of reading?.gaps ?? []) line(...gap.pixels,"#64dfce",5);
    const ends=ref?v.ends:reading.focus?.pixels ?? [];
    if (ends.length===2) line(...ends,"#49fcd8",9);
    for (const e of ends) dot(xy(e),"#49fcd8");
    dot(xy(v.probe),"#fff");
  }
  v.marks.forEach(({image,model},i)=>{
    if (ref && !image || !ref && !model) return;
    const [a,b,c,d,x,y]=matrix ?? [];
    const p=ref ? [a*image[0]+c*image[1]+x,b*image[0]+d*image[1]+y] : model;
    dot(p,["#ffdf7d","#ff9cbe","#bda8ff"][i],"ABC"[i]);
  });
}

export const format=s=>s ? [s.startMm,s.endMm,s.widthMm].map(n=>n.toFixed(2)).join("  /  ")+" mm" : "未测";
export function sheet(session,v,shot,make) {
  const indices=session.models.map((_,i)=>i);
  if (v.image!==null) indices.unshift(-1);
  const out=make(size*indices.length,size+204), ctx=out.getContext("2d");
  ctx.fillStyle="#151829";
  ctx.fillRect(0,0,out.width,out.height);
  const {result:r}=shot;
  indices.forEach((index,i)=>{
    const canvas=make(size,size);
    drawPanel(canvas,session,v,shot,index);
    const x=i*size;
    ctx.drawImage(canvas,x,68);
    ctx.fillStyle="#fff";
    ctx.font="bold 29px Hiragino Sans GB, Noto Sans CJK SC, sans-serif";
    const name=session.sources[index<0 ? session.models.length+v.image:index].name;
    ctx.fillText((index<0?"参考图":("模型 "+(index+1)))+"   "+name,x+32,46,size-64);
    const s=index<0?r.reference:r.readings[index].focus;
    ctx.fillStyle="#76edda";
    ctx.fillText((v.axis==="x"?"左 / 右 / 净宽    ":"上 / 下 / 净宽    ")+format(s)+
      (s?.ratio!=null?"    × "+s.ratio.toFixed(3)+" AB":""),x+32,size+118,size-64);
    ctx.fillStyle="#d4d9fe";
    ctx.font="25px Hiragino Sans GB, Noto Sans CJK SC, sans-serif";
    ctx.fillText(r.name+"   正交投影   "+r.mmPerPixel.toFixed(4)+" mm/px    "+r.fit.quality+
      (index<0?" · 手标换算":" · 可见几何"),x+32,size+168,size-64);
  });
  return out;
}
