// SPDX-License-Identifier: Apache-2.0
import { createLights, lightingSnapshot } from "/preview_lighting.js";
import { createNeckInspection, drawNeck } from "./neck_inspection.js";
import * as THREE from "three";

// Camera azimuth follows the proportion viewport: +X is character left.
const front = ["正面", 0, 0], left = ["左侧", 90, 0], right = ["右侧", -90, 0], back = ["背面", 180, 0];
const views = {
  body: [
    left, front, right,
    ["左斜前肩肘", 35, 0, "upper"], back, ["右斜后肩肘", -145, 0, "upper"],
    ["左斜前髋膝足", 35, 0, "lower"], ["侧面胸腰髋", -90, 0, "trunk"], ["右斜后髋膝足", -145, 0, "lower"],
  ],
  face: [
    ["左斜面", 45, 0], front, ["右斜面", -45, 0],
    left, ["仰视", 0, -30], right,
    ["俯视", 0, 30], ["眼缘斜仰视", 16, -26, "eyes"], ["半身", 0, 0, "portrait"],
  ],
  hair: [
    left, front, right,
    ["左斜后全貌", 135, 15, "full"], [...back, "full"], ["右斜后全貌", -135, 15, "full"],
    ["左斜仰视", 50, -30], ["顶部", 0, 90], ["右斜仰视", -50, -30],
  ],
  neck: [
    left, front, right,
    ["左耳后", 125, -10], back, ["右耳后", -125, -10],
    ["左下颌", 65, -25], ["仰视", 0, -35], ["右下颌", -65, -25],
  ],
};
const hints = {
  body: "先看全身正侧背与两侧肩肘，再看胸腰、髋膝、腕手与踝足。记录静态已有的凹陷和遮挡，绑骨后换姿复查。",
  face: "观察仰视眼缘、嘴鼻阴影与半身观感。",
  hair: "对照原画检查发根、发尖和两侧轮廓。可切换灰模查看几何走向。",
  neck: "测量阶段 4 预览，后续修补可能未同步。测线只看竖直贴合。关掉测线，恢复完整造型，复查两侧后颈曲线和仰视遮挡。",
};

export function inspectionVariants(compare, current, saved) {
  const variants = [{ label: "当前", params: current }];
  if (compare === "base") {
    const base = Object.fromEntries(Object.keys(current).map(k => [k, k.includes("scale") ? 1 : 0]));
    variants.unshift({ label: "装配基准", params: base });
  } else if (compare === "saved") {
    const params = Object.fromEntries(Object.keys(current).map(k => [k, saved?.[k] ?? (k.includes("scale") ? 1 : 0)]));
    variants.unshift({ label: "已保存", params });
  }
  return variants;
}

function meshesOf(root) {
  const list = [];
  root.traverse(obj => { if (obj.isMesh) list.push(obj); });
  return list;
}

// Fit both variants before masking any meshes. Hiding hair must not reframe the skull.
function framing(models, area, metrics, pivot) {
  const focus = new THREE.Box3();
  const full = new THREE.Box3();
  if (area === "body") {
    const bodyBounds = new THREE.Box3();
    for (const { head, body } of models) {
      for (const part of [head, body]) part.updateMatrixWorld(true);
      bodyBounds.expandByObject(body, true);
      full.expandByObject(head, true);
    }
    full.union(bodyBounds);
    const size = full.getSize(new THREE.Vector3());
    const height = bodyBounds.getSize(new THREE.Vector3()).y;
    if (!(height > 0 && Number.isFinite(size.length()))) throw Error("预览中缺少有效身体网格。");
    // The four uncropped views look down X or Z. Keep a common scale
    // across variants, including outstretched hands and tall accessories.
    return { center: full.getCenter(new THREE.Vector3()), span: 1.08 * Math.max(size.x, size.y, size.z),
      height, bodyCenter: bodyBounds.getCenter(new THREE.Vector3()) };
  }
  let height = 0;
  for (const { head } of models) {
    head.updateMatrixWorld(true);
    const skull = new THREE.Box3();
    for (const obj of meshesOf(head)) {
      if (obj.userData.acc_texture_group === "head") skull.expandByObject(obj, true);
    }
    const all = new THREE.Box3().setFromObject(head, true);
    const h = metrics?.head_height_m * head.scale.y || (skull.isEmpty() ? all : skull).getSize(new THREE.Vector3()).y;
    if (!(h > 0) || all.isEmpty()) throw new Error("预览中缺少有效头部网格。");
    height = Math.max(height, h);
    full.union(all);
    const center = (skull.isEmpty() ? all : skull).getCenter(new THREE.Vector3());
    if (Number.isFinite(metrics?.chin_z_m)) {
      const chin = head.localToWorld(new THREE.Vector3(0, metrics.chin_z_m - pivot[1], 0));
      center.y = chin.y + h * (area === "neck" ? -0.02 : 0.46);
    } else if (area === "neck") {
      center.y = head.position.y;
    }
    if (area === "hair") center.y += 0.12 * h;
    focus.expandByPoint(center);
  }
  const size = full.getSize(new THREE.Vector3());
  const span = height * { neck: 1.13, face: 1.29, hair: 2.12 }[area] + focus.getSize(new THREE.Vector3()).length();
  return { center: focus.getCenter(new THREE.Vector3()), span, height,
    fullCenter: full.getCenter(new THREE.Vector3()), fullSpan: 1.08 * size.length() };
}

