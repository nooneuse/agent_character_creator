// SPDX-License-Identifier: Apache-2.0
import { guardedFetch, setupImpact } from "./impact.js";
import { setupVisualInspection } from "/visual_inspection.js";
import { addStudioLights, createAssemblyInspection, studioExposure } from "/assembly_inspection.js";
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { setupRework, viewRework } from "./rework.js";
import { setupApprovals, syncApprovalButton } from "/approvals.js";
import { setupHistory } from "/history.js";
import { createVrmPreviewController } from "/vrm_preview.js";
import { createRefsController } from "/stage_refs.js";
import { createCandidatesController } from "/stage_candidates.js";
import { createGroupsController } from "/stage_groups.js";
import { createMaterialsController } from "/stage_materials.js";
import { createVrmPipelineController } from "/stage_vrm_pipeline.js";
import { createSettingsController } from "/settings_modal.js";

const VALID_TABS = new Set(["refs", "candidates", "groups", "proportion", "rig", "expressions", "vrm"]);
const VRM_TABS = new Set(["rig", "expressions", "vrm"]);

const workspaces = {
  refs: document.getElementById("refsWorkspace"),
  candidates: document.getElementById("candidatesWorkspace"),
  groups: document.getElementById("groupsWorkspace"),
  proportion: document.getElementById("proportionWorkspace"),
  rig: document.getElementById("vrmWorkspace"),
  expressions: document.getElementById("vrmWorkspace"),
  vrm: document.getElementById("vrmWorkspace"),
};

const tabButtons = {
  refs: document.getElementById("tabRefsBtn"),
  candidates: document.getElementById("tabCandidatesBtn"),
  groups: document.getElementById("tabGroupsBtn"),
  proportion: document.getElementById("tabProportionBtn"),
  rig: document.getElementById("tabRigBtn"),
  expressions: document.getElementById("tabExprBtn"),
  vrm: document.getElementById("tabVrmBtn"),
};

const newProjectBtn = document.getElementById("newProjectBtn");
const saveProjectBtn = document.getElementById("saveProjectBtn");
const settingsBtn = document.getElementById("settingsBtn");
const newProjectModal = document.getElementById("newProjectModal");
const newProjCloseBtn = document.getElementById("newProjCloseBtn");
const newProjCancelBtn = document.getElementById("newProjCancelBtn");
const newProjSubmitBtn = document.getElementById("newProjSubmitBtn");
const newProjIdInput = document.getElementById("newProjIdInput");
const newProjNameInput = document.getElementById("newProjNameInput");
const newProjError = document.getElementById("newProjError");

const container = document.getElementById("stageContainer");
const loadingBanner = document.getElementById("loadingBanner");
const errorBanner = document.getElementById("errorBanner");
const projectSelect = document.getElementById("projectSelect");
const revisionBadge = document.getElementById("revisionBadge");
const refCard = document.getElementById("refCard");
const refPreviewImg = document.getElementById("refPreviewImg");
const overlayToggle = document.getElementById("overlayToggle");
const overlayBar = document.getElementById("overlayBar");
const overlayImg = document.getElementById("overlayImg");
const overlayOpacity = document.getElementById("overlayOpacity");
const overlayOpacityVal = document.getElementById("overlayOpacityVal");
const overlayScale = document.getElementById("overlayScale");
const overlayScaleVal = document.getElementById("overlayScaleVal");
const overlayOffsetX = document.getElementById("overlayOffsetX");
const overlayOffsetY = document.getElementById("overlayOffsetY");
const cameraModeBtn = document.getElementById("cameraModeBtn");
const headsTallVal = document.getElementById("headsTallVal");
const skullHeightVal = document.getElementById("skullHeightVal");
const baseNote = document.getElementById("baseNote");
const saveBtn = document.getElementById("saveBtn");
const saveStatus = document.getElementById("saveStatus");

const controlsMap = {
  scale: { slider: document.getElementById("scaleSlider"), num: document.getElementById("scaleNum") },
  headW: { slider: document.getElementById("headScaleWSlider"), num: document.getElementById("headScaleWNum") },
  headD: { slider: document.getElementById("headScaleDSlider"), num: document.getElementById("headScaleDNum") },
  headH: { slider: document.getElementById("headScaleHSlider"), num: document.getElementById("headScaleHNum") },
  front: { slider: document.getElementById("frontSlider"), num: document.getElementById("frontNum") },
  up: { slider: document.getElementById("upSlider"), num: document.getElementById("upNum") },
  right: { slider: document.getElementById("rightSlider"), num: document.getElementById("rightNum") },
  pitch: { slider: document.getElementById("pitchSlider"), num: document.getElementById("pitchNum") },
  bodyScale: { slider: document.getElementById("bodyScaleSlider"), num: document.getElementById("bodyScaleNum") },
  bodyW: { slider: document.getElementById("bodyScaleWSlider"), num: document.getElementById("bodyScaleWNum") },
  bodyD: { slider: document.getElementById("bodyScaleDSlider"), num: document.getElementById("bodyScaleDNum") },
  bodyH: { slider: document.getElementById("bodyScaleHSlider"), num: document.getElementById("bodyScaleHNum") },
};
const propAgentBundleBtn = document.getElementById("propAgentBundleBtn");
const neckFixBundleBtn = document.getElementById("neckFixBundleBtn");
const propAgentBox = document.getElementById("propAgentBox");
const propAgentTitle = document.getElementById("propAgentTitle");
const propAgentNotesInput = document.getElementById("propAgentNotesInput");
const propCopyAgentBtn = document.getElementById("propCopyAgentBtn");
const propCloseAgentBtn = document.getElementById("propCloseAgentBtn");
const propAgentOutput = document.getElementById("propAgentOutput");

let currentProjectId = null;
let currentRevision = null;
let currentProjectData = null;
let propState = null;
let headGroup = new THREE.Group();
let bodyGroup = new THREE.Group();
let activeCameraMode = "ortho"; // "ortho" | "persp"
let currentView = "front";
let activeTab = "proportion"; // "proportion" | "vrm"
let propRafId = null;
let lastSavedPropJson = null;
let saveFlashTimer = null;

