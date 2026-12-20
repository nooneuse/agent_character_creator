// SPDX-License-Identifier: Apache-2.0
import { lightingSnapshot } from "/preview_lighting.js";
import * as THREE from "three";
import { loadSimulation } from "./skirt_simulation.js";
import { dynamicsActions, pairedChains } from "./skirt_motion.js";
import { library, libraryActions, addMotionOptions } from "./motion_library.js";
import { createVisibility, panelPoint } from "./regression_view.js";

const scenarios = { ...dynamicsActions, ...libraryActions };

const ui = suffix => document.getElementById("rg" + suffix);
const stills = {
  head: ["头发与头颈", ["侧面", "斜前", "正面", "斜后", "背面"].map((label, i) =>
    ({ label, angle: [-90, -45, 0, -135, 180][i] }))],
  face: ["表情与口型", ["", "blink", "blinkLeft", "blinkRight", "aa", "ih", "ou", "ee", "oh",
    "happy", "relaxed", "surprised", "angry", "sad"].map(expression => ({ label: expression || "默认", expression }))],
  gaze: ["八向视线", [[1,1], [0,1], [-1,1], [-1,0], [-1,-1], [0,-1], [1,-1], [1,0]].map((gaze, i) =>
    ({ label: "角色" + ["左上","上","右上","右","右下","下","左下","左"][i], gaze }))],
  hands: ["手部与袖口", ["leftHand", "rightHand"].flatMap((hand, i) => [null, 0, 1].map((fist, j) =>
    ({ label: ["左手", "右手"][i] + " · " + ["T-Pose", "张手", "握拳"][j], hand, fist })))],
};

function element(tag, text = "") {
  const el = document.createElement(tag);
  el.textContent = text;
  return el;
}

function contacts(reports, seek, labels) {
  const box = ui("Stats");
  box.replaceChildren();
  if (!reports.length) return;
  const table = element("table"), head = table.insertRow();
  for (const text of ["裙链", ...labels.map(label => label + " · 接触帧 / 最小间距")]) head.append(element("th", text));
  const rows = pairedChains(reports);
  for (const { name, sides } of rows) {
    const row = table.insertRow();
    row.insertCell().textContent = name;
    for (const { chain, issue } of sides) {
      const cell = row.insertCell();
      if (issue) cell.textContent = issue;
      else if (chain.minMm === null) cell.textContent = "无检测记录";
      else {
        cell.textContent = chain.hitFrames.length + " 帧 / " + chain.minMm.toFixed(2) + " mm";
        const jump = element("button", "F" + chain.closestFrame);
        jump.className = "ghost-btn";
        jump.onclick = () => seek(chain.closestFrame);
        cell.append(jump);
      }
    }
  }
  box.append(rows.length ? table : element("p", "没有可识别的裙链，仍可对照网格。"));
}

