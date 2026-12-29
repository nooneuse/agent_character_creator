// SPDX-License-Identifier: Apache-2.0
import { signals, timelineHit, timelineX, profileShot, guidePath, guideHandles } from "./profile_metrics.js";
import { scanProfiles } from "./rig_profiles.js";
import { Vector2, Vector3 } from "three";
import { bendSample, squatPhases, poseSheets } from "./rig_poses.js";
import { scenarios, FPS } from "./skirt_motion.js";
import { lightingSnapshot } from "./preview_lighting.js";

const size = 380, gap = 10, caption = 56, top = 100;
const layers = {studio:"原材质", clay:"灰模", base:"底色", ink:"剪影"};
const font = 'system-ui, sans-serif';

export function rigPlan(sim) {
  if (!sim.hasLibrary) throw Error("动作库缺失，请补齐内置动作后重试。");
  const take = sim.simulate("crouch",false,true);
  const samples = take.frames[0].map(frame=>{
    sim.restore(frame);
    return bendSample(name=>{
      const node = sim.rawBone(name);
      if (!node) throw Error("缺少骨骼 · "+name);
      return node.matrixWorld.elements.slice(12,15);
    });
  });
  const missing = [];
  for (const side of ["left","right"]) {
    for (const bone of ["Shoulder","Toes","ThumbDistal","IndexDistal","MiddleDistal","RingDistal","LittleDistal"]) {
      if (!sim.rawBone(side+bone)) missing.push(side+bone);
    }
  }
  const phases = squatPhases(samples);
  return {sha:sim.sha256, fps:FPS, phases, missing, sheets:poseSheets(phases),
    status:"待目视复查。未覆盖连续动作、物理重置和遮挡内侧，缺少的骨骼单独核对。"};
}

function layout(i,cols) {
  return {x:gap+(i%cols)*(gap+size),y:top+Math.floor(i/cols)*(gap+size+caption)};
}

export function sheetIndex(canvas,event,offset=0) {
  const cols = (canvas.width-gap)/(size+gap);
  const box = canvas.getBoundingClientRect();
  const x = (event.clientX-box.left)*canvas.width/box.width;
  const y = (event.clientY-box.top)*canvas.height/box.height-offset;
  const index = Math.floor((y-top)/(size+caption+gap))*cols+Math.floor((x-gap)/(size+gap));
  const p = layout(index,cols);
  if (index>=0 && x>=p.x && x<p.x+size && y>=p.y && y<p.y+size+caption) return index;
}

function timeline(ctx,page) {
  ctx.fillStyle="#111e30";
  ctx.fillRect(0,0,1570,page.offset);
  ctx.fillStyle="#f5f9ff";
  ctx.font="bold 26px "+font;
  ctx.fillText(page.title+"  ·  逐帧信号",24,36);
  ctx.font="18px "+font;
  for(const [i,[color,label]] of [["#344258","缺测"],["#568899","已测"],["#ffcb70","待看"],["#fd917c","达到提示值两倍"]].entries()) {
    const x=900+i*145;
    ctx.fillStyle=color;
    ctx.fillRect(x,19,20,16);
    ctx.fillStyle="#f5f9ff";
    ctx.fillText(label,x+28,35);
  }
  ctx.fillStyle="#afc6d9";
  ctx.fillText("点任意帧回看 · 物理关",24,74);
  const count=page.rows[0]?.track.frames.length;
  if(!count) return;
  for(let i=0;i<10;i++) {
    const frame=Math.round(i*count/10);
    ctx.fillText("F"+frame,timelineX(frame,count),74);
  }
  for(const [i,{track,key}] of page.rows.entries()) {
    const y=88+26*i;
    ctx.fillStyle="#d7eafa";
    if(i===0 || track!==page.rows[i-1].track) ctx.fillText(track.label+" "+track.angle+"°",24,y+18);
    ctx.fillText(signals[key].name,163,y+18);
    for(const {values,frame} of track.frames) {
      const ratio=values[key]/signals[key].level;
      ctx.fillStyle=values[key]==null?"#344258":ratio>=2?"#fd917c":ratio>=1?"#ffcb70":"#568899";
      const left=timelineX(frame,count);
      ctx.fillRect(left,y,timelineX(frame+1,count)-left,21);
    }
  }
}

