// SPDX-License-Identifier: Apache-2.0
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { createLights, lightingSnapshot } from "./preview_lighting.js";
import { presets } from "./lighting_settings.js";

const el = id => document.getElementById("sc" + id);
const marks = ["唯一对应", "未对应", "绕序相反", "重合等歧义", "法线变化"];
const colors = ["#abb3c5", "#f44360", "#f8ce39", "#a56bf6", "#ff7829"];
const stride = 9, faceSize = stride * 3;
const hint = "拖动旋转 · 滚轮缩放 · 点击模型选件 · 双击定位细节";

function download(blob, filename) {
  const link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = filename;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 10000);
}

function summary(report, select) {
  const { source: a, split: b, matched, alignment, angle, unknown_corners } = report;
  const pair = key => a[key] + " / " + b[key];
  el("Stats").replaceChildren();
  for (const [name, value] of [
    ["原件 / 拆件", pair("count")], ["唯一对应", matched], ["未对应", pair("unmatched")],
    ...(a.thin_unmatched || b.thin_unmatched ? [["其中极薄或退化", pair("thin_unmatched")]] : []),
    ["绕序相反", pair("flipped")], ["重合等歧义", pair("ambiguous")],
    ["其中同向重复余量", pair("duplicate_surplus")],
    ["法线变化 ≥ " + angle + "°", matched * 3 > unknown_corners ? b.changed : "—"],
  ]) {
    const row = document.createElement("div"), count = document.createElement("b");
    count.textContent = value;
    row.append(name, count);
    el("Stats").append(row);
  }
  const weak = alignment.uncertain || matched < Math.max(a.count, b.count) / 2;
  const modified = report.modified?.map(k => k === "source" ? "原件" : "拆件").join("、");
  el("Caution").classList.toggle("warn", weak || !!modified);
  el("Caution").textContent = (modified ? modified + "与登记版本不同，使用本地文件。 " : "") +
    (weak ? "对齐或对应不足，数字仅供定位。 " : "") +
    (alignment.yaw || Math.abs(alignment.scale - 1) > 1e-5 ?
      "拆件对齐旋转 " + alignment.yaw + "°，缩放 ×" + alignment.scale.toPrecision(4) + "。 " : "") +
    "仅比较唯一对应面的角法线。" + (unknown_corners ? unknown_corners + " 个角无法判断。" : "");
  el("Part").replaceChildren(new Option("全部 · " + b.parts.length + " 件", ""));
  b.parts.forEach((part, i) => el("Part").add(new Option(part.name, i)));
  el("Targets").replaceChildren();
  const targets = b.parts.map((part, i) => ({ i, n: part.changed + part.unmatched + part.flipped }));
  if (targets.some(t => t.n)) {
    const label = document.createElement("small");
    label.textContent = "差异较多 · 点击定位";
    el("Targets").append(label);
  }
  for (const { i, n } of targets.filter(t => t.n).sort((x, y) => y.n - x.n).slice(0, 4)) {
    const btn = document.createElement("button"), name = document.createElement("span");
    name.textContent = b.parts[i].name;
    btn.append(name, n + " 面");
    btn.title = "定位 " + name.textContent + " · 未对应、反向或法线变化";
    btn.onclick = () => select(i, true);
    el("Targets").append(btn);
  }
}

