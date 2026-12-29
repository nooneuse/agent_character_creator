// SPDX-License-Identifier: Apache-2.0
// Node entry point. Read only files explicitly supplied on the command line.
import {readFile,writeFile,mkdir} from "node:fs/promises";
import {createRequire} from "node:module";
import {pathToFileURL} from "node:url";
import {join} from "node:path";
import {requireValue as check} from "../web/part_glb.mjs";
import {readViews} from "../web/comparison_core.js";
import {loadModel,raster,size} from "../web/observe_mesh.mjs";
import {paint} from "../web/observe_render.mjs";
import {sha256} from "../web/part_fit.mjs";
import {hairViews} from "./hair_views.mjs";
import {bends,analyzeCage} from "./hair_flow_geometry.mjs";
import {profile,project} from "./hair_profiles.mjs";

const legend={
  center:"追查主弧是否需要在这里急转。",
  left:"沿截面起边追查局部凹陷。",right:"沿截面终边追查局部凹陷。",
  ridge:"看脊线和亮面能否顺着发束走完。",
  width:"沿两缘连线量宽，检查是否突然收窄、膨大或起叉。",
  depth:"垂直两缘连线量厚度或脊高，检查变化是否有接触依据。",
  twist:"排除主弧转向后仍有快速扭转，复查截面朝向。",
  strip:"片内带状区域的法线转折集中，复查高光与局部控制点。",
  edge:"导出网格的手选边转向集中，检查走边是否顺着发流。",
  projection:"仅为可见投影的转向。核对相邻机位、遮挡、发夹和设计意图后再决定是否试改。"
};

export function edgePoints(model,{part,vertices}) {
  const mesh=model.parts.find(p=>p.id===part);
  check(mesh && Array.isArray(vertices) && vertices.length>=3 && vertices.length<=16384 &&
    vertices.every(i=>Number.isInteger(i) && i>=0 && i<mesh.points.length/3) &&
    new Set(vertices).size===vertices.length,"手选边需要有效图元和不重复的顶点号。");
  const {points,idx}=mesh, key=(a,b)=>Math.min(a,b)*points.length+Math.max(a,b);
  const missing=new Set(vertices.slice(1).map((v,i)=>key(vertices[i],v)));
  for (let k=0;missing.size && k<(idx?.length??points.length/3);k+=3) {
    const a=idx?idx[k]:k,b=idx?idx[k+1]:k+1,c=idx?idx[k+2]:k+2;
    missing.delete(key(a,b)); missing.delete(key(b,c)); missing.delete(key(c,a));
  }
  check(!missing.size,"手选顶点之间没有网格边，请在同一图元内沿边依次选点。");
  return vertices.map(i=>[points[i*3],points[i*3+1],points[i*3+2]]);
}

function traces(model,edges,cages) {
  const result=[];
  for (const cage of cages) {
    const all=model.parts.filter(p=>p.nodeName===cage.node);
    check(cage.node && all.length && new Set(all.map(p=>p.id.split("/")[0])).size===1,
      "找不到唯一的放样节点 · "+cage.node);
    const data=analyzeCage(cage);
    if (cage.region!==undefined) check(["trunk","first","second"].includes(cage.region),"分叉区域名无效。");
    result.push({name:cage.node,source:cage.form,region:cage.region,profile:cage.profile,
      transition:cage.transition,mirror:cage.mirror,preserve_size:cage.preserve_size,perimeter:cage.perimeter,
      target:all.map(p=>p.id),rows:cage.rows.length,...data});
  }
  for (const edge of edges) {
    const {length,hints}=bends(edgePoints(model,edge));
    result.push({name:edge.part,source:"mesh",target:[edge.part],vertices:edge.vertices,length,
      hints:hints.map(h=>({...h,channel:"edge"}))});
  }
  let number=0;
  for (const trace of result) for (const h of trace.hints) {
    h.id=++number;
    h.why=legend[h.channel.replace(/\d+$/,"")];
  }
  return result;
}

export function init(model,hash) {
  const defaults=hairViews([model]).filter((_,i)=>[0,2,3,4,5].includes(i));
  return {version:1,sha256:hash,parts:model.parts.map(({id,nodeName,points})=>
    ({id,nodeName,count:points.length/3})),edges:[],views:defaults.map(({camera})=>({camera,profiles:[]}))};
}