function highlight(ctx,{points,guide},camera,x,y) {
  ctx.save();
  ctx.translate(x,y);
  ctx.beginPath();
  ctx.rect(0,0,size,size);
  ctx.clip();
  function pixel(world) {
    const p=world.clone().project(camera);
    return {x:(p.x+1)*size/2,y:(1-p.y)*size/2};
  }
  const line=points.map(p=>pixel(new Vector3(...p.worldM)));
  const c=line[line.length===3?1:0];
  ctx.lineCap=ctx.lineJoin="round";
  ctx.beginPath();
  if(guide) {
    const path=guidePath(c,guide.map(branch=>branch.map(pixel)));
    ctx.moveTo(path[0].x,path[0].y);
    const handles=guideHandles(path,line);
    for(let i=1;i<path.length;i++) {
      const p=path[i-1],q=path[i],a=handles[i-1],b=handles[i];
      ctx.bezierCurveTo(p.x+a.x,p.y+a.y,q.x-b.x,q.y-b.y,q.x,q.y);
    }
  } else {
    ctx.moveTo(line[0].x,line[0].y);
    ctx.lineTo(line[1].x,line[1].y);
  }
  // Keep both marks legible on white cloth, gold trim and dark materials.
  function contrastStroke(width) {
    ctx.strokeStyle="#07162b";
    ctx.lineWidth=width+4;
    ctx.stroke();
    ctx.strokeStyle="#39ffed";
    ctx.lineWidth=width;
    ctx.stroke();
  }
  contrastStroke(2);
  ctx.beginPath();
  ctx.arc(c.x,c.y,20,0,Math.PI*2);
  contrastStroke(3.5);
  ctx.restore();
}

// Simulate in chronological order, then seek. Keep only one additional clip in memory.
export async function drawRigSheet(sim,renderer,page,signal) {
  const canvas = document.createElement("canvas");
  const cols = page.columns || 4;
  canvas.width = (gap+size)*cols+gap;
  const offset=page.offset || 0;
  canvas.height = offset+top+Math.ceil(page.cells.length/cols)*(gap+size+caption);
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#101e30";
  ctx.fillRect(0,0,canvas.width,canvas.height);
  if(offset) timeline(ctx,page);
  ctx.translate(0,offset);
  ctx.fillStyle = "#eff6ff";
  ctx.font = "bold 30px "+font;
  ctx.fillText(page.title,20,41);
  ctx.fillStyle = "#76e3cf";
  ctx.font = "19px monospace";
  ctx.fillText("SHA "+sim.sha256.slice(0,12)+"   /   "+FPS+" fps",canvas.width-356,39);
  ctx.font = "19px "+font;
  ctx.fillStyle = "#c6d9ed";
  ctx.fillText(page.check,20,79,canvas.width-40);
  const light = lightingSnapshot();
  for (const mode of new Set(page.cells.map(c=>c.shot.mode))) {
    signal.throwIfAborted();
    const take = sim.simulate(mode,false,!page.cells.some(c=>c.shot.mode===mode && c.shot.physics));
    for (const [i,{shot,layer,label,priority}] of page.cells.entries()) {
      if (shot.mode!==mode) continue;
      signal.throwIfAborted();
      const {x,y} = layout(i,cols);
      const {frame,angle,physics} = shot;
      const ratio = renderer.getPixelRatio();
      const original = renderer.getSize(new Vector2());
      try {
        renderer.setDrawingBufferSize(size,size,1);
        const view = {...shot,silhouette:layer==="ink", surface:layer==="ink"?null:layer};
        const camera=sim.draw(ctx,take,frame,Number(physics),x,y,size,view,renderer);
        if (page.cells[i].points) highlight(ctx,page.cells[i],camera,x,y);
        if (renderer.getContext().isContextLost()) throw Error("渲染中断，请重新载入预览。");
      } finally {
        renderer.setDrawingBufferSize(original.x,original.y,ratio);
      }
      ctx.fillStyle = "#1c324b";
      ctx.fillRect(x,y+size,size,caption);
      ctx.fillStyle = priority==="P0"?"#79f1d3":"#edf5ff";
      ctx.font = "bold 18px "+font;
      ctx.fillText([priority,label,"F"+frame,angle+"°"].join("   "),x+12,y+size+23,size-24);
      ctx.fillStyle = "#c5d7e9";
      ctx.font = "16px "+font;
      ctx.fillText([scenarios[mode][0],layers[layer],physics?"物理开":"物理关"].join("  ·  "),x+12,y+size+46,size-24);
      if (i%3===2) await new Promise(resolve=>setTimeout(resolve,0));
    }
  }
  signal.throwIfAborted();
  return {canvas,light};
}