function cameraFor([, yaw, elevation, mode], frame, settings) {
  const { height, center } = frame;
  const detail = frame.bodyCenter && mode;
  const span = (detail ? height * (mode === "trunk" ? .66 : .76) :
    mode === "full" ? frame.fullSpan : mode === "portrait" ? 4.6 * height :
    mode === "eyes" ? 0.72 * frame.span : frame.span) / settings.zoom;
  const half = span / 2;
  const camera = new THREE.OrthographicCamera(-half, half, half, -half, 0.001, 40 * height + span * 4);
  const target = (mode === "full" ? frame.fullCenter : center).clone();
  if (detail) {
    target.copy(frame.bodyCenter);
    target.y += height * { upper: .16, lower: -.16, trunk: .19 }[mode];
  }
  if (mode === "portrait") target.y -= 1.42 * height;
  const direction = new THREE.Vector3().setFromSphericalCoords(
    1, THREE.MathUtils.degToRad(90 - elevation), THREE.MathUtils.degToRad(yaw),
  );
  if (elevation === 90) camera.up.set(0, 0, -1);
  camera.position.copy(target).addScaledVector(direction, 15 * height + span);
  camera.lookAt(target);
  camera.translateX(settings.x * frame.span);
  camera.translateY(settings.y * frame.span + (mode === "eyes" ? 0.16 * height : 0));
  return camera;
}

const tile = 512, row = tile + 42;
function drawSheet(ctx, preview, settings, state, neck) {
  const { renderer, scene, headGroup, bodyGroup, transformPreview } = preview;
  const { area, variants, hidden, gray } = settings;
  const stage = new THREE.Scene();
  stage.environment = scene.environment;
  const lights = createLights(stage, "assembly", { gray, background: area === "neck" ? 0x246477 : 0xcbd0de });
  const models = variants.map(({ params }) => {
    const head = headGroup.clone(), body = bodyGroup.clone();
    transformPreview(body, head, state.pivot_three, params);
    return { head, body };
  });
  if (area === "neck") settings.neck = neck.inspect(models, state, settings);
  const frame = framing(models, area, state.metrics, state.pivot_three);
  const cameras = views[area].map(view => cameraFor(view, frame, settings));
  if (area === "body") settings.framing = cameras.map(camera => ({
    position: camera.position.toArray(), rotation: camera.quaternion.toArray(), span: camera.right-camera.left,
  }));
  const columns = variants.length === 2 ? 2 : 3;
  ctx.canvas.width = columns * variants.length * tile;
  ctx.canvas.height = Math.ceil(cameras.length / columns) * row;
  ctx.fillStyle = "#f4f5fb";
  ctx.fillRect(0, 0, ctx.canvas.width, ctx.canvas.height);
  ctx.font = "600 22px system-ui";
  ctx.fillStyle = "#343956";
  const size = renderer.getSize(new THREE.Vector2());
  const ratio = renderer.getPixelRatio();
  const exposure = renderer.toneMappingExposure;
  if (gray) stage.overrideMaterial = new THREE.MeshStandardMaterial({
    color: 0x80899d, roughness: 0.85, side: THREE.DoubleSide,
  });
  // Capture synchronously on the existing WebGL context and restore it before the next frame.
  try {
    renderer.toneMappingExposure = lights.update().exposure;
    renderer.setDrawingBufferSize(tile, tile, 1);
    models.forEach(({ head, body }, index) => {
      const parts = [...meshesOf(head), ...meshesOf(body)];
      for (const item of hidden) parts[item.index].visible = false;
      stage.add(head, body);
      cameras.forEach((camera, i) => {
        const x = (i % columns * variants.length + index) * tile;
        const y = Math.floor(i / columns) * row;
        renderer.render(stage, camera);
        ctx.drawImage(renderer.domElement, x + 2, y + 42, tile - 4, tile - 4);
        if (settings.neck) drawNeck(ctx, camera, settings.neck, index, x + 2, y + 42, tile - 4);
        ctx.fillText(views[area][i][0] + "   ·   " + variants[index].label + (gray ? "   灰模" : "   贴图"), x + 14, y + 29);
      });
      stage.remove(head, body);
    });
  } finally {
    renderer.toneMappingExposure = exposure;
    renderer.setDrawingBufferSize(size.x, size.y, ratio);
    stage.overrideMaterial?.dispose();
  }
}

