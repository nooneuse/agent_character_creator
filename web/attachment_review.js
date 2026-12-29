// SPDX-License-Identifier: Apache-2.0
import * as THREE from "three";
import { sampleFrames, crossingRanges } from "./attachment_motion.js";
import { intersections, posed } from "./attachment_crossing.js";
import { scenarios } from "./skirt_motion.js";

const series = ["--accent", "--ok", "--warn"];
const mm = value => value.toFixed(1) + " mm";
const el = (tag, text) => Object.assign(document.createElement(tag), { textContent: text });
const partKey = p => JSON.stringify([p.name,p.primitive]);
const partLabel = p => p.name + (p.primitive ? " · " + p.primitive : "");

// Weight support is only a suggestion for picking a mesh. Do not assume the
// name, side, or that the influenced vertices are a separate mesh.
function inventory(sim) {
  const byBone = new Map();
  for (const c of sim.allChains) for (const joint of c.joints) byBone.set(joint.bone,c.name);
  const totals = new Map(), parts = new Map();
  for (const p of sim.tracker.parts) {
    const key = partKey(p);
    parts.set(key, parts.has(key) ? null : p);
    if (!p.mesh.isSkinnedMesh) continue;
    const { skinIndex, skinWeight } = p.mesh.geometry.attributes;
    const names = p.mesh.skeleton.bones.map(b => byBone.get(b));
    if (!names.some(Boolean)) continue;
    const scores = new Map();
    for (let i=0; i<skinIndex.count; i++) for (let j=0; j<4; j++) {
      const name = names[skinIndex.getComponent(i,j)], w = skinWeight.getComponent(i,j);
      if (name && w>0) scores.set(name,(scores.get(name) || 0)+w);
    }
    for (const [name,score] of scores) if (score > (totals.get(name)?.score || 0)) totals.set(name,{key,score});
  }
  return { parts, totals };
}

