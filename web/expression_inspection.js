// SPDX-License-Identifier: Apache-2.0
import * as THREE from "three";
import { VRMUtils } from "@pixiv/three-vrm";
import { createLights, lightingSnapshot, lightingLabel } from "./preview_lighting.js";
import { readInspectionVrm } from "./skirt_simulation.js";
import { renderMode } from "./visual_inspection.js";
import { casesFor, bindingInfo, difference, threshold, rowStatus, cellAt, isolatedPatches } from "./expression_checks.js";

const el = id => document.getElementById("ex" + id);
const areas = { eyes: "eyes", moods: "face", mouth: "mouth", mix: "eyes", talk: "mouth" };
const hints = {
  eyes: "对照眼窝线、发梢和另一只眼。留意眼线断裂和闭眼后露出的虹膜。",
  moods: "先看整脸，再切到双眼或嘴角。观察情绪变化时哪些细节被带动。",
  mouth: "沿两侧嘴角检查破口、残片和第二条唇缝。可切换分件着色定位来源。",
  mix: "每行固定情绪，只改变眨眼。睁眼情绪应能闭合，设计为闭眼的表情可有意屏蔽。",
  talk: "每行固定情绪，只改变口型。观察开口时嘴角与口腔能否连续衔接。",
};

// Estimate the focus of the neutral mesh from the actual VRM binds. This only
// frames the camera. It does not classify the semantics of meshes or textures.
function landmark(manager, names, head, scale) {
  const center = new THREE.Vector3(), point = new THREE.Vector3(), delta = new THREE.Vector3();
  let sum = 0;
  for (const name of names) {
    for (const bind of manager?.getExpression(name)?.binds || []) {
      for (const mesh of bind.primitives || []) {
        const geom = mesh.geometry, attr = geom.morphAttributes.position?.[bind.index];
        if (!attr) continue;
        for (let i = 0; i < attr.count; i++) {
          delta.fromBufferAttribute(attr, i);
          if (!geom.morphTargetsRelative) delta.sub(point.fromBufferAttribute(geom.attributes.position, i));
          const weight = delta.length() * Math.abs(bind.weight);
          if (!weight) continue;
          mesh.getVertexPosition(i, point).applyMatrix4(mesh.matrixWorld);
          if (point.distanceTo(head) > .4 * scale) continue;
          center.addScaledVector(point, weight);
          sum += weight;
        }
      }
    }
  }
  return sum ? center.divideScalar(sum) : null;
}

function framing(vrm) {
  const pos = name => vrm.humanoid.getNormalizedBoneNode(name)?.getWorldPosition(new THREE.Vector3());
  const head = pos("head"), hips = pos("hips");
  if (!head || !hips) throw Error("找不到头部或髋部骨骼，无法取景。");
  const scale = Math.max(.01, head.distanceTo(hips) * 1.6);
  const eyes = landmark(vrm.expressionManager, ["blink", "blinkLeft", "blinkRight"], head, scale);
  const mouth = landmark(vrm.expressionManager, ["aa", "oh"], head, scale);
  const face = head.clone().add(new THREE.Vector3(0, .03 * scale, .07 * scale));
  if (eyes && mouth) face.lerpVectors(eyes, mouth, .34);
  const size = eyes && mouth ? THREE.MathUtils.clamp(Math.abs(eyes.y - mouth.y) / .055, .7 * scale, 1.6 * scale) : scale;
  return {
    eyes: { center: eyes || face.clone().add(new THREE.Vector3(0, .02 * size, 0)), span: .20 * size },
    mouth: { center: mouth || face.clone().sub(new THREE.Vector3(0, .035 * size, 0)), span: .063 * size },
    face: { center: face, span: .30 * size },
  };
}

function makeCamera(frame, angle, aspect, crop) {
  const half = frame.span / (2 * crop.zoom);
  const camera = new THREE.OrthographicCamera(-half, half, half * aspect, -half * aspect, .01, 12);
  const target = frame.center.clone();
  target.y += crop.y;
  target.x += crop.x * Math.cos(angle);
  target.z -= crop.x * Math.sin(angle);
  camera.position.set(4 * Math.sin(angle), 0, 4 * Math.cos(angle)).add(target);
  camera.lookAt(target);
  camera.updateMatrixWorld();
  return camera;
}

function download(blob, name) {
  const a = document.createElement("a");
  a.href = URL.createObjectURL(blob);
  a.download = name;
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 1000);
}