export function analyze(model,hash,plan,controls,draw) {
  check(plan?.version===1 && plan.sha256===hash,"观察方案与 GLB 版本不符，请重新生成。");
  if (controls!==undefined) check(controls?.version===1 && controls.sha256===hash &&
    Array.isArray(controls.cages) && controls.cages.length<=128,"控制笼记录与 GLB 版本不符。");
  const {views,edges=[]}=plan;
  check(Array.isArray(edges) && edges.length<=128 && Array.isArray(views) && views.length,
    "请提供 1～16 个机位，最多 128 条手选边。");
  readViews(JSON.stringify(views.map(v=>v?.camera)));
  for (const v of views) check(Array.isArray(v.profiles??[]) && (v.profiles?.length??0)<=8,
    "每个机位最多支持八组可见边。");
  const signals=traces(model,edges,controls?.cages??[]);
  check(signals.length || views.some(v=>v.profiles?.length),"请提供控制笼记录、手选网格边或可见边范围。");
  const results=views.map(({camera,profiles=[]},i)=>{
    const depth=new Float64Array(size*size);
    const frame={...raster(model,camera,[],size,null,depth),depth};
    const locations=signals.flatMap(t=>t.hints.map(h=>({id:h.id,...project(model,camera,frame,h.point,t.target)})));
    const contours=profiles.map(p=>profile(model,camera,frame,p));
    const view={camera,locations,contours};
    draw?.(i,frame,view);
    return view;
  });
  const parts=model.parts.map(({id,nodeName})=>({id,nodeName}));
  return {version:1,sha256:hash,size,legend,parts,warnings:model.warnings,traces:signals,views:results};
}

function markers(make,model,frame,{locations,contours}) {
  const canvas=make(size,size),ctx=canvas.getContext("2d");
  paint(canvas,frame,model,[],true);
  function mark([x,y],color,r) {
    ctx.beginPath();
    ctx.arc(x,y,r,0,2*Math.PI);
    ctx.lineWidth=6; ctx.strokeStyle="#172132"; ctx.stroke();
    ctx.lineWidth=3; ctx.strokeStyle=color; ctx.stroke();
  }
  for (const {state,pixel} of locations) {
    if (state==="same-part") mark(pixel,"#ffbc65",10);
    if (state==="occluded") mark(pixel,"#ada1ff",7);
  }
  for (const {spec,samples,turns,sweeps} of contours) {
    for (const {pixels,at,blockedBy} of samples) {
      if (!pixels) continue;
      const pos=pixels[spec.edge==="min"?0:1], [x,y]=spec.axis==="x"?[pos,at]:[at,pos];
      ctx.fillStyle=blockedBy?"#ada1ff":"#109f94";
      ctx.fillRect(x-2,y-2,4,4);
    }
    for (const t of sweeps) mark(t.point,"#ffffff",7);
    for (const t of turns) mark(t.point,"#47f4d5",14);
  }
  return canvas.toBuffer("image/png");
}

async function main(args) {
  const usage="node server/hair_flow.mjs init MODEL.glb | run PLAN.json NEW_DIR MODEL.glb [CAGES.json] [--png]";
  const images=args.at(-1)==="--png";
  if (images) args.pop();
  const [cmd,first,output,file,cages]=args;
  check(cmd==="init"?!images && args.length===2:cmd==="run" && [4,5].includes(args.length),usage);
  const bytes=await readFile(file??first), model=loadModel(bytes), hash=await sha256(bytes);
  if (cmd==="init") return init(model,hash);
  const plan=JSON.parse(await readFile(first,"utf8"));
  const controls=cages?JSON.parse(await readFile(cages,"utf8")):undefined;
  let make;
  if (images) {
    try { make=createRequire(import.meta.url)("@napi-rs/canvas").createCanvas; }
    catch { throw Error("请安装复拍工具的 @napi-rs/canvas，或省去 --png 仅输出读数。"); }
  }
  const files=[];
  const data=analyze(model,hash,plan,controls,make && ((i,frame,v)=>files.push(markers(make,model,frame,v))));
  await mkdir(output);
  for (const [i,png] of files.entries()) await writeFile(join(output,(i+1)+".png"),png,{flag:"wx"});
  await writeFile(join(output,"report.json"),JSON.stringify(data,null,2),{flag:"wx"});
  return {report:join(output,"report.json"),hints:data.traces.reduce((n,t)=>n+t.hints.length,0),
    views:data.views.map(v=>({name:v.camera[0],onPart:v.locations.filter(l=>l.state==="same-part").length,
      occluded:v.locations.filter(l=>l.state==="occluded").length,
      sweeps:v.contours.reduce((n,c)=>n+c.sweeps.length,0),turns:v.contours.reduce((n,c)=>n+c.turns.length,0)})),
    note:"只提示复查。请说明造型或接触依据，核对相邻角度，保留有意转折。"};
}

if (process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href) {
  try { console.log(JSON.stringify(await main(process.argv.slice(2)),null,2)); }
  catch (error) { console.error(error.message); process.exitCode=1; }
}