let reviewSource = null;
const vrmController = createVrmPreviewController({
  getProject: () => reviewSource || { id: currentProjectId, revision: currentRevision },
  container: document.getElementById("vrmStageContainer"),
  loadingBanner: document.getElementById("vrmLoadingBanner"),
  errorBanner: document.getElementById("vrmErrorBanner"),
  metaSummary: document.getElementById("vrmMetaSummary"),
  downloadLink: document.getElementById("vrmDownloadLink"),
  cameraButtons: Array.from(document.querySelectorAll(".vrm-cam-btn")),
  pauseBtn: document.getElementById("vrmPauseBtn"),
  speedSlider: document.getElementById("vrmSpeedSlider"),
  speedVal: document.getElementById("vrmSpeedVal"),
  physicsToggle: document.getElementById("vrmPhysicsToggle"),
  helpersToggle: document.getElementById("vrmHelpersToggle"),
  dragToggle: document.getElementById("vrmDragToggle"),
  resetPhysicsBtn: document.getElementById("vrmResetPhysicsBtn"),
  autoBlinkToggle: document.getElementById("vrmAutoBlinkToggle"),
  autoTalkToggle: document.getElementById("vrmAutoTalkToggle"),
  exprButtons: Array.from(document.querySelectorAll(".expr-btn")),
  exprSliders: Array.from(document.querySelectorAll(".expr-slider")),
  resetExprBtn: document.getElementById("vrmResetExprBtn"),
  metaNameInput: document.getElementById("vrmMetaName"),
  metaVersionInput: document.getElementById("vrmMetaVersion"),
  metaAuthorsInput: document.getElementById("vrmMetaAuthors"),
  metaReferencesInput: document.getElementById("vrmMetaReferences"),
  metaCopyrightInput: document.getElementById("vrmMetaCopyright"),
  metaContactInput: document.getElementById("vrmMetaContact"),
  metaOtherLicenseUrlInput: document.getElementById("vrmMetaOtherLicenseUrl"),
  metaThirdPartyLicensesInput: document.getElementById("vrmMetaThirdPartyLicenses"),
  metaAvatarPermSelect: document.getElementById("vrmMetaAvatarPerm"),
  metaCommercialSelect: document.getElementById("vrmMetaCommercial"),
  metaCreditSelect: document.getElementById("vrmMetaCredit"),
  metaModSelect: document.getElementById("vrmMetaMod"),
  metaRedistToggle: document.getElementById("vrmMetaRedist"),
  exportReleaseBtn: document.getElementById("vrmExportReleaseBtn"),
  exportStatus: document.getElementById("vrmExportStatus"),
  releaseDownloads: document.getElementById("vrmReleaseDownloads"),
  relThumbPreview: document.getElementById("vrmRelThumbPreview"),
  relDownloadVrm: document.getElementById("vrmRelDownloadVrm"),
  relDownloadBlend: document.getElementById("vrmRelDownloadBlend"),
  relDownloadBundle: document.getElementById("vrmRelDownloadBundle"),
  rigPanel: document.getElementById("vrmRigPanel"),
  exprPanel: document.getElementById("vrmExprPanel"),
  releasePanel: document.getElementById("vrmReleasePanel"),
  bodyCamGroup: document.getElementById("vrmBodyCamGroup"),
  faceCamGroup: document.getElementById("vrmFaceCamGroup"),
  vrmaInput: document.getElementById("vrmVrmaInput"),
  clearVrmaBtn: document.getElementById("vrmClearVrmaBtn"),
  vrmaStatus: document.getElementById("vrmVrmaStatus"),
  onRevisionUpdated: (nextRev) => {
    currentRevision = nextRev;
    revisionBadge.textContent = `rev ${currentRevision}`;
    if (currentProjectData?.project) {
      currentProjectData.project.revision = nextRev;
    }
  },
});

const otherLicenseUrlEl = document.getElementById("vrmMetaOtherLicenseUrl");
document.querySelectorAll(".license-preset-btn[data-license-url]").forEach((btn) => {
  btn.addEventListener("click", () => {
    if (!otherLicenseUrlEl) return;
    otherLicenseUrlEl.value = btn.dataset.licenseUrl || "";
    otherLicenseUrlEl.focus();
  });
});

// Three.js scene setup
const scene = new THREE.Scene();
scene.background = new THREE.Color(0xe5e7ef);

const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
renderer.outputColorSpace = THREE.SRGBColorSpace;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
container.appendChild(renderer.domElement);

try {
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
  pmrem.dispose();
} catch {
  // Fallback safely to directional + hemisphere lighting only
}

const perspCam = new THREE.PerspectiveCamera(32, 1, 0.05, 50);
const orthoCam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0.05, 50);
let activeCam = orthoCam;

const orbitPersp = new OrbitControls(perspCam, renderer.domElement);
const orbitOrtho = new OrbitControls(orthoCam, renderer.domElement);
[orbitPersp, orbitOrtho].forEach((c) => {
  c.enableDamping = true;
  c.dampingFactor = 0.1;
  c.target.set(0, 0.82, 0);
});

