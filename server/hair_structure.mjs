// SPDX-License-Identifier: Apache-2.0
// Read only explicit CLI inputs. Never open an original head to plan a drawing.
import {readFile} from "node:fs/promises";
import {createRequire} from "node:module";
import {join} from "node:path";
import {pathToFileURL} from "node:url";
import {sha256} from "../web/part_fit.mjs";
import {requireValue as check} from "../web/part_glb.mjs";
import {loadModel,raster,size} from "../web/observe_mesh.mjs";
import {paint} from "../web/observe_render.mjs";
import {readViews} from "../web/comparison_core.js";
import {framedCameras,structureViews} from "./hair_views.mjs";
import {json,digest,save,read,publish} from "./hair_checkpoint.mjs";
import {contactShade} from "./hair_panels.mjs";
import {section} from "./hair_sections.mjs";

const filled=x=>typeof x==="string" && x.trim() && x.length<=800;
const list=(v,min,max)=>Array.isArray(v) && v.length>=min && v.length<=max;
const roles=["inner","main","accents","cover"];
const colors=["#66d9f1","#ffb16e","#e49afa","#adbdcc"];
const stages=["Inner","Main","Accents","Full"];

export function validateIntent(intent,images) {
  check(list(intent?.structures,1,4),"请按影响从大到小列出 1～4 项关键结构。");
  const questions=new Set();
  for (const item of intent.structures) {
    check([item?.question,item?.impact,item?.evidence,item?.hypothesis,item?.alternative,item?.test].every(filled),
      "每项需要 question、impact、evidence、hypothesis、alternative 和 test。");
    check(!questions.has(item.question.trim()) && item.hypothesis.trim()!==item.alternative.trim(),
      "请区分各项问题，并提出不同的解释。");
    questions.add(item.question.trim());
    const marks=item.marks??[];
    check(list(marks,images.length?1:0,24),"有参考图时，请为每项结构标出观察位置。");
    for (const m of marks) {
      const img=Number.isInteger(m?.image) && images[m.image];
      check(img && ["seen","inferred"].includes(m.kind) && list(m.points,2,64) &&
        m.points.every(p=>list(p,2,2) && p.every(Number.isFinite) &&
          p[0]>=0 && p[0]<img.width && p[1]>=0 && p[1]<img.height),
      "请检查标注的参考图序号、seen / inferred 类型与原图像素坐标。");
    }
  }
}

function groupViews(model) {
  return framedCameras([model],[["正面",0,0],["左前",45,0],["右前",-45,0],
    ["左侧",90,0],["右侧",-90,0],["背面",180,0],["高俯",0,70],["斜俯",-30,70],["仰视",0,-50]]);
}

const triangles=part=>(part.idx?.length??part.points.length/3)/3;

// A diagnostic can include the face, accessories and the same lock in several
// checks. Count only the explicit budget selection, from the current GLB.
export function exportBudget(parts,budget={parts:[],planned:null}) {
  const {parts:ids,planned=null}=budget??{};
  const counts=new Map(parts.map(p=>[p.id,triangles(p)]));
  check(list(ids,0,parts.length) && new Set(ids).size===ids.length && ids.every(id=>counts.has(id)),
    "预算图元重复或不存在，请核对 budget.parts。");
  check(planned===null || ids.length && Number.isSafeInteger(planned) && planned>=0,
    "填写预计三角面数时，请同时选择同一范围的预算图元。");
  const actual=ids.length?ids.reduce((sum,id)=>sum+counts.get(id),0):null;
  return {parts:ids,modelTriangles:parts.reduce((sum,p)=>sum+triangles(p),0),
    planned,actual,difference:planned===null?null:actual-planned};
}

export function init(record,model,hash) {
  return {version:1,plan:record.sha,sha256:hash,
    groupViews:groupViews(model),
    budget:{parts:[],planned:null},
    parts:model.parts.map(p=>({id:p.id,nodeName:p.nodeName,name:p.name,triangles:triangles(p)})),
    checks:record.intent.structures.map(({question})=>({question,inner:[],main:[],accents:[],cover:[],
      focus:null,angles:[[0,0],[0,55],[-50,-8],[50,-8]],cuts:[]}))};
}

