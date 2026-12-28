// SPDX-License-Identifier: Apache-2.0
import { lightingSnapshot } from "/preview_lighting.js";
import * as THREE from "three";
import { createAttachmentPanel } from "./attachment_panel.js";
import { loadSimulation } from "./skirt_simulation.js";
import { library, addMotionOptions } from "./motion_library.js";
import { FPS, scenarios, sheetFrames, deformationActions } from "./skirt_motion.js";

const el = id => document.getElementById("sd" + id);
const selected = select => select.selectedOptions[0].text;
const mm = value => value === null ? "—" : value.toFixed(2) + " mm";

function button(label, onClick) {
  const control = document.createElement("button");
  control.textContent = label;
  control.className = "ghost-btn small-btn";
  control.onclick = onClick;
  return control;
}

export function createSkirtDynamics(renderer, lighting, getProject) {
  const dialog = el("Dialog"), status = el("Status"), action = el("Action"), angle = el("Angle");
  const chain = el("Chain"), overlay = el("Overlay"), slider = el("Range"), play = el("Play");
  const sheet = el("Sheet"), bundle = el("Bundle"), result = el("Result");
  let url, session, sim, take, raf, generation = 0, following = false;
  let heat = false, local = null;
  const panel = createAttachmentPanel({
    canvas: el("Canvas"), seek,
    refresh() { stop(); invalidate(); render(); },
    pick(physics, pointer) {
      stop();
      return sim.pick(take, Number(slider.value), physics, renderView(), pointer);
    },
  });
  function showPanel(active, strain = false) {
    heat = strain;
    el("Strain").setAttribute("aria-pressed", heat);
    el("StrainGuide").hidden = el("StrainPanel").hidden = !heat;
    el("Pitch").hidden = !heat && !active;
    el("Region").hidden = heat || active || !library[action.value];
    overlay.parentElement.hidden = heat;
    el("Canvas").setAttribute("aria-label", heat ? "同帧对照，左侧正常材质，右侧拉伸热力图" : "同帧对照，左侧物理关，右侧物理开");
    for (const opt of action.options) {
      opt.hidden = !library[opt.value] && !active && Object.hasOwn(deformationActions, opt.value) !== heat;
    }
    stop();
    following = active;
    el("Contacts").setAttribute("aria-pressed", !active && !heat);
    el("Follow").setAttribute("aria-pressed", active);
    el("Guide").hidden = el("ContactPanel").hidden = active || heat;
    el("FollowGuide").hidden = el("Attachment").hidden = !active;
  }
  function setMode(active, strain = false, seam = false) {
    if (following === active && heat === strain) return;
    const wasHeat = heat;
    showPanel(active, strain);
    if (!seam) {
      if (wasHeat !== heat) angle.value = heat ? "0" : library[action.value]?.angle ?? "135";
      if (!active || wasHeat) el("Tilt").value = "0";
      local?.dispose();
      local = null;
    }
    panel.local(seam);
    if (action.selectedOptions[0].hidden) {
      action.value = heat ? "grasp" : "walk";
      if (heat) focusForAction();
      run();
      return;
    }
    if (heat) {
      focusForAction();
      analyze();
    }
    panel.activate(active ? take : null);
    invalidate();
    render();
  }
  el("Contacts").onclick = () => setMode(false);
  el("Follow").onclick = () => setMode(true);
  el("Strain").onclick = () => setMode(false, true);
  el("Seam").onclick = () => {
    panel.seam();
    setMode(true, false, true);
  };

  el("Gap").onclick = () => {
    const pair = local.report.seam.peak;
    panel.seam(pair);
    setMode(true, false, true);
    seek(pair.frame);
  };

  addMotionOptions(action);
  for (const [id, [label]] of Object.entries(scenarios)) {
    if (!library[id]) action.add(new Option(label, id));
  }

  function view() {
    return { lighting: lightingSnapshot(), angle: Number(angle.value), region: el("Region").hidden ? "" : el("Region").value,
      chain: chain.value ? Number(chain.value) : null,
      tilt: heat || following ? Number(el("Tilt").value) : 0,
      overlay: !heat && overlay.checked, frames: sheetFrames(action.value, Number(slider.value), sheet.selectedIndex) };
  }

  function renderView() {
    const tracking = following ? panel.setup() : null;
    return { ...view(), local: heat || tracking?.zoom === 0 ? local : null,
      zoom: Number(el("Zoom").value), marker: heat && local && el("Marker").checked, tracking };
  }

  // The live preview yields its renderer only while this dialog is open.
  function draw(canvas, exportSheet) {
    const config = renderView();
    const size = 512, header = 60;
    const frames = exportSheet ? config.frames : [Number(slider.value)];
    const cols = exportSheet ? frames.length : 2;
    canvas.width = size * cols;
    canvas.height = (size + header) * (exportSheet ? 2 : 1);
    const ctx = canvas.getContext("2d");
    ctx.fillStyle = "#f2f4fa";
    ctx.fillRect(0, 0, canvas.width, canvas.height);
    const original = renderer.getSize(new THREE.Vector2()), ratio = renderer.getPixelRatio();
    try {
      renderer.setDrawingBufferSize(size, size, 1);
      for (const physics of [0, 1]) {
        for (const [index, frame] of frames.entries()) {
          const x = size * (exportSheet ? index : physics);
          const y = exportSheet ? physics * (size + header) : 0;
          config.heat = heat && !!physics && !!local;
          sim.draw(ctx, take, frame, heat ? 0 : physics, x, y + header, size, config, renderer);
          ctx.font = "600 21px system-ui";
          ctx.fillStyle = physics ? "#087765" : "#505675";
          const caption = heat ? (physics ? (local ? "伸长率" : "无数据") : "原材质") : physics ? "物理开" : "物理关";
          ctx.fillText(caption, x + 16, y + 38);
          ctx.fillStyle = "#303856";
          ctx.font = "19px system-ui";
          const title = (exportSheet ? selected(action) + " · " : "") + selected(angle) +
            (config.region ? " · " + selected(el("Region")) : "");
          const label = scenarios[action.value][2][frame] || "";
          const metric = following ? panel.value(physics, frame) : heat && local ?
            selected(el("Side")) + " >50% · " + local.report.frames[frame].above + " 边" : "";
          ctx.fillText(title + "   F" + frame + " " + label, x + 105, y + 38, metric ? 220 : size - 117);
          if (metric) {
            ctx.fillStyle = "#565e75";
            ctx.font = "17px system-ui";
            ctx.fillText(metric, x + 338, y + 38, 166);
          }
          ctx.strokeStyle = "#ffffff";
          ctx.strokeRect(x, y, size, size + header);
        }
      }
    } finally {
      renderer.setDrawingBufferSize(original.x, original.y, ratio);
    }
  }

  function render() {
    const f = Number(slider.value);
    draw(el("Canvas"), false);
    if (following) panel.update(f);
    if (heat && local) showStrain(f);
    el("Time").textContent = "F" + f + " / " + slider.max + " · " + (f / FPS).toFixed(2) + " s";
    const hits = [];
    take.report.chains.forEach((c, i) => {
      const hit = c.hitFrames.includes(f);
      el("Rows").rows[i].classList.toggle("hit", hit);
      if (hit) hits.push(c.name);
    });
    el("Live").textContent = "F" + f + " 接触 · " + (hits.join("、") || "未记录到接触");
    for (const b of el("Keys").children) b.classList.toggle("active", Number(b.value) === f);
  }

  function invalidate() {
    generation++;
    result.hidden = true;
    bundle.disabled = el("Png").disabled = following && !panel.valid() || heat && !local;
    status.textContent = "";
  }

  function stop() {
    cancelAnimationFrame(raf);
    raf = null;
    play.textContent = "循环播放";
  }

  function seek(f) {
    stop();
    if (sheet.selectedIndex) invalidate();
    slider.value = f;
    render();
  }

  function focusChain() {
    invalidate();
    const { chains, colliders } = take.report;
    const selectedChain = chains.find(c => c.id === view().chain);
    const scope = selectedChain ? [selectedChain] : chains;
    const centers = new Set(scope.flatMap(c => c.joints.map(j => j.center || "无")));
    const refs = new Set(scope.flatMap(c => c.pairs.map(p => p.bone)));
    const detail = ["中心 " + ([...centers].join("、") || "—"), "引用 " + ([...refs].join("、") || "无")];
    if (colliders.some(c => !["sphere", "capsule"].includes(c.type))) detail.push("叠加仅显示球体与胶囊体");
    if (!chains.length) detail.push("未识别到 Skirt 开头的链，仍可对照网格");
    else if (scope.some(c => !c.joints.length || (c.pairs.length && c.minMm === null))) {
      detail.push("部分链未取得运行时采样");
    }
    if (selectedChain?.closestJoint) {
      detail.push("最近 " + selectedChain.closestJoint + " → " + colliders[selectedChain.closestCollider].bone);
    }
    el("Detail").textContent = detail.join(" · ");
    for (const [i, c] of chains.entries()) {
      el("Rows").rows[i].classList.toggle("active", c === selectedChain);
    }
    render();
  }

  function analyze() {
    local?.dispose();
    local = null;
    el("Numbers").hidden = true;
    try {
      local = sim.strain(take, { side: el("Side").value, focus: el("Focus").value, minMm: Number(el("Min").value) });
    } catch (err) {
      el("Issue").textContent = err.message;
      return;
    }
    const { radiusMm, parts, frames, missing, seam } = local.report;
    el("PairCount").textContent = seam.count === null ? "同位点过多，请手工测量接缝。" :
      seam.count ? "跨图元同位点 " + seam.count + " 对" : "采样区内没有跨图元同位点。";
    el("Gap").hidden = !seam.peak;
    if (seam.peak) el("Gap").textContent = "最大间距 " + mm(seam.peak.gapMm) + " · F" + seam.peak.frame + " ↗";
    el("Issue").textContent = missing.length ? "缺少指骨，部分动作可能不完整 · " + missing.join("、") : "";
    el("Scope").textContent = (take.report.motion ? "静置姿态" : "物理关 F0") + " 选区半径 " + radiusMm.toFixed(1) + " mm · " + parts.length +
      " 个图元。曲线为伸长超过 50% 的边数，点击跳帧。读数用于定位，需目视判断。";
    const peak = value => frames.reduce((best, f, i) => value(f) > value(frames[best]) ? i : best, 0);
    const many = peak(f => f.above), high = peak(f => f.worst?.ratio ?? 0);
    el("Peaks").replaceChildren(
      button("边数峰值 " + frames[many].above + " · F" + many, () => seek(many)),
      button("最大伸长 · F" + high, () => seek(high)));
    el("Numbers").hidden = false;
  }

  function showStrain(f) {
    const { frames, parts } = local.report;
    const { count, above, worst } = frames[f];
    el("Count").textContent = above + " / " + count + " 边";
    el("Max").textContent = worst ? (Math.max(0, worst.ratio-1)*100).toFixed(1) + "%" : "—";
    el("Worst").textContent = worst ? parts.find(p => p.id === worst.id).name + " · " + worst.id +
      " · 顶点 " + worst.a + " ↔ " + worst.b + " · " + worst.restMm.toFixed(2) + " → " + mm(worst.currentMm) : "无有效边";
    const plot = el("Plot"), ctx = plot.getContext("2d"), w = plot.width, h = plot.height;
    const max = Math.max(1, ...frames.map(row => row.above));
    ctx.fillStyle = "#f5f6fb";
    ctx.fillRect(0, 0, w, h);
    ctx.lineWidth = 4;
    ctx.strokeStyle = "#6a58d9";
    ctx.beginPath();
    frames.forEach((row, i) => ctx.lineTo(i*w/(frames.length-1), h-6-(h-12)*row.above/max));
    ctx.stroke();
    ctx.fillStyle = "#292957";
    ctx.fillRect(f*w/(frames.length-1)-2, 0, 4, h);
  }
  el("Plot").onclick = e => seek(Math.round(e.offsetX / el("Plot").clientWidth * take.report.end));
  for (const id of ["Side", "Focus", "Min"]) el(id).onchange = () => {
    stop(); analyze(); invalidate(); render();
  };
  for (const id of ["Zoom", "Tilt", "Marker"]) el(id).onchange = () => {
    stop(); invalidate(); render();
  };

  function run() {
    stop();
    invalidate();
    el("Region").hidden = heat || following || !library[action.value];
    const [, end, keys] = scenarios[action.value];
    take = sim.simulate(action.value);
    if (heat) analyze();
    else if (!following) { local?.dispose(); local = null; }
    panel.activate(following ? take : null);
    slider.max = end;
    slider.value = Object.keys(keys)[1];
    el("Keys").replaceChildren(...Object.entries(keys).map(([f, label]) => {
      const b = button(label + " · F" + f, () => seek(f));
      b.value = f;
      return b;
    }));
    const previous = chain.value;
    chain.replaceChildren(new Option("全部裙链", ""));
    el("Rows").replaceChildren();
    for (const c of take.report.chains) {
      chain.add(new Option(c.name, c.id));
      const row = el("Rows").insertRow();
      row.insertCell().textContent = c.name;
      row.insertCell().textContent = c.minMm === null ? "—" : c.hitFrames.length;
      row.insertCell().textContent = mm(c.minMm);
      const cell = row.insertCell();
      if (c.closestFrame !== null) {
        cell.append(button("F" + c.closestFrame, () => {
          chain.value = c.id;
          overlay.checked = true;
          stop();
          slider.value = c.closestFrame;
          focusChain();
        }));
      }
    }
    chain.value = previous || "";
    focusChain();
  }

  function close() {
    session?.abort.abort();
    stop();
    following = heat = false;
    local?.dispose();
    local = null;
    panel.local(false);
    panel.load(null);
    el("Modes").hidden = true;
    sim?.dispose();
    sim = session = take = null;
    invalidate();
    el("Body").hidden = true;
  }

  el("Open").onclick = () => open();
  async function open(initial) {
    close();
    const active = session = { ...getProject(), abort: new AbortController() };
    dialog.showModal();
    status.textContent = "正在载入独立的 VRM 副本并计算两组姿态…";
    el("Source").textContent = active.id + " · rev " + active.revision;
    try {
      const loaded = await loadSimulation(url, lighting, active.abort.signal);
      if (session !== active) { loaded.dispose(); return; }
      sim = loaded;
      panel.load(sim.tracker);
      el("Source").textContent += " · SHA-256 " + sim.sha256.slice(0, 12);
      chain.value = "";
      for (const opt of action.options) opt.disabled = !!library[opt.value] && !sim.hasLibrary;
      el("Region").value = "";
      if (initial && sim.hasLibrary) action.value = initial;
      if (Object.hasOwn(deformationActions, action.value) || action.selectedOptions[0].disabled) action.value = "walk";
      if (library[action.value]) angle.value = String(library[action.value].angle);
      el("Tilt").value = "0";
      showPanel(false);
      run();
      el("Body").hidden = el("Modes").hidden = false;
    } catch (err) {
      if (active === session) status.textContent = err.message;
    }
  }
  dialog.addEventListener("lightingchange", () => {
    if (!take || el("Body").hidden) return;
    invalidate();
    render();
  });
  dialog.onclose = () => { if (!dialog.open) close(); };
  function focusForAction() {
    const id = action.value;
    if (["wave", "waveHigh", "reach"].includes(id)) el("Side").value = "right";
    el("Focus").value = library[id] || id === "raise" ? "shoulder" : id === "wrist" ? "wrist" : "palm";
  }
  action.onchange = () => {
    if (library[action.value] && !following && !heat) angle.value = String(library[action.value].angle);
    if (heat) focusForAction();
    try { run(); }
    catch (err) { el("Modes").hidden = el("Body").hidden = true; status.textContent = err.message; }
  };
  el("Region").onchange = angle.onchange = overlay.onchange = chain.onchange = focusChain;
  sheet.onchange = invalidate;
  el("Prev").onclick = () => seek(Number(slider.value) - 1);
  el("Next").onclick = () => seek(Number(slider.value) + 1);
  slider.oninput = () => seek(slider.value);
  play.onclick = () => {
    if (raf !== null) { stop(); return; }
    if (sheet.selectedIndex) invalidate();
    play.textContent = "暂停";
    let position = Number(slider.value), last = performance.now();
    function tick(now) {
      position = (position + Math.max(0, now - last) * FPS * Number(el("Speed").value) / 1000) % (take.report.end + 1);
      last = now;
      const next = Math.floor(position);
      if (next !== Number(slider.value)) {
        slider.value = next;
        render();
      }
      raf = requestAnimationFrame(tick);
    }
    raf = requestAnimationFrame(tick);
  };

  function snapshot() {
    stop();
    const canvas = document.createElement("canvas");
    draw(canvas, true);
    return canvas.toDataURL();
  }
  el("Png").onclick = () => {
    const link = document.createElement("a");
    link.download = session.id + (following ? "-attachment-" : heat ? "-strain-" : "-") + action.value + "-" + angle.value + ".png";
    link.href = snapshot();
    link.click();
  };
  bundle.onclick = async () => {
    const captured = generation;
    bundle.disabled = true;
    status.textContent = "正在保存对照图并核对源文件…";
    try {
      const base = "/api/projects/" + encodeURIComponent(session.id);
      const response = await fetch(base + "/rig/skirt-dynamics", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_revision: session.revision, preview_source: session.previewSource, report: { ...take.report, view: view(),
          strain: heat ? { ...local.report, zoom: Number(el("Zoom").value), marker: el("Marker").checked } : undefined,
          attachment: following ? { ...panel.report(), local: local && { side: local.report.side,
            focus: local.report.focus, zoom: Number(el("Zoom").value) } } : undefined },
          png: snapshot() }),
      });
      const out = await response.json();
      if (!response.ok) throw Error(out.error || "请重新载入 VRM。");
      if (captured !== generation) return;
      const path = location.origin + base + "/files/" + out.directory;
      el("Text").value = out.agent_instruction + "\n本机对照图 " + path + "/frames.png\n本机报告 " + path + "/report.json";
      result.hidden = false;
      status.textContent = "已保存对照图和检查报告。";
    } catch (err) {
      if (captured === generation) status.textContent = err.message;
    } finally {
      if (captured === generation) bundle.disabled = false;
    }
  };
  el("Copy").onclick = async () => {
    try { await navigator.clipboard.writeText(el("Text").value); status.textContent = "已复制。"; }
    catch { el("Text").select(); }
  };
  return {
    open,
    isOpen: () => dialog.open,
    setSource(source) {
      url = source;
      el("Open").disabled = !source;
      if (dialog.open) dialog.close();
    },
  };
}