function setupPreviewLighting() {
  const panel = document.getElementById("lightPanel");
  const toggle = document.getElementById("lightToggle");
  const compare = document.getElementById("lightCompare");
  const sliders = [...panel.querySelectorAll("input")];
  const backgrounds = { light: "#e5e7ef", mid: "#949aa9", dark: "#414658" };
  const presets = {
    original: { Power: 100, Contrast: 0, Azimuth: 22, Elevation: 34, Kelvin: 6500, bg: "light" },
    soft: { Power: 66, Contrast: 32, Azimuth: -35, Elevation: 30, Kelvin: 5500, bg: "light" },
    contour: { Power: 63, Contrast: 80, Azimuth: -62, Elevation: 24, Kelvin: 6500, bg: "dark" },
  };
  const storageKey = "studio.proportion.lighting.v1";
  const settings = { ...presets.original };
  const keyOf = input => input.id.slice("light".length);
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey));
    if (saved && Object.hasOwn(backgrounds, saved.bg)) {
      for (const input of sliders) {
        const name = keyOf(input), n = saved[name];
        if (Number.isInteger(n) && n >= +input.min && n <= +input.max) settings[name] = n;
      }
      settings.bg = saved.bg;
    }
  } catch { /* Preferences are optional in private browsing. */ }

  const { key, fill, rim } = addStudioLights(scene);
  const original = { key: key.position.clone(), rim: rim.position.clone(), ground: fill.groundColor.clone(),
    direct: key.intensity, sky: fill.intensity, environment: scene.environmentIntensity };
  const up = new THREE.Vector3(0, 1, 0);
  const rad = THREE.MathUtils.degToRad;
  let comparing = false;
  function render() {
    const current = comparing ? presets.original : settings;
    const { Power, Contrast, Azimuth, Elevation, Kelvin, bg } = current;
    // Exposure scales direct, indirect and emissive contributions together.
    renderer.toneMappingExposure = studioExposure * Power / 100;
    const t = Contrast / 100;
    key.intensity = original.direct + t * 1.55;
    fill.intensity = original.sky * (1 - t * 0.90);
    scene.environmentIntensity = original.environment * (1 - t * 0.85);
    key.position.copy(original.key);
    if (Azimuth !== presets.original.Azimuth || Elevation !== presets.original.Elevation) {
      key.position.setFromSphericalCoords(1, rad(90 - Elevation), rad(Azimuth));
    }
    rim.position.copy(original.rim).applyAxisAngle(up, rad(Azimuth - presets.original.Azimuth));
    // Approximate a warm/cool illuminant relative to the original neutral white.
    const tint = new THREE.Color(Kelvin < 6500 ? 0xffb476 : 0xc1d9ff);
    const strength = Kelvin < 6500 ? (6500 - Kelvin) / 3500 : (Kelvin - 6500) / 2500;
    key.color.set(0xffffff).lerp(tint, strength);
    fill.color.set(0xffffff).lerp(tint, strength * 0.7);
    fill.groundColor.copy(original.ground).multiply(fill.color);
    scene.background.set(backgrounds[bg]);

    let mode = "自定义";
    for (const button of panel.querySelectorAll("[data-light]")) {
      const preset = presets[button.dataset.light];
      const active = Object.keys(preset).every(k => preset[k] === current[k]);
      button.setAttribute("aria-pressed", String(active));
      if (active) mode = button.textContent;
    }
    for (const button of panel.querySelectorAll("[data-bg]")) {
      button.style.setProperty("--sample", backgrounds[button.dataset.bg]);
      button.setAttribute("aria-pressed", String(button.dataset.bg === bg));
    }
    for (const input of sliders) {
      const name = keyOf(input);
      input.value = current[name];
      const unit = { Power: "%", Contrast: "%", Kelvin: " K" }[name] || "°";
      input.nextElementSibling.value = input.value + unit;
    }
    document.getElementById("lightMode").textContent = mode;
    for (const control of panel.querySelectorAll("input, [data-bg], [data-light]")) control.disabled = comparing;
    compare.disabled = !comparing && mode === "原光";
    compare.textContent = comparing ? "返回调光" : "对照原光";
    compare.setAttribute("aria-pressed", String(comparing));
  }

  function change(values) {
    Object.assign(settings, values);
    comparing = false;
    render();
    try { localStorage.setItem(storageKey, JSON.stringify(settings)); } catch { /* session only */ }
  }
  for (const input of sliders) input.oninput = () => change({ [keyOf(input)]: Number(input.value) });
  for (const button of panel.querySelectorAll("[data-light]")) button.onclick = () => change(presets[button.dataset.light]);
  for (const button of panel.querySelectorAll("[data-bg]")) button.onclick = () => change({ bg: button.dataset.bg });
  compare.onclick = () => { comparing = !comparing; render(); };
  function show(open) {
    panel.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    if (!open && comparing) { comparing = false; render(); }
  }
  toggle.onclick = () => show(panel.hidden);
  document.getElementById("lightClose").onclick = () => { show(false); toggle.focus(); };
  document.addEventListener("keydown", e => {
    if (e.key === "Escape" && !panel.hidden && activeTab === "proportion" && !document.querySelector("dialog[open]")) {
      show(false);
      toggle.focus();
    }
  });
  render();
  return () => {
    const mode = document.getElementById("lightMode").textContent;
    if (mode !== "自定义") return mode;
    const { Power, Contrast, Azimuth, Elevation, Kelvin } = settings;
    return `强度 ${Power}% · 对比 ${Contrast}% · ${Azimuth}° / ${Elevation}° · ${Kelvin} K`;
  };
}
const lightingLabel = setupPreviewLighting();

const grid = new THREE.GridHelper(3.0, 30, 0xb8bed0, 0xd4d8e4);
grid.position.y = 0.0;
scene.add(grid);
scene.add(bodyGroup);
scene.add(headGroup);

function showError(msg) {
  if (!msg) {
    errorBanner.classList.add("hidden");
    errorBanner.textContent = "";
    return;
  }
  errorBanner.textContent = msg;
  errorBanner.classList.remove("hidden");
}

function resizeRenderer() {
  const w = container.clientWidth;
  const h = container.clientHeight;
  if (!w || !h) return;
  renderer.setSize(w, h, false);
  const aspect = w / h;
  perspCam.aspect = aspect;
  perspCam.updateProjectionMatrix();

  const halfH = 0.96;
  orthoCam.left = -halfH * aspect;
  orthoCam.right = halfH * aspect;
  orthoCam.top = halfH;
  orthoCam.bottom = -halfH;
  orthoCam.updateProjectionMatrix();
}

window.addEventListener("resize", resizeRenderer);
if (typeof ResizeObserver !== "undefined") {
  new ResizeObserver(() => resizeRenderer()).observe(container);
}
resizeRenderer();

function setCameraView(view) {
  currentView = view;
  document.querySelectorAll(".view-btn").forEach((b) => {
    b.classList.toggle("active", b.dataset.view === view);
  });
  const dist = 3.2;
  const target = new THREE.Vector3(0, 0.82, 0);
  const posMap = {
    front: new THREE.Vector3(0, target.y, dist),
    left: new THREE.Vector3(dist, target.y, 0),
    right: new THREE.Vector3(-dist, target.y, 0),
    back: new THREE.Vector3(0, target.y, -dist),
  };
  const pos = posMap[view] || posMap.front;
  [ [perspCam, orbitPersp], [orthoCam, orbitOrtho] ].forEach(([cam, ctrl]) => {
    cam.position.copy(pos);
    ctrl.target.copy(target);
    cam.lookAt(target);
    ctrl.update();
  });
}

document.querySelectorAll(".view-btn").forEach((btn) => {
  btn.addEventListener("click", () => setCameraView(btn.dataset.view));
});

cameraModeBtn.addEventListener("click", () => {
  activeCameraMode = activeCameraMode === "ortho" ? "persp" : "ortho";
  activeCam = activeCameraMode === "ortho" ? orthoCam : perspCam;
  orbitOrtho.enabled = activeCameraMode === "ortho";
  orbitPersp.enabled = activeCameraMode === "persp";
  cameraModeBtn.textContent = activeCameraMode === "ortho" ? "正交视图 ⇄" : "透视视图 ⇄";
  setCameraView(currentView);
});
orbitOrtho.enabled = true;
orbitPersp.enabled = false;
setCameraView("front");