// Also available to a browser-only agent. A single source prevents mixing a
// baseline camera, hidden parts or a reference SHA into a first-build sheet.
export function bindRigViews({ui,sim,renderer,signal,prepare,jump,download}) {
  const dialog = ui("PoseBook"), menu = ui("PoseBookMenu"), info = ui("PoseBookInfo"), box = ui("PoseBookPage");
  const save = ui("PoseBookSave"), json = ui("PoseBookJson"), focus = ui("PoseBookFrame");
  const events = {signal};
  let plan, task;
  function reset() {
    task?.abort();
    save.disabled = json.disabled = focus.disabled = true;
    save.onclick = json.onclick = focus.onchange = null;
    focus.replaceChildren(new Option("定位到原动作…",""));
    box.replaceChildren();
  }
  async function render() {
    reset();
    const local = task = new AbortController();
    let page=plan.sheets[menu.selectedIndex], report;
    info.textContent="取景中 · "+menu.selectedOptions[0].text;
    try {
      if (!page) {
        ({report,page}=await scanProfiles(sim,menu.value,plan.phases,local.signal));
      }
      const {canvas,light} = await drawRigSheet(sim,renderer,page,local.signal);
      if (local.signal.aborted) return;
      info.textContent=report?report.status:"点画面回到同帧复查 · "+plan.status;
      if (report?.missing.length) info.textContent+=" 缺测 "+report.missing.map(m=>m.side+" "+m.zone).join("、");
      if (plan.missing.length) info.textContent+=" 缺骨 "+plan.missing.join("、");
      json.textContent=report?"导出测量":"导出机位";
      const targets=page.links || page.cells;
      const seek = cell=>{
        if (!cell) return;
        dialog.close();
        jump(cell);
      };
      canvas.style.minWidth = (page.columns || 4)*182+"px";
      function hit(event) {
        if(!report) return;
        const box=canvas.getBoundingClientRect();
        return timelineHit(page.rows,(event.clientX-box.left)*canvas.width/box.width,
          (event.clientY-box.top)*canvas.height/box.height);
      }
      if(report) canvas.onmousemove=event=>{
        const h=hit(event);
        if(!h) {canvas.title=""; return;}
        const value=h.track.frames[h.frame].values[h.key];
        canvas.title=h.track.label+" F"+h.frame+" · "+signals[h.key].name+" · "+
          (value==null?"缺测":(h.track.scaleMm*value).toFixed(2)+" mm");
      };
      canvas.onclick = event=>{
        const h=hit(event);
        seek(h ? {shot:profileShot(report.mode,h.track,h.frame),layer:"studio"}
          : page.cells[sheetIndex(canvas,event,page.offset)]);
      };
      targets.forEach(({label,shot,layer},i)=>focus.add(new Option(label+" F"+shot.frame+" · "+shot.angle+"° · "+layers[layer],i)));
      focus.onchange = ()=>seek(targets[focus.value]);
      box.replaceChildren(canvas);
      const name = sim.sha256.slice(0,12)+"-"+page.id;
      save.onclick = ()=>download(canvas.toDataURL(),name+".png");
      json.onclick = ()=>download(URL.createObjectURL(new Blob([JSON.stringify(report || {...plan,sheets:[page],light},null,2)],
        {type:"application/json"})),name+".json");
      save.disabled = json.disabled = false;
      focus.disabled = !targets.length;
    } catch (err) {
      if (!local.signal.aborted) info.textContent = "未出图 · "+err.message;
    }
  }
  ui("PoseBookOpen").hidden = false;
  ui("PoseBookOpen").addEventListener("click",()=>{
    prepare();
    dialog.showModal();
    try {
      if (!plan) {
        plan = rigPlan(sim);
        menu.replaceChildren(...plan.sheets.map((p,i)=>new Option((i+1)+" · "+p.title,p.id)));
        for (const id of ["crouch","raise","pickup"]) menu.add(new Option("轮廓扫描 · "+scenarios[id][0],id));
      }
      render();
    } catch (err) { info.textContent = "未取景 · "+err.message; }
  },events);
  menu.replaceChildren();
  reset();
  menu.addEventListener("change",render,events);
  ui("PoseBookClose").addEventListener("click",()=>dialog.close(),events);
  dialog.addEventListener("close",reset,events);
  signal.addEventListener("abort",()=>{ dialog.close(); reset(); },{once:true});
}
