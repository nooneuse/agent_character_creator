// SPDX-License-Identifier: Apache-2.0
import { enhanceLocal, sampleColors } from "./skin_review.js";
import { surfaceShots, flexionShots, scanSurface } from "./surface_scan.js";
import { cropAt } from "./regression_view.js";

function mark(ctx, x, y, radius, color, label) {
  ctx.beginPath();
  ctx.arc(x, y, radius, 0, 2 * Math.PI);
  ctx.lineWidth = 6;
  ctx.strokeStyle = "white";
  ctx.stroke();
  ctx.lineWidth = 3;
  ctx.strokeStyle = ctx.fillStyle = color;
  ctx.stroke();
  ctx.font = "bold 20px system-ui";
  if (!label) return;
  const dx = x > ctx.canvas.width - 46 ? -35 : 14, dy = y < 98 ? 30 : -14;
  ctx.strokeStyle = "white";
  ctx.strokeText(label, x + dx, y + dy);
  ctx.fillText(label, x + dx, y + dy);
}

const key = ({ mode, frame, angle, tilt, region, crop }) =>
  JSON.stringify([mode, frame, angle, tilt, region, crop.zoom, crop.x, crop.y]);

export function materialReview({ uv, ui, size, header, labels, signal, redraw, jump, snapshot, capture, pick }) {
  const layer = ui("Layer"), tilt = ui("Tilt"), boost = ui("Boost"), preset = ui("Preset");
  const probe = ui("Probe"), list = ui("Results"), status = ui("Progress"), marks = ui("Marks");
  let shots = [];
  let points = [], results = [], lastKey;
  const on = (el, event, fn) => el.addEventListener(event, fn, { signal });
  const active = () => !ui("Material").hidden;
  const probing = () => probe.getAttribute("aria-pressed") === "true";
  function stopProbe() {
    probe.setAttribute("aria-pressed", "false");
    points = [];
  }
  function clear() {
    results = [];
    list.replaceChildren();
    list.scrollTop = list.scrollLeft = 0;
    ui("Markers").hidden = true;
    status.textContent = "选快捷机位，或停在任意一帧扫描。";
    points = [];
  }
  function toggle(enabled) {
    ui("Surface").setAttribute("aria-pressed", String(enabled));
    ui("Material").hidden = ui("Review").hidden = !enabled;
    if (!enabled) {
      uv.toggle(false);
      stopProbe();
      clear();
    }
  }
  function sample(pointer) {
    if (points.length === 2) points = [];
    const px = v => Math.min(size-1, Math.floor((v+1)*size/2));
    points.push({ x: px(pointer.x), y: px(-pointer.y) });
  }

  function view() {
    return active() ? { surface: layer.value } : {};
  }

  function decorate(ctx, panels, current) {
    const id = key(current);
    if (ui("Hide").getAttribute("aria-pressed") !== "true") {
      ui("Hint").textContent = probing() ? "点选 A、B 比较屏幕颜色，关闭取色清空。" : "点画面放大，拖动平移。扫描始终使用底色。";
    }
    if (uv.active()) ui("Hint").textContent = "点模型查底色图，点图或编号回看动作。虚线可能被遮挡，色差仅供复核。";
    if (id !== lastKey) points = [];
    lastKey = id;
    preset.value = String(shots.findIndex(s => key(s) === id));
    const readings = [], lines = [];
    const enhanced = boost.checked && !boost.disabled;
    for (const [slot, side] of panels.entries()) {
      const x = size * slot;
      if (points.length || enhanced) {
        const image = ctx.getImageData(x, header, size, size);
        if (points.length) {
          const { samples, delta } = sampleColors(image, points);
          readings.push({ side, samples, delta });
          const values = samples.map((rgb, i) => (i ? "B " : "A ") + rgb.join("  "));
          if (delta) values.push("B−A  " + delta.join("  "));
          lines.push(labels[side] + " · RGB\n" + values.join("\n"));
        }
        if (enhanced) {
          enhanceLocal(image);
          ctx.putImageData(image, x, header);
        }
      }
      points.forEach((p, i) => mark(ctx, x+p.x, header+p.y, 9, i ? "#bb1365" : "#006572", i ? "B" : "A"));
    }
    ui("Readings").textContent = lines.join("\n") || (probing() ? "点画面选 A、B。第三点重新开始。" :
      ({ studio: "原材质 · 可调整光照", base: "底色 · 排除灯光影响", part: "分件 · 同色不一定是同一块皮肤", clay: "灰模 · 忽略贴图与透明度" })[layer.value]);
    if (enhanced) ui("Readings").textContent += "\n增强仅供观察，读数取增强前。";
    const showMarks = marks.checked && !uv.active();
    results.forEach(({ shot, side, hits }, i) => {
      const selected = key(shot) === id;
      list.children[i].setAttribute("aria-current", String(selected));
      if (selected && showMarks) {
        const offset = panels.indexOf(side) * size;
        hits.forEach((p, j) => mark(ctx, offset+p.x, header+p.y, 30, "#cb354c", String(j+1)));
      }
    });
    return { enhanced, points, readings, size, marks: showMarks, scans: results };
  }

  function addResult(shot, side, hits, canvas) {
    const button = document.createElement("button");
    button.type = "button";
    const thumb = document.createElement("canvas");
    thumb.width = thumb.height = 150;
    const ctx = thumb.getContext("2d");
    ctx.drawImage(canvas, 0, 0, 150, 150);
    ctx.scale(150/size, 150/size);
    hits.forEach(p => mark(ctx, p.x, p.y, 36, "#cb354c", ""));
    button.append(thumb, (labels.length > 1 ? labels[side] + " · " : "") + shot.label + " · " + hits.length);
    button.onclick = () => jump(shot);
    list.append(button);
    results.push({ shot, side, hits });
  }

  async function scan(batch) {
    const { current, panels } = snapshot();
    if (uv.active()) { uv.toggle(false); pick(false); }
    const targets = batch ? shots : [{ ...current, label: "F" + current.frame }];
    clear();
    marks.checked = true;
    const section = ui("Dialog").querySelector("section");
    section.inert = true;
    ui("Save").disabled = ui("Json").disabled = true;
    const cache = {};
    try {
      for (const [i, shot] of targets.entries()) {
        status.textContent = "扫描底色 " + (i+1) + " / " + targets.length + " · " + shot.label;
        await new Promise(requestAnimationFrame);
        if (signal.aborted) return;
        for (const side of panels) {
          const { base, parts, canvas } = capture(shot, side, cache);
          addResult(shot, side, scanSurface(base, parts, batch), canvas);
        }
      }
      const count = results.reduce((n, row) => n + row.hits.length, 0);
      status.textContent = "底色疑点 " + count + " 处 · 点缩略图回到同帧";
      ui("Markers").hidden = !count;
    } catch (err) {
      clear();
      status.textContent = "扫描中断 · " + err.message;
    } finally {
      if (!signal.aborted) {
        section.inert = ui("Save").disabled = ui("Json").disabled = false;
        redraw();
      }
    }
  }

  function setupShots(hasLibrary) {
    const presets = hasLibrary ? surfaceShots.concat(flexionShots) : surfaceShots;
    shots = presets.map(s => ({ ...s, crop: cropAt(s.zoom ?? 1) }));
    preset.replaceChildren(new Option("快捷机位", "-1"));
    shots.forEach((s, i) => preset.add(new Option(s.label, i)));
    ui("Batch").textContent = "扫 " + shots.length + " 个机位";
  }
  tilt.replaceChildren();
  for (const t of [0, -18, -20, -26, -45, -75, -78, 30, 60]) tilt.add(new Option("俯仰 " + t + "°", t));
  layer.value = "studio";
  boost.checked = boost.disabled = probe.disabled = false;
  ui("Dialog").querySelector("section").inert = false;
  toggle(false);
  on(preset, "change", () => preset.value === "-1" ? redraw() : jump(shots[preset.value]));
  on(tilt, "change", redraw);
  on(layer, "change", () => {
    probe.disabled = layer.value === "part";
    boost.disabled = probe.disabled || layer.value === "clay";
    if (probe.disabled) pick(false);
    redraw();
  });
  on(probe, "click", () => {
    uv.toggle(false);
    const enabled = !probing();
    pick(false);
    probe.setAttribute("aria-pressed", String(enabled));
    if (enabled) ui("Sheet").style.cursor = "crosshair";
    redraw();
  });
  on(boost, "change", redraw);
  on(marks, "change", redraw);
  on(ui("Scan"), "click", () => scan(false));
  on(ui("Batch"), "click", () => scan(true));
  return { setupShots, active, view, toggle, clear, probing, stopProbe, sample, decorate };
}
