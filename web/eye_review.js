// SPDX-License-Identifier: Apache-2.0
import * as THREE from "three";
import { gazeSupport } from "./gaze.js";
import { drawDetailSheet } from "./expression_details.js";
import { eyeCapture, suggestLayers } from "./eye_capture.js";
import { eyeCases, gazeLabel, selectionIssue, missingInput, openControlIssue, summarizeEyes } from "./eye_checks.js";
import { threshold } from "./expression_checks.js";

const labels = { closure: "闭眼遮挡", corner: "眼角空隙" };
function location(s) {
  return s.angle + "° · " + gazeLabel(s);
}

function reviewImage({ images, result, width, height }, col, crop) {
  const src = document.createElement("canvas"), dest = document.createElement("canvas");
  src.width = dest.width = width;
  src.height = dest.height = height;
  src.getContext("2d").putImageData(new ImageData(images[col], width, height), 0, 0);
  const out = dest.getContext("2d");
  out.fillStyle = "#e7e9f3";
  out.fillRect(0, 0, width, height);
  out.translate(width / 2, height / 2);
  out.scale(crop.zoom, crop.zoom);
  out.translate(-width / 2 - crop.x, -height / 2 + crop.y);
  out.imageSmoothingEnabled = false;
  out.drawImage(src, 0, 0);
  if (col === 2 && result.box) {
    const [x, y, r, b] = result.box;
    out.lineWidth = 3 / crop.zoom;
    out.strokeStyle = "#ff7e21";
    out.strokeRect(x - 7, y - 7, r - x + 15, b - y + 15);
  }
  return dest;
}

