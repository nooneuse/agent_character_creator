// SPDX-License-Identifier: Apache-2.0
import { bindBodyReview } from "./body_review.js";
import { bindJointDiff } from "./joint_diff_view.js";
import { bindRigViews } from "./rig_views.js";
import { setupPin } from "./poses.js";
import { attachmentActions } from "./attachment_motion.js";
import { attachmentReview } from "./attachment_review.js";
import { lightingSnapshot } from "/preview_lighting.js";
import * as THREE from "three";
import { loadSimulation } from "./skirt_simulation.js";
import { dynamicsActions, deformationActions, scenarios, pairedChains, FPS } from "./skirt_motion.js";
import { library, addMotionOptions } from "./motion_library.js";
import { comparisonName, createVisibility, panelPoint, cropAt, focusAt } from "./regression_view.js";
import { motionUV } from "./motion_uv.js";
import { motionScreen } from "./motion_screen.js";
import { materialReview } from "./motion_material.js";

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

// One to three hash-checked previews with a shared camera.
export async function showRegression(renderer, lighting, links, initial, project, target, pinSession) {
  const pose = links[0].pose, triple = links.length === 3;
  const poseRange = ui("PoseRange");
  let loopShot = pose, loopBase = 0;
  ui("BodyOpen").hidden = ui("DiffOpen").hidden = ui("PoseBookOpen").hidden = ui("Mark").hidden = poseRange.hidden = true;
  ui("Loop").checked = !!pose;
  ui("LoopLabel").textContent = "循环参照段";
  ui("Loop").onchange = pause;
  ui("Dialog").classList.toggle("triple", triple);
  const dialog = ui("Dialog"), mode = ui("Mode"), angle = ui("Angle"), frame = ui("Frame");
  const region = ui("Region"), version = ui("View"), zoom = ui("Zoom"), ink = ui("Ink"), play = ui("Play");
  const single = links.length === 1;
  const focus = ui("Target");
  focus.hidden = !target;
  function clearFocus() {
    focus.setAttribute("aria-pressed", "false");
    focus.textContent = target ? "仅看 " + target.name : "";
  }
  clearFocus();
  const indices = links.map((_, i) => i);
  const sides = () => {
    if (single || items || version.value === "both") return indices;
    return [triple ? Number(version.value) : 1];
  };
  let crop = cropAt(1), animation = null;
  ui("Screen").hidden = ui("Screening").hidden = true;
  version.hidden = single;
  play.hidden = true;
  ink.setAttribute("aria-pressed", "false");
  zoom.value = "1";
  ui("Heading").textContent = single ? "动态轮廓 · 形变 · 材质" : "同帧对照";
  const slider = ui("Seek"), canvas = ui("Sheet"), message = ui("Message");
  const abort = new AbortController(), sims = [];
  const size = 680, header = 60;
  canvas.width = 2 * size;
  canvas.height = size + header;
  canvas.hidden = true;
  const ctx = canvas.getContext("2d");
  let screening, takes = [], record, items, visibility, sharedCamera;
  const physics = ui("Physics"), hide = ui("Hide"), hint = ui("Hint");
  ui("MotionTools").hidden = true;
  physics.checked = true;
  hint.textContent = "";
  function pause() {
    cancelAnimationFrame(animation);
    animation = null;
    play.textContent = "慢放 ½×";
  }
  pause();
  const names = links[0].attachmentNames || [];
  const accessory = ui("Accessory");
  let enabled = names.length > 0 || !!attachmentActions[initial];
  const labels = links.map((l, i) => l.label || (i ? "副本" : "原件"));
  const review = attachmentReview({ ui, sims, names, labels, signal:abort.signal, pause, redraw:draw,
    jump(f,point) {
      pause();
      if (point) {
        region.value = "";
        resetCrop();
      }
      seek(f);
      if (point) {
        // A tail below the floor can lie outside the initial image. Project
        // into a fresh camera crop without clamping it to the original frame.
        const below = point[1] < 0;
        const p = new THREE.Vector3(...point);
        if (below) p.y *= .5;
        p.project(sharedCamera);
        crop = { zoom: below ? 2 : 4, x:p.x, y:p.y };
        zoom.value = String(crop.zoom);
        draw();
      }
    } });
  const uv = motionUV({ ui, size, header, labels, sims, pause, redraw: draw, signal: abort.signal,
    focus(projectPoint) {
      region.value = "";
      resetCrop();
      draw();
      const p = projectPoint(sharedCamera);
      crop = cropAt(4, p.x, p.y);
      zoom.value = "4";
      draw();
    },
  });
  const material = materialReview({ uv, ui, size, header, labels, signal: abort.signal, redraw: draw, pick: picking,
    snapshot() {
      pause();
      return { current: currentShot(), panels: sides() };
    },
    jump(shot) {
      pause();
      if (mode.value !== shot.mode) {
        mode.value = shot.mode;
        update();
      }
      region.value = shot.region;
      angle.value = shot.angle;
      ui("Tilt").value = shot.tilt;
      crop = shot.crop;
      zoom.value = crop.zoom;
      seek(shot.frame);
    },
    capture(shot, side, cache) {
      // Keep just one extra clip in memory. Restore the shared renderer before yielding.
      if (cache.mode !== shot.mode) {
        cache.mode = shot.mode;
        cache.takes = shot.mode === mode.value ? takes : sims.map(sim => sim.simulate(shot.mode));
      }
      const original = renderer.getSize(new THREE.Vector2()), ratio = renderer.getPixelRatio();
      const offscreen = element("canvas");
      offscreen.width = offscreen.height = size;
      const target = offscreen.getContext("2d", { willReadFrequently: true });
      const simulated = Number(physics.checked);
      const { camera } = sims[0].frameCamera(cache.takes[0], shot.frame, simulated, shot);
      function render(surface) {
        target.clearRect(0, 0, size, size);
        sims[side].draw(target, cache.takes[side], shot.frame, simulated, 0, 0, size,
          { ...shot, camera, surface }, renderer);
        return target.getImageData(0, 0, size, size);
      }
      try {
        renderer.setDrawingBufferSize(size, size, 1);
        const parts = render("part"), base = render("base");
        return { base, parts, canvas: offscreen };
      } finally {
        renderer.setDrawingBufferSize(original.x, original.y, ratio);
      }
    },
  });

  function currentShot() {
    return { mode: mode.value, frame: Number(slider.value), angle: Number(angle.value),
      tilt: Number(ui("Tilt").value), region: region.value, crop };
  }

  function picking(enabled) {
    material.stopProbe();
    hide.setAttribute("aria-pressed", String(enabled));
    canvas.style.cursor = enabled || uv.active() ? "crosshair" : "";
    hint.textContent = items ? "" : enabled ?
      (single ? "只点外层遮挡件。" : "仅同名且唯一的组件会同步隐藏。") :
      screening?.active() ? "标记可透视遮挡。换机位或关闭标记，复查实际轮廓。" :
      "点画面放大居中，拖动平移。剪影只看外轮廓。";
  }
  function restoreParts() {
    material.clear();
    visibility?.restore();
    clearFocus();
    picking(false);
  }
  const controls = [focus, mode, angle, region, frame, slider, play, version, zoom, ink, ui("Surface"), ui("Reset"), ui("Save"), ui("Json")];
  controls.forEach(el => { el.disabled = true; });
  version.replaceChildren(new Option("并排对照", "both"));
  if (triple) labels.forEach((label, i) => version.add(new Option("只看" + label, i)));
  else if (!single) version.add(new Option("只看" + labels[1], "copy"));
  ui("Title").textContent = [project, single ? "" : labels.join("与"),
    pose ? "参照 F" + pose.start + "–" + pose.end : "", links[0].warning].filter(Boolean).join(" · ");
  ui("Save").textContent = single ? "导出画面" : "导出对照图";
  ui("Stats").replaceChildren();
  message.textContent = "正在读取模型…";
  dialog.addEventListener("lightingchange", () => {
    if (!canvas.hidden) draw();
  }, { signal: abort.signal });
  dialog.showModal();
  ui("Close").onclick = () => dialog.close();
  dialog.onclose = () => {
    pause();
    abort.abort();
    material.toggle(false);
    restoreParts();
    ui("Light").disabled = false;
    ui("Tilt").hidden = true;
    visibility = sharedCamera = null;
    for (const sim of sims) sim.dispose();
    sims.length = takes.length = 0;
    for (const el of controls) el.onclick = el.onchange = el.oninput = null;
    ui("Stats").replaceChildren();
  };

  function draw() {
    const id = mode.value, f = Number(slider.value), view = { angle: Number(angle.value), region: region.hidden ? "" : region.value };
    if (!items && Number(ui("Tilt").value)) view.tilt = Number(ui("Tilt").value);
    ui("Tilt").hidden = !!items || (!material.active() && !view.tilt);
    const shot = items?.[f], label = shot?.label || "F" + f;
    const panels = sides();
    if (canvas.width !== size * panels.length) canvas.width = size * panels.length;
    canvas.classList.toggle("solo", panels.length === 1);
    canvas.classList.toggle("motion", !shot);
    canvas.classList.toggle("magnified", !shot && crop.zoom > 1);
    if (!shot) Object.assign(view, material.view(), { crop, silhouette: ink.getAttribute("aria-pressed") === "true",
      display: single ? "single" : version.value });
    const simulated = !shot && physics.checked;
    const state = simulated ? "物理开启" : "物理关闭";
    const detail = (view.region ? " · " + region.selectedOptions[0].text : "") +
      (view.silhouette ? " · 剪影" : "") + (view.crop?.zoom > 1 ? " · " + crop.zoom + "×" : "");
    const layer = view.surface ? " · " + ui("Layer").selectedOptions[0].text +
      (ui("Boost").checked && !ui("Boost").disabled ? "增强" : "") : "";
    ui("Light").disabled = !!view.silhouette || ["base", "part"].includes(view.surface);
    const original = renderer.getSize(new THREE.Vector2()), ratio = renderer.getPixelRatio();
    const warnings = [];
    const hidden = sims.map((_, i) => visibility.snapshot(i));
    let camera;
    try {
      renderer.setDrawingBufferSize(size, size, 1);
      // Keep the exact framing of the pair when the original is not painted.
      const base = loopShot?.mode === id ? loopBase : 0;
      if (!shot && panels[0] !== base) camera = sims[base].frameCamera(takes[base], f, Number(simulated), view).camera;
      for (const [slot, i] of panels.entries()) {
        const x = slot * size, side = labels[i], sim = sims[i];
        ctx.fillStyle = i ? "#e0f6ef" : "#eef0fc";
        ctx.fillRect(x, 0, size, header);
        ctx.fillStyle = i ? "#086855" : "#30376c";
        ctx.font = "bold 21px system-ui";
        const count = hidden[i].length;
        const caption = side + " · " + mode.selectedOptions[0].text + " · " + label;
        ctx.fillText(caption + detail + layer, x + 16, 37, size - 232);
        ctx.font = "16px system-ui";
        ctx.fillText(view.angle + "°" + (view.tilt ? "/" + view.tilt + "°" : "") + (shot ? "" : " · " + state) + (count ? " · 隐藏 " + count : ""),
          x + size - 195, 24, 184);
        ctx.font = "15px monospace";
        ctx.fillText("SHA " + sim.sha256.slice(0, 12), x + size - 195, 46);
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
      for (let i = 1; i < panels.length; i++) ctx.fillRect(i * size - 1, 0, 2, canvas.height);
      sharedCamera = camera;
      record = { project, physics: shot ? null : simulated, lighting: lightingSnapshot(), mode: id, ...view,
        shot: shot ? { ...shot, angle: view.angle } : null, frame: shot ? null : f, warnings,
        sources: sims.map((sim, i) => ({ side: triple ? ["history","original","copy"][i] : single ? "single" : i ? "copy" : "original",
          label: labels[i], displayed: panels.includes(i),
          sha256: sim.sha256, hidden: hidden[i], report: simulated ? takes[i].report : undefined })) };
      if (view.surface) {
        record.material = material.decorate(ctx, panels, currentShot());
        if (uv.active()) record.material.uv = uv.decorate(ctx, camera, panels, view.surface);
      }
      if (!shot) record.attachment = review.decorate(ctx, camera, f, size, header);
      if (screening) record.screenMarker = screening.decorate(ctx, camera, size, header, id, f, simulated, panels);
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
    const panels = sides();
    accessory.setAttribute("aria-pressed", String(enabled && !material.active()));
    review.update(!items && enabled && !material.active(), panels, takes, mode.value, physics.checked);
    contacts(!items && !enabled && physics.checked ? panels.map(i => takes[i].report) : [],
      f => { pause(); seek(f); }, panels.map(i => labels[i]));
  }

  function resetCrop() {
    crop = cropAt(1);
    zoom.value = "1";
  }

  function update() {
    pause();
    resetCrop();
    const id = mode.value;
    items = stills[id]?.[1];
    play.hidden = ui("MotionTools").hidden = !!items;
    poseRange.hidden = !loopShot || id !== loopShot.mode || loopShot.start === loopShot.end;
    if (items) {
      screening?.toggle(false);
      material.toggle(false);
      ui("Tilt").value = 0;
      restoreParts();
    } else picking(false);
    region.hidden = !!items;
    if (attachmentActions[id]) { screening?.toggle(false); enabled = true; picking(false); }
    takes = items ? [] : sims.map(sim => sim.simulate(id, enabled));
    const choices = items ? items.map(s => s.label) : scenarios[id][2];
    frame.replaceChildren();
    for (const [key, label] of Object.entries(choices)) frame.add(new Option(items ? label : label + " · F" + key, key));
    if (!items) frame.add(new Option("自选帧", "-1", false, false));
    slider.max = items ? items.length - 1 : scenarios[id][1];
    angle.value = items ? 0 : enabled && !target ? 135 : library[id]?.angle ?? 135;
    updateContacts();
    seek(Number(library[id] || attachmentActions[id] ? frame.options[1].value : frame.value));
  }

  try {
    for (const link of links) {
      const sim = await loadSimulation(link.url, lighting, abort.signal, !!pose);
      if (abort.signal.aborted) { sim.dispose(); return; }
      sims.push(sim);
    }
    visibility = createVisibility(sims.map(sim => sim.tracker));
    if (target) focus.onclick = () => {
      pause();
      const enable = focus.getAttribute("aria-pressed") !== "true";
      uv.toggle(false);
      restoreParts();
      if (enable && visibility.isolate(target.name)) {
        focus.setAttribute("aria-pressed", "true");
        focus.textContent = "恢复完整造型 · " + target.name;
      } else if (enable) {
        focus.textContent = "两侧无法唯一配对 · " + target.name;
      }
      draw();
    };
    picking(false);
    const options = { signal: abort.signal };
    if (!triple) screening = motionScreen({ ui, sims, signal: abort.signal, pause, draw,
      jump(hit, f) {
        pause();
        restoreParts();
        if (!single) version.value = "both";
        physics.checked = false;
        ink.setAttribute("aria-pressed", "false");
        ui("Tilt").value = 0;
        if (mode.value !== hit.action) {
          mode.value = hit.action;
          update();
        } else updateContacts();
        region.value = hit.region;
        angle.value = hit.angle;
        resetCrop();
        if (hit.region === "shoulders" || hit.kind === "drift" || hit.region === "") {
          const view = { region: hit.region, angle: hit.angle };
          const { camera } = sims[0].frameCamera(takes[0], f, 0, view);
          const { mesh } = sims[0].tracker.parts.find(p => p.id === hit.a.id);
          const p = mesh.getVertexPosition(hit.a.vertex, new THREE.Vector3()).applyMatrix4(mesh.matrixWorld).project(camera);
          crop = cropAt(4, p.x, p.y);
          zoom.value = "4";
        }
        seek(f);
      }
    });
    ui("Screen").addEventListener("click", () => {
      pause();
      if (!screening.active()) {
        enabled = false;
        material.toggle(false);
      }
      screening.toggle(!screening.active());
      picking(false);
      updateContacts();
      draw();
    }, options);
    accessory.addEventListener("click", () => {
      screening?.toggle(false);
      picking(false);
      pause();
      if (material.active()) {
        material.toggle(false);
        picking(false);
        enabled = true;
      } else enabled = !enabled;
      if (enabled && !takes[0].report.attachments) takes = sims.map(sim => sim.simulate(mode.value, true));
      updateContacts();
      draw();
    }, options);
    physics.addEventListener("change", () => { material.clear(); updateContacts(); draw(); }, options);
    ui("UV").addEventListener("click", () => {
      pause();
      uv.toggle(!uv.active(), sides());
      picking(false);
      draw();
    }, options);
    hide.addEventListener("click", () => {
      uv.toggle(false);
      picking(hide.getAttribute("aria-pressed") !== "true");
      draw();
    }, options);
    ui("Restore").addEventListener("click", () => { restoreParts(); draw(); }, options);
    ui("Surface").onclick = () => {
      screening?.toggle(false);
      pause();
      material.toggle(!material.active());
      updateContacts();
      picking(false);
      ink.setAttribute("aria-pressed", "false");
      draw();
    };
    version.onchange = () => {
      if (uv.active()) uv.toggle(true, sides());
      material.clear();
      updateContacts();
      draw();
    };
    ink.onclick = () => {
      if (material.active()) { material.toggle(false); picking(false); updateContacts(); }
      ink.setAttribute("aria-pressed", String(ink.getAttribute("aria-pressed") !== "true"));
      draw();
    };
    zoom.onchange = () => { crop = cropAt(Number(zoom.value), crop.x, crop.y); draw(); };
    ui("Reset").onclick = () => { resetCrop(); picking(false); draw(); };
    play.onclick = () => {
      if (animation !== null) return pause();
      const start = performance.now();
      const range = !poseRange.hidden && ui("Loop").checked ? loopShot : {start:0, end:Number(slider.max)};
      const from = Number(slider.value);
      const offset = from >= range.start && from <= range.end ? from - range.start : 0;
      play.textContent = "暂停";
      const tick = now => {
        const steps = Math.floor(Math.max(0, now - start) * FPS / 2000);
        const f = range.start + (offset + steps) % (range.end - range.start + 1);
        if (f !== Number(slider.value)) seek(f);
        animation = requestAnimationFrame(tick);
      };
      animation = requestAnimationFrame(tick);
    };

    let drag, clickPoint;
    canvas.addEventListener("pointerdown", event => {
      if (items || !event.isPrimary || event.button !== 0) return;
      clickPoint = undefined;
      const rect = canvas.getBoundingClientRect();
      const hit = panelPoint(event, rect, size, header, sides());
      if (!hit) return;
      pause();
      canvas.setPointerCapture(event.pointerId);
      clickPoint = hit;
      drag = { id: event.pointerId, x: event.clientX, y: event.clientY, scale: 2 * sides().length / rect.width / crop.zoom,
        crop };
    }, options);
    canvas.addEventListener("pointermove", event => {
      if (drag?.id !== event.pointerId) return;
      const dx = event.clientX - drag.x, dy = event.clientY - drag.y;
      if (clickPoint && Math.hypot(dx, dy) < 4) return;
      clickPoint = null;
      if (drag.crop.zoom === 1) return;
      crop = cropAt(drag.crop.zoom, drag.crop.x - dx * drag.scale, drag.crop.y + dy * drag.scale);
      draw();
    }, options);
    canvas.addEventListener("lostpointercapture", () => { drag = null; }, options);
    canvas.addEventListener("click", event => {
      if (items) return;
      // Pointer coordinates preserve subpixels that click events may round away.
      const hit = clickPoint === undefined ? panelPoint(event, canvas.getBoundingClientRect(), size, header, sides()) : clickPoint;
      clickPoint = undefined;
      if (!hit) return;
      pause();
      if (hide.getAttribute("aria-pressed") === "true") {
        material.clear();
        // Background screening yields between poses. Pick against the displayed frame.
        if (screening?.active()) sims.forEach((s,i) => s.restore(takes[i].frames[Number(physics.checked)][Number(slider.value)]));
        hint.textContent = visibility.hide(hit.side, sharedCamera, hit.pointer);
      } else if (uv.active()) {
        uv.locate(hit, sharedCamera, ui("Layer").value);
      } else if (material.probing()) {
        material.sample(hit.pointer);
      } else {
        crop = focusAt(crop, hit.pointer);
        zoom.value = String(crop.zoom);
      }
      draw();
    }, options);
    mode.replaceChildren();
    if (!single) {
      for (const [key, [label]] of Object.entries(stills)) mode.add(new Option(label, key));
    }
    const hasLibrary = sims.every(s => s.hasLibrary);
    material.setupShots(hasLibrary);
    const group = element("optgroup");
    group.label = "附件动态";
    for (const [key,[label]] of Object.entries(attachmentActions)) group.append(new Option(label,key));
    mode.append(group);
    if (hasLibrary) addMotionOptions(mode);
    for (const [key, [label]] of Object.entries(dynamicsActions)) mode.add(new Option(label, key));
    for (const id of ["raise", "grasp", "wrist"]) mode.add(new Option(deformationActions[id][0], id));
    if ((!single || pose) && library[initial] && !hasLibrary) {
      throw new Error("未载入动作库，无法对照" + library[initial].label + "。请检查本地动作文件。");
    }
    const fallback = single ? "walk" : "head";
    mode.value = Array.from(mode.options).some(o => o.value === initial) ? initial : fallback;
    angle.replaceChildren();
    for (const n of [0, 45, 55, 75, 90, 116, 135, 180, -135, -116, -90, -75, -55, -45]) angle.add(new Option("机位 " + n + "°", n));
    mode.onchange = update;
    frame.onchange = () => { pause(); seek(frame.value === "-1" ? Number(slider.value) : Number(frame.value)); };
    slider.oninput = () => { pause(); seek(Number(slider.value)); };
    region.value = "";
    region.onchange = angle.onchange = () => { resetCrop(); draw(); };
    ui("Save").onclick = () => { pause(); download(canvas.toDataURL(), comparisonName(record) + ".png"); };
    ui("Json").onclick = () => {
      pause();
      download(URL.createObjectURL(new Blob([JSON.stringify({ ...record, screening: screening?.report() }, null, 2)],
        { type: "application/json" })), comparisonName(record) + ".json");
    };
    if (pose && (mode.value !== pose.mode || pose.end > scenarios[mode.value][1]))
      throw Error("动作或帧段无法复现，请重新定位。");
    update();
    const select = (menu, value, label) => {
      if (![...menu.options].some(o => o.value === String(value))) menu.add(new Option(label + value + "°", value));
      menu.value = value;
    };
    if (pose) {
      select(angle, pose.angle, "机位 ");
      select(ui("Tilt"), pose.tilt, "俯仰 ");
      region.value = pose.region;
      physics.checked = pose.physics;
      crop = {...pose.crop};
      zoom.value = crop.zoom;
      updateContacts();
      seek(pose.frame);
    }
    const navigation = {ui,renderer,signal:abort.signal,download,
      prepare() {
        pause();
        screening?.toggle(false);
        material.toggle(false);
        enabled = false;
        if (!single) version.value = "both";
        restoreParts();
        updateContacts();
        draw();
      },
      jump({shot,layer,base=0}) {
        loopBase = base;
        loopShot = shot;
        ui("Loop").checked = true;
        ui("LoopLabel").textContent = "循环 F"+shot.start+"–"+shot.end;
        ui("Boost").checked = false;
        mode.value = shot.mode;
        physics.checked = shot.physics;
        select(ui("Tilt"), shot.tilt, "俯仰 ");
        ink.setAttribute("aria-pressed",String(layer==="ink"));
        update();
        region.value = shot.region;
        select(angle, shot.angle, "机位 ");
        crop = {...shot.crop};
        zoom.value = crop.zoom;
        seek(shot.frame);
        if (["clay","base"].includes(layer)) {
          material.toggle(true);
          ui("Layer").value = layer;
          ui("Layer").dispatchEvent(new Event("change"));
        }
      }
    };
    bindBodyReview({...navigation,sims,labels,project:links[0].poseSession || pinSession,
      currentShot:()=>items ? null : {...currentShot(),physics:physics.checked,
        layer:record?.silhouette?"ink":["base","clay"].includes(record?.surface)?record.surface:"studio"}});
    if (single) bindRigViews({...navigation,sim:sims[0]});
    else bindJointDiff({...navigation,sims,links,labels,currentShot});
    setupPin(pinSession, () => {
      pause();
      if (record.silhouette || record.surface || record.sources[0].hidden.length)
        throw Error("请恢复完整造型与原材质再指定参照。");
      return {sha:record.sources[0].sha256, shot:{...currentShot(), physics:physics.checked}};
    }, abort.signal);
    if (target && target.mode === mode.value && !items) {
      region.value = target.region;
      angle.value = target.angle;
      seek(target.frame);
    }
    controls.forEach(el => { el.disabled = false; });
  } catch (err) {
    if (!abort.signal.aborted) message.textContent = "无法生成对照 · " + err.message;
  }
}