// Four-connected background islands in a full projection. Deliberate openings
// and gaps between accessories count too. Keep the largest boxes for inspection.
export function openings(ids,n,queue=new Uint32Array(ids.length)) {
  const visited=new Uint8Array(ids.length),boxes=[];
  let count=0,tail;
  function add(k) {
    if (!ids[k] && !visited[k]) { visited[k]=1;queue[tail++]=k; }
  }
  for (let start=0;start<ids.length;start++) {
    if (ids[start] || visited[start]) continue;
    let left=n,top=n,right=0,bottom=0;
    tail=0;
    add(start);
    for (let i=0;i<tail;i++) {
      const k=queue[i],x=k%n,y=Math.floor(k/n);
      left=Math.min(left,x);right=Math.max(right,x);
      top=Math.min(top,y);bottom=Math.max(bottom,y);
      if (x) add(k-1);
      if (x<n-1) add(k+1);
      if (y) add(k-n);
      if (y<n-1) add(k+n);
    }
    if (!left || !top || right===n-1 || bottom===n-1) continue;
    count++;
    if (boxes.length===32 && tail<=boxes.at(-1).pixels) continue;
    boxes.push({pixels:tail,left,top,right,bottom});
    boxes.sort((a,b)=>b.pixels-a.pixels);
    if (boxes.length>32) boxes.pop();
  }
  return {count,boxes};
}

function prepare(model,item,spec) {
  check(spec?.question===item.question,"请保留原结构问题和顺序。");
  const groups=roles.map(key=>spec[key]);
  const known=new Set(model.parts.map(p=>p.id));
  check(groups.every(g=>list(g,0,known.size)) && groups.slice(0,2).some(g=>g.length),
    "请标出 inner 或 main 主体图元，其他层可留空。");
  const all=groups.flat(), chosen=new Set(all);
  check(all.length===chosen.size && all.every(id=>known.has(id)),"分层图元重复或不存在。");
  const {focus,angles,cuts}=spec;
  check((focus===null || list(focus,4,4)) && list(angles,1,6) && angles.every(a=>list(a,2,2)),
    "请指定 focus [x,y,z,范围] 或 null，和 1～6 个 [水平角,仰角]。");
  const target=new Set([...spec.inner,...spec.main]);
  const cameras=structureViews(model.parts.filter(p=>target.has(p.id)),focus,angles);
  readViews(JSON.stringify(cameras));
  check(list(cuts,0,8) && cuts.every(c=>list(c,2,2) && ["x","y","z"].includes(c[0]) &&
    Number.isFinite(c[1]) && Math.abs(c[1])<=1e5),"支持最多八个 [轴,平面坐标] 截面。");
  return {groups,cameras,cuts};
}

export async function analyze(record,recipe,model,hash,render={}) {
  check(recipe?.version===1 && recipe.sha256===hash && recipe.plan===record.sha,
    "结构计划或模型版本变化，请重新 init 并核对选件。");
  const items=record.intent.structures;
  check(recipe.checks?.length===items.length && Array.isArray(recipe.checks),"结构检查项不完整。");
  const jobs=items.map((item,i)=>prepare(model,item,recipe.checks[i]));
  const budget=exportBudget(model.parts,recipe.budget);
  const results=[],depth=new Float64Array(size*size);
  const cameras=recipe.groupViews===undefined?groupViews(model):recipe.groupViews;
  check(list(cameras,1,16),"整组审视需要 1～16 个机位。");
  readViews(JSON.stringify(cameras));
  const group=[],queue=new Uint32Array(size*size);
  for (const [i,camera] of cameras.entries()) {
    const frame=raster(model,camera,[],size,null,depth);
    const gaps=openings(frame.ids,size,queue);
    const image="group-"+(i+1)+".png";
    await render.group?.(image,frame,depth,gaps.boxes);
    group.push({camera,image,openings:gaps});
  }
  for (const [i,{groups,cameras,cuts}] of jobs.entries()) {
    const views=[], sections=[], box=cameras[0].slice(1,5);
    for (const [j,camera] of cameras.entries()) {
      const rows=[];
      for (let step=0;step<4;step++) {
        const hidden=groups.slice(step+1).flat();
        const frame=raster(model,camera,hidden,size,null,depth);
        const pixels=new Uint32Array(model.parts.length+1);
        for (const id of frame.ids) pixels[id]++;
        const visible=model.parts.filter((p,k)=>pixels[k+1]).map(p=>p.id);
        const ids=new Set(visible);
        rows.push({stage:stages[step],hidden,visible:groups.map(g=>g.filter(id=>ids.has(id)))});
        render.layer?.(frame,step,depth);
      }
      const name=(i+1)+"-view-"+(j+1)+".png";
      await render.view?.(name);
      views.push({camera,rows});
    }
    for (const [j,cut] of cuts.entries()) {
      const drawing=render.cut?.(box[3]);
      const data=section(model.parts,groups,box,cut,drawing?.line);
      await drawing?.save((i+1)+"-cut-"+(j+1)+".png",data);
      sections.push(data);
    }
    const seen=new Set(views.flatMap(v=>v.rows.at(-1).visible.flat()));
    const unseen=groups.slice(0,3).flat().filter(id=>!seen.has(id));
    results.push({question:items[i].question,views,sections,unseen});
  }
  return {version:1,plan:record.sha,sha256:hash,group,budget,checks:recipe.checks,results,warnings:model.warnings};
}