function updateOverlayStyle() {
  const show = overlayToggle.checked && Boolean(overlayImg.src);
  overlayBar.classList.toggle("hidden", !overlayToggle.checked);
  overlayImg.classList.toggle("hidden", !show);
  resizeRenderer();
  if (!show) return;
  const op = Number(overlayOpacity.value);
  const sc = Number(overlayScale.value);
  const ox = Number(overlayOffsetX.value);
  const oy = Number(overlayOffsetY.value);
  overlayOpacityVal.textContent = `${Math.round(op * 100)}%`;
  overlayScaleVal.textContent = `${sc.toFixed(2)}×`;
  overlayImg.style.opacity = String(op);
  overlayImg.style.transform = `translate(calc(-50% + ${ox}px), calc(-50% + ${oy}px)) scale(${sc})`;
}

[overlayToggle, overlayOpacity, overlayScale, overlayOffsetX, overlayOffsetY].forEach((el) => {
  el.addEventListener("input", updateOverlayStyle);
});

function readParams() {
  return {
    scale_mul: Number(controlsMap.scale.slider.value),
    head_scale_width: Number(controlsMap.headW.slider.value),
    head_scale_depth: Number(controlsMap.headD.slider.value),
    head_scale_height: Number(controlsMap.headH.slider.value),
    body_scale_mul: Number(controlsMap.bodyScale.slider.value),
    body_scale_width: Number(controlsMap.bodyW.slider.value),
    body_scale_depth: Number(controlsMap.bodyD.slider.value),
    body_scale_height: Number(controlsMap.bodyH.slider.value),
    offset_front_m: Number(controlsMap.front.slider.value) / 100.0,
    offset_up_m: Number(controlsMap.up.slider.value) / 100.0,
    offset_right_m: Number(controlsMap.right.slider.value) / 100.0,
    pitch_deg: Number(controlsMap.pitch.slider.value),
  };
}

function writeParamsToUi(p) {
  controlsMap.scale.slider.value = controlsMap.scale.num.value = Number(p.scale_mul ?? 1.0).toFixed(2);
  controlsMap.headW.slider.value = controlsMap.headW.num.value = Number(p.head_scale_width ?? 1.0).toFixed(2);
  controlsMap.headD.slider.value = controlsMap.headD.num.value = Number(p.head_scale_depth ?? 1.0).toFixed(2);
  controlsMap.headH.slider.value = controlsMap.headH.num.value = Number(p.head_scale_height ?? 1.0).toFixed(2);
  controlsMap.bodyScale.slider.value = controlsMap.bodyScale.num.value = Number(p.body_scale_mul ?? 1.0).toFixed(2);
  controlsMap.bodyW.slider.value = controlsMap.bodyW.num.value = Number(p.body_scale_width ?? 1.0).toFixed(2);
  controlsMap.bodyD.slider.value = controlsMap.bodyD.num.value = Number(p.body_scale_depth ?? 1.0).toFixed(2);
  controlsMap.bodyH.slider.value = controlsMap.bodyH.num.value = Number(p.body_scale_height ?? 1.0).toFixed(2);
  controlsMap.front.slider.value = controlsMap.front.num.value = ((p.offset_front_m ?? 0) * 100).toFixed(1);
  controlsMap.up.slider.value = controlsMap.up.num.value = ((p.offset_up_m ?? 0) * 100).toFixed(1);
  controlsMap.right.slider.value = controlsMap.right.num.value = ((p.offset_right_m ?? 0) * 100).toFixed(1);
  controlsMap.pitch.slider.value = controlsMap.pitch.num.value = Number(p.pitch_deg ?? 0).toFixed(1);
  applyTransformLive();
}

function transformPreview(bodyGroup, headGroup, pivot, p) {
  const [px, py, pz] = pivot;
  const bW = p.body_scale_mul * p.body_scale_width;
  const bD = p.body_scale_mul * p.body_scale_depth;
  const bH = p.body_scale_mul * p.body_scale_height;
  const hW = p.scale_mul * p.head_scale_width;
  const hD = p.scale_mul * p.head_scale_depth;
  const hH = p.scale_mul * p.head_scale_height;

  bodyGroup.scale.set(bW, bH, bD);
  headGroup.position.set(
    px * bW + p.offset_right_m,
    py * bH + p.offset_up_m,
    pz * bD + p.offset_front_m
  );
  headGroup.scale.set(hW, hH, hD);
  headGroup.rotation.set(THREE.MathUtils.degToRad(p.pitch_deg), 0, 0);

  return { bH, hH };
}

function applyTransformLive() {
  if (!propState) return;
  const p = readParams();
  const [, py] = propState.pivot_three;
  const { bH, hH } = transformPreview(bodyGroup, headGroup, propState.pivot_three, p);

  // Update real-time head-to-body ratio & scaled total height estimate
  const m = propState.metrics;
  if (m) {
    const newBodyMin = m.body_z_min * bH;
    const newHeadH = m.head_height_m * hH;
    const newSkullTop = py * bH + (m.skull_z_max - py) * hH + p.offset_up_m;
    const totalH = Math.max(0.1, newSkullTop - newBodyMin);
    const heads = totalH / Math.max(0.02, newHeadH);
    headsTallVal.textContent = `${heads.toFixed(2)} 头身`;
    skullHeightVal.textContent = `${totalH.toFixed(3)} m`;
  }
}

Object.values(controlsMap).forEach(({ slider, num }) => {
  slider.addEventListener("input", () => {
    num.value = slider.value;
    saveStatus.textContent = "";
    applyTransformLive();
  });
  num.addEventListener("input", () => {
    slider.value = num.value;
    saveStatus.textContent = "";
    applyTransformLive();
  });
});

async function generatePropAgentBundle(endpoint, title, loadingMsg, doneMsg) {
  if (!currentProjectId) return;
  if (propAgentBundleBtn) propAgentBundleBtn.disabled = true;
  if (neckFixBundleBtn) neckFixBundleBtn.disabled = true;
  if (propAgentTitle) propAgentTitle.textContent = title;
  if (propAgentOutput) propAgentOutput.textContent = loadingMsg;
  propAgentBox?.classList.remove("hidden");
  try {
    const res = await fetch(`/api/projects/${encodeURIComponent(currentProjectId)}/${endpoint}`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ notes: propAgentNotesInput?.value || "" }),
    });
    const out = await res.json();
    if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
    if (propAgentOutput) propAgentOutput.textContent = out.agent_instruction || JSON.stringify(out, null, 2);
    saveStatus.textContent = doneMsg;
    saveStatus.className = "save-status ok";
  } catch (err) {
    if (propAgentOutput) propAgentOutput.textContent = `生成失败：${err.message || err}`;
    saveStatus.textContent = `生成失败：${err.message || err}`;
    saveStatus.className = "save-status err";
  } finally {
    if (propAgentBundleBtn) propAgentBundleBtn.disabled = false;
    if (neckFixBundleBtn) neckFixBundleBtn.disabled = false;
  }
}