function comparisonView(report, binary, yaw) {
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
  const stage = el("Stage"), parts = report.split.parts;
  const renderer = new THREE.WebGLRenderer({ antialias: true });
  const canvas = renderer.domElement;
  stage.append(canvas);
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.setScissorTest(true);
  const camera = new THREE.OrthographicCamera(-1, 1, 1, -1, .001, 100);
  camera.position.z = 3;
  const controls = new OrbitControls(camera, canvas);
  const gray = new THREE.MeshStandardMaterial({ color: 0xc3c5cf, side: THREE.DoubleSide });
  const ink = new THREE.MeshBasicMaterial({ color: 0x171933, side: THREE.DoubleSide });
  const paint = new THREE.MeshLambertMaterial({ vertexColors: true, side: THREE.DoubleSide });
  const views = [report.source, report.split].map(({ count }, side) => {
    const data = new Float32Array(bytes.buffer, side * report.source.count * faceSize * 4, count * faceSize);
    const scene = new THREE.Scene(), lights = createLights(scene, "groups", { gray: true });
    const geometry = new THREE.BufferGeometry(), buffer = new THREE.InterleavedBuffer(data, stride);
    geometry.setAttribute("position", new THREE.InterleavedBufferAttribute(buffer, 3, 0));
    geometry.setAttribute("normal", new THREE.InterleavedBufferAttribute(buffer, 3, 3));
    geometry.setAttribute("color", new THREE.BufferAttribute(new Float32Array(count * 9), 3));
    // Reuse one index buffer for repeated selections of scattered source faces.
    if (!side) geometry.setIndex(new THREE.BufferAttribute(new Uint32Array(count * 3), 1));
    const mesh = new THREE.Mesh(geometry, gray);
    mesh.rotation.y = THREE.MathUtils.degToRad(yaw);
    scene.add(mesh);
    mesh.updateMatrixWorld();
    return { scene, mesh, geometry, data, lights };
  });
  let mode = "shade", selected = null, isolated = false;
  function draw() {
    const w = stage.clientWidth / 2, h = stage.clientHeight;
    if (!w || !h) return;
    camera.right = w / h;
    camera.left = -camera.right;
    camera.updateProjectionMatrix();
    views.forEach(({ scene, lights }, i) => {
      const settings = mode !== "shade" ? presets.original : presets[el("Light").value] || lightingSnapshot("groups");
      const { exposure, background } = lights.update(false, settings);
      scene.background.set(mode === "outline" ? 0xf2f3fa : background);
      renderer.toneMappingExposure = exposure;
      renderer.setViewport(i*w, 0, w, h);
      renderer.setScissor(i*w, 0, w, h);
      renderer.render(scene, camera);
    });
  }
  function setMode(next) {
    mode = next;
    for (const btn of el("Modes").children) {
      btn.classList.toggle("active", btn.dataset.mode === mode);
      btn.setAttribute("aria-pressed", btn.dataset.mode === mode);
    }
    el("Light").disabled = mode !== "shade";
    el("Legend").replaceChildren();
    if (mode === "diff") {
      marks.slice(1).forEach((label, i) => {
        const mark = document.createElement("b");
        mark.style.setProperty("--dot", colors[i+1]);
        mark.textContent = label + (i === 3 ? " ≥ " + report.angle + "°（右）" : "");
        el("Legend").append(mark);
      });
    } else {
      el("Legend").textContent = { shade: "同光照、同材质 · 保留各自的角法线", outline: "同机位剪影 · 检查外轮廓与孔洞",
        parts: "右侧按独立网格着色 · 点击查看零件名称" }[mode];
    }
    views.forEach(({ mesh, geometry, data }, side) => {
      mesh.material = mode === "outline" ? ink : mode === "diff" || (side && mode === "parts") ? paint : gray;
      if (mesh.material !== paint) return;
      const attr = geometry.attributes.color, color = new THREE.Color();
      let part = 0;
      for (let f = 0; f < data.length / faceSize; f++) {
        if (mode === "parts") {
          if (parts[part+1]?.start === f) part++;
          color.setHSL((part * .618) % 1, .68, .53);
        } else {
          const index = f * faceSize;
          color.set(colors[side && data[index+7] >= report.angle ? 4 : data[index+6]]);
        }
        color.multiplyScalar(1.55);
        for (let j = 0; j < 3; j++) color.toArray(attr.array, f*9 + j*3);
      }
      attr.needsUpdate = true;
    });
    draw();
  }
  function focus(part) {
    const box = new THREE.Box3(), p = new THREE.Vector3();
    for (const { mesh, geometry } of part ? [views[1]] : views) {
      const pos = geometry.attributes.position;
      for (let i = (part?.start || 0)*3, end = part ? i + part.count*3 : pos.count; i < end; i++)
        box.expandByPoint(p.fromBufferAttribute(pos, i).applyMatrix4(mesh.matrixWorld));
    }
    const size = box.getSize(p);
    box.getCenter(controls.target);
    camera.position.copy(controls.target).z += 3;
    camera.zoom = 1.8 / Math.max(size.y, size.x * 2 * stage.clientHeight / stage.clientWidth, .005);
    controls.update();
    draw();
  }
  function select(i, zoom = false) {
    const part = parts[i];
    selected = part || null;
    el("Part").value = part ? String(i) : "";
    el("Isolate").disabled = el("Focus").disabled = !part;
    isolated = !!part && isolated;
    el("Isolate").textContent = isolated ? "显示全部" : "仅看此件";
    el("Hit").textContent = hint;
    const source = views[0].geometry, index = source.index;
    let count = 0;
    if (isolated) {
      for (let j = part.start; j < part.start + part.count; j++) {
        const orig = views[1].data[j * faceSize + 8];
        if (orig >= 0) index.array.set([orig*3, orig*3+1, orig*3+2], 3 * count++);
      }
      views[1].geometry.setDrawRange(part.start*3, part.count*3);
    } else {
      count = report.source.count;
      for (let j = 0; j < index.count; j++) index.array[j] = j;
      views[1].geometry.setDrawRange(0, Infinity);
    }
    index.needsUpdate = true;
    source.setDrawRange(0, count*3);
    el("Detail").textContent = part ? part.count + " 面 · 未对应 " + part.unmatched + " · 反向 " + part.flipped +
      " · 歧义 " + part.ambiguous + " · 法线变化 " + part.changed + " · 背向角 " + part.normals.opposed +
      (isolated ? "。左侧仅显示唯一对应的 " + count + " 面。" : "") : "选择零件聚焦，检查局部着色与边界。";
    if (zoom) focus(part);
    else draw();
  }
  let start, target;
  canvas.addEventListener("pointerdown", e => { target = null; start = [e.clientX, e.clientY]; });
  canvas.addEventListener("pointerup", e => {
    if (!start || Math.hypot(e.clientX-start[0], e.clientY-start[1]) > 4) return;
    const rect = canvas.getBoundingClientRect(), x = (e.clientX-rect.left)*2/rect.width;
    const side = x >= 1 ? 1 : 0, { mesh, geometry, data } = views[side];
    const ray = new THREE.Raycaster();
    ray.setFromCamera({ x: (x-side)*2-1, y: 1-(e.clientY-rect.top)*2/rect.height }, camera);
    const hit = ray.intersectObject(mesh)[0];
    if (!hit) return;
    const face = geometry.index ? geometry.index.getX(hit.faceIndex*3)/3 : hit.faceIndex;
    const k = face * faceSize, angle = data[k+7], other = side ? face : data[k+8];
    const id = parts.findIndex(p => p.start <= other && other < p.start + p.count);
    if (id >= 0 && parts[id] !== selected) select(id);
    el("Hit").textContent = (parts[id]?.name || "原件") + " · " + marks[data[k+6]] +
      (angle >= 0 ? " · 最大角法线差 " + angle.toFixed(1) + "°" : "");
    target = hit.point;
  });
  canvas.ondblclick = () => {
    if (!target) return;
    camera.position.add(target.clone().sub(controls.target));
    controls.target.copy(target);
    camera.zoom *= 2;
    controls.update();
    draw();
  };
  const observer = new ResizeObserver(() => {
    renderer.setSize(stage.clientWidth, stage.clientHeight, false);
    draw();
  });
  observer.observe(stage);
  controls.addEventListener("change", draw);
  summary(report, select);
  el("Modes").onclick = e => { if (e.target.dataset.mode) setMode(e.target.dataset.mode); };
  el("Part").onchange = e => select(e.target.value, true);
  el("Focus").onclick = () => focus(selected);
  el("Isolate").onclick = () => { isolated = !isolated; select(el("Part").value, true); };
  el("Reset").onclick = () => select("", true);
  el("Light").onchange = draw;
  select("", true);
  setMode(mode);
  return {
    save(filename) {
      draw();
      const out = document.createElement("canvas"), ctx = out.getContext("2d");
      out.width = canvas.width;
      out.height = canvas.height + (mode === "diff" ? 84 : 48);
      ctx.fillStyle = "#202435";
      ctx.fillRect(0, 0, out.width, out.height);
      ctx.drawImage(canvas, 0, 48);
      ctx.fillStyle = "#fff";
      ctx.font = "16px sans-serif";
      ctx.fillText("定稿 · " + report.slot + " · rev " + report.revision, 14, 30, out.width/2-20);
      ctx.fillText("拆件 · " + el("Modes").querySelector(".active").textContent +
        (isolated ? " · " + selected.name + "（仅对应面）" : ""), out.width/2 + 14, 30, out.width/2-20);
      if (mode === "diff") {
        ctx.font = "14px sans-serif";
        marks.slice(1).forEach((label, i) => {
          ctx.fillStyle = colors[i+1];
          ctx.fillText("● " + label + (i === 3 ? " ≥ " + report.angle + "°" : ""),
            i*out.width/4 + 8, out.height-12, out.width/4-12);
        });
      }
      out.toBlob(blob => download(blob, filename));
    },
    dispose() {
      observer.disconnect();
      controls.dispose();
      for (const v of views) v.geometry.dispose();
      for (const m of [paint, ink, gray]) m.dispose();
      renderer.dispose();
      canvas.remove();
      el("Targets").replaceChildren();
      for (const id of ["Modes", "Part", "Focus", "Isolate", "Reset", "Light", "Save", "Json"])
        el(id).onclick = el(id).onchange = null;
    },
  };
}

