// SPDX-License-Identifier: Apache-2.0
import * as THREE from "three";
import { VRMUtils } from "@pixiv/three-vrm";
import { createLights, lightingSnapshot, lightingLabel } from "./preview_lighting.js";
import { readInspectionVrm } from "./skirt_simulation.js";
import { drawLashSheet, drawDetailSheet } from "./expression_details.js";
import { drawFaceGuides, faceSteps, sampleFace } from "./face_guides.js";
import { drawSkinSheet } from "./skin_review.js";
import { trialSummary, partDetails } from "./expression_reduction.js";
import { eyeReview } from "./eye_review.js";
import { contourView } from "./contour_view.js";
import { profileReading } from "./face_contour.js";
import { drawSilhouette } from "./regression_view.js";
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

export function framing(vrm) {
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
    located: { eyes, mouth },
    eyes: { center: eyes || face.clone().add(new THREE.Vector3(0, .02 * size, 0)), span: .20 * size },
    mouth: { center: mouth || face.clone().sub(new THREE.Vector3(0, .035 * size, 0)), span: .063 * size },
    face: { center: face, span: .30 * size },
  };
}

// A neutral *candidate* only. Search the central face surface between
// the two measured regions, never arbitrary accessories in front of it.
function noseCandidate(manager, { eyes, mouth }) {
  if (!eyes || !mouth || eyes.y <= mouth.y) return null;
  const gap = eyes.y - mouth.y, p = new THREE.Vector3();
  const targets = new Set(["aa", "oh", "blink"].flatMap(name =>
    (manager?.getExpression(name)?.binds || []).flatMap(b => b.primitives || [])));
  let tip = null;
  for (const mesh of targets) {
    for (let i = 0; i < mesh.geometry.attributes.position.count; i++) {
      mesh.getVertexPosition(i, p).applyMatrix4(mesh.matrixWorld);
      if (Math.abs(p.x-mouth.x) > gap*.14 || p.y < mouth.y+.24*gap || p.y > eyes.y-.2*gap) continue;
      if (!tip || p.z > tip.z) tip = p.clone();
    }
  }
  return tip;
}

