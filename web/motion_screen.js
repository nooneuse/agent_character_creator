// SPDX-License-Identifier: Apache-2.0
import * as THREE from "three";
import { screenMotion } from "./strain_metrics.js";
import { scenarios } from "./skirt_motion.js";

const actionName = id => scenarios[id][0];
const value = hit => hit.ratio != null ? hit.ratio.toFixed(2)+"×" : hit.gapMm.toFixed(2)+" mm";
const scope = "物理关 · 抬臂看双肩，握拳和行走看小指侧掌缘，行走和大步跑看躯干。";
const guide = "肩袖跨分件同位点间距 ≥ 1 mm、局部边长 ≥ 原长 1.5 倍时展示分件峰值。仅供定位，仍需独立检查完整造型和其他问题。";

export function motionScreen({ ui, sim, signal, pause, jump, draw }) {
  const panel = ui("Screening"), button = ui("Screen"), run = ui("Measure"), zone = ui("Zone");
  const progress = ui("ScreenProgress"), list = ui("Peaks"), marker = ui("Marker"), nearby = ui("Nearby");
  const details = ui("Coverage"), coverage = details.querySelector("div");
  let report, selected, task, hits = [];
  const options = { signal };
  const active = () => !panel.hidden;
  const buttonFor = (title, click) => {
    const b = document.createElement("button");
    b.textContent = title;
    b.className = "ghost-btn";
    b.onclick = click;
    return b;
  };
  function toggle(show) {
    button.setAttribute("aria-pressed", String(show));
    panel.hidden = !show;
    if (!show) task?.abort();
  }
  function reset() {
    hits = [];
    list.replaceChildren();
    nearby.replaceChildren();
    selected = null;
    ui("Filters").hidden = true;
    progress.textContent = scope + "全程逐帧测量，结果随「导出记录」保存。";
    coverage.textContent = guide + "按静置位置圈选蒙皮网格，跳过原长 ≤ 1.2 mm 的边。同位点容差 0.01 mm。未测其他部位、同分件裂缝和物理碰撞。";
  }
  reset();
  toggle(false);
  button.hidden = false;
  details.open = false;
  marker.checked = true;
  signal.addEventListener("abort", () => {
    toggle(false);
    reset();
    run.onclick = null;
  }, { once: true });

  function choose(hit, frame) {
    selected = hit;
    Array.from(list.children).forEach((b,i) => b.setAttribute("aria-pressed", String(hits[i] === hit)));
    const label = document.createElement("div");
    label.textContent = hit.a.name + (hit.a.id !== hit.b.id ? " ↔ " + hit.b.name : "") +
      (hit.restMm ? " · 原长 " + hit.restMm.toFixed(2) + " mm" : " · 同位点间距") + " · " + hit.angle + "°";
    const row = document.createElement("div");
    row.className = "ms-row";
    for (const s of hit.samples) {
      const b = buttonFor("F"+s.frame+"\n"+s.distanceMm.toFixed(2)+" mm", () => choose(hit, s.frame));
      b.value = String(s.frame);
      row.append(b);
    }
    nearby.replaceChildren(label, row);
    jump(hit, frame);
  }

  function show() {
    selected = null;
    nearby.replaceChildren();
    hits = report.results.filter(h => (h.gapMm >= 1 || h.ratio >= 1.5) &&
      (!zone.value || h.label === zone.value));
    hits.sort((a,b) => (b.gapMm ?? 0)-(a.gapMm ?? 0) || (b.ratio ?? 0)-(a.ratio ?? 0));
    progress.textContent = hits.length ? hits.length+" 条线索 · 物理关 · 点击看峰值与邻帧" : "当前范围没有达到提示值的线索，仍需目视复查。";
    list.replaceChildren(...hits.map(h => {
      const b = buttonFor(h.label+" · "+(h.gapMm != null ? "接缝" : "拉伸")+"    "+value(h), () => choose(h,h.frame));
      const sub = document.createElement("small");
      sub.textContent = actionName(h.action)+" · F"+h.frame+" · "+h.a.name;
      b.append(sub);
      b.setAttribute("aria-pressed", "false");
      return b;
    }));
    list.scrollTop = 0;
    draw();
  }
  zone.addEventListener("change", show, options);
  marker.addEventListener("change", draw, options);
  run.disabled = false;
  run.textContent = "开始筛查";
  run.onclick = async () => {
    if (task) return task.abort();
    pause();
    task = new AbortController();
    run.textContent = "取消";
    reset();
    report = null;
    draw();
    progress.textContent = "正在定位蒙皮网格…";
    try {
      report = await screenMotion(sim, task.signal, id => { progress.textContent = "正在逐帧测量 · "+actionName(id); });
      const { missing, exclusions } = report;
      const lines = report.coverage.map(c => c.label+" · "+actionName(c.action)+" "+c.frames+" 帧 · "+c.edges+" 边"+
        (c.pairs ? " · "+c.pairs+" 对同位点" : ""));
      coverage.textContent = [guide, "仅测原长 > 1.2 mm 的蒙皮边，按静置位置圈选，可能含邻近部件。同位点容差 0.01 mm。",
        ...lines, exclusions, ...missing].join("\n");
      details.open = missing.length > 0;
      zone.replaceChildren(new Option("全部部位", ""));
      for (const label of new Set(report.coverage.map(c => c.label))) zone.add(new Option(label, label));
      ui("Filters").hidden = false;
      show();
    } catch (err) {
      if (!signal.aborted) progress.textContent = task.signal.aborted ? "已取消，可重新筛查。" : "未完成筛查 · "+err.message;
    } finally {
      task = null;
      if (!signal.aborted) {
        run.textContent = report ? "重新筛查" : "开始筛查";
        if (!report) draw();
      }
    }
  };

  function decorate(ctx, camera, size, header, mode, frame, physics) {
    const hit = selected;
    if (!active() || !hit) return;
    const tracking = hit.action === mode && !physics;
    for (const b of nearby.querySelectorAll("button")) {
      b.setAttribute("aria-pressed", String(tracking && Number(b.value) === frame));
    }
    if (!tracking || !marker.checked) return;
    const points = [hit.a, hit.b].map(({ id, vertex }) => {
      const { mesh } = sim.tracker.parts.find(p => p.id === id);
      const p = mesh.getVertexPosition(vertex, new THREE.Vector3()).applyMatrix4(mesh.matrixWorld).project(camera);
      return [(1+p.x)*size/2, header+(1-p.y)*size/2];
    });
    ctx.save();
    ctx.beginPath();
    ctx.rect(0,header,size,size);
    ctx.clip();
    ctx.beginPath();
    ctx.moveTo(...points[0]);
    ctx.lineTo(...points[1]);
    for (const [x,y] of points) {
      ctx.moveTo(x+12,y);
      ctx.arc(x,y,12,0,2*Math.PI);
    }
    ctx.lineWidth = 5;
    ctx.strokeStyle = "white";
    ctx.stroke();
    ctx.lineWidth = 3;
    ctx.strokeStyle = "#ca325f";
    ctx.stroke();
    ctx.restore();
    return { hit, frame };
  }
  return { active, toggle, decorate, report: () => report };
}