export function setupSegmentComparison(getRevision, getYaw) {
  const button = document.getElementById("grpCompare"), dialog = el("Dialog");
  let projectId, view, request;
  function clear() {
    request?.abort();
    view?.dispose();
    view = null;
    el("Body").hidden = el("Save").disabled = el("Json").disabled = true;
    el("Source").textContent = "";
  }
  function close() {
    clear();
    dialog.close();
  }
  async function load() {
    clear();
    const role = el("Role").value, revision = getRevision();
    request = new AbortController();
    const { signal } = request;
    el("Status").textContent = "正在本地读取原件和拆件，核对三角面与角法线…";
    try {
      const response = await fetch("/api/projects/" + encodeURIComponent(projectId) + "/parts/compare", {
        method: "POST", headers: { "Content-Type": "application/json" }, signal,
        body: JSON.stringify({ role, expected_revision: revision }),
      });
      const { views, ...report } = await response.json();
      if (signal.aborted) return;
      if (!response.ok) throw new Error(report.error || "无法读取模型");
      if (revision !== getRevision() || revision !== report.revision) throw new Error("项目已变化，请重新打开对照。");
      el("Status").textContent = "";
      el("Body").hidden = false;
      el("Source").textContent = report.slot + " · rev " + revision;
      view = comparisonView(report, atob(views), getYaw());
      el("Save").disabled = el("Json").disabled = false;
      const name = report.slot + "-split-r" + revision;
      el("Save").onclick = () => view.save(name + ".png");
      el("Json").onclick = () => download(new Blob([JSON.stringify(report, null, 2)], { type: "application/json" }), name + ".json");
    } catch (error) {
      if (!signal.aborted) {
        clear();
        el("Status").textContent = error.message;
      }
    }
  }
  button.onclick = () => { dialog.showModal(); load(); };
  el("Role").onchange = load;
  el("Close").onclick = close;
  dialog.onclose = () => { if (!dialog.open) clear(); };
  return { close, update(id, selected, files) {
    if (id !== projectId || dialog.open) close();
    projectId = id;
    const roles = ["head", "body"].filter(role => selected[role] && files["parts_" + role + "_glb"]);
    button.hidden = !roles.length;
    const previous = el("Role").value;
    el("Role").replaceChildren(...roles.map(role => new Option(role === "head" ? "头部" : "身体", role)));
    if (roles.includes(previous)) el("Role").value = previous;
  } };
}