function canvas() {
  try { return createRequire(import.meta.url)("@napi-rs/canvas"); }
  catch { throw Error("出图需要本机复拍依赖 @napi-rs/canvas，见 docs/model-observation.md。"); }
}

async function sketch(dir,intent,images) {
  for (const [index,image] of images.entries()) {
    const sheet=canvas().createCanvas(image.width,image.height),ctx=sheet.getContext("2d");
    ctx.drawImage(image,0,0);
    const unit=Math.max(1,Math.max(image.width,image.height)/500);
    intent.structures.forEach(({marks},i)=>{
      const paths=marks.filter(m=>m.image===index);
      for (const m of paths) {
        ctx.beginPath();
        m.points.forEach(([x,y],k)=>k?ctx.lineTo(x,y):ctx.moveTo(x,y));
        ctx.setLineDash(m.kind==="seen"?[]:[4*unit,3*unit]);
        ctx.lineWidth=3*unit; ctx.strokeStyle="#142031"; ctx.stroke();
        ctx.lineWidth=1.6*unit; ctx.strokeStyle=colors[i]; ctx.stroke();
      }
      if (paths.length) {
        const [x,y]=paths[0].points[0];
        ctx.fillStyle="#142031"; ctx.beginPath(); ctx.arc(x,y,7*unit,0,Math.PI*2); ctx.fill();
        ctx.fillStyle=colors[i];ctx.font="bold "+10*unit+"px sans-serif";
        ctx.textAlign="center";ctx.fillText(String(i+1),x,y+3.5*unit);
      }
    });
    await save(join(dir,"reference-"+(index+1)+".png"),sheet.toBuffer("image/png"));
  }
}

function renderer(dir,model) {
  const {createCanvas}=canvas(), tile=createCanvas(size,size);
  const width=570, bar=44, sheet=createCanvas(width*2,(width+bar)*2),ctx=sheet.getContext("2d");
  return {
    async group(name,frame,depth,boxes) {
      contactShade(frame,depth);
      paint(tile,frame,model,[],true);
      await save(join(dir,name),tile.toBuffer("image/png"));
      if (!boxes.length) return;
      const pen=tile.getContext("2d");
      pen.strokeStyle="#ff846c";pen.lineWidth=2;
      for (const {left,top,right,bottom} of boxes)
        pen.strokeRect(left-4,top-4,right-left+9,bottom-top+9);
      await save(join(dir,"openings-"+name),tile.toBuffer("image/png"));
    },
    layer(frame,step,depth) {
      contactShade(frame,depth);
      paint(tile,frame,model,[],true);
      const x=(step%2)*width,y=Math.floor(step/2)*(width+bar);
      ctx.fillStyle="#111421";ctx.fillRect(x,y,width,bar);
      ctx.fillStyle="#eeeefa";ctx.font="bold 22px sans-serif";
      ctx.fillText((step+1)+"   "+stages[step],x+18,y+30);
      ctx.drawImage(tile,x,y+bar,width,width);
    },
    view:name=>save(join(dir,name),sheet.toBuffer("image/png")),
    cut(span) {
      const plot=createCanvas(1000,1080),c=plot.getContext("2d");
      c.fillStyle="#111421";c.fillRect(0,0,1000,1080);
      c.strokeStyle="#41485e";c.lineWidth=1;
      for (let i=0;i<=10;i++) {
        c.beginPath();c.moveTo(i*100,80);c.lineTo(i*100,1080);
        c.moveTo(0,80+i*100);c.lineTo(1000,80+i*100);c.stroke();
      }
      c.lineWidth=3;c.lineCap="round";
      return {
        line(p,q,role) {
          c.strokeStyle=colors[role];c.beginPath();
          c.moveTo(500+p[0]*1000/span,580-p[1]*1000/span);
          c.lineTo(500+q[0]*1000/span,580-q[1]*1000/span);c.stroke();
        },
        save(name,{axis,at,right,up,segments}) {
          c.font="22px sans-serif";c.fillStyle="#eeeefa";
          c.fillText(`${axis} = ${at} m    right ${right}    up ${up}    grid ${+(span*100).toPrecision(4)} mm`,18,31);
          roles.forEach((key,i)=>{c.fillStyle=colors[i];c.fillText(key,18+i*160,65);});
          if (!segments) c.fillText("No cut in frame",700,65);
          return save(join(dir,name),plot.toBuffer("image/png"));
        }
      };
    }
  };
}