propAgentBundleBtn?.addEventListener("click", () =>
  generatePropAgentBundle(
    "proportion/agent-bundle",
    "✨ 视觉调比例任务包",
    "正在生成 Agent 视觉调比例任务包…",
    "已生成 Agent 视觉调比例任务包！完成后点 ① 中「↻ 刷新状态」查看效果。"
  )
);

neckFixBundleBtn?.addEventListener("click", () =>
  generatePropAgentBundle(
    "proportion/neck-fix-bundle",
    "🩹 头颈衔接修复任务包",
    "正在生成 Agent 修复头颈缺口任务包…",
    "已生成头颈修复任务包。修复完成后，在第 4 页点击「↻ 刷新状态」验收。重新组装会覆盖本次修复。"
  )
);

propCopyAgentBtn?.addEventListener("click", async () => {
  try {
    await navigator.clipboard.writeText(propAgentOutput?.textContent || "");
    propCopyAgentBtn.textContent = "已复制 ✓";
    setTimeout(() => {
      propCopyAgentBtn.textContent = "一键复制任务包";
    }, 1500);
  } catch {
    // Ignore clipboard failure
  }
});

propCloseAgentBtn?.addEventListener("click", () => propAgentBox?.classList.add("hidden"));

document.getElementById("resetBtn").addEventListener("click", () => {
  writeParamsToUi({
    scale_mul: 1.0,
    head_scale_width: 1.0,
    head_scale_depth: 1.0,
    head_scale_height: 1.0,
    body_scale_mul: 1.0,
    body_scale_width: 1.0,
    body_scale_depth: 1.0,
    body_scale_height: 1.0,
    offset_front_m: 0.0,
    offset_up_m: 0.0,
    offset_right_m: 0.0,
    pitch_deg: 0.0,
  });
  saveStatus.textContent = "已重置头身与三轴缩放到初始基准 (1.00)";
  saveStatus.className = "save-status";
});

function clearGroup(group) {
  while (group.children.length > 0) {
    const child = group.children[0];
    group.remove(child);
  }
}

function defaultMaterialGroupForTexture(texGrp) {
  if (texGrp === "upper_body") return "upper_clothes";
  if (texGrp === "lower_body") return "lower_clothes";
  return texGrp || "";
}

function clonePreviewMaterial(source) {
  if (!source?.clone) return source;
  const copy = source.clone();
  copy.userData.previewSource = source.uuid;
  return copy;
}

function applyMaterialStylesLive(root, styles) {
  const grpStyles = styles?.groups || {};
  root.traverse((obj) => {
    if (!obj.isMesh || !obj.material) return;
    const texGrp = obj.userData?.acc_texture_group || "";
    const matGrp = obj.userData?.acc_material_group || defaultMaterialGroupForTexture(texGrp);
    const cfg = (matGrp && grpStyles[matGrp]) || (texGrp && grpStyles[texGrp]) || null;
    if (!obj.userData._accMatCloned) {
      if (Array.isArray(obj.material)) {
        obj.material = obj.material.map(clonePreviewMaterial);
      } else if (typeof obj.material.clone === "function") {
        obj.material = clonePreviewMaterial(obj.material);
      }
      obj.userData._accMatCloned = true;
    }
    const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
    mats.forEach((mat) => {
      mat.side = THREE.DoubleSide;
      if (mat.map) mat.map.colorSpace = THREE.SRGBColorSpace;
      const mode = cfg?.mode || "mtoon_matte";
      if (mode === "pbr_gloss") {
        mat.emissiveMap = null;
        mat.emissive = new THREE.Color(0x000000);
        mat.emissiveIntensity = 0.0;
        mat.roughness = Number(cfg?.roughness ?? 0.30);
        mat.metalness = Number(cfg?.metallic ?? 0.08);
        mat.envMapIntensity = 1.25;
      } else {
        if (mat.map) {
          mat.emissiveMap = mat.map;
          mat.emissive = new THREE.Color(0xffffff);
          mat.emissiveIntensity = mode === "mtoon_gloss" ? 0.22 : 0.28;
        }
        mat.roughness = mode === "mtoon_gloss" ? 0.62 : 0.92;
        mat.metalness = 0.0;
        mat.envMapIntensity = mode === "mtoon_gloss" ? 0.45 : 0.15;
      }
      mat.needsUpdate = true;
    });
  });
}

const visualButton = document.getElementById("propVisual");
const inspecting = setupVisualInspection(visualButton, renderer, scene, () => ({
  camera: activeCam, roots: [bodyGroup, headGroup], id: currentProjectId, revision: currentRevision,
  label: "组装预览 · 当前比例 · " + lightingLabel(), inspectUV: materialsController.inspectUV,
}));

const inspection = createAssemblyInspection({
  renderer, scene, headGroup, bodyGroup, transformPreview,
  snapshot: () => ({
    id: currentProjectId, revision: currentRevision, state: propState,
    params: readParams(), references: currentProjectData.reference_images || [],
  }),
});