export function makeCamera(frame, angle, aspect, crop) {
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
    const { url, id, revision, reference: paired, faceTrial } = source();
    const reduction = el("Reduction");
    reduction.hidden = !faceTrial;
    reduction.open = false;
    if (faceTrial) {
      reduction.querySelector("summary").textContent = trialSummary(faceTrial) + " · 查看采样峰值";
      reduction.querySelector("div").textContent = [
        ...partDetails(faceTrial), "相关预设 · " + faceTrial.roles.join("、"),
        "峰值来自局部几何采样。请在原件对照和完整造型中复看相关动作与联动。",
      ].join("\n");
    }
    const abort = new AbortController(), { signal } = abort;
    let scene, reference, job = 0;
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
      el("Scan").replaceChildren();
      el("Before").replaceChildren();
      el("After").replaceChildren();
      cancelAnimationFrame(job);
      if (scene) VRMUtils.deepDispose(scene);
      if (reference) VRMUtils.deepDispose(reference.root);
      canvas.width = 1;
      dialog.onclose = null;
    };
    el("Eye").hidden = true;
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
      if (!meshes.length) throw Error("没有可见分件，无法检查。");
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
      const poseSelect = el("Pose"), layer = el("Layer"), cover = el("Cover");
      const markers = el("Markers").querySelector("input"), ink = el("Ink").querySelector("input");
      const guide = el("Guide").querySelector("input");
      const lashKind = el("LashKind"), boost = el("Boost"), probe = el("Probe");
      let sampling = false, points = [];
      lashKind.value = "width";
      boost.checked = false;
      guide.checked = false;
      const poseOptions = ["eyes", "moods", "mouth"].flatMap(g => casesFor(g));
      const sequence = el("Sequence"), anchor = el("Anchor"), lines = el("Lines");
      const labelsByName = Object.fromEntries(poseOptions.map(r =>
        [r.name, r.label + (r.name.startsWith("blink") ? "眨眼" : "")]));
      sequence.replaceChildren(new Option("原貌 · 眨眼 · 开心", "pair"),
        ...Object.entries(labelsByName).map(([name, label]) => new Option(label, name)));
      let nose, sample, edits = {}, point = null;
      lines.checked = true;
      anchor.value = "";
      listen(sequence, "change", () => { point = sample = null; reset(); });
      listen(lines, "change", draw);
      listen(anchor, "change", () => {
        if (anchor.value === "skipNose") {
          edits = { ...edits, nose: null };
          anchor.value = "";
        }
        draw();
      });
      listen(el("ClearHeight"), "click", () => { point = null; draw(); });
      listen(el("Auto"), "click", () => {
        edits = {};
        point = null;
        lines.checked = true;
        anchor.value = "";
        draw();
      });
      poseSelect.replaceChildren(new Option("静止原貌", ""), ...poseOptions.map(r => new Option(labelsByName[r.name], r.name)));
      ink.checked = false;
      markers.checked = true;
      const ordered = [...meshes].sort((a, b) => (b.morphTargetInfluences?.length || 0) - (a.morphTargetInfluences?.length || 0));
      const options = () => ordered.map(m => new Option(meshLabel(m), String(meshes.indexOf(m))));
      layer.replaceChildren(...options());
      cover.replaceChildren(new Option("选择叠加分件…", ""), ...options());
      const detail = () => !areas[group];
      let loading = false, loadError = "", contour, review;
      const needsReference = () => group === "compare" || group === "contour";
      const third = el("Third");
      third.querySelector("input").checked = true;
      async function loadReference(url, label) {
        if (loading) return;
        el("Scan").hidden = true;
        loading = true;
        loadError = "";
        el("Load").disabled = true;
        draw();
        try {
          const file = await readInspectionVrm(url, signal, true);
          const root = file.gltf.scene, avatar = file.gltf.userData.vrm;
          if (signal.aborted || !dialog.open) return VRMUtils.deepDispose(root);
          if (!avatar?.humanoid) {
            VRMUtils.deepDispose(root);
            throw Error("请选择带人形骨架的 VRM。");
          }
          VRMUtils.rotateVRM0(avatar);
          root.traverse(o => { if (o.isMesh) o.frustumCulled = false; });
          if (reference) {
            stage.remove(reference.root);
            VRMUtils.deepDispose(reference.root);
          }
          root.visible = false;
          stage.add(root);
          reference = { root, label, sha256: file.sha256, manager: avatar.expressionManager, model: file.gltf };
          contour = null;
          el("Scan").replaceChildren();
          el("Before").replaceChildren();
          el("After").replaceChildren();
        } catch (err) {
          loadError = "原件读取失败，请选择内嵌资源的 VRM。";
        } finally {
          loading = false;
          if (!signal.aborted) {
            el("Load").disabled = false;
            if (needsReference()) draw();
          }
        }
      }
      listen(el("Load"), "click", () => el("File").click());
      listen(el("File"), "change", async e => {
        const file = e.target.files[0];
        if (!file) return;
        e.target.value = "";
        const url = URL.createObjectURL(file);
        try { await loadReference(url, file.name); } finally { URL.revokeObjectURL(url); }
      });

      // The original never gets independently fitted or posed by mesh index.
      function capture(weights, w, h, degrees = 0, original = false, isolated = null, view = null) {
        const frame = view?.frame ?? frames[region.value], image = document.createElement("canvas");
        image.width = w;
        image.height = h;
        if (renderer.getPixelRatio() !== 1 || renderer.domElement.width !== w || renderer.domElement.height !== h) renderer.setDrawingBufferSize(w, h, 1);
        const out = image.getContext("2d", { willReadFrequently: true });
        // Mirror horizontal panning across the two profile rows.
        const offset = group === "profile" && degrees > 0 ? { ...crop, x: -crop.x } : crop;
        camera = makeCamera(frame, THREE.MathUtils.degToRad(degrees), h / w, view?.offset ?? offset);
        try {
          if (original) {
            if (view?.shift) {
              camera.position.add(view.shift);
              camera.updateMatrixWorld();
            }
            scene.visible = false;
            reference.root.visible = true;
            const other = reference.manager;
            other?.resetValues();
            for (const [key, value] of Object.entries(weights)) other?.setValue(key, value);
            other?.update();
          } else {
            pose(weights);
            if (isolated) for (const mesh of meshes) mesh.visible = isolated.includes(mesh);
          }
          const paint = () => renderer.render(stage, camera);
          if (group === "profile" && ink.checked) drawSilhouette(out, stage, renderer, paint, 0, 0, w, h);
          else {
            renderMode(meshes, view?.mode || "studio", paint);
            out.drawImage(renderer.domElement, 0, 0, w, h);
          }
          return image;
        } finally {
          if (original) {
            scene.visible = true;
            reference.root.visible = false;
          }
          if (isolated) for (const mesh of meshes) mesh.visible = !hidden.has(mesh);
        }
      }

      function drawDetails() {
        const frame = frames[region.value], degrees = +angle.value;
        const title = tabs.find(t => t.value === group).textContent + "   ·   " + identity + "   ·   " + lightingLabel("vrm");
        const result = { id, revision, sha256, group, info, region: region.value, center: frame.center.toArray(),
          span: frame.span, crop, lighting: lightingSnapshot(), angle: degrees, mode: "studio",
          hidden: [...hidden].map(meshId), frozen: [...frozen.keys()].map(meshId) };
        if (group === "guides") {
          const frame = { center: frames.eyes.center.clone().lerp(frames.mouth.center, .5), span: frames.eyes.span };
          if (nose === undefined) {
            pose({});
            nose = noseCandidate(manager, frames.located);
          }
          sample ??= sampleFace({ capture, frame, eyesY: frames.located.eyes?.y,
            mouthY: frames.located.mouth?.y, nose, poses: faceSteps(sequence.value), info });
          const sheet = drawFaceGuides(ctx, sample, { title, labelsByName, edits, point, guides: lines.checked });
          layout = sheet.layout;
          el("ClearHeight").hidden = !point;
          const { upper, lower } = sheet.refs;
          const warning = upper != null && lower != null && upper >= lower ? "上下眼缘顺序有误，请重新校正。" :
            sheet.readings.some(r => r.missing) ? "部分表情缺少绑定。" : "";
          const hint = anchor.value ? "点击第一格原貌校正高度，其他格沿用同一条线。" :
            "先核对原貌的估计线，点任一格测高度。" + (sequence.value === "pair" || sequence.value.startsWith("blink") ?
              "对比眼缝落点，弧度请看「眼线走势」。横杠表示未测得。" :
              "口部暗区受舌头、阴影影响，嘴角纵深请切到「五元音」看斜侧。");
          status(warning + hint, !!warning);
          return { ...result, ...sheet, center: frame.center.toArray(), span: frame.span, kind: sequence.value };
        }
        if (group === "occlusion") {
          if (!review) {
            pose({});
            review = eyeReview({ el, gltf, stage, meshes, meshId, pose, makeCamera, frame: frames.eyes,
              vrm, renderer, lights, signal, listen, reset, busy, status, info });
          }
          const sheet = review.draw(ctx, title, crop);
          layout = sheet.layout;
          return { ...result, ...sheet };
        }
        if (group === "contour") {
          pose({});
          reference.manager?.resetValues();
          reference.manager?.update();
          stage.updateMatrixWorld(true);
          const head = model => model.userData.vrm.humanoid.getNormalizedBoneNode("head")?.getWorldPosition(new THREE.Vector3());
          const shift = head(reference.model)?.sub(head(gltf));
          if (!shift) throw Error("原件缺少头骨，无法对齐。");
          result.reference = { label: reference.label, sha256: reference.sha256, headOffset: shift.toArray() };
          contour ??= contourView(el, gltf, reference.model, frames.eyes, shift, reset);
          const sheet = contour(ctx, result, capture, title + "   ·   " + region.selectedOptions[0].text, crop);
          layout = sheet.layout;
          el("Scan").hidden = false;
          status((reference.sha256 === sha256 ? "两份文件相同。 " : "") +
            "静止原貌 · 头骨对齐。条长表示相对偏移，点击角度定位该视角最大变化。正值向外。请核对脸部网格与未改五官。悬停读数，点图放大。");
          return { ...result, ...sheet };
        }
        if (group === "lashes") {
          const course = lashKind.value === "course";
          if (course) result.mode = "course";
          const sheet = drawLashSheet(ctx, title, capture, info, markers.checked, course ? frame.span : null);
          const { eyes, note } = sheet.measurement;
          const count = side => eyes[side]?.samples.length || 0;
          const summary = "有效采样 · 画左 " + count("left") + " 列，画右 " + count("right") + " 列。";
          const hint = markers.checked ? "先确认青线落在上眼线。" : "打开「显示采样」可核对位置。";
          const missing = course && (!info.blink.binds || !info.happy.binds) ? "缺少眨眼或开心绑定。" :
            course && Object.values(sheet.measurement.course).some(side => side?.blink?.archMm == null || side?.happy?.archMm == null) ? "部分眼线缺少内、中或外段，未推算弧度。" : "";
          status("主要用于闭眼。睁眼易混入虹膜和下睫毛，请核对原图与分层。" + summary + (course ? "青线为眨眼，粉线为开心。核对采样位置，必要时关闭标记看原图。" + missing : hint + note), !!(note || missing));
          return { ...result, ...sheet };
        }
        const key = poseSelect.value, label = poseSelect.selectedOptions[0].text;
        const weights = value => key ? { [key]: value } : {};
        const width = 780, height = region.value === "face" ? 730 : 400;
        const caption = [title, region.selectedOptions[0].text, crop.zoom + "×"];
        const warn = key && !info[key].binds ? "当前预览缺少所选绑定。 " : "";
        if (group === "skin") {
          const sheet = drawSkinSheet(ctx, capture, result, caption.join("   ·   "), label, weights(1), points, boost.checked);
          layout = sheet.layout;
          const hint = sampling ? "依次点分界两侧，第三次重新取点。退出两点取色后可放大。" : "点图同步放大。开启两点取色，比较同一位置在各视图中的差异。";
          status(warn + hint + " 读数取增强前的画面，材质分区仅供定位。", !!warn);
          return { ...result, ...sheet };
        }
        let rows, cols, render, hint;
        if (group === "profile") {
          result.mode = ink.checked ? "silhouette" : "studio";
          result.angle = null;
          const angles = [35, 45, 55, 65];
          cols = angles.map(a => a + "°");
          rows = [-1, 1].map(sign => ({ label: sign < 0 ? "左斜侧" : "右斜侧",
            angles: angles.map(a => a * sign), weights: weights(1) }));
          render = (row, j) => capture(row.weights, width, height, row.angles[j]);
          caption.push(label, ink.checked ? "剪影" : "原材质");
          hint = "点远侧下眼睑，两侧镜像放大。头发可能遮挡剪影，切回原材质确认。";
        } else {
          caption.push(angle.selectedOptions[0].text);
          rows = (key ? [0, .5, 1] : [0]).map(v => ({ label: v ? label + " " + v*100 + "%" : "静止原貌", weights: weights(v) }));
          if (group === "compare") {
            const fixed = key && !bindingInfo(reference.manager)[key].binds;
            cols = [fixed ? "原件 · 缺绑定，保持静止" : "原件", "当前预览", "两版变化"];
            result.reference = { label: reference.label, sha256: reference.sha256, fixed: !!fixed };
            result.guide = guide.checked;
            result.threshold = threshold;
            caption.push("原件 SHA " + reference.sha256.slice(0, 12));
            for (const row of rows) row.referenceWeights = fixed ? {} : row.weights;
            result.third = third.querySelector(":checked").value;
            if (result.third !== "difference") cols[2] = "原位查看 · " + cols[result.third === "original" ? 0 : 1];
            render = (row, j) => capture(j ? row.weights : row.referenceWeights, width, height, degrees, !j);
            hint = (reference.sha256 === sha256 ? "两份文件相同。 " : "") + reference.label + " · " + reference.sha256.slice(0, 12) + "。共用当前机位，先核对未改的五官是否对齐。点图同步放大，水平线经过放大中心。";
          } else {
            if (layer.value === cover.value) cover.value = "";
            for (const option of cover.options) option.disabled = option.value === layer.value;
            const main = meshes[layer.value], extra = meshes[cover.value];
            cols = ["单独显示  #" + layer.value, extra && "叠加  #" + cover.value, "完整造型"].filter(Boolean);
            result.layers = [main, extra].filter(Boolean).map(meshId);
            caption.push(result.layers.map(m => m.name).join(" + "));
            render = (row, j) => capture(row.weights, width, height, degrees, false,
              j === cols.length - 1 ? null : j === 1 ? [main, extra] : [main]);
            hint = "在眨眼或情绪页点选主分件，再选一个遮挡件。比较眼尾在哪一列缺失。点图同步放大。";
          }
        }
        const sheet = drawDetailSheet(ctx, { group, title: caption.join("   ·   "), width, height, cols, rows, render, guide: result.guide, third: result.third });
        status(warn + hint, !!warn);
        layout = sheet.layout;
        return { ...result, ...sheet };
      }

      function draw() {
        review?.stop();
        cancelAnimationFrame(job);
        busy(true);
        pick(null);
        record = null;
        el("Reading").hidden = group !== "contour" || !reference || loading || !!loadError;
        el("Reading").textContent = "正在取样…";
        if (detail()) {
          if (needsReference() && (!reference || loading || loadError)) {
            canvas.hidden = true;
            status(loading ? "正在读取原件…" : loadError || "选择同一角色的原件 VRM，共用当前预览的取景。文件仅在本机读取。", !!loadError);
            return;
          }
          canvas.hidden = false;
          status("正在绘制…");
          job = requestAnimationFrame(() => {
            if (!dialog.open || signal.aborted) return;
            const original = renderer.getSize(new THREE.Vector2()), ratio = renderer.getPixelRatio();
            try {
              lights.update();
              record = drawDetails();
              if (group === "contour") {
                el("Reading").textContent = profileReading(record, null);
              }
              busy(false);
            } catch (err) {
              el("Reading").hidden = el("Scan").hidden = true;
              canvas.hidden = true;
              status("检查失败 · " + err.message, true);
            } finally {
              renderer.setDrawingBufferSize(original.x, original.y, ratio);
            }
          });
          return;
        }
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
        points = [];
        sampling = false;
        probe.setAttribute("aria-pressed", "false");
        crop = { x: 0, y: 0, zoom: 1 };
        zoom(detail() && group !== "lashes" && group !== "guides");
        canvas.parentElement.scrollTop = 0;
        draw();
      }
      function choose(tab, sameView = false) {
        group = tab.value;
        for (const t of tabs) t.setAttribute("aria-pressed", String(t === tab));
        canvas.setAttribute("aria-label", tab.textContent + "对照图");
        if (detail()) clearOverrides();
        if (!sameView) {
          region.value = areas[group] || "eyes";
          if (detail()) angle.value = "0";
        }
        el("Scan").hidden = true;
        const scanning = group === "contour", checking = group === "occlusion";
        el("Eye").hidden = !checking;
        region.options[0].text = scanning ? "眼下与面颊" : "双眼与刘海";
        region.options[1].text = scanning ? "嘴周" : "嘴角与唇缝";
        el("SurfaceA").hidden = el("SurfaceB").hidden = !scanning;
        third.hidden = group !== "compare";
        el("Link").hidden = group !== "compare" && group !== "layers";
        el("Link").textContent = group === "compare" ? "同位分层" : "同位对照";
        const guiding = group === "guides";
        el("Face").hidden = !guiding;
        if (guiding) region.value = "face";
        else sample = null;
        const fixed = guiding || group === "profile" || group === "lashes" || scanning || checking;
        region.hidden = guiding || group === "lashes" || checking;
        angle.hidden = fixed;
        mode.hidden = detail();
        poseSelect.hidden = guiding || !detail() || group === "lashes" || scanning || checking;
        el("Load").hidden = !needsReference();
        el("Guide").hidden = group !== "compare";
        el("Markers").hidden = lashKind.hidden = group !== "lashes";
        el("Skin").hidden = group !== "skin";
        el("Ink").hidden = group !== "profile";
        el("ResetDetail").hidden = guiding || !detail() || group === "lashes";
        layer.hidden = cover.hidden = group !== "layers";
        dialog.querySelector("footer").hidden = detail();
        canvas.style.pointerEvents = group === "lashes" ? "none" : "";
        if (needsReference() && paired && !reference && !loading && !loadError) {
          loadReference(paired.url, paired.label);
        }
        hold.hidden = group !== "talk" && group !== "mix";
        vowel.hidden = group !== "talk";
        if (sameView) draw();
        else reset();
      }
      listen(el("Link"), "click", () => choose(tabs.find(t => t.value === (group === "compare" ? "layers" : "compare")), true));
      function pointerCell(e) {
        const rect = canvas.getBoundingClientRect();
        return cellAt((e.clientX - rect.left) * canvas.width / rect.width,
          (e.clientY - rect.top) * canvas.height / rect.height, layout, record.rows.length, record.cols?.length);
      }
      for (const event of ["pointermove", "pointerleave"]) {
        listen(canvas, event, e => {
          if (record?.group === "contour") {
            el("Reading").textContent = profileReading(record, event === "pointerleave" ? null : pointerCell(e));
          }
        });
      }
      listen(canvas, "click", e => {
        if (!record || group === "lashes") return;
        const cell = pointerCell(e);
        if (!cell) return;
        if (group === "guides") {
          const index = cell.row*3+cell.col;
          const y = (1-cell.y)*layout.h/2;
          if (anchor.value) {
            if (index) return status("请在第一格静止原貌上点选参照高度。", true);
            edits = { ...edits, [anchor.value]: y };
            anchor.value = "";
          } else point = { index, x: (cell.x+1)*layout.w/2, y };
          lines.checked = true;
          draw();
          return;
        }
        if (group === "skin") {
          if (sampling) {
            if (points.length === 2) points = [];
            points.push({ x: Math.floor((cell.x + 1) * layout.w / 2), y: Math.floor((1 - cell.y) * layout.h / 2) });
            draw();
            return;
          }
          points = [];
        }
        if (detail() && crop.zoom === 8) return reset();
        if (zooming) {
          crop = { zoom: Math.min(crop.zoom * 2, 8),
            x: crop.x + cell.x * (record.viewHalf?.x ?? camera.right) * (group === "profile" && cell.row ? -1 : 1),
            y: crop.y + cell.y * (record.viewHalf?.y ?? camera.top) };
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
        if (hits[cell.col]) layer.value = String(meshes.indexOf(hits[cell.col]));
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
      function clearOverrides() {
        for (const mesh of hidden) mesh.visible = true;
        hidden.clear();
        frozen.clear();
      }
      listen(el("Restore"), "click", () => {
        clearOverrides();
        draw();
      });
      const filename = () => ["expressions", sha256.slice(0, 12), group, region.value, record.mode,
        record.reference?.sha256.slice(0, 12), record.layers?.map(m => m.index).join("_"),
        record.third, record.boost && "enhanced", record.kind, record.sampleId != null && "s" + record.sampleId,
        record.angle && record.angle + "deg", crop.zoom > 1 && crop.zoom + "x", detail() && !poseSelect.hidden && poseSelect.value].filter(Boolean).join("-");
      listen(el("ResetDetail"), "click", reset);
      listen(probe, "click", () => {
        sampling = !sampling;
        probe.setAttribute("aria-pressed", sampling);
        canvas.style.cursor = sampling ? "crosshair" : "zoom-in";
        draw();
      });
      listen(el("Clear"), "click", () => { points = []; draw(); });
      listen(poseSelect, "change", () => { points = []; draw(); });
      for (const field of [el("Before"), el("After")]) listen(field, "change", reset);
      for (const field of [markers, ink, guide, cover, layer, third, lashKind, boost]) listen(field, "change", draw);
      listen(el("Save"), "click", () => {
        const name = filename();
        canvas.toBlob(blob => { if (blob) download(blob, name + ".png"); });
      });
      listen(el("Json"), "click", () => download(new Blob([JSON.stringify(record, null, 2)],
        { type: "application/json" }), filename() + ".json"));
      for (const tab of tabs) listen(tab, "click", () => choose(tab));
      for (const select of [mode, hold, vowel]) listen(select, "change", draw);
      for (const select of [region, angle]) listen(select, "change", reset);
      listen(dialog, "lightingchange", () => { sample = null; review?.invalidate(); draw(); });
      el("Load").disabled = false;
      angle.value = "0";
      mode.value = "studio";
      hold.value = ".7";
      vowel.value = "aa";
      el("Tools").hidden = dialog.querySelector("footer").hidden = false;
      choose(faceTrial && paired ? tabs.find(t => t.value === "compare") : tabs[0]);
    } catch (err) {
      if (!signal.aborted) status("检查失败 · " + err.message, true);
    }
  };
  return () => dialog.open;
}
