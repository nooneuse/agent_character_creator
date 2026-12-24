// SPDX-License-Identifier: Apache-2.0
import { compareMotion } from "./motion_delta.js";
import { screenMotion } from "./strain_metrics.js";
import { scenarios } from "./skirt_motion.js";

const actionName = id => scenarios[id][0];
const value = hit => hit.ratio != null ? hit.ratio.toFixed(2)+"×" : hit.gapMm.toFixed(2)+" mm";
const scope = "物理关 · 抬臂看双肩，握拳和行走看小指侧掌缘，行走和大步跑看躯干。";
const guide = "肩袖跨分件同位点间距 ≥ 1 mm、局部边长 ≥ 原长 1.5 倍时展示分件峰值。仅供定位，仍需独立检查完整造型和其他问题。";

const pairScope = "比较两份 VRM 实际变化的蒙皮权重，复查肩袖、掌缘、躯干和邻近腰饰，再用行走补查其他改动。关闭物理，同一组点逐帧复测。";
const pairGuide = "同一对点的峰值变化 ≥ 1 mm 或伸长比变化 ≥ 0.15 时提示。每组保留增减各一处。请独立看完整造型与连续动作，清单不限定检查或修复范围，空清单不代表合格。";
const metric = { seam:"间距", stretch:"拉伸", drift:"漂移" };
const direction = h => h.delta > 0 ? "up" : "down";
const unit = h => h.kind === "stretch" ? "×" : " mm";
const pairValues = values => values.map(v => v.toFixed(2)).join(" → ");

function comparisonRows(results, trend) {
  const order = { seam:0, drift:1, stretch:2 };
  return results.filter(h => (!trend || trend === direction(h)) &&
    Math.abs(h.delta) >= (h.kind === "stretch" ? .15 : 1))
    .sort((a,b) => order[a.kind]-order[b.kind] || Math.abs(b.delta)-Math.abs(a.delta));
}