export function eyeReview(options) {
  const { el, gltf, meshes, meshId, info, vrm, frame, signal, renderer, lights, listen, reset, busy, status } = options;
  const capture = eyeCapture(options);
  const support = gazeSupport(vrm, gltf.parser.json.extensions?.VRMC_vrm?.lookAt);
  const { roles: suggested, driven } = suggestLayers(gltf, meshes, frame);
  let roles = suggested.slice(), kind = "closure", selected, reports, job;
  const buttons = { closure: el("Closure"), corner: el("Corner") };
  const run = el("Run"), picker = el("Sample"), strip = el("Peaks");
  const choices = el("Choices"), search = el("Search");
  function configure(show) {
    choices.hidden = !show;
    el("Parts").setAttribute("aria-expanded", show);
    if (show) {
      search.value = "";
      list();
    }
  }
  function list() {
    const q = search.value.trim().toLowerCase();
    const entries = [];
    meshes.forEach((mesh, i) => {
      const id = meshId(mesh);
      const name = "#" + i + " " + id.name + " · " + id.materials.join(" / ");
      if (q ? !name.toLowerCase().includes(q) : !roles[i]) return;
      const label = document.createElement("label"), select = document.createElement("select");
      select.add(new Option("忽略", ""));
      select.add(new Option("眼球", "eye"));
      select.add(new Option("脸与眼睑", "skin"));
      select.value = roles[i];
      select.dataset.index = i;
      label.title = name;
      label.append(select, name);
      entries.push(label);
    });
    el("List").replaceChildren(...(entries.length ? entries : ["没有对应分件，输入 # 可列出全部。"]));
  }
  function invalidate() {
    reports = selected = null;
  }
  function setParts() {
    invalidate();
    list();
    reset();
  }
  listen(el("Parts"), "click", () => configure(choices.hidden));
  listen(search, "input", list);
  listen(el("List"), "change", e => {
    roles[e.target.dataset.index] = e.target.value;
    setParts();
  });
  listen(el("Suggest"), "click", () => { roles = suggested.slice(); setParts(); });
  configure(false);

  function stop() {
    if (!job) return;
    cancelAnimationFrame(job);
    job = 0;
    run.textContent = "扫描两项";
    picker.disabled = false;
    el("ResetDetail").disabled = false;
    el("Parts").disabled = false;
    for (const button of Object.values(buttons)) button.disabled = false;
    strip.inert = false;
  }
  signal.addEventListener("abort", stop);
  function start() {
    if (job) { stop(); reset(); return; }
    configure(false);
    busy(true);
    el("Sheet").hidden = true;
    picker.disabled = el("ResetDetail").disabled = el("Parts").disabled = true;
    for (const button of Object.values(buttons)) button.disabled = true;
    strip.inert = true;
    run.textContent = "取消扫描";
    const next = { closure: eyeCases("closure"), corner: eyeCases("corner") };
    const queue = Object.entries(next).flatMap(([mode, samples]) => samples.map(s => [mode, s]));
    let n = 0, control;
    function step() {
      const size = renderer.getSize(new THREE.Vector2()), ratio = renderer.getPixelRatio();
      try {
        lights.update();
        const until = performance.now() + 35;
        do {
          const [mode, s] = queue[n++];
          const closure = mode === "closure";
          const baseline = s.control || s.baseline;
          if (baseline) control = s;
          s.issue = missingInput(s, info, support.available) || (!closure && !roles.includes("skin") ? "未选择脸部" : "");
          if (!baseline && control.issue) s.issue ||= control.issue;
          if (!s.issue) {
            const { result, width, height } = capture(mode, s, roles);
            Object.assign(s, result);
            if (baseline && closure) s.issue = openControlIssue(s, width, height);
            if (!closure && (!s.skin || (baseline && !s.eye))) s.issue = "眼角分层未覆盖脸部和睁眼";
          }
        } while (n < queue.length && performance.now() < until);
        status("正在扫描 · " + n + " / " + queue.length + "　含睁眼对照，可随时取消。");
        if (n < queue.length) job = requestAnimationFrame(step);
        else {
          stop();
          reports = next;
          selected = null;
          reset();
        }
      } catch (err) {
        stop();
        status("扫描中断 · " + err.message, true);
      } finally {
        renderer.setDrawingBufferSize(size.x, size.y, ratio);
      }
    }
    job = requestAnimationFrame(step);
  }
  listen(run, "click", start);
  for (const [mode, button] of Object.entries(buttons)) listen(button, "click", () => {
    kind = mode;
    selected = null;
    reset();
  });
  listen(picker, "change", () => { selected = reports[kind][picker.value]; reset(); });
  listen(strip, "click", e => {
    if (e.target.dataset.index != null) { selected = reports[kind][e.target.dataset.index]; reset(); }
  });

  function navigation() {
    for (const [mode, button] of Object.entries(buttons)) {
      button.setAttribute("aria-pressed", kind === mode);
      button.textContent = labels[mode];
      if (reports) {
        const { hits, measured, total } = summarizeEyes(reports[mode]);
        button.textContent += (measured ? " · " + hits + " / " + measured : "") +
          (measured < total ? " · " + (total - measured) + " 未验证" : "");
      }
    }
    el("Parts").textContent = "核对分件 · 眼球 " + roles.filter(r => r === "eye").length +
      " / 脸 " + roles.filter(r => r === "skin").length;
    picker.hidden = strip.hidden = !reports;
    run.disabled = !!selectionIssue(roles, driven);
    run.title = selectionIssue(roles, driven);
    if (!reports || selected) return;
    const samples = reports[kind];
    const { peaks } = summarizeEyes(samples);
    const ranked = [...samples].sort((a, b) => Number(a.control) - Number(b.control) ||
      Number(!!a.issue) - Number(!!b.issue) || (b.count || 0) - (a.count || 0));
    selected = peaks[0] || ranked[0];
    picker.replaceChildren(...ranked.map(s => new Option(s.label + " · " + location(s) +
      " · " + (s.issue || s.count + " px"), samples.indexOf(s))));
    strip.replaceChildren(...peaks.map(s => {
      const button = document.createElement("button");
      button.dataset.index = samples.indexOf(s);
      button.textContent = s.label + " · " + s.count;
      return button;
    }));
  }

  function draw(ctx, title, crop) {
    navigation();
    const closure = kind === "closure";
    const s = selected || eyeCases(kind)[0];
    const sampleId = reports?.[kind].indexOf(s);
    picker.value = sampleId;
    for (const button of strip.children) button.setAttribute("aria-pressed", +button.dataset.index === sampleId);
    const probe = closure ? reports?.closure.find(p => p.control && p.angle === s.angle && p.x === s.x && p.y === s.y) : null;
    const cases = probe && probe !== s ? [s, probe] : [s];
    const frames = cases.map(c => capture(kind, c, roles, true));
    const { width, height, offset, span, result } = frames[0];
    let issue = selectionIssue(roles, driven) || s.issue;
    if (!reports && !issue) {
      if (closure) issue = openControlIssue(result, width, height);
      else if (!result.eye || !result.skin) issue = "请核对眼球和脸部选件";
    }
    const rows = cases.map((c, i) => {
      const suffix = c.issue || (!i && issue) ? "未验证" : frames[i].result.count;
      return { ...c, label: c.label + " · " + suffix };
    });
    const cols = closure ? ["完整造型", "隐藏眼球组", "红色 · 隐藏前后变化"] :
      ["完整造型", "脸与眼睑 ＋ 眼球组", "红色 · 分层空隙"];
    const sheet = drawDetailSheet(ctx, {
      title: [title, labels[kind], location(s), crop.zoom + "×", issue || (!reports ? "选件预览" : "")].filter(Boolean).join("   ·   "),
      rows, cols, width, height, render: (row, j) => reviewImage(frames[rows.indexOf(row)], j, crop),
    });
    const hint = closure ? "开心按笑眼采样，睁眼设计请按实际判断。箭头表示正面画面中的视线。" :
      "蓝色为眼球组。分层去掉头发和眼妆，空隙是否可见请看完整造型。";
    status(issue ? "未验证 · " + issue + "。请核对分件或绑定。" :
      !reports ? "先看睁眼对照，核对眼球和面部选件。扫描后按姿势列出峰值，点击可复看。" :
      "命中帧 / 已测帧 · 按姿势显示最大变化像素数，点击复看。 " + hint, !!issue);
    return { ...sheet, kind, sampleId, angle: s.angle, span, offset, cropPixels: crop, threshold,
      antialias: renderer.getContext().getContextAttributes()?.antialias,
      viewHalf: { x: width / (2 * crop.zoom), y: height / (2 * crop.zoom) },
      summary: reports && Object.fromEntries(Object.entries(reports).map(([k, list]) => [k, summarizeEyes(list)])),
      support, driven, issue: issue || "", selected: s,
      parts: meshes.flatMap((mesh, i) => roles[i] ? [{ ...meshId(mesh), role: roles[i] }] : []),
      samples: reports || null };
  }
  return { draw, invalidate, stop };
}
