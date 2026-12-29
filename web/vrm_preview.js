// SPDX-License-Identifier: Apache-2.0
import { checkedPreview, previewVersions, previewTriangles } from "./vrm_guide.js";
import { setupReleaseTextures } from "./release_textures.js";
import { setupAvatarReduction } from "./avatar_reduction.js";
import { createFlow, releaseProgress } from "./flow_guide.js";
import { connectLights } from "/preview_lighting.js";
import { guardedFetch } from "./impact.js";
import { showRegression } from "./regression.js";
import { setupExpressionInspection } from "./expression_inspection.js";
import { library, bindMotions, loadMotions } from "./motion_library.js";
import { FPS, handPose } from "./skirt_motion.js";
import { createSkirtDynamics } from "./skirt_dynamics.js";
import { createSkirtInspection } from "./skirt_weights.js";
import { setupVisualInspection } from "/visual_inspection.js";
import { createGazePanel } from "./gaze.js";
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { VRMLoaderPlugin, VRMUtils } from "@pixiv/three-vrm";

const FINGER_GROUPS = [
  ["ThumbMetacarpal", "ThumbProximal", "ThumbDistal"],
  ["IndexProximal", "IndexIntermediate", "IndexDistal"],
  ["MiddleProximal", "MiddleIntermediate", "MiddleDistal"],
  ["RingProximal", "RingIntermediate", "RingDistal"],
  ["LittleProximal", "LittleIntermediate", "LittleDistal"],
];

const EXPR_PRESETS = [
  "happy",
  "relaxed",
  "surprised",
  "angry",
  "sad",
  "blink",
  "blinkLeft",
  "blinkRight",
  "aa",
  "ih",
  "ou",
  "ee",
  "oh",
];

const VOWEL_SEQUENCE = ["aa", "ih", "ou", "ee", "oh"];

