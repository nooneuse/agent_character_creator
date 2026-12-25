// SPDX-License-Identifier: Apache-2.0
// One visibility pass per camera over the complete split, including occluders.
// Only per-vertex priorities and budgets are sent to the independent Blender worker.
import {readFile,writeFile} from "node:fs/promises";
import {join} from "node:path";
import {pathToFileURL} from "node:url";
import {createHash} from "node:crypto";
import {loadModel,raster,size} from "../web/observe_mesh.mjs";
import {newView,validate,scan} from "../web/observation.mjs";
import {requireValue as check} from "../web/part_glb.mjs";
import {framedCameras} from "./hair_views.mjs";

const fullSize=768;
export function probes(recipe, digest, model) {
  if (recipe==null) return [];
  check(recipe.version===1 && recipe.projection==="orthographic" && recipe.size===size &&
    Array.isArray(recipe.sources) && Array.isArray(recipe.views) && recipe.views.length<=16,
    "请选择建模观察导出的正交方案或报告。");
  const slot=recipe.sources.findIndex(s=>s.type==="model" && s.sha256===digest);
  check(slot===0 || slot===1,"观察方案与当前分件版本不符，请用原分件重新观察。");
  const views=[];
  for (const raw of recipe.views) {
    check(Array.isArray(raw?.camera) && raw.parts?.[slot],"观察方案缺少机位或分件记录。");
    const part=raw.parts[slot];
    const v={...newView(raw.camera,1),axis:raw.axis,at:raw.at,probe:raw.probe,parts:[part]};
    validate(v,[model],[]);
    check(v.camera[0].isWellFormed(),"请检查机位名称。");
    if (part.selected.length) views.push(v);
  }
  check(views.length,"观察方案中没有选件，请在测线上标出目标开口。");
  return views;
}

function gap(model,v,ids) {
  return scan(ids,model.parts,v.parts[0].selected,v.axis,v.at).gaps
    .find(({pixels:[a,b]})=>a<v.probe && v.probe<b);
}

export function observe(model,views) {
  const marks=model.parts.map(p=>new Uint8Array(p.points.length/3));
  const cameras=framedCameras([model],[
    ["正视全貌",0,0],["左前",45,0],["右前",-45,0],["左侧",90,0],
    ["右侧",-90,0],["正后",180,0],["后上方",180,70],["前下方",0,-60],
  ]);
  const pixels=new Float64Array(marks.length);
  const openings=[];
  for (const v of [...cameras.map(c=>newView(c,1)),...views]) {
    const custom=v.parts[0].selected.length>0;
    const n=custom?size:fullSize, faces=new Uint32Array(n*n);
    const {ids}=raster(model,v.camera,v.parts[0].hidden,n,faces);
    const tag=(k,value)=>{
      const part=ids[k]-1, mark=marks[part], idx=model.parts[part].idx;
      const a=3*faces[k];
      for(let j=a;j<a+3;j++){
        const i=idx?idx[j]:j;
        if (mark[i]<value) mark[i]=value;
      }
    };
    if (custom) {
      const hit=gap(model,v,ids);
      if (!hit) continue;
      for (const end of hit.pixels) {
        for(let a=Math.max(0,v.at-3);a<=Math.min(n-1,v.at+3);a++){
          for(let b=Math.max(0,Math.ceil(end)-4);b<=Math.min(n-1,end+3);b++){
            const k=v.axis==="x"?a*n+b:b*n+a;
            if(ids[k] && hit.parts.includes(model.parts[ids[k]-1].id)) tag(k,4);
          }
        }
      }
      openings.push({view:v,before:hit});
      continue;
    }
    // Framing has a margin. An edge next to empty space receives the highest
    // soft priority, followed by a boundary with another visible primitive.
    for(let k=n;k<ids.length-n;k++){
      const id=ids[k];
      if(!id) continue;
      pixels[id-1]++;
      const outside=!ids[k-1] || !ids[k+1] || !ids[k-n] || !ids[k+n];
      const seam=ids[k-1]!==id || ids[k+1]!==id || ids[k-n]!==id || ids[k+n]!==id;
      tag(k,outside?3:seam?2:1);
    }
  }
  check(!views.length || openings.length,"测点没有命中开口，请核对测线、选件和遮挡。");
  return {marks,pixels,cameras,openings,skipped:views.length-openings.length};
}

