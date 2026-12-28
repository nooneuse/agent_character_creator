// SPDX-License-Identifier: Apache-2.0
import { createLights, lightingSnapshot } from "/preview_lighting.js";
import * as THREE from "three";

const categories = { legs: "双腿合计", leftLeg: "左腿", rightLeg: "右腿", hips: "髋骨", skirt: "裙摆物理链", other: "其他骨骼" };
const colors = ["#334465", "#137ed4", "#16bfbb", "#ffd25c", "#ee4859"];
const ramp = colors.map(hex => new THREE.Color(hex));
const percent = n => n > 0 && n < 0.0005 ? "<0.1%" : (100 * n).toFixed(1) + "%";
const boneName = (bones, id) => bones[id].name + " · #" + id;
const byId = id => document.getElementById(id);

function boneColor(id) {
  return id === undefined ? "#b2bacb" : "hsl(" + (id * 137.508 % 360) + ",70%,51%)";
}

function tint(target, weights, bones, mode) {
  let value = 0, dominant;
  for (const [id, w] of Object.entries(weights)) {
    const category = bones[id].category;
    if (mode === "dominant") {
      if (w > value) { dominant = Number(id); value = w; }
    } else if (category === mode || mode === "bone:" + id ||
               (mode === "legs" && (category === "leftLeg" || category === "rightLeg"))) {
      value += w;
    }
  }
  if (mode === "dominant") return target.set(boneColor(dominant));
  const f = Math.min(1, value) * (ramp.length - 1);
  const i = Math.min(ramp.length - 2, Math.floor(f));
  return target.copy(ramp[i]).lerp(ramp[i + 1], f - i);
}

function legend(ctx, bones, scope, mode) {
  ctx.font = "21px system-ui";
  ctx.fillStyle = "#334465";
  if (mode === "dominant") {
    ctx.fillText("按平均权重列出前六根骨骼 · 顶点按最大单骨权重着色", 22, 82);
    scope.bones.slice(0, 6).forEach(({ node }, i) => {
      const x = 22 + (i % 3) * 374, y = 100 + Math.floor(i / 3) * 28;
      ctx.fillStyle = boneColor(node);
      ctx.fillRect(x, y, 20, 20);
      ctx.fillStyle = "#334465";
      ctx.fillText(boneName(bones, node), x + 27, y + 18, 330);
    });
    return 164;
  }
  const gradient = ctx.createLinearGradient(25, 0, 725, 0);
  colors.forEach((color, i) => gradient.addColorStop(i / 4, color));
  ctx.fillStyle = gradient;
  ctx.fillRect(25, 62, 700, 16);
  ctx.fillStyle = "#334465";
  for (let i = 0; i < 5; i++) ctx.fillText(i * 25 + "%", 25 + i * 168, 104);
  ctx.fillText("圆圈标记峰值投影，可能被遮挡", 770, 83);
  return 120;
}

// Render the export's bind geometry, never the animated or optimized preview skeleton.
function draw(renderer, data, scope, mode, title, peak) {
  const canvas = byId("skCanvas");
  const n = 576;
  canvas.width = 2 * n;
  canvas.height = 2 * n + (mode === "dominant" ? 164 : 120);
  const ctx = canvas.getContext("2d");
  ctx.fillStyle = "#f3f5fa";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.fillStyle = "#172440";
  ctx.font = "600 25px system-ui";
  ctx.fillText(title, 22, 40, canvas.width - 44);
  const { bones } = data.report;
  const top = legend(ctx, bones, scope, mode);
  const stage = new THREE.Scene();
  const { key } = createLights(stage, "weights");
  const direction = key.position.clone();
  const material = new THREE.MeshLambertMaterial({ vertexColors: true, side: THREE.DoubleSide });
  const bounds = new THREE.Box3();
  const color = new THREE.Color();
  const size = renderer.getSize(new THREE.Vector2()), ratio = renderer.getPixelRatio();
  try {
    for (const part of data.geometry) {
      if (scope.node !== undefined && part.node !== scope.node) continue;
      const geo = new THREE.BufferGeometry();
      stage.add(new THREE.Mesh(geo, material));
      geo.setAttribute("position", new THREE.Float32BufferAttribute(part.points.flat(), 3));
      geo.setIndex(part.indices);
      geo.computeVertexNormals();
      geo.computeBoundingBox();
      bounds.union(geo.boundingBox);
      const values = new Float32Array(part.points.length * 3);
      part.influences.forEach((w, i) => tint(color, w, bones, mode).toArray(values, 3 * i));
      geo.setAttribute("color", new THREE.BufferAttribute(values, 3));
    }
    const center = bounds.getCenter(new THREE.Vector3());
    const radius = Math.max(...bounds.getSize(new THREE.Vector3()).toArray(), 0.001) * 0.58;
    const camera = new THREE.OrthographicCamera(-radius, radius, radius, -radius, 0.0001, radius * 10);
    renderer.setDrawingBufferSize(n, n, 1);
    const views = [["正面", 0, 1], ["背面", 0, -1], ["左侧", 1, 0], ["右侧", -1, 0]];
    views.forEach(([label, x, z], i) => {
      const left = i % 2 * n, y = top + Math.floor(i / 2) * n;
      camera.position.set(x, 0, z).multiplyScalar(radius * 4).add(center);
      camera.lookAt(center);
      key.position.copy(direction).applyAxisAngle(camera.up, Math.atan2(x, z));
      renderer.render(stage, camera);
      ctx.drawImage(renderer.domElement, left + 2, y + 2, n - 4, n - 4);
      ctx.fillStyle = stage.background.r < 0.15 ? "#ffffff" : "#34466a";
      ctx.font = "600 23px system-ui";
      ctx.fillText(label, left + 15, y + 32);
      if (peak?.location) {
        const p = new THREE.Vector3(...peak.location.position).project(camera);
        ctx.beginPath();
        ctx.arc(left + n / 2 + p.x * (n - 4) / 2, y + n / 2 - p.y * (n - 4) / 2, 10, 0, 2 * Math.PI);
        ctx.lineWidth = 6;
        ctx.strokeStyle = "#10213c";
        ctx.stroke();
        ctx.lineWidth = 3;
        ctx.strokeStyle = "white";
        ctx.stroke();
      }
    });
  } finally {
    renderer.setDrawingBufferSize(size.x, size.y, ratio);
    for (const item of stage.children) item.geometry?.dispose();
    material.dispose();
  }
}