export function createVrmPreviewController(els) {
  const {
    container,
    loadingBanner,
    errorBanner,
    metaSummary,
    downloadLink,
    cameraButtons,
    pauseBtn,
    speedSlider,
    speedVal,
    physicsToggle,
    helpersToggle,
    dragToggle,
    resetPhysicsBtn,
    autoBlinkToggle,
    autoTalkToggle,
    exprButtons = [],
    exprSliders = [],
    resetExprBtn,
    metaNameInput,
    metaVersionInput,
    metaAuthorsInput,
    metaReferencesInput,
    metaCopyrightInput,
    metaContactInput,
    metaOtherLicenseUrlInput,
    metaThirdPartyLicensesInput,
    metaAvatarPermSelect,
    metaCommercialSelect,
    metaCreditSelect,
    metaModSelect,
    metaRedistToggle,
    exportReleaseBtn,
    exportStatus,
    releaseDownloads,
    relThumbPreview,
    relDownloadVrm,
    relDownloadBlend,
    relDownloadBundle,
    rigPanel,
    exprPanel,
    releasePanel,
    bodyCamGroup,
    faceCamGroup,
    vrmaInput,
    clearVrmaBtn,
    vrmaStatus,
    onRevisionUpdated,
  } = els;

  let active = false;
  let viewMode = "rig"; // "rig" | "expressions" | "vrm"
  let rafId = null;
  let currentVrm = null;
  let currentVrmUrl = null;
  let versionFiles, versions = [], activeSource, pending = 0, trialUrl;
  const bar = document.getElementById("vrmVersions");
  const picker = document.getElementById("vrmVersion");
  const count = document.getElementById("vrmTriangles");
  const refresh = document.getElementById("vrmTrials");
  const hint = document.getElementById("vrmVersionHint");
  const previewProject = () => ({...els.getProject(), previewSource:activeSource});
  let vrmaMixer = null;
  let vrmaAction = null;
  let activeProjectId = null;
  let activeProjectRevision = null;
  const hipsRest = new THREE.Vector3();
  let playMotion = null;
  let activeMotion = "stride";
  let paused = false;
  let animTime = 0;
  let animSpeed = 1.0;
  let physicsEnabled = true;
  let dragModeEnabled = false;

  let autoBlinkEnabled = autoBlinkToggle ? autoBlinkToggle.checked : true;
  let autoTalkEnabled = autoTalkToggle ? autoTalkToggle.checked : false;
  let activeExprPreset = "neutral";
  let blinkCooldown = 2.6;
  let blinkProgress = -1;
  let talkPhase = 0;
  const manualExprWeights = Object.fromEntries(EXPR_PRESETS.map((k) => [k, 0]));

  const scene = new THREE.Scene();

  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.NoToneMapping;
  container.appendChild(renderer.domElement);
  const dynamics = createSkirtDynamics(renderer, scene, previewProject);
  const skirtInspection = createSkirtInspection(renderer, previewProject);
  const gaze = createGazePanel(document.getElementById("gazePanel"), renderer.domElement);

  try {
    const pmrem = new THREE.PMREMGenerator(renderer);
    scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    pmrem.dispose();
  } catch {
    // Fallback to directional + hemisphere lights
  }

  const camera = new THREE.PerspectiveCamera(32, 1, 0.04, 50);
  camera.position.set(0, 0.92, 2.75);

  const orbit = new OrbitControls(camera, renderer.domElement);
  orbit.enableDamping = true;
  orbit.dampingFactor = 0.1;
  orbit.target.set(0, 0.80, 0);
  orbit.update();

  connectLights(scene, "vrm");

  const grid = new THREE.GridHelper(3.4, 34, 0xb8bed0, 0xd4d8e4);
  grid.position.y = 0.0;
  scene.add(grid);

  const vrmRoot = new THREE.Group();
  const trials = setupAvatarReduction(els.getProject, els.requestRework, els.openTrial, (workspace, count, viewer) => {
    textures.choose(workspace, count, viewer);
    visitRelease("publish");
    document.getElementById("relTextureSource").scrollIntoView({block:"nearest"});
  }, updateVersions);
  const partNames = new WeakMap();
  scene.add(vrmRoot);

  const helperRoot = new THREE.Group();
  helperRoot.visible = false;
  scene.add(helperRoot);

  const contour = document.getElementById("vrmContour"), regression = document.getElementById("rgDialog");
  contour.onclick = () => showRegression(renderer, scene, [{ url: currentVrmUrl, label: "当前预览" }],
    !vrmaMixer && library[activeMotion] ? activeMotion : "squat", els.getProject().id, null,
    !document.body.classList.contains("rw-viewer") && viewMode === "rig" && activeSource === "master" ? els.getProject() : null);
  const visualButton = document.getElementById("vrmVisual");
  const structure = document.getElementById("exprInspect");
  const checkingFace = setupExpressionInspection(structure, renderer, scene, () => ({
    ...els.getProject(), url: currentVrmUrl,
  }));
  const inspecting = setupVisualInspection(visualButton, renderer, scene, () => ({
    ...els.getProject(), camera, roots: [vrmRoot],
    label: viewMode === "expressions" ? "表情与眼神" : "动作与物理",
  }));

  const clock = new THREE.Clock();

  function showError(msg) {
    if (!msg) {
      errorBanner.classList.add("hidden");
      errorBanner.textContent = "";
      return;
    }
    errorBanner.textContent = msg;
    errorBanner.classList.remove("hidden");
  }

  function resize() {
    const w = container.clientWidth;
    const h = container.clientHeight;
    if (!w || !h) return;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }
  window.addEventListener("resize", resize);
  if (typeof ResizeObserver !== "undefined") {
    new ResizeObserver(() => resize()).observe(container);
  }

  function getBone(name) {
    return currentVrm?.humanoid?.getNormalizedBoneNode(name) || null;
  }

  function resetAllHumanoidBones() {
    if (!currentVrm?.humanoid?.humanBones) return;
    for (const name of Object.keys(currentVrm.humanoid.humanBones)) {
      const node = getBone(name);
      if (node) {
        node.rotation.set(0, 0, 0);
      }
    }
    const hips = getBone("hips");
    if (hips) {
      hips.position.copy(hipsRest);
    }
  }

  function setRot(name, rx, ry, rz) {
    const n = getBone(name);
    if (n) n.rotation.set(rx, ry, rz);
  }

  function applyBuiltin(t) {
    if (!currentVrm?.humanoid) return;
    resetAllHumanoidBones();

    const hips = getBone("hips");

    if (viewMode === "expressions") {
      // Keep the face in frame even after inspecting a deep crouch or a turn.
      playMotion?.("idle", 0);
      return;
    }
    if (library[activeMotion]) {
      playMotion?.(activeMotion, t * FPS);
      return;
    }

    if (activeMotion === "head_shake") {
      setRot("leftUpperArm", 0.06, -0.20, -0.96);
      setRot("rightUpperArm", 0.06, 0.20, 0.96);
      setRot("leftLowerArm", 0.62, -0.18, -0.04);
      setRot("rightLowerArm", 0.62, 0.18, 0.04);
      const yaw = Math.sin(t * 2.8) * 0.42;
      const roll = Math.sin(t * 1.4) * 0.16;
      const pitch = Math.sin(t * 2.1) * 0.10;
      setRot("neck", pitch * 0.4, yaw * 0.4, roll * 0.4);
      setRot("head", pitch * 0.6, yaw * 0.6, roll * 0.6);
      return;
    }

    if (activeMotion === "hand_check") {
      handPose(setRot, Math.pow(0.5 - 0.5 * Math.cos(t * 2.2), 1.25));
      return;
    }

    if (activeMotion === "jump") {
      const cycle = (t * 1.4) % 1.0;
      let yOff = 0.0;
      let crouch = 0.0;
      if (cycle < 0.25) {
        crouch = Math.sin((cycle / 0.25) * Math.PI);
        yOff = -0.05 * crouch;
      } else if (cycle < 0.75) {
        const u = (cycle - 0.25) / 0.5;
        yOff = 0.22 * Math.sin(u * Math.PI);
      } else {
        const u = (cycle - 0.75) / 0.25;
        crouch = Math.sin(u * Math.PI) * 0.7;
        yOff = -0.04 * crouch;
      }
      if (hips) {
        hips.position.y = hipsRest.y + yOff;
      }
      setRot("leftUpperLeg", -0.38 * crouch, 0.0, 0.04);
      setRot("rightUpperLeg", -0.38 * crouch, 0.0, -0.04);
      setRot("leftLowerLeg", 0.75 * crouch, 0.0, 0.0);
      setRot("rightLowerLeg", 0.75 * crouch, 0.0, 0.0);
      setRot("leftUpperArm", 0.0, -0.45, -1.02 + (yOff > 0.02 ? 0.55 : -0.06));
      setRot("rightUpperArm", 0.0, 0.45, 1.02 - (yOff > 0.02 ? 0.55 : -0.06));
    }
  }

  function focusCamera(preset) {
    const rootOffset = vrmRoot.position;
    if (["front", "back", "side"].includes(preset)) {
      // Fit overhead gestures without changing the user's orbit between clips.
      const height = hipsRest.y || .9;
      const distance = height * Math.max(1.24, 1.04 / camera.aspect) /
        Math.tan(THREE.MathUtils.degToRad(camera.fov / 2));
      orbit.target.copy(rootOffset).y += height * 1.10;
      const yaw = preset === "front" ? 0 : preset === "back" ? Math.PI : Math.PI / 2;
      camera.position.set(distance * Math.sin(yaw), height * .1, distance * Math.cos(yaw)).add(orbit.target);
      orbit.update();
      return;
    }
    if (!currentVrm?.humanoid) return;

    currentVrm.scene.updateMatrixWorld(true);
    const isHeadPreset = preset === "head" || preset === "head_up" || preset === "head_left" || preset === "head_right";
    const focusBoneName = isHeadPreset ? "head" : preset === "left_hand" ? "leftHand" : "rightHand";
    const node = getBone(focusBoneName);
    if (!node) return;
    const wp = new THREE.Vector3();
    node.getWorldPosition(wp);
    if (preset === "head") {
      orbit.target.set(wp.x, wp.y + 0.05, wp.z);
      camera.position.set(wp.x + 0.04, wp.y + 0.08, wp.z + 0.68);
    } else if (preset === "head_up") {
      orbit.target.set(wp.x, wp.y + 0.05, wp.z);
      camera.position.set(wp.x + 0.05, wp.y - 0.14, wp.z + 0.58);
    } else if (preset === "head_left") {
      orbit.target.set(wp.x, wp.y + 0.05, wp.z);
      camera.position.set(wp.x + 0.44, wp.y + 0.08, wp.z + 0.50);
    } else if (preset === "head_right") {
      orbit.target.set(wp.x, wp.y + 0.05, wp.z);
      camera.position.set(wp.x - 0.44, wp.y + 0.08, wp.z + 0.50);
    } else {
      const sideSign = preset === "left_hand" ? 0.06 : -0.06;
      orbit.target.copy(wp);
      camera.position.set(wp.x + sideSign, wp.y - 0.04, wp.z + 0.46);
    }
    orbit.update();
  }

  // Horizontal drag interaction (for testing SpringBone whip & settle)
  const raycaster = new THREE.Raycaster();
  let press;
  renderer.domElement.addEventListener("pointerdown", event => {
    press = [event.clientX, event.clientY];
  });
  renderer.domElement.addEventListener("click", event => {
    if (viewMode !== "vrm" || !currentVrm || !press ||
        Math.hypot(press[0]-event.clientX, press[1]-event.clientY) > 4 ||
        !document.getElementById("avPanel").open) return;
    const r = renderer.domElement.getBoundingClientRect();
    raycaster.setFromCamera(new THREE.Vector2(2*(event.clientX-r.left)/r.width-1,
      1-2*(event.clientY-r.top)/r.height),camera);
    const hit = raycaster.intersectObject(currentVrm.scene,true).find(h => h.object.isMesh && h.object.visible);
    for (let obj = hit?.object; obj; obj = obj.parent) {
      if (partNames.has(obj)) return trials.pick(partNames.get(obj));
    }
  });
  const dragPlane = new THREE.Plane(new THREE.Vector3(0, 1, 0), 0);
  const pointerNdc = new THREE.Vector2();
  const hitPoint = new THREE.Vector3();
  const dragStartHit = new THREE.Vector3();
  const rootStartPos = new THREE.Vector3();
  let isDraggingModel = false;

  function intersectFloor(ev, outVec) {
    const rect = renderer.domElement.getBoundingClientRect();
    pointerNdc.x = ((ev.clientX - rect.left) / rect.width) * 2 - 1;
    pointerNdc.y = -((ev.clientY - rect.top) / rect.height) * 2 + 1;
    raycaster.setFromCamera(pointerNdc, camera);
    return raycaster.ray.intersectPlane(dragPlane, outVec) !== null;
  }

  renderer.domElement.addEventListener("pointerdown", (ev) => {
    if (!active || !currentVrm) return;
    if (ev.button !== 0) return;
    if (!dragModeEnabled && !ev.shiftKey) return;
    if (!intersectFloor(ev, hitPoint)) return;
    isDraggingModel = true;
    orbit.enabled = false;
    dragStartHit.copy(hitPoint);
    rootStartPos.copy(vrmRoot.position);
    renderer.domElement.setPointerCapture(ev.pointerId);
    renderer.domElement.style.cursor = "grabbing";
  });

  renderer.domElement.addEventListener("pointermove", (ev) => {
    if (!isDraggingModel) return;
    if (!intersectFloor(ev, hitPoint)) return;
    const dx = hitPoint.x - dragStartHit.x;
    const dz = hitPoint.z - dragStartHit.z;
    vrmRoot.position.x = THREE.MathUtils.clamp(rootStartPos.x + dx, -1.2, 1.2);
    vrmRoot.position.z = THREE.MathUtils.clamp(rootStartPos.z + dz, -1.2, 1.2);
  });

  function endDrag(ev) {
    if (!isDraggingModel) return;
    isDraggingModel = false;
    orbit.enabled = true;
    renderer.domElement.style.cursor = dragModeEnabled ? "grab" : "auto";
    if (ev && renderer.domElement.hasPointerCapture(ev.pointerId)) {
      renderer.domElement.releasePointerCapture(ev.pointerId);
    }
  }
  renderer.domElement.addEventListener("pointerup", endDrag);
  renderer.domElement.addEventListener("pointercancel", endDrag);

  function stopExternalVrma() {
    if (vrmaAction) {
      vrmaAction.stop();
      vrmaAction = null;
    }
    if (vrmaMixer) {
      vrmaMixer.stopAllAction();
      vrmaMixer = null;
    }
    clearVrmaBtn?.classList.add("hidden");
  }

  function disposeCurrentVrm() {
    if (trialUrl) URL.revokeObjectURL(trialUrl);
    trialUrl = currentVrmUrl = activeSource = null;
    gaze.load(null);
    playMotion = null;
    stopExternalVrma();
    if (currentVrm) {
      vrmRoot.remove(currentVrm.scene);
      VRMUtils.deepDispose(currentVrm.scene);
      currentVrm = null;
    }
    while (helperRoot.children.length > 0) {
      const child = helperRoot.children[0];
      child.traverse((node) => {
        node.geometry?.dispose?.();
        if (node.material) {
          const mats = Array.isArray(node.material) ? node.material : [node.material];
          mats.forEach((m) => m?.dispose?.());
        }
      });
      helperRoot.remove(child);
    }
    vrmRoot.position.set(0, 0, 0);
  }

  const drawRelease = createFlow(releasePanel, "验收与发布步骤",
    { check: "检查预览", publish: "署名与许可", download: "下载成品" }, visitRelease);
  let release;
  function visitRelease(step) {
    const { preview, current, downloads } = release;
    const disabled = [];
    if (!downloads.length) disabled.push("download");
    if (!preview) disabled.push("publish");
    const progress = downloads.length ? "已有导出记录" : "尚未正式导出";
    const download = ["查看已导出文件", () => visitRelease("download")];
    if (step === "check") {
      drawRelease(step, { progress, disabled,
        title: preview ? "最后看看完整角色" : "先生成角色预览",
        hint: preview ? "核对动作、表情和材质。不加附件可以直接填写署名与许可，填写后再导出本地文件。"
          : "回到绑骨与物理，完成绑定后再来验收。",
        action: preview ? ["填写署名与许可 →", () => visitRelease("publish")]
          : ["去绑骨与物理", () => els.navigate("rig")],
        more: [downloads.length && download, preview && ["回看表情", () => els.navigate("expressions")]] });
    } else if (step === "publish") {
      drawRelease(step, { progress, disabled, title: "确认作者和使用范围",
        hint: "填写名称和作者，逐项核对许可。可先试压对照贴图。底部按钮会把信息写入模型，生成 VRM、Blender 工程和 ZIP，文件都留在本机。",
        more: [downloads.length && download] });
    } else {
      const archive = downloads.includes("release_bundle");
      drawRelease(step, { progress, disabled, title: current ? "下载已导出的角色" : "查看上次导出",
        hint: current ? "下方可单独下载文件。修改模型、署名或许可后，需要重新导出。"
          : "这些是上次导出的文件，可能与当前预览不同。要包含最新修改，请重新检查并导出。",
        action: archive ? "vrmRelDownloadBundle" : downloads.includes("release_vrm") ? "vrmRelDownloadVrm" : "vrmRelDownloadBlend",
        more: [preview && ["检查预览并重新导出", () => visitRelease("check")]] });
    }
  }

  const textures = setupReleaseTextures(() => ({ id: activeProjectId, revision: activeProjectRevision }));
  function syncReleaseUi(data) {
    textures.sync(data);
    const meta = data?.release_meta || {};
    const files = data?.files || {};
    if (metaNameInput && meta.name) {
      metaNameInput.value = meta.name;
    } else if (metaNameInput && !metaNameInput.value && data?.project?.name) {
      metaNameInput.value = data.project.name;
    }
    if (metaVersionInput && meta.version) metaVersionInput.value = meta.version;
    if (metaAuthorsInput && Array.isArray(meta.authors)) {
      metaAuthorsInput.value = meta.authors.join(", ");
    }
    if (metaReferencesInput && Array.isArray(meta.references)) {
      metaReferencesInput.value = meta.references.join(", ");
    }
    if (metaCopyrightInput && meta.copyright_information !== undefined) {
      metaCopyrightInput.value = meta.copyright_information;
    }
    if (metaContactInput && meta.contact_information !== undefined) {
      metaContactInput.value = meta.contact_information;
    }
    if (metaOtherLicenseUrlInput && meta.other_license_url !== undefined) {
      metaOtherLicenseUrlInput.value = meta.other_license_url;
    }
    if (metaThirdPartyLicensesInput && meta.third_party_licenses !== undefined) {
      metaThirdPartyLicensesInput.value = meta.third_party_licenses;
    }
    if (metaAvatarPermSelect && meta.avatar_permission) {
      metaAvatarPermSelect.value = meta.avatar_permission;
    }
    if (metaCommercialSelect && meta.commercial_usage) {
      metaCommercialSelect.value = meta.commercial_usage;
    }
    if (metaCreditSelect && meta.credit_notation) {
      metaCreditSelect.value = meta.credit_notation;
    }
    if (metaModSelect && meta.modification) {
      metaModSelect.value = meta.modification;
    }
    if (metaRedistToggle && meta.allow_redistribution !== undefined) {
      metaRedistToggle.checked = Boolean(meta.allow_redistribution);
    }

    const hasAnyRelease = Boolean(
      files.release_vrm || files.release_blend || files.release_bundle || files.release_thumbnail
    );
    if (releaseDownloads) {
      releaseDownloads.classList.toggle("hidden", !hasAnyRelease);
    }
    const ts = Date.now();
    const bindLink = (el, url) => {
      if (!el) return;
      if (url) {
        el.href = `${url}?t=${ts}`;
        el.classList.remove("hidden");
      } else {
        el.classList.add("hidden");
      }
    };
    bindLink(relDownloadVrm, files.release_vrm);
    bindLink(relDownloadBlend, files.release_blend);
    bindLink(relDownloadBundle, files.release_bundle);
    release = releaseProgress(files);
    visitRelease(release.step);
    if (relThumbPreview) {
      if (files.release_thumbnail) {
        relThumbPreview.src = `${files.release_thumbnail}?t=${ts}`;
        relThumbPreview.classList.remove("hidden");
      } else {
        relThumbPreview.classList.add("hidden");
      }
    }
  }

  function updateVersions(candidates = []) {
    const selected = picker.disabled ? picker.value : activeSource;
    versions = previewVersions(versionFiles, candidates);
    picker.replaceChildren(...versions.map(v => new Option(v.label, v.key)));
    picker.value = selected || "";
    if (selected && !picker.value) {
      // The viewed trial was discarded. Leave no stale model under another label.
      loadVersion(versions.find(v => v.url === versionFiles.vrm_preview), true);
    }
    hint.textContent = "仅切换预览，不改变发布选择";
  }

  refresh.onclick = async () => {
    const files = versionFiles, session = els.getProject();
    refresh.disabled = true;
    hint.textContent = "正在核对同版候选…";
    try {
      const result = await els.requestRework(session, "avatar-list");
      if (files !== versionFiles || session.revision !== els.getProject().revision) return;
      updateVersions(result.candidates);
      if (!versions.some(v => !v.url)) hint.textContent = "当前版本没有可查看的减面候选";
    } catch (err) {
      if (files === versionFiles) hint.textContent = err.message;
    } finally {
      if (files === versionFiles) refresh.disabled = false;
    }
  };
  picker.onchange = () => loadVersion(versions.find(v => v.key === picker.value), true, true);

  async function candidateUrl(workspace) {
    const session = els.getProject();
    const data = await els.requestRework(session, "inspect", {workspace});
    if (!data.task.avatar || !data.preview || data.problems.length || data.task.status !== "open")
      throw Error("候选已变化，请刷新候选。");
    const blob = await checkedPreview("/api/projects/" + encodeURIComponent(session.id) +
      "/files/.rework/" + workspace + "/files/exports/avatar_preview.vrm", data.preview);
    if (session.revision !== els.getProject().revision) throw Error("项目版本已变化，请刷新。");
    return URL.createObjectURL(blob);
  }

  async function loadProjectData(data, forceReload = false) {
    trials.reset();
    forceReload ||= picker.disabled || activeProjectRevision !== data.project?.revision;
    if (data?.project?.id) {
      if (activeProjectId !== data.project.id) {
        // Never carry another creator's identity or permissions to a new project.
        for (const field of releasePanel.querySelectorAll("input, select, textarea")) {
          if (field.type === "checkbox") field.checked = field.defaultChecked;
          else if (field.tagName === "SELECT") field.selectedIndex = 0;
          else field.value = field.defaultValue;
        }
        exportStatus.textContent = "";
      }
      activeProjectId = data.project.id;
    }
    if (data?.project?.revision !== undefined) {
      activeProjectRevision = data.project.revision;
    }
    syncReleaseUi(data);
    versionFiles = data.files || {};
    const url = versionFiles.vrm_preview;
    const review = url?.startsWith("blob:");
    bar.hidden = !url || review;
    refresh.hidden = !versionFiles.vrm_master;
    refresh.disabled = false;
    activeSource = null;
    picker.disabled = false;
    updateVersions();
    const version = versions.find(v => v.url === url);
    return loadVersion(review ? {url} : version, forceReload, review && !!currentVrm);
  }

  async function loadVersion(version, forceReload, keepCamera = false) {
    const seq = ++pending;
    showError("");
    picker.value = version?.key || "";
    structure.disabled = contour.disabled = visualButton.disabled = true;
    skirtInspection.setSource(null);
    dynamics.setSource(null);
    if (downloadLink) downloadLink.classList.add("hidden");
    if (!version) {
      count.textContent = "";
      picker.disabled = false;
      disposeCurrentVrm();
      syncMotion();
      metaSummary.textContent = "尚未生成预览 VRM，请先在第 5 页「绑骨物理」完成装配导出。";
      loadingBanner.textContent =
        viewMode === "expressions"
          ? "尚未生成 VRM 预览：请先在第 5 页完成绑骨物理装配后再进入第 6 页制作表情。"
          : viewMode === "vrm"
          ? "尚未生成 VRM 预览：请先完成第 5 页绑骨物理后即可总检并发布。"
          : "完成绑定后，角色会在这里试演动作。";
      loadingBanner.classList.remove("hidden");
      return;
    }

    if (!forceReload && !picker.disabled && currentVrmUrl === version.url && currentVrm) {
      activeSource = version.key;
      structure.disabled = contour.disabled = visualButton.disabled = picker.disabled = false;
      skirtInspection.setSource(currentVrmUrl);
      dynamics.setSource(currentVrmUrl);
      downloadLink?.classList.remove("hidden");
      loadingBanner.classList.add("hidden");
      return;
    }

    picker.disabled = true;
    count.textContent = "载入中…";
    loadingBanner.textContent = "正在载入" + (version.label || "验收模型") + "…";
    loadingBanner.classList.remove("hidden");
    let objectUrl;
    try {
      const vrmUrl = version.url || (objectUrl = await candidateUrl(version.key));
      if (seq !== pending) return;
      const source = vrmUrl.startsWith("blob:") ? vrmUrl : vrmUrl + "?t=" + Date.now();
      const banks = await loadMotions().catch(() => null);
      const nextHelperRoot = new THREE.Group();
      const loader = new GLTFLoader();
      loader.register((parser) => new VRMLoaderPlugin(parser, { helperRoot: nextHelperRoot }));

      const gltf = await new Promise((resolve, reject) => {
        loader.load(source, resolve, undefined, reject);
      });

      if (seq !== pending) {
        VRMUtils.deepDispose(gltf.scene);
        return;
      }
      const triangles = previewTriangles(gltf.parser.json);
      const vrm = gltf.userData.vrm;
      if (!vrm) {
        throw new Error("未能从文件解析出 VRM 1.0 数据");
      }

      VRMUtils.removeUnnecessaryVertices(gltf.scene);
      VRMUtils.combineSkeletons(gltf.scene);
      VRMUtils.rotateVRM0(vrm);

      vrm.scene.traverse((obj) => {
        obj.frustumCulled = false;
        const idx = gltf.parser.associations.get(obj)?.nodes;
        const node = gltf.parser.json.nodes[idx];
        if (node?.mesh != null) partNames.set(obj, node.name);
      });

      disposeCurrentVrm();
      currentVrm = vrm;
      gaze.load(vrm, gltf.parser.json.extensions?.VRMC_vrm?.lookAt);
      currentVrmUrl = vrmUrl;
      activeSource = version.key;
      trialUrl = objectUrl;
      count.textContent = triangles.toLocaleString("en-US") + " 面";
      skirtInspection.setSource(vrmUrl);
      dynamics.setSource(vrmUrl);
      if (downloadLink) {
        downloadLink.href = source;
        downloadLink.download = trialUrl ? "trial-" + version.key.slice(0,8) + ".vrm" : vrmUrl.split("/").pop();
        downloadLink.classList.remove("hidden");
      }
      vrmRoot.add(vrm.scene);

      while (nextHelperRoot.children.length > 0) {
        const h = nextHelperRoot.children[0];
        h.traverse((node) => {
          if (node.material) {
            const mats = Array.isArray(node.material) ? node.material : [node.material];
            mats.forEach((m) => {
              m.depthTest = false;
              m.transparent = true;
              m.opacity = 0.85;
            });
          }
          node.renderOrder = 999;
        });
        helperRoot.add(h);
      }
      helperRoot.visible = Boolean(helpersToggle?.checked);

      const hipsNode = getBone("hips");
      if (hipsNode) hipsRest.copy(hipsNode.position);
      playMotion = banks && hipsNode ? bindMotions(vrm.humanoid, banks) : null;
      syncMotion();

      // Reset pose & spring state cleanly on first frame
      animTime = 0;
      applyBuiltin(0);
      applyExpressions(0);
      vrm.update(0);
      vrm.springBoneManager?.reset();

      const meta = vrm.meta || {};
      const boneCount = Object.keys(vrm.humanoid?.humanBones || {}).length;
      // A release can be opened without the rigging sidecar. Count the
      // serialized chains, not the runtime manager's individual joints.
      const physics = gltf.parser.json.extensions?.VRMC_springBone;
      const springCount = physics?.springs?.length ?? 0;
      const colliderCount = physics?.colliders?.length ?? 0;
      const exprMap = vrm.expressionManager?.expressionMap || {};
      const exprCount = Object.entries(exprMap).filter(([k, expr]) => {
        if (!expr) return false;
        const binds = expr._binds || expr.binds;
        if (Array.isArray(binds)) return binds.length > 0;
        if (typeof binds?.size === "number") return binds.size > 0;
        return !["neutral", "lookUp", "lookDown", "lookLeft", "lookRight"].includes(k);
      }).length;


      let mtoonMatCount = 0;
      let totalMatSet = new Set();
      vrm.scene.traverse((obj) => {
        if (!obj.isMesh || !obj.material) return;
        const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
        mats.forEach((mat) => {
          if (!mat || totalMatSet.has(mat.uuid)) return;
          totalMatSet.add(mat.uuid);
          if (mat.isMToonMaterial || mat.type === "MToonMaterial" || mat.userData?.vrmMaterialProperties) {
            mtoonMatCount += 1;
          }
        });
      });
      const shownPbr = Math.max(0, totalMatSet.size - mtoonMatCount);

      metaSummary.innerHTML =
        `<div><strong>名称：</strong>${meta.name || "VRM Avatar"}</div>` +
        `<div><strong>规范：</strong>VRM ${meta.metaVersion || "1.0"} · ` +
        `<strong>人形骨：</strong>${boneCount} · ` +
        `<strong>表情：</strong>${exprCount}</div>` +
        `<div><strong>物理链：</strong>${springCount} · ` +
        `<strong>碰撞体：</strong>${colliderCount} · ` +
        `<strong>MToon：</strong>${mtoonMatCount} · ` +
        `<strong>PBR：</strong>${shownPbr}</div>`;

      structure.disabled = contour.disabled = visualButton.disabled = false;
      if (!keepCamera) focusCamera(viewMode === "expressions" ? "head" : "front");
    } catch (err) {
      if (seq !== pending) return;
      disposeCurrentVrm();
      metaSummary.textContent = count.textContent = "未载入";
      picker.value = "";
      showError(`VRM 加载失败：${err.message || err}`);
    } finally {
      if (objectUrl && objectUrl !== trialUrl) URL.revokeObjectURL(objectUrl);
      if (seq === pending) {
        picker.disabled = false;
        loadingBanner.classList.add("hidden");
      }
    }
  }

  const groups = document.getElementById("motionGroups");
  const gridButtons = document.getElementById("motionGrid");
  const review = document.getElementById("motionReview");
  const caption = document.getElementById("motionCaption");
  const motions = { ...library };
  for (const [id, label] of Object.entries({
    tpose: "原始 T-Pose", head_shake: "左右摇头", hand_check: "抬手看手指", jump: "轻跳重力",
  })) motions[id] = { label, group: "专项" };

  function showGroup(group) {
    for (const btn of groups.children) btn.setAttribute("aria-pressed", btn.textContent === group);
    for (const btn of gridButtons.children) btn.hidden = motions[btn.dataset.motion].group !== group;
  }

  function syncMotion() {
    for (const btn of gridButtons.children) {
      const active = !vrmaMixer && activeMotion === btn.dataset.motion;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-pressed", active);
    }
    const c = motions[activeMotion];
    const arranged = ["wave", "waveHigh", "reach", "squat"].includes(activeMotion);
    const source = arranged ? "编排 · 100STYLE 底姿" :
      c.source === "accad" ? "ACCAD" : c.source ? "100STYLE" : "专项检查";
    const hint = c.transition === "once" ? " · 单次，点动作重播" : "";
    caption.textContent = vrmaMixer ? "外部动作 · 点任一动作切回" :
      currentVrm && c.source && !playMotion ? "动作库未载入，请刷新或使用专项检查。" :
      c.label + " · " + source + hint;
    review.disabled = !playMotion || !c.source || !!vrmaMixer;
  }

  function selectMotion(id) {
    stopExternalVrma();
    activeMotion = id;
    animTime = 0;
    showGroup(motions[id].group);
    syncMotion();
    if (vrmaStatus) vrmaStatus.textContent = "正在使用内置动作检验";
    applyBuiltin(0);
    currentVrm?.update(0);
    currentVrm?.springBoneManager?.reset();
  }
  for (const name of new Set(Object.values(motions).map(m => m.group))) {
    const btn = document.createElement("button");
    btn.textContent = name;
    btn.onclick = () => showGroup(name);
    groups.append(btn);
  }
  for (const [id, c] of Object.entries(motions)) {
    const btn = document.createElement("button");
    btn.className = "motion-btn";
    btn.dataset.motion = id;
    btn.textContent = c.label;
    btn.onclick = () => selectMotion(id);
    gridButtons.append(btn);
  }
  showGroup(motions[activeMotion].group);
  syncMotion();
  review.onclick = () => dynamics.open(activeMotion);
  clearVrmaBtn?.addEventListener("click", () => selectMotion(activeMotion));

  vrmaInput?.addEventListener("change", async () => {
    const file = vrmaInput.files?.[0];
    vrmaInput.value = "";
    if (!file) return;
    if (!currentVrm) {
      if (vrmaStatus) vrmaStatus.textContent = "请先生成并加载预览 VRM 后再导入 .vrma 动作";
      return;
    }
    if (vrmaStatus) vrmaStatus.textContent = `正在加载 ${file.name}…`;
    const objUrl = URL.createObjectURL(file);
    try {
      const { VRMAnimationLoaderPlugin, createVRMAnimationClip } = await import("@pixiv/three-vrm-animation");
      const vrmaLoader = new GLTFLoader();
      vrmaLoader.register((parser) => new VRMAnimationLoaderPlugin(parser));
      const gltf = await new Promise((resolve, reject) => {
        vrmaLoader.load(objUrl, resolve, undefined, reject);
      });
      const vrmAnim = gltf.userData?.vrmAnimations?.[0];
      if (!vrmAnim) {
        throw new Error("文件中未找到 VRMAnimation (VRMC_vrm_animation) 数据");
      }
      stopExternalVrma();
      resetAllHumanoidBones();
      gaze.reset();
      const clip = createVRMAnimationClip(vrmAnim, currentVrm);
      vrmaMixer = new THREE.AnimationMixer(currentVrm.scene);
      vrmaAction = vrmaMixer.clipAction(clip);
      vrmaAction.play();
      syncMotion();
      clearVrmaBtn?.classList.remove("hidden");
      if (vrmaStatus) vrmaStatus.textContent = `正在播放外部动作：${file.name}`;
    } catch (err) {
      if (vrmaStatus) vrmaStatus.textContent = `动作加载失败：${err.message || err}`;
    } finally {
      URL.revokeObjectURL(objUrl);
    }
  });

  cameraButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      cameraButtons.forEach((b) => b.classList.toggle("active", b === btn));
      focusCamera(btn.dataset.focus || "front");
    });
  });

  pauseBtn.addEventListener("click", () => {
    paused = !paused;
    pauseBtn.textContent = paused ? "继续动作" : "暂停动作";
  });

  speedSlider.addEventListener("input", () => {
    animSpeed = Number(speedSlider.value) || 1.0;
    speedVal.textContent = `${animSpeed.toFixed(2)}×`;
  });

  physicsToggle.addEventListener("change", () => {
    physicsEnabled = physicsToggle.checked;
    if (!physicsEnabled) {
      currentVrm?.springBoneManager?.reset();
    }
  });

  helpersToggle.addEventListener("change", () => {
    helperRoot.visible = helpersToggle.checked;
  });

  dragToggle.addEventListener("change", () => {
    dragModeEnabled = dragToggle.checked;
    renderer.domElement.style.cursor = dragModeEnabled ? "grab" : "auto";
  });

  function syncExpressionUi() {
    exprButtons.forEach((btn) => {
      btn.classList.toggle("active", Boolean(activeExprPreset) && btn.dataset.expr === activeExprPreset);
    });
    exprSliders.forEach((slider) => {
      const name = slider.dataset.expr;
      const v = Number(manualExprWeights[name] || 0);
      slider.value = v.toFixed(2);
      const valSpan = document.querySelector(`[data-expr-val="${name}"]`);
      if (valSpan) {
        valSpan.textContent = v.toFixed(2);
        valSpan.classList.toggle("active", v > 0);
      }
    });
  }

  function clearManualExpressions() {
    for (const k of EXPR_PRESETS) {
      manualExprWeights[k] = 0;
    }
  }

  function applyExpressions(dt) {
    const mgr = currentVrm?.expressionManager;
    if (!mgr) return;

    const outWeights = { ...manualExprWeights };

    // Auto natural blink unless eye-closing preset/wink already active
    if (
      autoBlinkEnabled &&
      outWeights.happy < 0.35 &&
      outWeights.relaxed < 0.35 &&
      outWeights.blinkLeft < 0.2 &&
      outWeights.blinkRight < 0.2
    ) {
      if (blinkProgress >= 0) {
        blinkProgress += dt;
        const closeDur = 0.08;
        const openDur = 0.10;
        const totalDur = closeDur + openDur;
        let pulse = 0;
        if (blinkProgress < closeDur) {
          pulse = blinkProgress / closeDur;
        } else if (blinkProgress < totalDur) {
          pulse = 1 - (blinkProgress - closeDur) / openDur;
        } else {
          blinkProgress = -1;
          blinkCooldown = 3.0 + Math.random() * 1.6;
        }
        outWeights.blink = Math.max(outWeights.blink || 0, Math.max(0, Math.min(1, pulse)));
      } else {
        blinkCooldown -= dt;
        if (blinkCooldown <= 0) {
          blinkProgress = 0;
        }
      }
    }

    // Optional vowel lip-sync loop (A/I/U/E/O)
    if (autoTalkEnabled) {
      talkPhase += dt * 5.5;
      const idx = Math.floor(talkPhase) % VOWEL_SEQUENCE.length;
      const frac = talkPhase - Math.floor(talkPhase);
      const env = Math.sin(Math.PI * frac) ** 1.1 * 0.85;
      const vKey = VOWEL_SEQUENCE[idx];
      outWeights[vKey] = Math.max(outWeights[vKey] || 0, env);
    }

    for (const k of EXPR_PRESETS) {
      mgr.setValue(k, outWeights[k] || 0);
    }
  }

  // Bind expression controls
  autoBlinkToggle?.addEventListener("change", () => {
    autoBlinkEnabled = autoBlinkToggle.checked;
    if (!autoBlinkEnabled) {
      blinkProgress = -1;
    }
  });

  autoTalkToggle?.addEventListener("change", () => {
    autoTalkEnabled = autoTalkToggle.checked;
    talkPhase = 0;
  });

  exprButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      const target = btn.dataset.expr || "neutral";
      activeExprPreset = target;
      clearManualExpressions();
      if (target !== "neutral" && Object.prototype.hasOwnProperty.call(manualExprWeights, target)) {
        manualExprWeights[target] = 1.0;
      }
      syncExpressionUi();
      applyExpressions(0);
    });
  });

  exprSliders.forEach((slider) => {
    slider.addEventListener("input", () => {
      const target = slider.dataset.expr;
      if (!target) return;
      manualExprWeights[target] = Number(slider.value) || 0;
      activeExprPreset = "";
      syncExpressionUi();
      applyExpressions(0);
    });
  });

  resetExprBtn?.addEventListener("click", () => {
    gaze.reset();
    activeExprPreset = "neutral";
    clearManualExpressions();
    if (autoTalkToggle) {
      autoTalkToggle.checked = false;
      autoTalkEnabled = false;
    }
    syncExpressionUi();
    applyExpressions(0);
  });

  resetPhysicsBtn.addEventListener("click", () => {
    vrmRoot.position.set(0, 0, 0);
    currentVrm?.springBoneManager?.reset();
    cameraButtons.forEach((b) => b.classList.toggle("active", b.dataset.focus === "front"));
    focusCamera("front");
  });

  function collectReleaseMetaForm() {
    return {
      texture_compression: textures.collect(),
      name: (metaNameInput?.value || "").trim(),
      version: (metaVersionInput?.value || "1.0.0").trim() || "1.0.0",
      authors: (metaAuthorsInput?.value || "")
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean),
      references: (metaReferencesInput?.value || "")
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean),
      copyright_information: (metaCopyrightInput?.value || "").trim(),
      contact_information: (metaContactInput?.value || "").trim(),
      other_license_url: (metaOtherLicenseUrlInput?.value || "").trim(),
      third_party_licenses: (metaThirdPartyLicensesInput?.value || "").trim(),
      avatar_permission: metaAvatarPermSelect?.value || "onlyAuthor",
      commercial_usage: metaCommercialSelect?.value || "personalNonProfit",
      credit_notation: metaCreditSelect?.value || "required",
      modification: metaModSelect?.value || "prohibited",
      allow_redistribution: Boolean(metaRedistToggle?.checked),
    };
  }

  async function saveReleaseMetaDraft() {
    if (!activeProjectId) return;
    const res = await fetch(`/api/projects/${encodeURIComponent(activeProjectId)}/release-meta`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(collectReleaseMetaForm()),
    });
    const out = await res.json();
    if (!res.ok) throw new Error(out.error || `保存 VRM 元信息失败 (HTTP ${res.status})`);
    return out.release_meta;
  }

  exportReleaseBtn?.addEventListener("click", async () => {
    if (!activeProjectId) return;
    const metaForm = collectReleaseMetaForm();
    const { name, authors } = metaForm;

    if (!name) {
      if (exportStatus) {
        exportStatus.textContent = "请先填写「模型名称」。";
        exportStatus.className = "save-status err";
      }
      metaNameInput?.focus();
      return;
    }
    if (authors.length === 0) {
      if (exportStatus) {
        exportStatus.textContent = "请先填写「作者名（必填）」，不会擅自代填署名。";
        exportStatus.className = "save-status err";
      }
      metaAuthorsInput?.focus();
      return;
    }

    const id = activeProjectId;
    exportReleaseBtn.disabled = true;
    if (exportStatus) {
      exportStatus.textContent = "正在渲染 512×512 头像缩略图并打包正式 VRM + Blend + ZIP…";
      exportStatus.className = "save-status";
    }

    try {
      const payload = {
        expected_revision: activeProjectRevision,
        ...metaForm,
        ...textures.selection(),
      };

      const res = await guardedFetch(`/api/projects/${encodeURIComponent(activeProjectId)}/export-release`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (id !== activeProjectId) return;
      if (!res) {
        if (exportStatus) exportStatus.textContent = "已取消，未执行本次操作。";
        return;
      }
      const out = await res.json();
      if (id !== activeProjectId) return;
      if (!res.ok) {
        throw new Error(out.error || `HTTP ${res.status}`);
      }

      activeProjectRevision = out.revision;
      if (typeof onRevisionUpdated === "function") {
        onRevisionUpdated(out.revision);
      }

      const nextData = {
        project: { id: activeProjectId, name: out.release_meta?.name || name, revision: out.revision },
        release_meta: out.release_meta,
        release_check: out.release_check,
        files: out.files,
      };
      await loadProjectData(nextData, true);

      if (id !== activeProjectId) return;
      if (release.downloads.length) visitRelease("download");
      const chk = out.release_check || {};
      if (exportStatus) {
        exportStatus.textContent =
          `正式发布导出成功（rev ${out.revision} · 表情 ${chk.bound_expression_count ?? "未确认"} · ` +
          `物理 ${chk.spring_count ?? "未确认"} · MToon ${chk.mtoon_material_count ?? "--"}）！`;
        exportStatus.className = "save-status ok";
      }
    } catch (err) {
      if (id !== activeProjectId) return;
      if (exportStatus) {
        exportStatus.textContent = `导出失败：${err.message || err}`;
        exportStatus.className = "save-status err";
      }
    } finally {
      exportReleaseBtn.disabled = false;
    }
  });

  function renderLoop() {
    if (!active) return;
    rafId = requestAnimationFrame(renderLoop);
    if (inspecting() || checkingFace() || dynamics.isOpen() || regression.open) { clock.getDelta(); return; }

    const dt = Math.min(clock.getDelta(), 0.05);
    if (currentVrm) {
      if (vrmaMixer) {
        if (!paused) {
          vrmaMixer.update(dt * animSpeed);
        }
      } else {
        if (!paused && viewMode !== "expressions") {
          animTime += dt * animSpeed;
        }
        applyBuiltin(animTime);
      }
      applyExpressions(dt);
      if (viewMode === "expressions") gaze.update(dt);
      if (physicsEnabled) {
        currentVrm.update(dt);
      } else {
        currentVrm.humanoid?.update();
        currentVrm.lookAt?.update(dt);
        currentVrm.expressionManager?.update();
        currentVrm.nodeConstraintManager?.update();
        currentVrm.springBoneManager?.reset();
        currentVrm.scene.updateMatrixWorld(true);
      }
      if (helperRoot.visible) {
        helperRoot.children.forEach((h) => h.update?.());
      }
    }

    orbit.update();
    renderer.render(scene, camera);
  }

  function setMode(nextMode) {
    if (nextMode !== "expressions") gaze.reset();
    contour.hidden = nextMode !== "rig";
    visualButton.hidden = nextMode === "vrm";
    viewMode = nextMode === "expressions" || nextMode === "vrm" ? nextMode : "rig";
    document.getElementById("sdOpen").hidden = viewMode !== "rig";
    document.getElementById("skInspect").hidden = viewMode !== "rig";
    rigPanel?.classList.toggle("hidden", viewMode !== "rig");
    exprPanel?.classList.toggle("hidden", viewMode !== "expressions");
    releasePanel?.classList.toggle("hidden", viewMode !== "vrm");
    bodyCamGroup?.classList.toggle("hidden", viewMode === "expressions");
    faceCamGroup?.classList.toggle("hidden", viewMode !== "expressions");

    const defaultFocus = viewMode === "expressions" ? "head" : "front";
    cameraButtons.forEach((b) => b.classList.toggle("active", b.dataset.focus === defaultFocus));
    if (currentVrm) {
      if (!vrmaMixer) {
        applyBuiltin(animTime);
        currentVrm.update(0);
        currentVrm.springBoneManager?.reset();
      }
      focusCamera(defaultFocus);
    } else if (!picker.disabled) {
      loadingBanner.textContent =
        viewMode === "expressions"
          ? "尚未生成 VRM 预览：请先在第 5 页完成绑骨物理装配后再进入第 6 页制作表情。"
          : viewMode === "vrm"
          ? "尚未生成 VRM 预览：请先完成第 5 页绑骨物理后即可总检并发布。"
          : "完成绑定后，角色会在这里试演动作。";
    }
  }

  function setActive(nextActive) {
    if (!nextActive) gaze.reset();
    active = Boolean(nextActive);
    if (active) {
      resize();
      clock.getDelta();
      if (!rafId) {
        renderLoop();
      }
    } else if (rafId) {
      cancelAnimationFrame(rafId);
      rafId = null;
    }
  }

  return {
    compare: (links, mode, id, target) => {
      const initial = viewMode === "rig" && !vrmaMixer && library[activeMotion] ? activeMotion : "head";
      return showRegression(renderer, scene, links, mode || initial, id, target);
    },
    setActive,
    setMode,
    loadProjectData,
    focusCamera,
    saveReleaseMetaDraft,
  };
}