// Mesh IDs are scoped to this loaded preview. Do not assume a particular grouping or asset.
function partControls(container, meshes, refresh) {
  container.replaceChildren();
  const groups = new Map();
  const parts = meshes.map((mesh, index) => {
    const group = mesh.userData.acc_texture_group || "其他";
    if (!groups.has(group)) groups.set(group, []);
    const part = { index, group, name: mesh.name || "mesh " + index };
    groups.get(group).push(part);
    return part;
  });
  const hidden = new Set();
  function checkbox(parent, text, change) {
    const label = document.createElement("label");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.checked = true;
    input.onchange = () => { change(input.checked); refresh(); };
    label.append(input, text);
    parent.append(label);
    return input;
  }
  const labels = { hair: "头发", head: "头部", accessories: "配饰", upper_body: "上身", lower_body: "下身" };
  for (const [group, items] of groups) {
    const children = [];
    const show = (item, enabled) => enabled ? hidden.delete(item) : hidden.add(item);
    const toggle = checkbox(container, (labels[group] || group) + " · " + items.length, enabled => {
      items.forEach(item => show(item, enabled));
      children.forEach(input => { input.checked = enabled; });
    });
    if (items.length === 1) continue;
    const details = document.createElement("details");
    const summary = document.createElement("summary");
    summary.textContent = "逐件选择";
    details.append(summary);
    container.append(details);
    for (const item of items) {
      children.push(checkbox(details, item.name, enabled => {
        show(item, enabled);
        toggle.checked = items.every(p => !hidden.has(p));
        toggle.indeterminate = !toggle.checked && items.some(p => !hidden.has(p));
      }));
    }
  }
  return () => {
    if (hidden.size === parts.length) throw new Error("请至少显示一个分件。");
    return [...hidden];
  };
}

function referenceControls(container, references) {
  container.replaceChildren();
  const select = document.createElement("select");
  select.setAttribute("aria-label", "查看原画");
  select.add(new Option("查看参考图", ""));
  const titles = { concept_three_view: "全身三视图", head_front: "头部正面", head_back: "头部背面",
    body_front: "身体正面", body_back: "身体背面", body_left: "身体左侧", body_right: "身体右侧",
    head_left: "头部左侧", head_right: "头部右侧", concept: "角色原画" };
  for (const ref of references) {
    if (ref.url && titles[ref.slot]) select.add(new Option(titles[ref.slot], ref.url));
  }
  if (select.length === 1) return;
  const link = document.createElement("a");
  link.target = "_blank";
  link.rel = "noopener";
  const img = document.createElement("img");
  img.alt = "打开原画";
  link.hidden = true;
  link.append(img);
  select.onchange = () => {
    link.hidden = !select.value;
    if (select.value) link.href = img.src = select.value;
  };
  container.append(select, link);
}