export function motionScreen({ ui, sims, signal, pause, jump, draw }) {
  const panel = ui("Screening"), button = ui("Screen"), run = ui("Measure"), zone = ui("Zone");
  const progress = ui("ScreenProgress"), list = ui("Peaks"), marker = ui("Marker"), nearby = ui("Nearby");
  const details = ui("Coverage"), coverage = details.querySelector("div");
  const paired = sims.length === 2, trend = ui("Trend"), more = ui("More");
  let expanded = false;
  panel.classList.toggle("paired", paired);
  button.textContent = paired ? "动态退步对照" : "形变筛查";
  ui("ScreenHeading").textContent = paired ? "局部返工 · 动态对照" : "动态形变筛查";
  trend.hidden = !paired;
  trend.value = "";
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
    expanded = false;
    more.hidden = true;
    list.replaceChildren();
    nearby.replaceChildren();
    selected = null;
    ui("Filters").hidden = true;
    progress.textContent = (paired ? pairScope : scope) + "全程逐帧测量，结果随「导出记录」保存。";
    details.querySelector("summary").textContent = "覆盖范围与未验证项";
    coverage.textContent = (paired ? pairGuide : guide) + "按静置位置圈选蒙皮网格，跳过原长 ≤ 1.2 mm 的边。同位点容差 0.01 mm。未测其他部位、同分件裂缝和物理碰撞。";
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
      (hit.restMm ? " · 原长 " + hit.restMm.toFixed(2) + " mm" : hit.kind === "drift" ? " · 相对漂移" : " · 同位点间距") + " · " + hit.angle + "°";
    if (paired) {
      label.textContent += "\n两版峰值帧  "+hit.peaks.map(p => "F"+p.frame).join(" → ");
      if (hit.regionPeaks) label.textContent += "\n选区最大间距  "+pairValues(hit.regionPeaks)+" mm（位置可不同）";
      if (hit.kind === "drift") label.textContent += " · 相对首帧";
      label.textContent += "\n同点同帧 · 原件 → 副本"+unit(hit);
    }
    const row = document.createElement("div");
    row.className = "ms-row";
    for (const s of hit.samples) {
      const text = paired ? pairValues(s.values) : s.distanceMm.toFixed(2)+" mm";
      const b = buttonFor("F"+s.frame+"\n"+text, () => choose(hit, s.frame));
      b.value = String(s.frame);
      row.append(b);
    }
    nearby.replaceChildren(label, row);
    jump(hit, frame);
  }

  function show() {
    const candidates = report.results.filter(h => !zone.value || h.label === zone.value);
    if (paired) {
      hits = comparisonRows(candidates, trend.value);
      const total = hits.length;
      const keys = new Set();
      const highlights = hits.filter(h => {
        const key = [h.label,h.kind,direction(h)].join(":");
        if (keys.has(key)) return false;
        keys.add(key);
        return true;
      });
      more.hidden = highlights.length === total;
      more.textContent = expanded ? "收起 · 仅看各部位最大变化" : "展开全部 "+total+" 条线索";
      if (!expanded) hits = highlights;
      progress.textContent = "同点峰值 · "+(expanded ? "全部线索" : "按部位看最大增减");
    } else {
      hits = candidates.filter(h => h.gapMm >= 1 || h.ratio >= 1.5);
      hits.sort((a,b) => (b.gapMm ?? 0)-(a.gapMm ?? 0) || (b.ratio ?? 0)-(a.ratio ?? 0));
      progress.textContent = hits.length+" 条线索 · 物理关 · 点击看峰值与邻帧";
    }
    if (paired && hits.length) progress.textContent += " · 仅供复看";
    if (paired && !report.coverage.some(c => c.count)) progress.textContent = "没有可对照的采样，请复核覆盖范围和实际动作。";
    else if (!hits.length) progress.textContent = "当前范围没有达到提示值的线索，仍需目视复查。";
    if (!hits.includes(selected)) {
      selected = null;
      nearby.replaceChildren();
    }
    list.replaceChildren(...hits.map(h => {
      const text = paired ? (h.delta > 0 ? "↑ 退步" : "↓ 改善")+" · "+h.label+metric[h.kind]+
        "   "+pairValues(h.peaks.map(p => p.value))+unit(h) :
        h.label+" · "+(h.gapMm != null ? "接缝" : "拉伸")+"    "+value(h);
      const b = buttonFor(text, () => choose(h,h.frame));
      if (paired) b.dataset.trend = direction(h);
      const sub = document.createElement("small");
      sub.textContent = actionName(h.action)+" · F"+h.frame+" · "+h.a.name;
      b.append(sub);
      b.setAttribute("aria-pressed", String(h === selected));
      return b;
    }));
    const current = list.querySelector('[aria-pressed="true"]');
    list.scrollTop = current ? Math.max(0, current.offsetTop-list.offsetTop-list.clientHeight/2) : 0;
    draw();
  }
  more.addEventListener("click", () => { expanded = !expanded; show(); }, options);
  trend.addEventListener("change", show, options);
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
      const notify = id => { progress.textContent = "正在逐帧测量 · "+actionName(id); };
      report = paired ? await compareMotion(sims,task.signal,notify) : await screenMotion(sims[0],task.signal,notify);
      const { missing, exclusions } = report;
      if (paired) {
        const skipped = report.changes.filter(c => !c.sampled);
        if (missing.length || skipped.length) details.querySelector("summary").textContent = "有未验证项，请复核 · 查看覆盖范围";
        const lines = new Map();
        for (const c of report.coverage) {
          const key = c.label+" · "+actionName(c.action)+" "+c.frames+" 帧 · "+metric[c.kind];
          lines.set(key,(lines.get(key) || 0)+c.count);
        }
        coverage.textContent = [pairGuide, exclusions, report.changes.length+" 个分件权重变化，"+
          skipped.length+" 个未采到变化边或关联点。", ...Array.from(lines, ([k,n]) => k+" "+n+" 处"),
          ...missing, ...skipped.map(c => c.name+" · 未覆盖")].join("\n");
      } else {
        const lines = report.coverage.map(c => c.label+" · "+actionName(c.action)+" "+c.frames+" 帧 · "+c.edges+" 边"+
          (c.pairs ? " · "+c.pairs+" 对同位点" : ""));
        coverage.textContent = [guide, "仅测原长 > 1.2 mm 的蒙皮边，按静置位置圈选，可能含邻近部件。同位点容差 0.01 mm。",
          ...lines, exclusions, ...missing].join("\n");
      }
      details.open = missing.length > 0;
      trend.value = "";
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

  function decorate(ctx, camera, size, header, mode, frame, physics, panels) {
    const hit = selected;
    if (!active() || !hit) return;
    const tracking = hit.action === mode && !physics;
    for (const b of nearby.querySelectorAll("button")) {
      b.setAttribute("aria-pressed", String(tracking && Number(b.value) === frame));
    }
    if (!tracking || !marker.checked) return;
    for (const [slot,side] of panels.entries()) {
      const tracker = sims[side].tracker;
      const points = [hit.a,hit.b].map(endpoint => {
        const id = side ? endpoint.copyId : endpoint.id;
        const part = tracker.parts.find(p => p.id === id);
        const p = tracker.position({ ...endpoint, part }).project(camera);
        return [(1+p.x)*size/2, header+(1-p.y)*size/2];
      });
      ctx.save();
      ctx.translate(slot*size,0);
      drawMarker(ctx,points,size,header);
      ctx.restore();
    }
    return { hit, frame };
  }
  return { active, toggle, decorate, report: () => report };
}

function drawMarker(ctx,points,size,header) {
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
}