export function attachmentReview({ ui, sims, names, labels, signal, jump, pause, redraw }) {
  const box = ui("Attachments"), chain = ui("Spring"), plot = ui("Curve");
  const primary = ui("PartA"), neighbor = ui("PartB"), results = ui("Crossings");
  const range = ui("Range"), scan = ui("Sample"), marks = ui("Marks3D");
  const options = { signal };
  range.value = "keys";
  primary.replaceChildren();
  neighbor.replaceChildren();
  let catalogs, sides, takes, action, rows, current, token = 0, samples = null, scanning = false;
  function clear() {
    token++;
    samples = null;
    results.replaceChildren();
    scan.disabled = !primary.value;
    scanning = false;
    scan.textContent = "检查网格";
  }
  function changeMesh() {
    clear();
    if (primary.value && primary.value === neighbor.value) {
      scan.disabled = true;
      results.textContent = "请选择不同的网格。";
    }
    redraw();
  }
  function button(label,f,point) {
    const b = el("button",label+" · F"+f);
    b.type = "button";
    b.className = "ghost-btn";
    b.onclick = () => jump(f,point);
    return b;
  }
  function choose(suggest = true) {
    clear();
    const name = chain.value;
    if (suggest) {
      const values = catalogs.map(c => c.totals.get(name)?.key);
      primary.value = values.find(Boolean) || "";
    }
    if (suggest && neighbor.value === primary.value) neighbor.value = "";
    scan.disabled = !primary.value || primary.value === neighbor.value;
    rows = sides.map(i => {
      const lines = takes[i].report.attachments.filter(c => c.name === name);
      const line = lines.length === 1 ? lines[0] : null;
      const row = el("div", "");
      const title = el("strong", labels[i]);
      title.style.color = `var(${series[i]})`;
      row.append(title);
      if (!line?.motion) row.append(lines.length>1 ? "链重名" : line ? "无可用关节" : "缺失此链");
      else {
        const m = line.motion;
        row.append(button("峰值 "+mm(m.peakMm),m.peakFrame));
        if (m.stop != null) row.append(button("停后 "+mm(m.afterMm),m.afterFrame),
          button("末帧 "+mm(m.endMm),m.distanceMm.length-1));
        if (line.hitFrames.length) row.append(button("接触 "+line.hitFrames.length+" 帧",line.closestFrame));
        else row.append(line.minMm == null ? "无碰撞记录" : "求解未接触");
      }
      return { i, row, line };
    });
    ui("Readout").replaceChildren(...rows.map(r => r.row));
  }
  function update(active, panels, recordings, id, physics) {
    clear();
    box.hidden = !active;
    if (!active) return;
    sides = panels; takes = recordings; action = id;
    ui("Measurements").hidden = !physics;
    ui("AttachHelp").textContent = physics
      ? "链末端相对起帧的偏移 · 已扣除挂点运动。点曲线定位，灰底为停稳后。接触仅统计求解器检测。"
      : "物理已关闭。重新开启可查看曲线和抽查网格。";
    if (!physics) return;
    if (!catalogs) {
      catalogs = sims.map(inventory);
      const keys = new Map(), suggestions = new Map();
      for (const c of catalogs) {
        for (const [k,p] of c.parts) if (p) keys.set(k,partLabel(p));
        for (const [name,{key}] of c.totals) if (c.parts.get(key)) suggestions.set(key,name);
      }
      const sorted = [...keys].sort(([a],[b])=>Number(suggestions.has(b))-Number(suggestions.has(a)));
      for (const menu of [primary,neighbor]) {
        menu.replaceChildren(new Option(menu===primary ? "选择附件网格" : "仅查最低点",""));
        for (const [key,label] of sorted) {
          menu.add(new Option((suggestions.has(key) ? suggestions.get(key)+" · " : "")+label,key));
        }
      }
      const all = [...new Set([...names, ...sims.flatMap(s=>s.allChains.map(c=>c.name))])];
      chain.replaceChildren(...all.map(n=>new Option((names.includes(n) ? "★ " : "")+n,n)));
      chain.disabled = !all.length;
    }
    choose(!primary.value);
  }
  // This chart is part of the sidebar. Keep the actual frame annotations fixed.
  const style = getComputedStyle(plot);
  const color = name => style.getPropertyValue(name).trim();
  function chart(f) {
    const ctx = plot.getContext("2d"), w = plot.width, h = plot.height;
    ctx.clearRect(0,0,w,h);
    const max = Math.max(1,...rows.map(r=>r.line?.motion?.peakMm || 0));
    const x = n => n*w/scenarios[action][1], y = v => h-5-(h-13)*v/max;
    for (const {i,line} of rows) {
      if (!line?.motion) continue;
      const m = line.motion;
      if (m.stop != null && rows.find(r=>r.line?.motion).i === i) {
        ctx.fillStyle = color("--raised"); ctx.fillRect(x(m.stop),0,w,h);
      }
      ctx.strokeStyle = color(series[i]); ctx.lineWidth = 3;
      ctx.setLineDash(i ? [10,5] : []);
      ctx.beginPath();
      m.distanceMm.forEach((v,n)=>ctx.lineTo(x(n),y(v)));
      ctx.stroke();
      ctx.fillStyle = color(series[i]);
      ctx.beginPath(); ctx.arc(x(f),y(m.distanceMm[f]),5,0,Math.PI*2);ctx.fill();
    }
    ctx.fillStyle = "#ef6333";
    for (const {i,frames,issue} of samples || []) {
      if (!issue) for (const r of frames) if (r.pairs) ctx.fillRect(x(r.f),i*6,Math.max(2,x(1)),5);
    }
    ctx.setLineDash([]);
    ctx.fillStyle = color("--ink"); ctx.fillRect(x(f)-1,0,2,h);
  }

  function showSamples() {
    results.replaceChildren();
    for (const {i, frames, issue} of samples) {
      const row = el("div","");
      row.append(el("strong",labels[i]));
      if (issue) row.append(issue);
      else {
        const low = frames.reduce((a,b)=>a.low[1]<b.low[1]?a:b);
        row.append(button("最低 "+mm(low.low[1]*1000),low.f,low.low));
        if (neighbor.value) {
          const hits = frames.filter(r=>r.pairs);
          row.append("相交 "+hits.length+"/"+frames.length+" 帧");
          for (const {start,end,focus} of crossingRanges(frames)) {
            const label = start !== end ? "F"+start+"–"+end : start===0 ? "起帧" : "相交";
            row.append(button(label, focus.f, focus.point));
          }
        }
      }
      results.append(row);
    }
    results.append(el("small","点帧号放大。橙色为相交，绿圈为最低顶点（相对 Y=0）。只检查所选网格，起帧相交可能是接合，未检出仍需目视。"));
  }

  async function inspect() {
    pause();
    clear();
    scanning = true;
    redraw();
    const run = token;
    const frames = range.value === "all" ? Array.from({length:scenarios[action][1]+1},(_,i)=>i)
      : sampleFrames(scenarios[action],current,rows.map(({line})=>({...line?.motion,closestFrame:line?.closestFrame})));
    const output = [];
    for (const i of sides) {
      const parts = catalogs[i].parts;
      const a = parts.get(primary.value), b = parts.get(neighbor.value);
      const entry = { i, frames: [] };
      output.push(entry);
      if (!a || (neighbor.value && !b)) { entry.issue = "网格缺失或重名，未验证"; continue; }
      for (const f of frames) {
        scan.textContent = "停止 · "+(output.length)+"/"+sides.length+" F"+f;
        await new Promise(resolve=>setTimeout(resolve,0));
        if (signal.aborted || token !== run) return;
        try {
          sims[i].restore(takes[i].frames[1][f]);
          const mesh = posed(a.mesh);
          entry.frames.push({ f, low:mesh.lowest, ...(b && intersections(mesh,posed(b.mesh))) });
        } catch (err) {
          entry.issue = "未验证 · "+err.message;
          entry.frames = [];
          break;
        } finally {
          sims[i].restore(takes[i].frames[1][current]);
        }
      }
    }
    samples = output;
    scan.disabled = false;
    scanning = false;
    scan.textContent = "检查网格";
    showSamples();
    redraw();
  }

  function decorate(ctx, camera, f, size, header) {
    if (box.hidden || ui("Measurements").hidden) return;
    current = f;
    chart(f);
    const record = { chain:chain.value, mesh:primary.value && JSON.parse(primary.value),
      neighbor:neighbor.value && JSON.parse(neighbor.value), range:range.value, samples, markers:marks.checked };
    if (samples && marks.checked) for (const { i, frames } of samples) {
      const hit = frames.find(v=>v.f===f);
      if (!hit) continue;
      const slot = sides.indexOf(i);
      ctx.save();
      ctx.translate(slot*size,header);
      ctx.beginPath();ctx.rect(0,0,size,size);ctx.clip();
      if (hit.low[1] < 0) {
        const ground = new THREE.Vector3(...hit.low);
        ground.y = 0;
        ground.project(camera);
        const y = (1-ground.y)*size/2;
        ctx.save();
        ctx.strokeStyle="#495372";ctx.fillStyle="#323952";ctx.lineWidth=2;
        ctx.setLineDash([8,6]);ctx.beginPath();
        ctx.moveTo(0,y);ctx.lineTo(size,y);ctx.stroke();
        ctx.font="bold 17px system-ui";
        ctx.fillText("Y = 0",14,y-7);
        ctx.restore();
      }
      for (const [point,color] of [[hit.low,"#078674"],[hit.point,"#ee4b24"]]) {
        if (!point) continue;
        const p = new THREE.Vector3(...point).project(camera);
        ctx.beginPath();ctx.arc((1+p.x)*size/2,(1-p.y)*size/2,12,0,Math.PI*2);
        ctx.strokeStyle="white";ctx.lineWidth=6;ctx.stroke();
        ctx.strokeStyle=color;ctx.lineWidth=3;ctx.stroke();
      }
      ctx.restore();
    }
    return record;
  }

  window.addEventListener("studio-theme-change", () => {
    if (!box.hidden && !ui("Measurements").hidden && current != null) chart(current);
  }, options);
  plot.addEventListener("click",e=>{
    const r=plot.getBoundingClientRect();
    jump(Math.round((e.clientX-r.left)/r.width*scenarios[action][1]));
  },options);
  chain.addEventListener("change",()=>{ choose(); redraw(); },options);
  for (const menu of [primary,neighbor,range]) menu.addEventListener("change",changeMesh,options);
  marks.addEventListener("change",redraw,options);
  scan.addEventListener("click",()=>scanning ? changeMesh() : inspect(),options);
  signal.addEventListener("abort",()=>{ box.hidden=true; results.replaceChildren(); ui("Readout").replaceChildren(); },{once:true});
  return { update, decorate };
}