function download(url, name) {
  const a = element("a");
  a.href = url;
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

// Two private VRMs and a single shared camera, pinned to the verified blobs.
export async function showRegression(renderer, lighting, links, initial, project) {
  const dialog = ui("Dialog"), mode = ui("Mode"), angle = ui("Angle"), frame = ui("Frame");
  const region = ui("Region");
  const slider = ui("Seek"), canvas = ui("Sheet"), message = ui("Message");
  const abort = new AbortController(), sims = [];
  const size = 680, header = 60;
  canvas.width = 2 * size;
  canvas.height = size + header;
  canvas.hidden = true;
  const ctx = canvas.getContext("2d");
  let takes = [], record, items, visibility, sharedCamera;
  const physics = ui("Physics"), hide = ui("Hide"), hint = ui("Hint");
  ui("MotionTools").hidden = true;
  physics.checked = true;
  function picking(enabled) {
    hide.setAttribute("aria-pressed", String(enabled));
    canvas.style.cursor = enabled ? "crosshair" : "";
    hint.textContent = enabled ? "只点外层遮挡件。两侧名称唯一且相同时同步隐藏。" : "先看完整造型。可隐藏外裙，保留勾勒腿形的裤腿。";
  }
  function restoreParts() {
    visibility?.restore();
    picking(false);
  }
  const controls = [mode, angle, region, frame, slider, ui("Save"), ui("Json")];
  controls.forEach(el => { el.disabled = true; });
  const labels = links.map((l, i) => l.label || (i ? "副本" : "原件"));
  ui("Title").textContent = project + " · " + labels.join("与");
  ui("Stats").replaceChildren();
  message.textContent = "正在读取两个固定版本…";
  dialog.addEventListener("lightingchange", () => {
    if (!canvas.hidden) draw();
  }, { signal: abort.signal });
  dialog.showModal();
  ui("Close").onclick = () => dialog.close();
  dialog.onclose = () => {
    abort.abort();
    restoreParts();
    visibility = sharedCamera = null;
    for (const sim of sims) sim.dispose();
    sims.length = takes.length = 0;
    for (const el of controls) el.onclick = el.onchange = el.oninput = null;
    ui("Stats").replaceChildren();
  };

  function draw() {
    const id = mode.value, f = Number(slider.value), view = { angle: Number(angle.value), region: region.hidden ? "" : region.value };
    const shot = items?.[f], label = shot?.label || "F" + f;
    const simulated = !shot && physics.checked;
    const state = simulated ? "物理开启" : "物理关闭";
    const crop = view.region ? " · " + region.selectedOptions[0].text : "";
    const original = renderer.getSize(new THREE.Vector2()), ratio = renderer.getPixelRatio();
    const warnings = [];
    const hidden = sims.map((_, i) => visibility.snapshot(i));
    let camera;
    try {
      renderer.setDrawingBufferSize(size, size, 1);
      for (const [i, sim] of sims.entries()) {
        const x = i * size, side = labels[i];
        ctx.fillStyle = i ? "#e0f6ef" : "#eef0fc";
        ctx.fillRect(x, 0, size, header);
        ctx.fillStyle = i ? "#086855" : "#30376c";
        ctx.font = "bold 22px system-ui";
        const count = hidden[i].length;
        const caption = side + " · " + mode.selectedOptions[0].text + " · " + label + crop;
        ctx.fillText(caption + (shot ? "" : " · " + state) + (count ? " · 隐藏 " + count : ""), x + 18, 38, size - 265);
        ctx.font = "18px monospace";
        ctx.fillText(view.angle + "° · " + sim.sha256.slice(0, 12), x + size - 229, 37);
        if (shot) {
          const result = sim.still(ctx, { ...shot, closeup: id !== "head", angle: view.angle },
            x, header, size, renderer, camera);
          if (result.warning) {
            warnings.push(side + " · " + result.warning);
            ctx.fillStyle = "#763700";
            ctx.font = "bold 20px system-ui";
            ctx.fillText(result.warning, x + 16, header + 34);
          }
          camera = result.camera;
        } else {
          camera = sim.draw(ctx, takes[i], f, Number(simulated), x, header, size, { ...view, camera }, renderer);
        }
      }
      ctx.fillStyle = "#fff";
      ctx.fillRect(size - 1, 0, 2, canvas.height);
      sharedCamera = camera;
      record = { project, physics: shot ? null : simulated, lighting: lightingSnapshot(), mode: id, ...view,
        shot: shot ? { ...shot, angle: view.angle } : null, frame: shot ? null : f, warnings,
        sources: sims.map((sim, i) => ({ side: i ? "copy" : "original", sha256: sim.sha256,
          hidden: hidden[i], report: simulated ? takes[i].report : undefined })) };
      message.textContent = warnings.join("　") || (shot ? "同机位 · 静置姿态 · " + label :
        state + " · 60 帧/秒 · " + label + " / " + slider.max);
      canvas.hidden = false;
    } finally {
      renderer.setDrawingBufferSize(original.x, original.y, ratio);
    }
  }

  function seek(f) {
    slider.value = f;
    frame.value = String(f);
    if (!frame.value) frame.value = "-1";
    if (items?.[f].angle != null) angle.value = items[f].angle;
    draw();
  }

  function updateContacts() {
    contacts(physics.checked ? takes.map(t => t.report) : [], seek, labels);
  }

  function update() {
    const id = mode.value;
    items = stills[id]?.[1];
    ui("MotionTools").hidden = !!items;
    if (items) restoreParts();
    region.hidden = !library[id];
    takes = items ? [] : sims.map(sim => sim.simulate(id));
    const choices = items ? items.map(s => s.label) : scenarios[id][2];
    frame.replaceChildren();
    for (const [key, label] of Object.entries(choices)) frame.add(new Option(items ? label : label + " · F" + key, key));
    if (!items) frame.add(new Option("自选帧", "-1", false, false));
    slider.max = items ? items.length - 1 : scenarios[id][1];
    angle.value = items ? 0 : library[id]?.angle ?? 135;
    updateContacts();
    seek(Number(library[id] ? frame.options[1].value : frame.value));
  }

  try {
    for (const link of links) {
      const sim = await loadSimulation(link.url, lighting, abort.signal);
      if (abort.signal.aborted) { sim.dispose(); return; }
      sims.push(sim);
    }
    visibility = createVisibility(sims.map(sim => sim.tracker));
    picking(false);
    const options = { signal: abort.signal };
    physics.addEventListener("change", () => { updateContacts(); draw(); }, options);
    hide.addEventListener("click", () => picking(hide.getAttribute("aria-pressed") !== "true"), options);
    ui("Restore").addEventListener("click", () => { restoreParts(); draw(); }, options);
    canvas.addEventListener("click", event => {
      if (items || hide.getAttribute("aria-pressed") !== "true") return;
      const hit = panelPoint(event, canvas.getBoundingClientRect(), size, header);
      if (!hit) return;
      hint.textContent = visibility.hide(hit.side, sharedCamera, hit.pointer);
      draw();
    }, options);
    mode.replaceChildren();
    for (const [key, [label]] of Object.entries(stills)) mode.add(new Option(label, key));
    if (sims.every(s => s.hasLibrary)) addMotionOptions(mode);
    for (const [key, [label]] of Object.entries(dynamicsActions)) mode.add(new Option(label, key));
    if (library[initial] && !sims.every(s => s.hasLibrary)) {
      throw new Error("未载入动作库，无法对照" + library[initial].label + "。请检查本地动作文件。");
    }
    mode.value = Array.from(mode.options).some(o => o.value === initial) ? initial : "head";
    angle.replaceChildren();
    for (const n of [0, 45, 90, 135, 180, -135, -90, -45]) angle.add(new Option("机位 " + n + "°", n));
    mode.onchange = update;
    frame.onchange = () => seek(frame.value === "-1" ? Number(slider.value) : Number(frame.value));
    slider.oninput = () => seek(Number(slider.value));
    region.value = "";
    region.onchange = angle.onchange = draw;
    const name = () => [project, record.mode, record.shot?.label || "F" + record.frame, record.angle].join("-");
    ui("Save").onclick = () => download(canvas.toDataURL(), name() + ".png");
    ui("Json").onclick = () => download(URL.createObjectURL(new Blob([JSON.stringify(record, null, 2)],
      { type: "application/json" })), name() + ".json");
    update();
    controls.forEach(el => { el.disabled = false; });
  } catch (err) {
    if (!abort.signal.aborted) message.textContent = "无法生成对照 · " + err.message;
  }
}