export function createAssemblyInspection(preview) {
  const get = id => document.getElementById(id);
  const open = get("inspectAssembly"), dialog = get("assemblyCheck"), sheet = get("acSheet");
  const status = get("acStatus"), bundle = get("acBundle"), download = get("acDownload"), text = get("acText");
  const tabs = dialog.querySelectorAll("[data-area]");
  const zoom = get("acZoom"), x = get("acX"), y = get("acY"), gray = get("acGray"), compare = get("acCompare");
  let snapshot, area, getHidden, settings;
  const neck = createNeckInspection(preview, refresh);

  const message = get("acMessage"), copy = get("acCopy");
  copy.onclick = async () => {
    try {
      await navigator.clipboard.writeText(text.value);
      status.textContent = "任务包已复制。";
    } catch {
      text.select();
      status.textContent = "请手动复制已选中的任务包。";
    }
  };
  function refresh() {
    message.hidden = copy.hidden = text.hidden = true;
    status.textContent = "";
    settings = null;
    sheet.hidden = true;
    get("acHint").textContent = "";
    download.disabled = bundle.disabled = true;
    try {
      const variants = inspectionVariants(compare.value, snapshot.params, snapshot.state.params);
      const next = { area, variants, lighting: lightingSnapshot("assembly"), hidden: getHidden(), gray: gray.checked, comparison: compare.value,
        zoom: Number(zoom.value), x: Number(x.value), y: Number(y.value), views: views[area] };
      drawSheet(sheet.getContext("2d"), preview, next, snapshot.state, neck);
      settings = next;
      sheet.hidden = false;
      download.disabled = bundle.disabled = false;
      const same = variants.length === 2 && Object.keys(snapshot.params).every(k => variants[0].params[k] === snapshot.params[k]);
      get("acHint").textContent = hints[area] + (same ? " 两组比例相同。" : "") + " 点击图片放大。";
    } catch (err) {
      message.hidden = false;
      status.textContent = err.message;
    }
  }
  dialog.addEventListener("lightingchange", refresh);
  function reset() {
    zoom.value = 1;
    x.value = y.value = 0;
    refresh();
  }
  function selectArea(key) {
    area = key;
    get("neckControls").hidden = key !== "neck";
    for (const tab of tabs) {
      tab.className = (tab.dataset.area === key ? "primary-btn" : "ghost-btn") + " small-btn";
      tab.setAttribute("aria-pressed", String(tab.dataset.area === key));
    }
    sheet.classList.remove("expanded");
    sheet.parentElement.scrollTo(0, 0);
    reset();
  }
  function restore() {
    getHidden = partControls(get("acParts"), [...meshesOf(preview.headGroup), ...meshesOf(preview.bodyGroup)], refresh);
  }
  open.onclick = () => {
    snapshot = preview.snapshot();
    get("acVersion").textContent = snapshot.id + " · rev " + snapshot.revision;
    compare.value = "current";
    gray.checked = false;
    restore();
    referenceControls(get("acRefs"), snapshot.references);
    dialog.showModal();
    dialog.scrollTop = 0;
    selectArea("body");
  };
  for (const tab of tabs) tab.onclick = () => selectArea(tab.dataset.area);
  for (const control of [zoom, x, y, gray, compare]) control.onchange = refresh;
  get("acReset").onclick = reset;
  get("acRestore").onclick = () => { restore(); refresh(); };
  sheet.onclick = event => {
    const parent = sheet.parentElement;
    const u = event.offsetX / sheet.clientWidth, v = event.offsetY / sheet.clientHeight;
    const expanded = sheet.classList.toggle("expanded");
    parent.scrollTo(expanded ? u * sheet.clientWidth - parent.clientWidth / 2 : 0,
      expanded ? v * sheet.clientHeight - parent.clientHeight / 2 : 0);
  };
  sheet.onkeydown = event => {
    if (event.key === "Enter" || event.key === " ") { event.preventDefault(); sheet.click(); }
  };
  download.onclick = () => {
    const link = document.createElement("a");
    link.download = snapshot.id + "-r" + snapshot.revision + "-" + area + "-" + compare.value + (gray.checked ? "-gray" : "") + ".png";
    link.href = sheet.toDataURL();
    link.click();
  };
  bundle.onclick = async () => {
    const captured = settings;
    bundle.disabled = true;
    message.hidden = false;
    copy.hidden = text.hidden = true;
    status.textContent = "正在本地保存检查图…";
    try {
      const res = await fetch("/api/projects/" + encodeURIComponent(snapshot.id) + "/proportion/inspection", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_revision: snapshot.revision, settings: captured, png: sheet.toDataURL() }),
      });
      const out = await res.json();
      if (settings !== captured) return;
      if (!res.ok) throw new Error(out.error || "生成失败，请刷新后重试。");
      status.textContent = "已保存检查图和参数。复制下方任务包交给 Agent。";
      text.value = out.agent_instruction + "\n本机查看 " + location.origin + "/api/projects/" +
        encodeURIComponent(snapshot.id) + "/files/" + out.directory + "/views.png";
      copy.hidden = text.hidden = false;
      text.scrollIntoView({ block: "nearest" });
    } catch (err) {
      if (settings === captured) status.textContent = err.message;
    } finally {
      if (settings === captured) bundle.disabled = false;
    }
  };
  dialog.onclose = () => {
    if (dialog.open) return;
    neck.reset();
    settings = snapshot = getHidden = null;
    sheet.width = sheet.height = 1;
    get("acParts").replaceChildren();
  };
  return {
    setReady(ready) {
      open.disabled = !ready;
      if (!ready && dialog.open) dialog.close();
    },
  };
}