export async function structure(args) {
  const [cmd,file,...rest]=args;
  check(file && (cmd==="plan" && list(rest,1,17) || cmd==="init" && rest.length===1 ||
    cmd==="run" && rest.length===3),
  "hair_structure.mjs plan INTENT NEW_DIR [IMAGES...] | init RECORD MODEL | run RECORD RECIPE NEW_DIR MODEL");
  if (cmd==="plan") {
    const [dir,...refs]=rest, intent=await read(file), images=[],sources=[];
    for (const path of refs) {
      const bytes=await readFile(path);
      const head=bytes.toString("latin1",0,12);
      check(head.startsWith("\x89PNG\r\n\x1a\n") || head.startsWith("\xff\xd8\xff") ||
        head.startsWith("RIFF") && head.endsWith("WEBP"),"结构标注仅支持 PNG、JPEG 或 WebP。");
      const image=await canvas().loadImage(bytes);
      images.push(image);
      sources.push({sha256:await sha256(bytes),width:image.width,height:image.height});
    }
    validateIntent(intent,images);
    await publish(dir,async stage=>{
      await sketch(stage,intent,images);
      return {version:1,intent,sources};
    });
    return {record:join(dir,"record.json"),questions:intent.structures.map(s=>s.question)};
  }
  const {record:data,sha}=await read(file);
  check(data?.version===1 && sha===await digest(data),"结构记录已变化，请核对原计划。");
  validateIntent(data.intent,data.sources);
  const record={...data,sha};
  const bytes=await readFile(rest.at(-1)),hash=await sha256(bytes),model=loadModel(bytes);
  if (cmd==="init") return init(record,model,hash);
  const [recipe,dir]=rest;
  const spec=await read(recipe);
  const summary=await publish(dir,async stage=>{
    const result=await analyze(record,spec,model,hash,renderer(stage,model));
    await save(join(stage,"report.json"),json(result));
    const structures=result.results.map(({question,views})=>({question,camera:views[0].camera}));
    await save(join(stage,"review-fields.json"),json({structures,qualityReview:true}));
    const assessment=structures.map(({question})=>({question,full:"",diagnostic:"",state:"",quality:"",action:""}));
    const group={firstLook:"",flow:"",hierarchy:"",roots:"",tips:"",volume:"",action:"",recheck:""};
    await save(join(stage,"assessment.json"),json({plan:sha,sha256:hash,group,budget:result.budget,
      sectionChoices:[],assessment}));
    const checks=result.results.map(({question,unseen,sections})=>
      ({question,unseen,emptyCuts:sections.filter(s=>!s.segments).map(s=>[s.axis,s.at])}));
    return {version:1,plan:sha,sha256:hash,reportHash:await digest(result),checks};
  });
  return {firstLook:join(dir,"group-1.png"),assessment:join(dir,"assessment.json"),
    report:join(dir,"report.json"),checks:summary.checks};
}

if (process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href) {
  try { console.log(json(await structure(process.argv.slice(2))).trim()); }
  catch (error) { console.error(error.message);process.exitCode=1; }
}