export function setupExpressionInspection(button, renderer, lighting, source) {
  const dialog = el("Dialog"), canvas = el("Sheet"), ctx = canvas.getContext("2d", { willReadFrequently: true });
  const note = el("Note"), region = el("Region"), mode = el("Mode"), hold = el("Hold"), vowel = el("Vowel");
  const tabs = [...el("Tabs").children], angle = el("Angle");
  el("Close").onclick = () => dialog.close();
  button.onclick = async () => {
    const { url, id, revision } = source();
    const abort = new AbortController(), { signal } = abort;
    let scene, job = 0;
    function status(message, warning = false) {
      note.textContent = message;
      note.classList.toggle("warn", warning);
    }
    function busy(value) {
      el("Save").disabled = el("Json").disabled = value;
    }
    function listen(node, event, callback) {
      node.addEventListener(event, callback, { signal });
    }
    dialog.onclose = () => {
      abort.abort();
      cancelAnimationFrame(job);
      if (scene) VRMUtils.deepDispose(scene);
      canvas.width = 1;
      dialog.onclose = null;
    };
    el("Identity").textContent = id;
    el("Tools").hidden = canvas.hidden = dialog.querySelector("footer").hidden = true;
    busy(true);
    status("正在读取 VRM，定位眼睛和嘴角…");
    dialog.showModal();
    try {
      const { gltf, sha256 } = await readInspectionVrm(url, signal);
      if (signal.aborted || !dialog.open) return VRMUtils.deepDispose(gltf.scene);
      scene = gltf.scene;
      const vrm = gltf.userData.vrm;
      if (!vrm?.humanoid) throw Error("请使用带人形骨架的 VRM。");
      VRMUtils.rotateVRM0(vrm);
      const stage = new THREE.Scene(), meshes = [], hidden = new Set(), frozen = new Map();
      stage.environment = lighting.environment;
      stage.add(scene);
      const lights = createLights(stage, "vrm");
      scene.traverseVisible(o => {
        if (o.isMesh && o.material) { o.frustumCulled = false; meshes.push(o); }
      });
      const manager = vrm.expressionManager, info = bindingInfo(manager);
      function pose(weights) {
        manager?.resetValues();
        for (const [name, value] of Object.entries(weights)) {
          if (manager?.getExpression(name)) manager.setValue(name, value);
        }
        manager?.update();
        for (const [mesh, rest] of frozen) {
          rest.forEach((value, i) => { mesh.morphTargetInfluences[i] = value; });
        }
        stage.updateMatrixWorld(true);
      }
      pose({});
      const frames = framing(vrm);
      const identity = [id, revision != null ? "rev " + revision : "", "SHA " + sha256.slice(0, 12)].filter(Boolean).join(" · ");
      el("Identity").textContent = identity;
      let group, selected, crop, zooming, record, layout, camera;
      const meshId = mesh => ({ index: meshes.indexOf(mesh), name: mesh.name, parent: mesh.parent?.name,
        materials: [mesh.material].flat().map(m => m.name) });
      const meshLabel = mesh => "#" + meshes.indexOf(mesh) + " " + (mesh.name || mesh.parent?.name || "网格");
      function pick(mesh, trace = "") {
        selected = mesh;
        el("Picked").textContent = trace + (mesh ? meshLabel(mesh) + " · " + meshId(mesh).materials.join(" / ") :
          trace ? "未命中网格" : zooming ? "点击前三列中的细节，各行同步放大。再次点选可继续放大。" :
            "点前三列追踪同一位置的网格。冻结仅暂停所选网格的形变。");
        el("Freeze").disabled = !mesh?.morphTargetInfluences?.length || frozen.has(mesh);
        el("Hide").disabled = !mesh;
        el("Restore").disabled = !hidden.size && !frozen.size;
      }
      function zoom(value) {
        zooming = value;
        el("Zoom").setAttribute("aria-pressed", String(value));
        canvas.style.cursor = value ? "zoom-in" : "crosshair";
        pick(null);
      }
      function markPatches(image, x, y) {
        const patches = isolatedPatches(image.data, image.width, image.height);
        for (const p of patches) {
          ctx.beginPath();
          ctx.arc(x + (p.left + p.right) / 2, y + (p.top + p.bottom) / 2,
            Math.hypot(p.right - p.left, p.bottom - p.top) / 2 + 13, 0, Math.PI * 2);
          ctx.lineWidth = 7;
          ctx.strokeStyle = "#282043";
          ctx.stroke();
          ctx.lineWidth = 4;
          ctx.strokeStyle = "#ffe976";
          ctx.stroke();
        }
        return patches;
      }
      function findPatches() {
        return mode.value === "primitive" && region.value === "mouth" && angle.value === "0" && crop.zoom === 1;
      }
      function drawRow(row, n) {
        const { left, top, w, h, gap } = layout;
        const y = top + n * (h + gap);
        const original = renderer.getSize(new THREE.Vector2()), ratio = renderer.getPixelRatio();
        try {
          renderer.setDrawingBufferSize(w, h, 1);
          renderMode(meshes, mode.value, () => {
            row.weights.forEach((weights, col) => {
              pose(weights);
              renderer.render(stage, camera);
              ctx.drawImage(renderer.domElement, left + col * (w + gap), y, w, h);
            });
          });
        } finally {
          renderer.setDrawingBufferSize(original.x, original.y, ratio);
        }
        const first = ctx.getImageData(left, y, w, h), last = ctx.getImageData(left + 2 * (w + gap), y, w, h);
        const heat = ctx.createImageData(w, h);
        row.changedPixels = difference(first.data, last.data, heat.data);
        ctx.putImageData(heat, left + 3 * (w + gap), y);
        if (findPatches()) {
          const middle = ctx.getImageData(left + w + gap, y, w, h);
          row.patches = [first, middle, last].map((img, col) => markPatches(img, left + col * (w + gap), y));
        }
        row.status = rowStatus(row, info, row.changedPixels);
        const mid = y + h / 2;
        ctx.fillStyle = "#f5f6fb";
        ctx.fillRect(0, y, left - gap, h);
        ctx.fillStyle = "#202441";
        ctx.font = "bold 32px system-ui";
        ctx.fillText(row.label, 22, mid - 38);
        ctx.font = "24px system-ui";
        ctx.fillStyle = "#626b86";
        ctx.fillText(row.name, 22, mid);
        ctx.fillStyle = row.status ? "#ab480f" : "#455375";
        ctx.fillText(row.status || "变化像素", 22, mid + 46, left - 40);
        ctx.fillText(row.changedPixels.toLocaleString() + " px", 22, mid + 80);
      }
      function draw() {
        cancelAnimationFrame(job);
        busy(true);
        pick(null);
        record = null;
        const rows = casesFor(group, Number(hold.value), vowel.value);
        const w = 560, h = region.value === "face" ? 540 : region.value === "mouth" ? 288 : 256;
        const gap = 10, left = 220, top = 114;
        layout = { w, h, left, top, gap };
        const frame = frames[region.value];
        camera = makeCamera(frame, THREE.MathUtils.degToRad(+angle.value), h / w, crop);
        canvas.width = left + 4 * (w + gap) - gap;
        canvas.height = top + (h + gap) * rows.length;
        ctx.fillStyle = "white";
        ctx.fillRect(0, 0, canvas.width, canvas.height);
        ctx.font = "bold 28px system-ui";
        ctx.fillStyle = "#373366";
        const adjusted = hidden.size + frozen.size;
        const name = tabs.find(t => t.value === group).textContent;
        const title = [name, rows[0].overlay && hold.selectedOptions[0].text, region.selectedOptions[0].text,
          findPatches() && "黄圈 · 孤立色块",
          angle.selectedOptions[0].text, mode.selectedOptions[0].text, crop.zoom + "×", lightingLabel("vrm"),
          adjusted && ("诊断中 · 隐藏 " + hidden.size + " · 冻结 " + frozen.size), identity].filter(Boolean).join("   ·   ");
        ctx.fillText(title, 8, 39, canvas.width - 16);
        const overlay = rows[0].overlay;
        const what = group === "talk" ? "口型 " + vowel.selectedOptions[0].text : overlay ? "眨眼" : "";
        const captions = [overlay ? what + " 0%" : "原貌  0%", what + " 50%", what + " 100%", "首尾变化  ·  亮色标出差异"];
        captions.forEach((text, i) => {
          ctx.fillStyle = i === 3 ? "#a34318" : "#61688a";
          ctx.fillText(text, left + i * (w + gap) + 6, 91);
        });
        lights.update();
        const result = { id, revision, sha256, group, mode: mode.value, region: region.value, angle: +angle.value,
          center: frame.center.toArray(), span: frame.span, crop, lighting: lightingSnapshot(), width: w, height: h,
          hidden: [...hidden].map(meshId), frozen: [...frozen.keys()].map(meshId), threshold, info, rows };
        let n = 0;
        function next() {
          if (signal.aborted || !dialog.open) return;
          try {
            drawRow(rows[n], n);
            if (++n < rows.length) {
              status("生成中 · " + n + " / " + rows.length);
              job = requestAnimationFrame(next);
              return;
            }
            record = result;
            busy(false);
            const missing = rows.filter(row => Object.keys(row.weights[2]).some(name => !info[name].binds)).length;
            const unchanged = rows.filter(row => row.changedPixels === 0).length;
            const flagged = rows.flatMap(row => row.patches || []).filter(patches => patches.length).length;
            const warning = [missing && missing + " 行缺绑定", unchanged && unchanged + " 行首尾未见变化",
              flagged && flagged + " 帧有孤立色块",
              adjusted && "已调整分件，验收前请恢复全部"].filter(Boolean).join(" · ");
            const hint = findPatches() ? "黄圈提示中间色块两侧的小块。分件着色忽略贴图透明度，请切回原材质确认。" :
              hints[group] + " 变化量仅供定位。";
            status((warning ? warning + "。 " : "") + hint, !!warning);
          } catch (err) {
            canvas.hidden = true;
            status("检查失败 · " + err.message, true);
          }
        }
        canvas.hidden = false;
        status("正在生成对照…");
        job = requestAnimationFrame(next);
      }
      function reset() {
        crop = { x: 0, y: 0, zoom: 1 };
        zoom(false);
        canvas.parentElement.scrollTop = 0;
        draw();
      }
      function choose(tab) {
        group = tab.value;
        for (const t of tabs) t.setAttribute("aria-pressed", String(t === tab));
        region.value = areas[group];
        hold.hidden = group !== "talk" && group !== "mix";
        vowel.hidden = group !== "talk";
        reset();
      }
      listen(canvas, "click", e => {
        if (!record) return;
        const rect = canvas.getBoundingClientRect();
        const cell = cellAt((e.clientX - rect.left) * canvas.width / rect.width,
          (e.clientY - rect.top) * canvas.height / rect.height, layout, record.rows.length);
        if (!cell) return;
        if (zooming) {
          crop = { zoom: Math.min(crop.zoom * 2, 8),
            x: crop.x + cell.x * camera.right, y: crop.y + cell.y * camera.top };
          draw();
          return;
        }
        const ray = new THREE.Raycaster();
        ray.setFromCamera(cell, camera);
        const targets = meshes.filter(mesh => mesh.visible);
        const hits = record.rows[cell.row].weights.map(weights => {
          pose(weights);
          return ray.intersectObjects(targets, false)
            .find(hit => ![hit.object.material].flat()[hit.face.materialIndex]?.isOutline)?.object;
        });
        record.probe = { ...cell, hits: hits.map(mesh => mesh ? meshId(mesh) : null) };
        const trace = hits.map(mesh => mesh ? "#" + meshes.indexOf(mesh) : "空").join(" → ");
        pick(hits[cell.col], trace + "　所选 ");
      });
      listen(el("Zoom"), "click", () => zoom(!zooming));
      listen(el("Reset"), "click", reset);
      listen(el("Freeze"), "click", () => {
        pose({});
        frozen.set(selected, selected.morphTargetInfluences.slice());
        draw();
      });
      listen(el("Hide"), "click", () => {
        hidden.add(selected);
        selected.visible = false;
        draw();
      });
      listen(el("Restore"), "click", () => {
        for (const mesh of hidden) mesh.visible = true;
        hidden.clear();
        frozen.clear();
        draw();
      });
      const filename = () => "expressions-" + sha256.slice(0, 12) + "-" + group + "-" + region.value + "-" + mode.value;
      listen(el("Save"), "click", () => {
        const name = filename();
        canvas.toBlob(blob => { if (blob) download(blob, name + ".png"); });
      });
      listen(el("Json"), "click", () => download(new Blob([JSON.stringify(record, null, 2)],
        { type: "application/json" }), filename() + ".json"));
      for (const tab of tabs) listen(tab, "click", () => choose(tab));
      for (const select of [mode, hold, vowel]) listen(select, "change", draw);
      for (const select of [region, angle]) listen(select, "change", reset);
      listen(dialog, "lightingchange", draw);
      angle.value = "0";
      mode.value = "studio";
      hold.value = ".7";
      vowel.value = "aa";
      el("Tools").hidden = dialog.querySelector("footer").hidden = false;
      choose(tabs[0]);
    } catch (err) {
      if (!signal.aborted) status("检查失败 · " + err.message, true);
    }
  };
  return () => dialog.open;
}