let previewGeneration = 0;
async function loadProportionMeshesFromData(data) {
  const generation = ++previewGeneration;
  visualButton.disabled = true;
  inspection.setReady(false);
  if (!data.files?.body_glb || !data.files?.head_glb || !propState?.pivot_three) {
    clearGroup(bodyGroup);
    clearGroup(headGroup);
    refCard.classList.add("hidden");
    baseNote.textContent = "可先在右侧完成「① 5 组 UV / 4K 贴图」或直接点击「一键组装并刷新 3D 预览」。";
    loadingBanner.textContent = "尚未生成第 4 页预览模型：可在右侧 ① 点击「一键组装并刷新 3D 预览」直接试看！";
    loadingBanner.classList.remove("hidden");
    return;
  }

  if (data.files.three_view) {
    refPreviewImg.src = data.files.three_view;
    overlayImg.src = data.files.three_view;
    refCard.classList.remove("hidden");
  } else {
    refCard.classList.add("hidden");
  }

  const baseHeadScale = data.assembly_params?.head_scale ?? 0.7;
  baseNote.textContent = `当前底包基准 head_scale=${baseHeadScale} · 初始约 ${propState.metrics?.heads_tall ?? "--"} 头身`;

  clearGroup(bodyGroup);
  clearGroup(headGroup);

  const [bodyScene, headScene] = await Promise.all([
    loadGlb(`${data.files.body_glb}?t=${Date.now()}`),
    loadGlb(`${data.files.head_glb}?t=${Date.now()}`),
  ]);
  if (generation !== previewGeneration) return;
  const curStyles = materialsController.getMaterialStyles();
  applyMaterialStylesLive(bodyScene, curStyles);
  applyMaterialStylesLive(headScene, curStyles);
  bodyGroup.add(bodyScene);
  headGroup.add(headScene);

  writeParamsToUi(propState.params || {});
  lastSavedPropJson = JSON.stringify(readParams());
  updateOverlayStyle();
  inspection.setReady(true);
  visualButton.disabled = false;
  loadingBanner.classList.add("hidden");
}

const loader = new GLTFLoader();

function loadGlb(url) {
  return new Promise((resolve, reject) => {
    loader.load(url, (gltf) => resolve(gltf.scene), undefined, reject);
  });
}