export function compare(source,candidate,plan) {
  const {cameras,openings}=plan;
  const angles=cameras.map(camera=>{
    const a=raster(source,camera,[],fullSize).ids,b=raster(candidate,camera,[],fullSize).ids;
    let changed=0,union=0,switched=0;
    for(let i=0;i<a.length;i++){
      if(a[i] || b[i]) union++;
      if(Boolean(a[i])!==Boolean(b[i])) changed++;
      else if(a[i]!==b[i]) switched++;
    }
    return {camera,changed,union,switched};
  });
  const gaps=openings.map(({view:v,before})=>{
    const after=gap(candidate,v,raster(candidate,v.camera,v.parts[0].hidden).ids);
    check(after && after.parts.every((p,i)=>p===before.parts[i]),"指定开口消失或边界换件，请提高预算或锁定相关件。");
    const mm=v.camera[4]*1000/size;
    return {camera:v.camera,hidden:!!v.parts[0].hidden.length,before:before.pixels,after:after.pixels,
      shiftMm:after.pixels.map((x,i)=>(x-before.pixels[i])*mm)};
  });
  return {angles,gaps,skipped:plan.skipped};
}

// Dispersion of incident unit normals measures changes of direction in world
// space. Long coplanar spans stay unweighted even when tessellated densely.
export function features({points:p,idx},mask,pixels) {
  const sums=new Float64Array(p.length), counts=new Uint32Array(mask.length);
  for(let k=0;k<(idx?.length ?? mask.length);k+=3){
    const a=3*(idx?idx[k]:k),b=3*(idx?idx[k+1]:k+1),c=3*(idx?idx[k+2]:k+2);
    const x=p[b]-p[a],y=p[b+1]-p[a+1],z=p[b+2]-p[a+2];
    const u=p[c]-p[a],v=p[c+1]-p[a+1],w=p[c+2]-p[a+2];
    const i=y*w-z*v,j=z*u-x*w,l=x*v-y*u;
    const length=Math.hypot(i,j,l);
    if(!length) continue;
    for(const t of [a,b,c]){
      counts[t/3]++;
      sums[t]+=i/length; sums[t+1]+=j/length; sums[t+2]+=l/length;
    }
  }
  let visible=0,outline=0,turn=0,opening=0;
  for(let k=0;k<mask.length;k++){
    const magnitude=Math.hypot(sums[k*3],sums[k*3+1],sums[k*3+2]);
    const bend=counts[k]?Math.min(1,Math.sqrt(Math.max(0,1-magnitude/counts[k]))*4):0;
    turn+=bend;
    if(mask[k]) visible++;
    if(mask[k]>=2) outline++;
    if(mask[k]===4) opening++;
    // 255 is reserved for the immediate neighborhood of a marked opening.
    mask[k]=mask[k]===4?255:Math.round([0,30,82,120][mask[k]]+bend*104);
  }
  const n=mask.length;
  return {mask:Buffer.from(mask).toString("base64"),pixels,visible:visible/n,
    outline:outline/n,bend:turn/n,opening};
}

async function main(dir,phase) {
  const read=name=>readFile(join(dir,name));
  const write=(name,x)=>writeFile(join(dir,name),JSON.stringify(x),{flag:"wx"});
  const raw=await read("source.glb"),model=loadModel(raw);
  if(phase==="compare"){
    const plan=JSON.parse(await read("cameras.json"));
    return write("changes.json",compare(model,loadModel(await read("preview.glb")),plan));
  }
  const recipe=JSON.parse(await read("observation.json"));
  const views=probes(recipe,createHash("sha256").update(raw).digest("hex"),model);
  const {marks,pixels,cameras,openings,skipped}=observe(model,views);
  await write("cameras.json",{cameras,openings,skipped});
  await write("visibility.json",Object.fromEntries(model.parts.map((p,i)=>
    [p.id,{name:p.nodeName,...features(p,marks[i],pixels[i])}])));
}

if(process.argv[1] && import.meta.url===pathToFileURL(process.argv[1]).href){
  main(process.argv[2],process.argv[3]).catch(e=>{console.error(e.message);process.exitCode=1;});
}
