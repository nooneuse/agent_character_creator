// SPDX-License-Identifier: Apache-2.0
import * as THREE from "three";
import { loadSimulation } from "./skirt_simulation.js";
import { FPS, scenarios, sheetFrames } from "./skirt_motion.js";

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
  let url, session, sim, take, raf, generation = 0;
  for (const [id, [label]] of Object.entries(scenarios)) action.add(new Option(label, id));

  function view() {
    return { angle: Number(angle.value), chain: chain.value ? Number(chain.value) : null,
      overlay: overlay.checked, frames: sheetFrames(action.value, Number(slider.value), sheet.selectedIndex) };
  }

  // The live preview yields its renderer only while this dialog is open.
  function draw(canvas, exportSheet) {
    const config = view();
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
          sim.draw(ctx, take, frame, physics, x, y + header, size, config, renderer);
          ctx.font = "600 21px system-ui";
          ctx.fillStyle = physics ? "#087765" : "#505675";
          ctx.fillText(physics ? "物理开" : "物理关", x + 16, y + 38);
          ctx.fillStyle = "#303856";
          ctx.font = "19px system-ui";
          const title = exportSheet ? selected(action) + " · " + selected(angle) : selected(angle);
          const label = scenarios[action.value][2][frame] || "";
          ctx.fillText(title + "   F" + frame + " " + label, x + 105, y + 38, size - 117);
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
    bundle.disabled = false;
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

  function run() {
    stop();
    invalidate();
    const [, end, keys] = scenarios[action.value];
    take = sim.simulate(action.value);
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
    sim?.dispose();
    sim = session = take = null;
    invalidate();
    el("Body").hidden = true;
  }

  el("Open").onclick = async () => {
    close();
    const active = session = { ...getProject(), abort: new AbortController() };
    dialog.showModal();
    status.textContent = "正在载入独立的 VRM 副本并计算两组姿态…";
    el("Source").textContent = active.id + " · rev " + active.revision;
    try {
      const loaded = await loadSimulation(url, lighting, active.abort.signal);
      if (session !== active) { loaded.dispose(); return; }
      sim = loaded;
      el("Source").textContent += " · SHA-256 " + sim.sha256.slice(0, 12);
      chain.value = "";
      run();
      el("Body").hidden = false;
    } catch (err) {
      if (active === session) status.textContent = err.message;
    }
  };
  dialog.onclose = () => { if (!dialog.open) close(); };
  action.onchange = () => {
    try { run(); }
    catch (err) { el("Body").hidden = true; status.textContent = err.message; }
  };
  angle.onchange = overlay.onchange = chain.onchange = focusChain;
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
    link.download = session.id + "-" + action.value + "-" + angle.value + ".png";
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
        body: JSON.stringify({ expected_revision: session.revision, report: { ...take.report, view: view() },
          png: snapshot() }),
      });
      const out = await response.json();
      if (!response.ok) throw Error(out.error || "请重新载入 VRM。");
      if (captured !== generation) return;
      const path = location.origin + base + "/files/" + out.directory;
      el("Text").value = out.agent_instruction + "\n本机对照图 " + path + "/frames.png\n本机报告 " + path + "/report.json";
      result.hidden = false;
      status.textContent = "已保存对照图和接触报告。";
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
    isOpen: () => dialog.open,
    setSource(source) {
      url = source;
      el("Open").disabled = !source;
      if (dialog.open) dialog.close();
    },
  };
}