function row(body, cells) {
  const tr = body.insertRow();
  for (const text of cells) tr.insertCell().textContent = text;
  return tr;
}

function save(blob, name) {
  const link = document.createElement("a");
  link.download = name;
  link.href = URL.createObjectURL(blob);
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
}

export function createSkirtInspection(renderer, getProject) {
  const dialog = byId("skirtDialog"), open = byId("skInspect"), content = byId("skContent");
  const extra = byId("skExtra"), mode = byId("skMode"), status = byId("skStatus");
  const agent = byId("skAgent"), bundle = byId("skBundle"), text = byId("skText");
  const png = byId("skPng"), json = byId("skJson"), canvas = byId("skCanvas");
  let session, data, selected, view;

  function invalidate() {
    view = null;
    agent.disabled = png.disabled = true;
    status.textContent = "";
    bundle.hidden = true;
  }

  function refresh() {
    invalidate();
    const { parts, total, bones } = data.report;
    const scope = parts.find(p => p.node === selected) || total;
    const name = scope === total ? "全部 " + parts.length + " 件" : scope.name + " · #" + scope.node;
    byId("skScope").textContent = name + "  /  " + scope.vertices.toLocaleString() + " 顶点";
    byId("skAll").disabled = scope === total;
    const stats = byId("skStats");
    stats.replaceChildren();
    for (const [key, label] of Object.entries(categories)) {
      const s = scope.categories[key];
      row(stats, [label, percent(s.mean), percent(s.peak), s.count.toLocaleString()]);
    }
    for (const tr of byId("skParts").rows) tr.classList.toggle("selected", Number(tr.dataset.node) === selected);
    const key = mode.value;
    const peak = key.startsWith("bone:") ? scope.bones.find(b => "bone:" + b.node === key) : scope.categories[key];
    const label = mode.selectedOptions[0].text;
    const loc = peak?.location;
    byId("skPeak").textContent = key === "dominant" ? "单骨主导色在三角面内插值，精确数值请切换到对应骨骼。" :
      loc ? label + " · 峰值 " + percent(peak.peak) + " · 节点 #" + loc.node + " / 图元 " + loc.primitive +
        " / 顶点 " + loc.vertex + " · XYZ (" + loc.position.map(v => v.toFixed(4)).join(", ") + ") m" :
        "当前范围没有来自「" + label + "」的权重。";
    try {
      canvas.hidden = true;
      draw(renderer, data, scope, key, session.id + "   /   " + label + "   /   " + name, peak);
      canvas.hidden = false;
      view = { mode: key, isolated_node: selected, lighting: lightingSnapshot("weights") };
      agent.disabled = png.disabled = false;
    } catch (err) {
      status.textContent = "热力图生成失败：" + err.message;
    }
  }

  function populate() {
    const { report, candidates } = data;
    const { parts, regions, bones, warnings, source, sha256 } = report;
    byId("skSource").textContent = session.id + " · rev " + session.revision + " · " + source + " · " + sha256.slice(0, 10);
    const automatic = new Set(parts.filter(p => p.tagged || p.influenced).map(p => p.node));
    extra.replaceChildren(new Option("仅自动范围", ""));
    for (const p of candidates) {
      if (!automatic.has(p.node)) extra.add(new Option("#" + p.node + " " + p.name + " · " + (p.group || "未分组"), p.node));
    }
    extra.value = report.extra_node ?? "";
    extra.disabled = extra.length === 1;
    json.disabled = false;
    const locked = parts.filter(hipsOnly);
    const note = locked.length ? locked.length + " 件只跟随髋骨。腰饰可能需要固定，可筛选分件复核。" : "";
    byId("skNotes").textContent = [...warnings, note].join(" ");
    if (!parts.length) return;
    content.hidden = false;
    mode.replaceChildren();
    for (const [key, label] of Object.entries(categories)) mode.add(new Option(label, key));
    mode.add(new Option("主导骨骼分色", "dominant"));
    const group = document.createElement("optgroup");
    group.label = "按单根骨骼查看";
    for (const bone of report.total.bones) group.append(new Option(boneName(bones, bone.node), "bone:" + bone.node));
    mode.append(group);
    const bands = byId("skBands");
    bands.replaceChildren();
    regions.forEach((band, i) => row(bands, [["下段", "中段", "上段"][i], ...["hips", "skirt", "legs", "other"]
      .map(k => band.vertices ? percent(band.categories[k].mean) : "—")]));
    selected = report.extra_node;
    byId("skFilter").value = "all";
    showRows();
    refresh();
  }

  function hipsOnly(part) {
    return part.bones.length === 1 && !part.unweighted && part.categories.hips.count > 0;
  }

  function showRows() {
    const filter = byId("skFilter").value;
    const parts = data.report.parts.filter(p => filter === "all" || (filter === "hips" && hipsOnly(p)) ||
      (filter === "legs" && p.categories.legs.count) || (filter === "missing" && p.tagged && !p.influenced));
    byId("skCount").textContent = "分件 · " + parts.length;
    const list = byId("skParts");
    list.replaceChildren();
    for (const p of [...parts].sort((a, b) => b.categories.legs.peak - a.categories.legs.peak || b.vertices - a.vertices)) {
      const c = p.categories;
      const tr = row(list, ["", percent(c.hips.mean), percent(c.skirt.mean), percent(c.legs.peak)]);
      const button = document.createElement("button");
      button.textContent = "#" + p.node + " " + p.name;
      button.title = (p.group || "未分组") + " · " + p.vertices + " 顶点";
      tr.cells[0].append(button);
      tr.dataset.node = p.node;
      tr.onclick = () => { selected = p.node; refresh(); };
    }
    list.parentElement.scrollTop = 0;
  }

  byId("skFilter").onchange = () => {
    selected = null;
    showRows();
    refresh();
  };

  async function request(fields) {
    const res = await fetch("/api/projects/" + encodeURIComponent(session.id) + "/rig/skirt-weights", {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ expected_revision: session.revision, preview_source: session.previewSource, node: extra.value ? Number(extra.value) : null, ...fields }),
    });
    const out = await res.json();
    if (!res.ok) throw new Error(out.error || "请刷新项目后再试。");
    return out;
  }

  async function load() {
    const active = session;
    invalidate();
    data = null;
    content.hidden = extra.disabled = json.disabled = true;
    status.textContent = "正在读取 VRM 的蒙皮和物理链…";
    byId("skNotes").textContent = "";
    try {
      const out = await request({});
      if (session !== active) return;
      status.textContent = "";
      data = out;
      populate();
    } catch (err) {
      if (session === active) {
        status.textContent = err.message;
        extra.disabled = false;
      }
    }
  }

  open.onclick = () => {
    session = getProject();
    extra.replaceChildren();
    byId("skSource").textContent = "";
    byId("skFilter").value = "all";
    dialog.showModal();
    load();
  };
  extra.onchange = load;
  dialog.addEventListener("lightingchange", () => { if (data && !content.hidden) refresh(); });
  mode.onchange = refresh;
  byId("skAll").onclick = () => { selected = null; refresh(); };
  json.onclick = () => save(new Blob([JSON.stringify({ ...data.report, view }, null, 2)], { type: "application/json" }),
    session.id + "-skirt-weights.json");
  png.onclick = () => {
    const name = session.id + "-skirt-" + mode.value.replace(":", "-") + ".png";
    canvas.toBlob(blob => save(blob, name));
  };
  agent.onclick = async () => {
    const captured = view;
    agent.disabled = true;
    status.textContent = "正在核对 VRM 并保存报告…";
    try {
      const out = await request({ png: canvas.toDataURL(), sha256: data.report.sha256, view });
      if (captured !== view) return;
      status.textContent = "已保存本次检查图和报告。";
      const base = location.origin + "/api/projects/" + encodeURIComponent(session.id) + "/files/" + out.directory;
      text.value = out.agent_instruction + "\n本机报告 " + base + "/report.json\n本机热力图 " + base + "/weights.png";
      bundle.hidden = false;
    } catch (err) {
      if (captured === view) status.textContent = err.message;
    } finally {
      if (captured === view) agent.disabled = false;
    }
  };
  byId("skCopy").onclick = async () => {
    try {
      await navigator.clipboard.writeText(text.value);
      status.textContent = "已复制。";
    } catch { text.select(); }
  };
  dialog.onclose = () => {
    if (dialog.open) return;
    session = data = view = null;
    byId("skParts").replaceChildren();
    canvas.width = canvas.height = 1;
  };
  return {
    setSource(url) {
      open.disabled = !url;
      if (dialog.open) dialog.close();
    },
  };
}