async function loadProject(projectId) {
  ++previewGeneration;
  visualButton.disabled = true;
  inspection.setReady(false);
  currentProjectId = projectId;
  showError("");
  loadingBanner.classList.remove("hidden");
  saveStatus.textContent = "";

  try {
    const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}`);
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();

    if (currentProjectId !== projectId) return;
    currentProjectData = data;
    currentRevision = data.project.revision;
    revisionBadge.textContent = `rev ${currentRevision}`;
    propState = data.proportion_state;

    // Feed all stage controllers cleanly without blocking earlier stages if later GLBs aren't built yet
    refsController.loadProjectData(data);
    candidatesController.loadProjectData(data);
    groupsController.loadProjectData(data);
    materialsController.loadProjectData(data);
    vrmPipelineController.loadProjectData(data);
    vrmController.loadProjectData(data);
    settingsController.syncFromPayload(data.provider_status, data.settings_defaults);

    await loadProportionMeshesFromData(data);
  } catch (err) {
    showError(`加载失败：${err.message || err}`);
    loadingBanner.classList.add("hidden");
  }
}

saveBtn.addEventListener("click", async () => {
  if (!currentProjectId) return;
  saveBtn.disabled = true;
  saveStatus.textContent = "正在将比例与接缝写入 work/character.blend（保留 MToon 与物理分组）…";
  saveStatus.className = "save-status";

  try {
    const p = readParams();
    const res = await guardedFetch(`/api/projects/${encodeURIComponent(currentProjectId)}/proportion`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        expected_revision: currentRevision,
        ...p,
      }),
    });
    if (!res) {
      if (saveStatus) saveStatus.textContent = "已取消，未执行本次操作。";
      return;
    }
    const out = await res.json();
    if (!res.ok) {
      throw new Error(out.error || `HTTP ${res.status}`);
    }
    currentRevision = out.revision;
    revisionBadge.textContent = `rev ${currentRevision}`;
    propState = out.proportion_state;
    lastSavedPropJson = JSON.stringify(readParams());
    saveStatus.textContent = `已成功保存至 work/character.blend（rev ${currentRevision} · 约 ${out.proportion_state?.current_metrics?.heads_tall ?? "--"} 头身）！`;
    saveStatus.className = "save-status ok";
  } catch (err) {
    saveStatus.textContent = `保存失败：${err.message || err}`;
    saveStatus.className = "save-status err";
  } finally {
    saveBtn.disabled = false;
  }
});

function handleRevisionUpdate(nextRev, reloadFull = false) {
  if (typeof nextRev === "number") {
    currentRevision = nextRev;
    revisionBadge.textContent = `rev ${currentRevision}`;
  }
  if (reloadFull && currentProjectId) {
    loadProject(currentProjectId);
  }
}

const settingsController = createSettingsController({
  onUpdated(payload) {
    refsController.updateProviderStatus(payload.providers, payload.settings?.defaults);
    candidatesController.updateProviderStatus(payload.providers, payload.settings?.defaults);
    groupsController.updateProviderStatus(payload.providers, payload.settings?.defaults);
    materialsController.updateProviderStatus(payload.providers);
    vrmPipelineController.updateProviderStatus(payload.providers);
  },
});

const refsController = createRefsController({
  getRevision: () => currentRevision,
  onMutated: handleRevisionUpdate,
  openSettings: () => settingsController.open(),
});

const candidatesController = createCandidatesController({
  getRevision: () => currentRevision,
  onMutated: handleRevisionUpdate,
  openSettings: () => settingsController.open(),
  onViewPrefsChanged(prefs) {
    groupsController.applyViewPrefs?.(prefs);
  },
});

const groupsController = createGroupsController({
  getRevision: () => currentRevision,
  onMutated: handleRevisionUpdate,
  openSettings: () => settingsController.open(),
  onViewPrefsChanged(prefs) {
    candidatesController.applyViewPrefs?.(prefs);
  },
  onGroupsUpdated(nextGroups) {
    if (currentProjectData) currentProjectData.groups = nextGroups;
    materialsController.updateGroups?.(nextGroups);
  },
});

const materialsController = createMaterialsController({
  getRevision: () => currentRevision,
  onMutated: handleRevisionUpdate,
  openSettings: () => settingsController.open(),
  onMaterialsChanged(styles) {
    applyMaterialStylesLive(bodyGroup, styles);
    applyMaterialStylesLive(headGroup, styles);
  },
  async onAssembled(out) {
    propState = out.proportion_state || propState;
    if (currentProjectData) {
      currentProjectData.files = out.files || currentProjectData.files;
      currentProjectData.assembly_params = out.assembly_params || currentProjectData.assembly_params;
      currentProjectData.proportion_state = propState;
    }
    showError("");
    await loadProportionMeshesFromData({
      files: out.files || currentProjectData?.files || {},
      assembly_params: out.assembly_params || currentProjectData?.assembly_params || {},
    });
  },
  async onReloaded(out) {
    propState = out.proportion_state || propState;
    if (currentProjectData) {
      currentProjectData = out;
    }
    showError("");
    await loadProportionMeshesFromData(out);
  },
  async onVrmMaterialsHotSwapped(out) {
    if (currentProjectData) {
      if (out.files) currentProjectData.files = out.files;
      if (out.stage56_vrm) currentProjectData.stage56_vrm = out.stage56_vrm;
      if (out.stage4_textures) currentProjectData.stage4_textures = out.stage4_textures;
      if (out.material_styles) currentProjectData.material_styles = out.material_styles;
      if (out.proportion_state && Object.keys(out.proportion_state).length) {
        propState = out.proportion_state;
        currentProjectData.proportion_state = out.proportion_state;
      }
    }
    if ((out.updated_targets || []).includes("character") && out.files?.body_glb && out.files?.head_glb) {
      await loadProportionMeshesFromData({
        files: out.files,
        assembly_params: currentProjectData?.assembly_params || {},
      });
    }
    if ((out.updated_targets || []).includes("vrm")) {
      await vrmController.loadProjectData(
        {
          project: currentProjectData?.project || { id: currentProjectId, revision: out.revision },
          files: out.files || currentProjectData?.files || {},
          stage56_vrm: out.stage56_vrm || currentProjectData?.stage56_vrm || {},
          release_meta: currentProjectData?.release_meta || {},
        },
        true
      );
    }
  },
});

const vrmSyncMaterialsBtn = document.getElementById("vrmSyncMaterialsBtn");
const vrmSyncMaterialsStatus = document.getElementById("vrmSyncMaterialsStatus");
vrmSyncMaterialsBtn?.addEventListener("click", async () => {
  if (!currentProjectId) return;
  vrmSyncMaterialsBtn.disabled = true;
  if (vrmSyncMaterialsStatus) {
    vrmSyncMaterialsStatus.textContent = "正在无损热更新材质混搭到当前已绑骨 VRM（免重跑第 5~6 步）…";
    vrmSyncMaterialsStatus.className = "save-status";
  }
  try {
    const res = await guardedFetch(`/api/projects/${encodeURIComponent(currentProjectId)}/materials/reapply`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        expected_revision: currentRevision,
        target: "vrm",
      }),
    });
    if (!res) {
      if (vrmSyncMaterialsStatus) vrmSyncMaterialsStatus.textContent = "已取消，未执行本次操作。";
      return;
    }
    const out = await res.json();
    if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
    if (typeof out.revision === "number") handleRevisionUpdate(out.revision, false);
    if (currentProjectData) {
      if (out.files) currentProjectData.files = out.files;
      if (out.stage56_vrm) currentProjectData.stage56_vrm = out.stage56_vrm;
      if (out.stage4_textures) currentProjectData.stage4_textures = out.stage4_textures;
      if (out.material_styles) currentProjectData.material_styles = out.material_styles;
    }
    await vrmController.loadProjectData(
      {
        project: currentProjectData?.project || { id: currentProjectId, revision: out.revision },
        files: out.files || currentProjectData?.files || {},
        stage56_vrm: out.stage56_vrm || currentProjectData?.stage56_vrm || {},
        release_meta: currentProjectData?.release_meta || {},
      },
      true
    );
    if (vrmSyncMaterialsStatus) {
      vrmSyncMaterialsStatus.textContent = `已同步最新材质混搭到预览 VRM (rev ${out.revision})，请确认后点击下方「写入元信息并导出正式版」。`;
      vrmSyncMaterialsStatus.className = "save-status ok";
    }
  } catch (err) {
    if (vrmSyncMaterialsStatus) {
      vrmSyncMaterialsStatus.textContent = `同步失败：${err.message || err}`;
      vrmSyncMaterialsStatus.className = "save-status err";
    }
  } finally {
    vrmSyncMaterialsBtn.disabled = false;
  }
});

const vrmPipelineController = createVrmPipelineController({
  guardedFetch,
  getRevision: () => currentRevision,
  onMutated: handleRevisionUpdate,
  openSettings: () => settingsController.open(),
  async onVrmUpdated(out, forceReload = true) {
    if (currentProjectData) {
      if (out.files) currentProjectData.files = out.files;
      if (out.stage56_vrm) currentProjectData.stage56_vrm = out.stage56_vrm;
      if (out.project) currentProjectData.project = out.project;
    }
    await vrmController.loadProjectData(out, forceReload);
  },
});

setupRework(() => ({ id: currentProjectId, revision: currentRevision, tab: activeTab }));
setupImpact(() => ({ id: currentProjectId, revision: currentRevision, tab: activeTab }));
setupHistory(() => ({ id: currentProjectId, revision: currentRevision, tab: activeTab }));
setupApprovals(() => ({ id: currentProjectId, revision: currentRevision, tab: activeTab }));

settingsBtn?.addEventListener("click", () => settingsController.open());

async function refreshProjectList(selectedId = null) {
  const res = await fetch("/api/projects");
  const listData = await res.json();
  refsController.updateProviderStatus(listData.provider_status, listData.settings_defaults);
  candidatesController.updateProviderStatus(listData.provider_status, listData.settings_defaults);
  groupsController.updateProviderStatus(listData.provider_status, listData.settings_defaults);
  materialsController.updateProviderStatus(listData.provider_status);
  vrmPipelineController.updateProviderStatus(listData.provider_status);
  settingsController.syncFromPayload(listData.provider_status, listData.settings_defaults);
  const projects = listData.projects || [];
  projectSelect.innerHTML = "";
  projects.forEach((p) => {
    const opt = document.createElement("option");
    opt.value = p.id;
    opt.textContent = `${p.name || p.id} (${p.id})`;
    projectSelect.appendChild(opt);
  });
  if (selectedId && projects.some((p) => p.id === selectedId)) {
    projectSelect.value = selectedId;
  }
  return projects;
}

async function bootstrap() {
  const qs = new URLSearchParams(window.location.search);
  if (qs.has("rework") || qs.has("rigTrial")) {
    return viewRework(qs, vrmController, setActiveTab, source => { reviewSource = source; });
  }
  const reqId = qs.get("project");
  const rawTab = qs.get("tab") || "proportion";
  const reqTab = VALID_TABS.has(rawTab) ? rawTab : "proportion";
  setActiveTab(reqTab, false);
  const projects = await refreshProjectList(reqId);
  const initial = reqId && projects.some((p) => p.id === reqId) ? reqId : projects[0]?.id;
  if (initial) {
    projectSelect.value = initial;
    await loadProject(initial);
    let restored, accepted;
    try {
      accepted = JSON.parse(sessionStorage.getItem("reworkNotice"));
      sessionStorage.removeItem("reworkNotice");
      restored = JSON.parse(sessionStorage.getItem("stageRestore"));
      sessionStorage.removeItem("stageRestore");
    } catch { /* Storage may be disabled. */ }
    const reworked = accepted?.id === initial && accepted.rev === currentRevision;
    if (reworked || (restored?.id === initial && restored.revision === currentRevision)) {
      const notice = document.getElementById("histNotice");
      notice.textContent = reworked ? "已接受返工 · 可从定稿与历史恢复 " + accepted.label :
        "已恢复 · 可在定稿与历史中通过自动保存 #" + restored.backup + " 撤回";
      notice.hidden = false;
      setTimeout(() => { notice.hidden = true; }, 8000);
    }
  } else {
    showError("当前没有找到角色项目。");
    loadingBanner.classList.add("hidden");
  }
}

function setActiveTab(tab, pushUrl = true) {
  activeTab = VALID_TABS.has(tab) ? tab : "proportion";
  syncApprovalButton(activeTab);
  const activeWsEl = workspaces[activeTab];
  new Set(Object.values(workspaces)).forEach((el) => {
    if (el) el.classList.toggle("hidden", el !== activeWsEl);
  });
  Object.entries(tabButtons).forEach(([key, btn]) => {
    if (btn) btn.classList.toggle("active", key === activeTab);
  });

  if (pushUrl) {
    const url = new URL(window.location.href);
    url.searchParams.set("tab", activeTab);
    window.history.replaceState({}, "", url);
  }

  refsController.setActive(activeTab === "refs");
  candidatesController.setActive(activeTab === "candidates");
  groupsController.setActive(activeTab === "groups");
  const isVrmTab = VRM_TABS.has(activeTab);
  if (isVrmTab) {
    vrmController.setMode(activeTab);
  }
  vrmController.setActive(isVrmTab);

  if (activeTab === "proportion") {
    resizeRenderer();
    if (!propRafId) {
      animate();
    }
  } else if (propRafId) {
    cancelAnimationFrame(propRafId);
    propRafId = null;
  }
}

Object.entries(tabButtons).forEach(([key, btn]) => {
  if (btn) btn.addEventListener("click", () => setActiveTab(key));
});

function closeNewProjectModal() {
  newProjectModal.classList.add("hidden");
  newProjError.textContent = "";
}

newProjectBtn.addEventListener("click", () => {
  newProjError.textContent = "";
  newProjIdInput.value = "";
  newProjNameInput.value = "";
  newProjectModal.classList.remove("hidden");
  newProjIdInput.focus();
});

newProjCloseBtn.addEventListener("click", closeNewProjectModal);
newProjCancelBtn.addEventListener("click", closeNewProjectModal);
newProjectModal.addEventListener("click", (ev) => {
  if (ev.target === newProjectModal) closeNewProjectModal();
});

async function saveAllProjectState() {
  if (!currentProjectId || !saveProjectBtn) return;
  if (saveFlashTimer) {
    clearTimeout(saveFlashTimer);
    saveFlashTimer = null;
  }
  saveProjectBtn.disabled = true;
  saveProjectBtn.textContent = "保存中…";
  showError("");
  try {
    await refsController.saveState?.();
    await groupsController.saveState?.();
    await materialsController.saveState?.();
    await vrmController.saveReleaseMetaDraft?.();

    const curPropJson = propState?.pivot_three ? JSON.stringify(readParams()) : null;
    if (propState?.pivot_three && lastSavedPropJson && curPropJson !== lastSavedPropJson) {
      const p = readParams();
      const res = await guardedFetch(`/api/projects/${encodeURIComponent(currentProjectId)}/proportion`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: currentRevision,
          ...p,
        }),
      });
      if (!res) {
        saveProjectBtn.textContent = "💾 保存项目";
        saveStatus.textContent = "已取消应用比例，其他配置已保存。";
        return;
      }
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `保存头身比例失败 (HTTP ${res.status})`);
      currentRevision = out.revision;
      revisionBadge.textContent = `rev ${currentRevision}`;
      propState = out.proportion_state;
      lastSavedPropJson = JSON.stringify(readParams());
    }

    saveProjectBtn.textContent = "✓ 已保存";
    saveFlashTimer = setTimeout(() => {
      if (saveProjectBtn) saveProjectBtn.textContent = "💾 保存项目";
    }, 2200);
  } catch (err) {
    showError(`保存项目失败：${err.message || err}`);
    saveProjectBtn.textContent = "⚠ 保存失败";
    saveFlashTimer = setTimeout(() => {
      if (saveProjectBtn) saveProjectBtn.textContent = "💾 保存项目";
    }, 2600);
  } finally {
    saveProjectBtn.disabled = false;
  }
}

saveProjectBtn?.addEventListener("click", saveAllProjectState);
window.addEventListener("keydown", (ev) => {
  if ((ev.metaKey || ev.ctrlKey) && ev.key.toLowerCase() === "s") {
    ev.preventDefault();
    if (!document.querySelector("dialog[open]") && currentProjectId) saveAllProjectState();
  }
});

newProjSubmitBtn.addEventListener("click", async () => {
  const pid = newProjIdInput.value.trim();
  const pname = newProjNameInput.value.trim() || pid;
  if (!pid) {
    newProjError.textContent = "请输入项目 ID";
    return;
  }
  newProjSubmitBtn.disabled = true;
  newProjError.textContent = "";
  try {
    const res = await fetch("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id: pid, name: pname }),
    });
    const out = await res.json();
    if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
    closeNewProjectModal();
    await refreshProjectList(pid);
    const url = new URL(window.location.href);
    url.searchParams.set("project", pid);
    url.searchParams.set("tab", "refs");
    window.history.replaceState({}, "", url);
    setActiveTab("refs", false);
    await loadProject(pid);
  } catch (err) {
    newProjError.textContent = `创建失败：${err.message || err}`;
  } finally {
    newProjSubmitBtn.disabled = false;
  }
});

projectSelect.addEventListener("change", () => {
  if (projectSelect.value) {
    const url = new URL(window.location.href);
    url.searchParams.set("project", projectSelect.value);
    window.history.replaceState({}, "", url);
    loadProject(projectSelect.value);
  }
});

function animate() {
  if (activeTab !== "proportion") return;
  propRafId = requestAnimationFrame(animate);
  if (inspecting()) return;
  (activeCameraMode === "ortho" ? orbitOrtho : orbitPersp).update();
  renderer.render(scene, activeCam);
}

bootstrap();
