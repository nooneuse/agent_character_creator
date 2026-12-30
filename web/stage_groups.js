// SPDX-License-Identifier: Apache-2.0
import { studioOrder } from "./approvals.js";
import { issued, reviewOptions } from "./agent_review.js";
import { createFlow, groupProgress, roleName, unfinishedJob } from "./flow_guide.js";
import { isSegmentApi, segmentChannels, segmentRoute } from "./candidate_channels.js";
import { setupSegmentComparison } from "./segment_comparison.js";
import { connectLights } from "/preview_lighting.js";
import { guardedFetch } from "./impact.js";
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";

const TEX_CATALOG = {
  head: { label: "头部 / 脸部", color: 0xf2b88f },
  hair: { label: "头发 / 头饰", color: 0x5b72f2 },
  upper_body: { label: "上半身", color: 0xeb4d8c },
  lower_body: { label: "下半身 (含腿鞋)", color: 0x33c7b8 },
  accessories: { label: "大件配饰", color: 0xf5c72e },
  unassigned: { label: "未归类", color: 0x9aa3b2 },
};

const PHY_CATALOG = {
  fixed: { label: "固定 (无物理)", color: 0x9aa3b2 },
  swing_hair: { label: "头发物理", color: 0x4780fa },
  swing_skirt: { label: "裙摆物理", color: 0xf25273 },
  swing_tail: { label: "尾巴物理", color: 0x40d96b },
  swing_ribbons: { label: "丝带 / 配饰物理", color: 0xfab829 },
  swing_wings: { label: "翅膀轻摆（翼根固定）", color: 0x9666ed },
};

const MAT_CATALOG = {
  head: { label: "头部 / 脸部", color: 0xf2b88f },
  hair: { label: "头发", color: 0x5b72f2 },
  upper_clothes: { label: "上半身衣着", color: 0xeb4d8c },
  upper_accessories: { label: "上半身饰品", color: 0xf97316 },
  upper_skin: { label: "上半身皮肤", color: 0xfca5a5 },
  lower_clothes: { label: "下半身衣着", color: 0x33c7b8 },
  lower_accessories: { label: "下半身饰品", color: 0xfacc15 },
  lower_skin: { label: "下半身皮肤", color: 0xfdba74 },
  accessories: { label: "独立大件配饰", color: 0xa855f7 },
  unassigned: { label: "未归类", color: 0x9aa3b2 },
};

const CANONICAL_TEX = ["head", "hair", "upper_body", "lower_body", "accessories", "unassigned"];
const CANONICAL_MAT = [
  "head",
  "hair",
  "upper_clothes",
  "upper_accessories",
  "upper_skin",
  "lower_clothes",
  "lower_accessories",
  "lower_skin",
  "accessories",
  "unassigned",
];
const CANONICAL_PHY = Object.keys(PHY_CATALOG);

function defaultMaterialGroupForTexture(texGroup) {
  if (texGroup === "upper_body") return "upper_clothes";
  if (texGroup === "lower_body") return "lower_clothes";
  return texGroup || "unassigned";
}
const FALLBACK_PALETTE = [
  0x5b5fe0, 0xec4899, 0x10b981, 0xf59e0b, 0x06b6d4, 0x8b5cf6,
  0xf97316, 0x84cc16, 0x3b82f6, 0xef4444, 0x14b8a6, 0xa855f7,
];

function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("读取模型文件失败"));
    reader.readAsDataURL(file);
  });
}

function colorForGroup(dim, key, dynamicMap) {
  const catalog = dim === "texture" ? TEX_CATALOG : dim === "material" ? MAT_CATALOG : PHY_CATALOG;
  if (catalog[key]) return catalog[key].color;
  if (!key) return 0x9aa3b2;
  if (!dynamicMap.has(key)) {
    dynamicMap.set(key, FALLBACK_PALETTE[dynamicMap.size % FALLBACK_PALETTE.length]);
  }
  return dynamicMap.get(key);
}

function normalizePartKey(prefix, rawName) {
  if (rawName.startsWith("head__") || rawName.startsWith("body__")) return rawName;
  return `${prefix}__${rawName}`;
}

function countMeshTriangles(mesh) {
  const geo = mesh?.geometry;
  if (!geo) return 0;
  if (geo.index) return Math.floor(geo.index.count / 3);
  const pos = geo.attributes?.position;
  return pos ? Math.floor(pos.count / 3) : 0;
}

function cloneMaterialPreservingMaps(srcMat) {
  if (Array.isArray(srcMat)) {
    return srcMat.map((m) => (m && typeof m.clone === "function" ? m.clone() : m));
  }
  if (srcMat && typeof srcMat.clone === "function") {
    return srcMat.clone();
  }
  return new THREE.MeshStandardMaterial({ color: 0xcfd4e3, roughness: 0.72, metalness: 0.05 });
}

function setMatSelectionVisual(matOrArr, selected, dimOut) {
  const list = Array.isArray(matOrArr) ? matOrArr : [matOrArr];
  list.forEach((m) => {
    if (!m || !m.isMaterial) return;
    if (m.emissive) {
      m.emissive.setHex(selected ? 0xffffff : 0x000000);
      m.emissiveIntensity = selected ? 0.32 : 0.0;
    }
    m.transparent = dimOut;
    m.opacity = dimOut ? 0.14 : 1.0;
    m.needsUpdate = true;
  });
}

function classifyPartHeuristic(rec, hasBodyMeshes) {
  const low = rec.key.toLowerCase();
  const relY = rec.bboxNorm?.relY ?? 0.5;
  const relZ = rec.bboxNorm?.relZ ?? 0.5;
  const absX = rec.bboxNorm?.absX ?? 0.0;

  if (rec.source === "head") {
    if (/(face|skin|head|eye|iris|lash|brow|mouth|lip|nose|tooth|teeth|tongue)/.test(low)) {
      return { texGroup: "head", matGroup: "head", phyGroup: "fixed" };
    }
    if (/(hairpin|ribbon|bow|ornament|star|clip|accessory)/.test(low)) {
      const tg = hasBodyMeshes ? "hair" : "accessories";
      const pg = relY < 0.45 && /ribbon|dangle/.test(low) ? "swing_ribbons" : "fixed";
      return { texGroup: tg, matGroup: tg === "hair" ? "upper_accessories" : "accessories", phyGroup: pg };
    }
    if (/(ear|bun|ahoge|bang|fringe)/.test(low)) {
      const pg = relY < 0.42 && relZ < 0.65 ? "swing_hair" : "fixed";
      return { texGroup: "hair", matGroup: "hair", phyGroup: pg };
    }
    if (relY < 0.48) {
      return { texGroup: "hair", matGroup: "hair", phyGroup: "swing_hair" };
    }
    if (relY >= 0.58 && relY <= 0.86 && absX < 0.34 && relZ > 0.52) {
      return { texGroup: "head", matGroup: "head", phyGroup: "fixed" };
    }
    return { texGroup: "hair", matGroup: "hair", phyGroup: "fixed" };
  }

  if (rec.source === "body") {
    if (/tail/.test(low)) return { texGroup: "accessories", matGroup: "accessories", phyGroup: "swing_tail" };
    if (/(ribbon|bow|chain|charm|wing|backpack)/.test(low)) {
      return {
        texGroup: "accessories",
        matGroup: "accessories",
        phyGroup: /ribbon|chain|charm/.test(low) ? "swing_ribbons" : "fixed",
      };
    }
    if (/skirt|dress/.test(low)) return { texGroup: "lower_body", matGroup: "lower_clothes", phyGroup: "swing_skirt" };
    if (/(garter|anklet|buckle|belt)/.test(low)) return { texGroup: "lower_body", matGroup: "lower_accessories", phyGroup: "fixed" };
    if (/(thigh|calf|shin|knee)/.test(low)) return { texGroup: "lower_body", matGroup: "lower_skin", phyGroup: "fixed" };
    if (/(shoe|boot|loafer|sock|stocking|leg|foot|feet|pant|short)/.test(low)) {
      return { texGroup: "lower_body", matGroup: "lower_clothes", phyGroup: "fixed" };
    }
    if (/(neck|clavicle|shoulder|hand|palm|finger|wrist|arm)/.test(low) && !/sleeve/.test(low)) {
      return { texGroup: "upper_body", matGroup: "upper_skin", phyGroup: "fixed" };
    }
    if (/(brooch|button|badge|pin|tie|collar_ornament)/.test(low)) {
      return { texGroup: "upper_body", matGroup: "upper_accessories", phyGroup: "fixed" };
    }
    if (/(shirt|coat|cardigan|sweater|collar|sleeve|torso|jacket|hoodie)/.test(low)) {
      return { texGroup: "upper_body", matGroup: "upper_clothes", phyGroup: "fixed" };
    }
    if (relZ < 0.30 && relY < 0.52) return { texGroup: "accessories", matGroup: "accessories", phyGroup: "swing_tail" };
    if (relY < 0.36) return { texGroup: "lower_body", matGroup: "lower_clothes", phyGroup: "fixed" };
    if (relY < 0.58) {
      return { texGroup: "lower_body", matGroup: "lower_clothes", phyGroup: relZ < 0.68 ? "swing_skirt" : "fixed" };
    }
    return { texGroup: "upper_body", matGroup: "upper_clothes", phyGroup: "fixed" };
  }

  const tg = rec.texGroup || "unassigned";
  return {
    texGroup: tg,
    matGroup: rec.matGroup || defaultMaterialGroupForTexture(tg),
    phyGroup: rec.phyGroup || "fixed",
  };
}

export function createGroupsController({ navigate, chooseCandidate, getRevision, onMutated, openSettings, onViewPrefsChanged, onGroupsUpdated }) {
  const stageContainer = document.getElementById("grpStageContainer");
  const loadingBanner = document.getElementById("grpLoadingBanner");
  const errorBanner = document.getElementById("grpErrorBanner");

  const modelButtons = document.querySelectorAll(".grp-model");
  const colorModeSelect = document.getElementById("grpColorMode");
  const isolateToggle = document.getElementById("grpIsolateToggle");
  const multiSelectToggle = document.getElementById("grpMultiSelectToggle");
  const showAllBtn = document.getElementById("grpShowAllBtn");
  const yawSelect = document.getElementById("grpYawSelect");
  const resetCamBtn = document.getElementById("grpResetCamBtn");

  // Section 1: Acquisition & Import

  const acquireSummaryPill = document.getElementById("grpAcquireSummaryPill");
  const sourceStatus = document.getElementById("grpSourceStatus");
  const roleSelect = document.getElementById("grpRoleSelect");
  const providerSelect = document.getElementById("grpProviderSelect");
  const activeProviderInfo = document.getElementById("grpActiveProviderInfo");
  const openSettingsBtn = document.getElementById("grpOpenSettingsBtn");
  const apiPanel = document.getElementById("grpApiPanel");
  const granularitySelect = document.getElementById("grpGranularitySelect");
  const inputModeSelect = document.getElementById("grpInputModeSelect");
  const splitConnCheck = document.getElementById("grpSplitConnCheck");
  const dryRunBtn = document.getElementById("grpDryRunBtn");
  const segmentBtn = document.getElementById("grpSegmentBtn");
  const dryRunOutput = document.getElementById("grpDryRunOutput");
  const jobsTable = document.getElementById("grpJobsTable");
  const agentPanel = document.getElementById("grpAgentPanel");
  const methodButtons = document.querySelectorAll("#grpMethod button");
  let segmentMode = "agent";
  let lastChannels = {};
  const tripoWebLink = document.getElementById("grpTripoWebLink");
  const agentBundleBtn = document.getElementById("grpAgentBundleBtn");
  const copyAgentBtn = document.getElementById("grpCopyAgentBtn");
  const agentOutput = document.getElementById("grpAgentOutput");
  const uploadDropzone = document.getElementById("grpUploadDropzone");
  const uploadInput = document.getElementById("grpUploadInput");
  const acquireStatus = document.getElementById("grpAcquireStatus");

  // Section 2: Group Stats, Polycount & Visibility
  const reloadGroupsBtn = document.getElementById("grpReloadGroupsBtn");
  const autoModeSelect = document.getElementById("grpAutoModeSelect");
  const autoGroupBtn = document.getElementById("grpAutoGroupBtn");
  const groupNotesInput = document.getElementById("grpGroupNotesInput");
  const groupAgentBox = document.getElementById("grpGroupAgentBox");
  const copyGroupAgentBtn = document.getElementById("grpCopyGroupAgentBtn");
  const closeGroupAgentBtn = document.getElementById("grpCloseGroupAgentBtn");
  const groupAgentOutput = document.getElementById("grpGroupAgentOutput");
  const countsSummary = document.getElementById("grpCountsSummary");
  const validationWarn = document.getElementById("grpValidationWarn");
  const dimBtns = Array.from(document.querySelectorAll(".grp-dim-btn"));
  const statsList = document.getElementById("grpStatsList");

  // Section 3: Selection, Batch Edit, Save & Export
  const activePartEmpty = document.getElementById("grpActivePartEmpty");
  const activePartBox = document.getElementById("grpActivePartBox");
  const activePartName = document.getElementById("grpActivePartName");
  const activePartMeta = document.getElementById("grpActivePartMeta");
  const clearSelBtn = document.getElementById("grpClearSelBtn");
  const partTexSelect = document.getElementById("grpPartTexSelect");
  const partPhySelect = document.getElementById("grpPartPhySelect");
  const partMatSelect = document.getElementById("grpPartMatSelect");
  const nudgeBadge = document.getElementById("grpNudgeBadge");
  const nudgeX = document.getElementById("grpNudgeX");
  const nudgeY = document.getElementById("grpNudgeY");
  const nudgeZ = document.getElementById("grpNudgeZ");
  const nudgeXVal = document.getElementById("grpNudgeXVal");
  const nudgeYVal = document.getElementById("grpNudgeYVal");
  const nudgeZVal = document.getElementById("grpNudgeZVal");
  const nudgeResetBtn = document.getElementById("grpNudgeResetBtn");
  const nudgeClearAllBtn = document.getElementById("grpNudgeClearAllBtn");
  const searchInput = document.getElementById("grpSearchInput");
  const groupFilterSelect = document.getElementById("grpGroupFilterSelect");
  const selectFilteredBtn = document.getElementById("grpSelectFilteredBtn");
  const clearSelListBtn = document.getElementById("grpClearSelListBtn");
  const partList = document.getElementById("grpPartList");
  const saveBtn = document.getElementById("grpSaveBtn");
  const exportBtn = document.getElementById("grpExportBtn");
  const saveStatus = document.getElementById("grpSaveStatus");
  const exportedList = document.getElementById("grpExportedList");

  let renderer = null;
  let scene = null, refreshLights;
  let camera = null;
  let controls = null;
  let headRoot = null;
  let bodyRoot = null;
  let rafId = null;
  let active = false;
  let loadedSig = null;
  let loadSeq = 0;
  let pollTimer = null, pollVersion = 0;

  const gltfLoader = new GLTFLoader();
  const raycaster = new THREE.Raycaster();
  const pointerDownPos = new THREE.Vector2();

  let projectId = null;
  let projectData = null;
  let projectFiles = {};
  let rawGroups = { texture_groups: {}, material_groups: {}, physics_groups: {} };
  let partMap = new Map();
  let selectedPartKeys = new Set();
  let statsDimension = "texture"; // "texture" | "material" | "physics"
  let hiddenTexGroups = new Set();
  let hiddenMatGroups = new Set();
  let hiddenPhyGroups = new Set();
  let partNudges = new Map(); // partKey -> [dx, dy, dz] in glTF meters
  let modelYawDeg = -90;
  let lastSliderScreen = [0, 0, 0];
  const Y_AXIS = new THREE.Vector3(0, 1, 0);

  const comparison = setupSegmentComparison(getRevision, () => modelYawDeg);
  let step, dirty = false, changedSinceExport = false;
  const draw = createFlow(document.getElementById("groupsFlow"), "拆件与分组步骤",
    { split: "获取分件", group: "检查分组", export: "保存导出" }, visit);
  function progress() {
    return groupProgress(projectFiles, rawGroups, projectData.part_groups_exported, projectData.project.selected);
  }

  function visit(next) {
    step = next;
    showGuide();
  }

  const hairButton = document.getElementById("grpHairRebuild");
  hairButton.onclick = () => document.dispatchEvent(new CustomEvent("hair-rebuild", {
    detail: { project: projectId, revision: getRevision() },
  }));
  const faceButton = document.getElementById("grpFaceTopology");
  faceButton.onclick = () => document.dispatchEvent(new CustomEvent("face-topology", {
    detail: { project: projectId, revision: getRevision(), parts: [...selectedPartKeys] },
  }));
  let partsPending = false;

  function resetGuide() {
    const assets = projectData.project.assets || {};
    partsPending = ["head", "body"].some(role => {
      const item = assets["parts_" + role + "_segmented"];
      return ["hair_rebuild", "face_topology", "reduction"].includes(item?.source_meta?.stage) &&
        assets.work_parts_classified_blend?.source_meta?.[role + "_sha256"] !== item.sha256;
    });
    changedSinceExport = partsPending;
    step = partsPending ? "group" : progress().step;
  }

  function showGuide() {
    if (!projectId || !step) return;
    document.getElementById("grpHair").hidden = !projectFiles.parts_head_glb;
    faceButton.disabled = hairButton.disabled = dirty;
    document.getElementById("grpHairHint").textContent = dirty ? "先保存分组调整，再创建头部副本。"
      : partsPending ? "已采用新分件。请复核变化件的分组和位置，重新导出后再做贴图。"
      : "做 UV 前可在副本上试做。支持只保存候选。";
    const { missing, grouped } = progress();
    document.getElementById("grpReduce").disabled = dirty || !grouped;
    document.getElementById("grpReduceHint").textContent = dirty || !grouped ? "先保存分组，再按纹理组试减。"
      : partsPending ? "请复核分组并重新导出，再进入贴图。" : "按目标面数、保留比例或 Smart UV 上限试减。";
    const count = 2 - missing.length;
    const done = count === 2 ? ["split"] : [];
    const unassigned = [...partMap.values()].filter(rec => rec.texGroup === "unassigned").length;
    const assigned = partMap.size > 0 && !unassigned;
    if (assigned && grouped && !dirty) done.push("group");
    const goGroup = ["检查分组 →", () => visit("group")];
    const goSplit = ["去获取分件", () => visit("split")];
    const goExport = ["核对并导出 →", () => visit("export")];
    const disabled = count ? [] : ["group", "export"];
    const progressText = `已拆件 ${count} / 2 个部位`;
    if (step === "split") {
      const role = roleSelect.value, name = roleName(role);
      const job = unfinishedJob(projectData.project.jobs, ["segment"], role);
      const direct = segmentMode === "studio";
      const copy = isSegmentApi(providerSelect.value) && copyMode.value && !uploadCopy;
      const needModel = !projectData.project.selected?.[role];
      const ready = !missing.includes(role);
      const blocked = !!job || !!copy || needModel;
      segmentBtn.hidden = !direct || blocked;
      agentBundleBtn.disabled = dryRunBtn.disabled = blocked;
      const other = missing.find(r => r !== role);
      const change = other && [`切换到${roleName(other)}`, () => { roleSelect.value = other; resetCopy(); }];
      const candidates = ["去选定" + name + "模型", () => chooseCandidate(role)];
      draw(step, { done, disabled, progress: progressText,
        title: job ? `同步${name}拆件任务` : ready ? `${name}已有分件` : `准备${name}分件`,
        hint: job ? "先取回原任务的结果，避免重复提交。"
          : ready ? "若需重新拆件，可在下方选择通道或导入替换。已有分件可以直接分组。"
          : needModel ? "先选定模型，或在下方直接导入已拆好的 GLB。"
          : copy ? "先在本机生成上传副本，回读检查不会上传文件或扣费。"
          : providerSelect.value === "agent_local" ? "复制任务包交给 Agent，在本机拆分定稿副本。登记后点「更新进度」。"
          : direct ? "先预检定稿和拆件参数。提交付费拆件前会再次确认。也可导入本地分件。"
          : "将任务包交给 Agent 拆件，完成后更新进度。已有分件可以直接导入。",
        action: job ? ["同步已有任务", () => pollSegmentJob(job.job_id)]
          : ready ? change || goGroup : needModel ? candidates : copy ? "grpBuildCopy"
          : direct ? "grpDryRunBtn" : "grpAgentBundleBtn",
        more: [!ready && change, count && (!ready || change) && goGroup] });
    } else if (step === "group") {
      draw(step, { done, disabled, progress: dirty ? "有未保存的调整" : progressText,
        title: assigned ? "核对零件归属" : "把零件分到合适的组",
        hint: assigned ? "切换纹理、材质和物理统计，点选模型可调整归属。确认后再导出各组。"
          : "可让 Agent 对照造型分组，完成后点「更新进度」。也可在下方试用规则分组或手动调整。",
        action: !count ? goSplit : assigned ? goExport : "grpAutoGroupBtn",
        more: [missing.length && goSplit, !assigned && goExport] });
    } else {
      const exported = projectData.part_groups_exported?.length && !changedSinceExport;
      draw(step, { done, disabled, progress: dirty ? "有未保存的调整" : progressText,
        title: unassigned ? `还有 ${unassigned} 件未归类` : exported ? "已有贴图分组文件" : "为贴图准备分组模型",
        hint: unassigned ? "请先检查未归类零件。仅保存会留下分组记录，不生成贴图用的模型。"
          : exported ? "可以继续使用下方已导出的文件。若之后改过分件或分组，请重新导出。"
          : "导出会同时保存分组并生成贴图用的 GLB。仅保存适合稍后继续调整。",
        action: !count ? goSplit : unassigned ? goGroup : exported ? ["去贴图与组装 →", () => navigate("proportion")] : "grpExportBtn",
        more: [!unassigned && ["返回分组检查", () => visit("group")], missing.length && goSplit] });
    }
  }

  function markEdited() {
    if (dirty) return;
    dirty = changedSinceExport = true;
    showGuide();
  }

  function afterSplit() {
    changedSinceExport = true;
    const next = progress();
    roleSelect.value = next.role;
    resetCopy();
    visit(next.missing.length ? "split" : "group");
  }

  function stopPolling() {
    pollVersion++;
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function initThree() {
    if (renderer) return;
    renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    stageContainer.appendChild(renderer.domElement);

    scene = new THREE.Scene();

    camera = new THREE.PerspectiveCamera(34, 1, 0.05, 40);
    camera.position.set(0, 0.88, 2.9);

    controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.target.set(0, 0.78, 0);

    refreshLights = connectLights(scene, "groups", { neutral: () => colorModeSelect.value !== "textured" });

    headRoot = new THREE.Group();
    bodyRoot = new THREE.Group();
    scene.add(bodyRoot);
    scene.add(headRoot);

    renderer.domElement.addEventListener("pointerdown", (ev) => {
      if (ev.button === 0) pointerDownPos.set(ev.clientX, ev.clientY);
    });
    renderer.domElement.addEventListener("pointerup", (ev) => {
      if (ev.button !== 0 || !active) return;
      const dist = Math.hypot(ev.clientX - pointerDownPos.x, ev.clientY - pointerDownPos.y);
      if (dist <= 5) pickMeshAtEvent(ev);
    });

    window.addEventListener("resize", resizeRenderer);
    resizeRenderer();
  }

  function resizeRenderer() {
    if (!renderer || !active) return;
    const w = Math.max(200, stageContainer.clientWidth);
    const h = Math.max(200, stageContainer.clientHeight);
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    camera.updateProjectionMatrix();
  }

  function animate() {
    if (!active) return;
    rafId = requestAnimationFrame(animate);
    controls?.update();
    renderer?.render(scene, camera);
  }

  function resetCamera() {
    if (!camera || !controls) return;
    camera.position.set(0, 0.88, 2.9);
    controls.target.set(0, 0.78, 0);
    controls.update();
  }

  function applyYawRotation() {
    const rad = THREE.MathUtils.degToRad(modelYawDeg);
    if (headRoot) headRoot.rotation.y = rad;
    if (bodyRoot) bodyRoot.rotation.y = rad;
  }

  function gltfToScreenVec(vec3) {
    const rad = THREE.MathUtils.degToRad(modelYawDeg);
    return new THREE.Vector3(vec3[0] || 0, vec3[1] || 0, vec3[2] || 0).applyAxisAngle(Y_AXIS, rad);
  }

  function screenToGltfVec(vScreen) {
    const rad = THREE.MathUtils.degToRad(modelYawDeg);
    return new THREE.Vector3(vScreen[0] || 0, vScreen[1] || 0, vScreen[2] || 0).applyAxisAngle(Y_AXIS, -rad);
  }

  function sanitizeNudgeVec(vec) {
    if (!Array.isArray(vec) || vec.length !== 3) return null;
    const arr = vec.map((v) => Math.round(Number(v || 0) * 1e5) / 1e5);
    return arr.some((v) => Math.abs(v) > 1e-6) ? arr : null;
  }

  function loadPartNudgesFromGroups(groupsObj) {
    partNudges.clear();
    const raw = groupsObj?.part_nudges;
    if (raw && typeof raw === "object") {
      Object.entries(raw).forEach(([k, vec]) => {
        const clean = sanitizeNudgeVec(vec);
        if (clean) partNudges.set(k, clean);
      });
    }
  }

  function applyPartNudgeToMesh(rec) {
    if (!rec?.mesh || !rec.basePosition) return;
    const nudge = partNudges.get(rec.key);
    if (!nudge) {
      rec.mesh.position.copy(rec.basePosition);
      return;
    }
    const gVec = new THREE.Vector3(nudge[0], nudge[1], nudge[2]);
    if (rec.parentInvLinear) gVec.applyMatrix3(rec.parentInvLinear);
    rec.mesh.position.copy(rec.basePosition).add(gVec);
  }

  function applyAllPartNudges() {
    partMap.forEach((rec) => applyPartNudgeToMesh(rec));
  }

  function updateNudgeBadge() {
    if (!nudgeBadge) return;
    nudgeBadge.textContent = String(partNudges.size);
  }

  function syncNudgeSlidersFromSelection() {
    updateNudgeBadge();
    const keys = Array.from(selectedPartKeys).filter((k) => partMap.has(k));
    if (!keys.length) {
      lastSliderScreen = [0, 0, 0];
      if (nudgeX) nudgeX.value = "0";
      if (nudgeY) nudgeY.value = "0";
      if (nudgeZ) nudgeZ.value = "0";
      if (nudgeXVal) nudgeXVal.textContent = "0 mm";
      if (nudgeYVal) nudgeYVal.textContent = "0 mm";
      if (nudgeZVal) nudgeZVal.textContent = "0 mm";
      return;
    }
    const avg = [0, 0, 0];
    keys.forEach((k) => {
      const sv = gltfToScreenVec(partNudges.get(k) || [0, 0, 0]);
      avg[0] += sv.x;
      avg[1] += sv.y;
      avg[2] += sv.z;
    });
    avg[0] /= keys.length;
    avg[1] /= keys.length;
    avg[2] /= keys.length;
    lastSliderScreen = avg;
    const fmt = (v) => `${Math.round(v * 1000)} mm`;
    if (nudgeX) nudgeX.value = String(Math.max(-0.15, Math.min(0.15, avg[0])));
    if (nudgeY) nudgeY.value = String(Math.max(-0.15, Math.min(0.15, avg[1])));
    if (nudgeZ) nudgeZ.value = String(Math.max(-0.15, Math.min(0.15, avg[2])));
    if (nudgeXVal) nudgeXVal.textContent = fmt(avg[0]);
    if (nudgeYVal) nudgeYVal.textContent = fmt(avg[1]);
    if (nudgeZVal) nudgeZVal.textContent = fmt(avg[2]);
  }

  function pickMeshAtEvent(ev) {
    if (!renderer || !camera) return;
    const rect = renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(
      ((ev.clientX - rect.left) / rect.width) * 2 - 1,
      -((ev.clientY - rect.top) / rect.height) * 2 + 1
    );
    raycaster.setFromCamera(ndc, camera);
    const targets = [];
    if (bodyRoot?.visible) targets.push(bodyRoot);
    if (headRoot?.visible) targets.push(headRoot);
    const hits = raycaster.intersectObjects(targets, true);
    const first = hits.find((h) => h.object?.isMesh && h.object.visible && h.object.userData?.partKey);
    if (!first) return;
    if (step !== "group") visit("group");
    const key = first.object.userData.partKey;
    const isMulti = ev.shiftKey || Boolean(multiSelectToggle?.checked);
    if (isMulti) {
      if (selectedPartKeys.has(key)) selectedPartKeys.delete(key);
      else selectedPartKeys.add(key);
      syncSelectionUI(true);
    } else {
      selectSinglePart(key, true);
    }
  }

  function getGroupKeys(dim) {
    const base = dim === "texture" ? [...CANONICAL_TEX] : dim === "material" ? [...CANONICAL_MAT] : [...CANONICAL_PHY];
    const keys = new Set(base);
    const src =
      dim === "texture"
        ? rawGroups.texture_groups || {}
        : dim === "material"
        ? rawGroups.material_groups || {}
        : rawGroups.physics_groups || {};
    Object.keys(src).forEach((k) => keys.add(k));
    partMap.forEach((rec) => {
      const k = dim === "texture" ? rec.texGroup : dim === "material" ? rec.matGroup : rec.phyGroup;
      if (k) keys.add(k);
    });
    return Array.from(keys);
  }

  function rebuildPartMapFromGroups() {
    partMap.clear();
    const texByPart = new Map();
    const matByPart = new Map();
    const phyByPart = new Map();
    Object.entries(rawGroups.texture_groups || {}).forEach(([gname, gmeta]) => {
      (gmeta?.parts || []).forEach((p) => texByPart.set(p, gname));
    });
    Object.entries(rawGroups.material_groups || {}).forEach(([gname, gmeta]) => {
      (gmeta?.parts || []).forEach((p) => matByPart.set(p, gname));
    });
    Object.entries(rawGroups.physics_groups || {}).forEach(([gname, gmeta]) => {
      (gmeta?.parts || []).forEach((p) => phyByPart.set(p, gname));
    });

    const allKeys = new Set([...texByPart.keys(), ...matByPart.keys(), ...phyByPart.keys()]);
    Array.from(allKeys)
      .sort()
      .forEach((key) => {
        const tg = texByPart.get(key) || "unassigned";
        partMap.set(key, {
          key,
          source: key.startsWith("head__") ? "head" : key.startsWith("body__") ? "body" : "other",
          mesh: null,
          origMaterial: null,
          colorMaterial: null,
          tris: 0,
          bboxNorm: null,
          texGroup: tg,
          matGroup: matByPart.get(key) || defaultMaterialGroupForTexture(tg),
          phyGroup: phyByPart.get(key) || "fixed",
        });
      });
  }

  function populateDropdowns() {
    const texKeys = getGroupKeys("texture");
    const matKeys = getGroupKeys("material");
    const phyKeys = getGroupKeys("physics");

    const buildOpts = (selectEl, keys, catalog) => {
      if (!selectEl) return;
      selectEl.innerHTML = "";
      keys.forEach((k) => {
        const opt = document.createElement("option");
        opt.value = k;
        opt.textContent = catalog[k] ? `${k} (${catalog[k].label})` : k;
        selectEl.appendChild(opt);
      });
    };
    buildOpts(partTexSelect, texKeys, TEX_CATALOG);
    buildOpts(partMatSelect, matKeys, MAT_CATALOG);
    buildOpts(partPhySelect, phyKeys, PHY_CATALOG);

    if (groupFilterSelect) {
      const prev = groupFilterSelect.value;
      groupFilterSelect.innerHTML = `<option value="all">全部分组</option>`;
      texKeys.forEach((k) => {
        const opt = document.createElement("option");
        opt.value = `tex:${k}`;
        opt.textContent = `纹理: ${k}`;
        groupFilterSelect.appendChild(opt);
      });
      matKeys.forEach((k) => {
        const opt = document.createElement("option");
        opt.value = `mat:${k}`;
        opt.textContent = `材质: ${k}`;
        groupFilterSelect.appendChild(opt);
      });
      phyKeys.forEach((k) => {
        const opt = document.createElement("option");
        opt.value = `phy:${k}`;
        opt.textContent = `物理: ${k}`;
        groupFilterSelect.appendChild(opt);
      });
      if (Array.from(groupFilterSelect.options).some((o) => o.value === prev)) {
        groupFilterSelect.value = prev;
      }
    }
  }

  function computeStatsAndWarnings() {
    let totalTris = 0;
    let headTris = 0;
    let bodyTris = 0;
    const texStats = new Map();
    const matStats = new Map();
    const phyStats = new Map();
    CANONICAL_TEX.forEach((k) => texStats.set(k, { key: k, count: 0, tris: 0, hasHead: false, hasBody: false }));
    CANONICAL_MAT.forEach((k) => matStats.set(k, { key: k, count: 0, tris: 0, hasHead: false, hasBody: false }));
    CANONICAL_PHY.forEach((k) => phyStats.set(k, { key: k, count: 0, tris: 0, hasHead: false, hasBody: false }));

    partMap.forEach((rec) => {
      const tris = rec.tris || 0;
      totalTris += tris;
      if (rec.source === "head") headTris += tris;
      else if (rec.source === "body") bodyTris += tris;

      if (!texStats.has(rec.texGroup)) {
        texStats.set(rec.texGroup, { key: rec.texGroup, count: 0, tris: 0, hasHead: false, hasBody: false });
      }
      const ts = texStats.get(rec.texGroup);
      ts.count += 1;
      ts.tris += tris;
      if (rec.source === "head") ts.hasHead = true;
      if (rec.source === "body") ts.hasBody = true;

      const mg = rec.matGroup || defaultMaterialGroupForTexture(rec.texGroup);
      if (!matStats.has(mg)) {
        matStats.set(mg, { key: mg, count: 0, tris: 0, hasHead: false, hasBody: false });
      }
      const ms = matStats.get(mg);
      ms.count += 1;
      ms.tris += tris;
      if (rec.source === "head") ms.hasHead = true;
      if (rec.source === "body") ms.hasBody = true;

      if (!phyStats.has(rec.phyGroup)) {
        phyStats.set(rec.phyGroup, { key: rec.phyGroup, count: 0, tris: 0, hasHead: false, hasBody: false });
      }
      const ps = phyStats.get(rec.phyGroup);
      ps.count += 1;
      ps.tris += tris;
      if (rec.source === "head") ps.hasHead = true;
      if (rec.source === "body") ps.hasBody = true;
    });

    const warnings = [];
    texStats.forEach((st) => {
      if (st.key !== "unassigned" && st.hasHead && st.hasBody) {
        warnings.push(`⚠ 纹理组「${st.key}」混用了头部 (head__) 与身体 (body__) 零件，导出 GLB 会发生坐标系重叠。`);
      }
      if (st.key !== "unassigned" && st.tris > 80000) {
        warnings.push(`⚠ 纹理组「${st.key}」三角面数 ${st.tris.toLocaleString()} 超过 Smart UV 单文件上限 (80,000)，可试减或拆分任务。`);
      }
    });
    const unassignedCount = texStats.get("unassigned")?.count || 0;
    if (partMap.size > 0 && unassignedCount > 0) {
      warnings.push(`尚有 ${unassignedCount} 个零件处于未归类 (unassigned)，请在「检查分组」中确认归属。`);
    }

    return { totalTris, headTris, bodyTris, texStats, matStats, phyStats, warnings };
  }

  function renderStatsPanel() {
    showGuide();
    const { totalTris, headTris, bodyTris, texStats, matStats, phyStats, warnings } = computeStatsAndWarnings();
    if (countsSummary) {
      countsSummary.innerHTML =
        `<div>零件总数：<strong>${partMap.size}</strong> · 总三角面：<strong>${totalTris.toLocaleString()}</strong></div>` +
        `<div>头部面数：<strong>${headTris.toLocaleString()}</strong> · 身体面数：<strong>${bodyTris.toLocaleString()}</strong></div>`;
    }
    if (validationWarn) {
      if (warnings.length) {
        validationWarn.innerHTML = warnings.join("<br />");
        validationWarn.classList.remove("hidden");
      } else {
        validationWarn.textContent = "";
        validationWarn.classList.add("hidden");
      }
    }
    if (!statsList) return;
    statsList.innerHTML = "";
    const map = statsDimension === "texture" ? texStats : statsDimension === "material" ? matStats : phyStats;
    const hiddenSet =
      statsDimension === "texture" ? hiddenTexGroups : statsDimension === "material" ? hiddenMatGroups : hiddenPhyGroups;
    const catalog = statsDimension === "texture" ? TEX_CATALOG : statsDimension === "material" ? MAT_CATALOG : PHY_CATALOG;
    const prefix = statsDimension === "texture" ? "tex" : statsDimension === "material" ? "mat" : "phy";
    const dynMap = new Map();
    const curFilter = groupFilterSelect?.value || "all";

    Array.from(map.values()).forEach((st) => {
      if (st.count === 0 && !catalog[st.key]) return;
      const isHidden = hiddenSet.has(st.key);
      const filterVal = `${prefix}:${st.key}`;
      const row = document.createElement("div");
      row.className = `grp-stat-row${isHidden ? " is-hidden" : ""}${curFilter === filterVal ? " active-filter" : ""}`;

      const main = document.createElement("div");
      main.className = "grp-stat-main";
      const swatch = document.createElement("span");
      swatch.className = "grp-swatch";
      swatch.style.background = `#${colorForGroup(statsDimension, st.key, dynMap).toString(16).padStart(6, "0")}`;
      const title = document.createElement("span");
      title.style.overflow = "hidden";
      title.style.textOverflow = "ellipsis";
      title.style.whiteSpace = "nowrap";
      title.innerHTML = `<strong>${st.key}</strong> <span style="color:var(--muted)">${catalog[st.key]?.label || ""}</span>`;
      main.appendChild(swatch);
      main.appendChild(title);

      const badge = document.createElement("span");
      const isErr = statsDimension === "texture" && st.key !== "unassigned" && st.hasHead && st.hasBody;
      const isWarn = statsDimension === "texture" && st.key !== "unassigned" && st.tris > 80000;
      badge.className = `grp-tri-badge${isErr ? " err" : isWarn ? " warn" : ""}`;
      badge.textContent = `${st.count}件 · ${st.tris.toLocaleString()}面`;

      const eyeBtn = document.createElement("button");
      eyeBtn.type = "button";
      eyeBtn.className = "grp-eye-btn";
      eyeBtn.title = isHidden ? `显示 ${st.key} 组` : `临时隐藏 ${st.key} 组`;
      eyeBtn.textContent = isHidden ? "🙈" : "👁";
      eyeBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        if (hiddenSet.has(st.key)) hiddenSet.delete(st.key);
        else hiddenSet.add(st.key);
        applyMeshColors();
        renderStatsPanel();
      });

      row.addEventListener("click", () => {
        if (!groupFilterSelect) return;
        groupFilterSelect.value = groupFilterSelect.value === filterVal ? "all" : filterVal;
        renderPartList(false);
        renderStatsPanel();
      });

      row.appendChild(main);
      row.appendChild(badge);
      row.appendChild(eyeBtn);
      statsList.appendChild(row);
    });
  }

  function applyMeshColors() {
    refreshLights?.();
    const mode = colorModeSelect?.value || "texture";
    const isolate = Boolean(isolateToggle?.checked);
    const firstKey = selectedPartKeys.size ? selectedPartKeys.values().next().value : null;
    const anchorRec = firstKey ? partMap.get(firstKey) : null;
    const dynMap = new Map();

    partMap.forEach((rec) => {
      if (!rec.mesh) return;
      const mg = rec.matGroup || defaultMaterialGroupForTexture(rec.texGroup);
      const hidden =
        hiddenTexGroups.has(rec.texGroup) || hiddenMatGroups.has(mg) || hiddenPhyGroups.has(rec.phyGroup);
      rec.mesh.visible = !hidden;

      const isSelected = selectedPartKeys.has(rec.key);
      let dimOut = false;
      if (isolate && anchorRec) {
        const anchorMg = anchorRec.matGroup || defaultMaterialGroupForTexture(anchorRec.texGroup);
        if (mode === "physics") dimOut = rec.phyGroup !== anchorRec.phyGroup;
        else if (mode === "material") dimOut = mg !== anchorMg;
        else if (mode === "texture") dimOut = rec.texGroup !== anchorRec.texGroup;
        else dimOut = !isSelected;
      }

      if (mode === "textured" && rec.origMaterial) {
        rec.mesh.material = rec.origMaterial;
        setMatSelectionVisual(rec.origMaterial, isSelected, dimOut);
      } else if (rec.colorMaterial) {
        rec.mesh.material = rec.colorMaterial;
        const gkey = mode === "texture" ? rec.texGroup : mode === "material" ? mg : mode === "physics" ? rec.phyGroup : rec.key;
        const dim = mode === "physics" ? "physics" : mode === "material" ? "material" : "texture";
        const hex = colorForGroup(dim, gkey, dynMap);
        rec.colorMaterial.color.setHex(hex);
        setMatSelectionVisual(rec.colorMaterial, isSelected, dimOut);
      }
    });
  }

  function syncSelectionUI(scrollList = false) {
    const valid = Array.from(selectedPartKeys).filter((k) => partMap.has(k));
    selectedPartKeys = new Set(valid);

    if (!valid.length) {
      activePartEmpty?.classList.remove("hidden");
      activePartBox?.classList.add("hidden");
    } else {
      activePartEmpty?.classList.add("hidden");
      activePartBox?.classList.remove("hidden");
      const recs = valid.map((k) => partMap.get(k));
      const sumTris = recs.reduce((acc, r) => acc + (r.tris || 0), 0);
      if (recs.length === 1) {
        const rec = recs[0];
        activePartName.textContent = rec.key;
        activePartMeta.textContent = `${rec.source === "head" ? "头" : "身"} · ${rec.tris.toLocaleString()}面`;
        partTexSelect.value = rec.texGroup;
        if (partMatSelect) partMatSelect.value = rec.matGroup || defaultMaterialGroupForTexture(rec.texGroup);
        partPhySelect.value = rec.phyGroup;
      } else {
        activePartName.textContent = `已多选 ${recs.length} 个零件`;
        activePartMeta.textContent = `合计 ${sumTris.toLocaleString()} 面`;
        const texSet = new Set(recs.map((r) => r.texGroup));
        const matSet = new Set(recs.map((r) => r.matGroup || defaultMaterialGroupForTexture(r.texGroup)));
        const phySet = new Set(recs.map((r) => r.phyGroup));
        if (texSet.size === 1) partTexSelect.value = recs[0].texGroup;
        if (partMatSelect && matSet.size === 1) {
          partMatSelect.value = recs[0].matGroup || defaultMaterialGroupForTexture(recs[0].texGroup);
        }
        if (phySet.size === 1) partPhySelect.value = recs[0].phyGroup;
      }
    }
    applyMeshColors();
    syncNudgeSlidersFromSelection();
    renderStatsPanel();
    renderPartList(scrollList);
  }

  function selectSinglePart(partKey, scrollList = false) {
    selectedPartKeys.clear();
    if (partKey && partMap.has(partKey)) selectedPartKeys.add(partKey);
    syncSelectionUI(scrollList);
  }

  function getFilteredPartRecords() {
    const q = (searchInput?.value || "").trim().toLowerCase();
    const gf = groupFilterSelect?.value || "all";
    return Array.from(partMap.values()).filter((rec) => {
      if (q && !rec.key.toLowerCase().includes(q)) return false;
      if (gf.startsWith("tex:") && rec.texGroup !== gf.slice(4)) return false;
      if (gf.startsWith("mat:") && (rec.matGroup || defaultMaterialGroupForTexture(rec.texGroup)) !== gf.slice(4)) {
        return false;
      }
      if (gf.startsWith("phy:") && rec.phyGroup !== gf.slice(4)) return false;
      return true;
    });
  }

  function renderPartList(scrollActive = false) {
    if (!partList) return;
    partList.innerHTML = "";
    const recs = getFilteredPartRecords();
    recs.forEach((rec) => {
      const checked = selectedPartKeys.has(rec.key);
      const row = document.createElement("div");
      row.className = `grp-part-row ${checked ? "active" : ""}`;

      const cb = document.createElement("input");
      cb.type = "checkbox";
      cb.className = "grp-part-check";
      cb.checked = checked;
      cb.addEventListener("click", (ev) => {
        ev.stopPropagation();
        if (cb.checked) selectedPartKeys.add(rec.key);
        else selectedPartKeys.delete(rec.key);
        syncSelectionUI(false);
      });

      const nameEl = document.createElement("span");
      nameEl.textContent = rec.key;
      nameEl.style.flex = "1";
      nameEl.style.overflow = "hidden";
      nameEl.style.textOverflow = "ellipsis";
      nameEl.style.whiteSpace = "nowrap";

      const chips = document.createElement("div");
      chips.className = "grp-chips";
      const mg = rec.matGroup || defaultMaterialGroupForTexture(rec.texGroup);
      const matChip = mg !== rec.texGroup ? `<span class="grp-chip">材:${mg}</span>` : "";
      chips.innerHTML =
        `<span class="grp-chip">${rec.tris}面</span>` +
        `<span class="grp-chip">${rec.texGroup}</span>` +
        matChip +
        `<span class="grp-chip">${rec.phyGroup}</span>`;

      row.appendChild(cb);
      row.appendChild(nameEl);
      row.appendChild(chips);
      row.addEventListener("click", (ev) => {
        if (ev.shiftKey || multiSelectToggle?.checked) {
          if (selectedPartKeys.has(rec.key)) selectedPartKeys.delete(rec.key);
          else selectedPartKeys.add(rec.key);
          syncSelectionUI(false);
        } else {
          selectSinglePart(rec.key, false);
        }
      });
      partList.appendChild(row);
      if (scrollActive && checked) row.scrollIntoView({ block: "nearest" });
    });
  }

  function normalizeSceneRoot(root, targetBoxMinY = 0, targetHeight = 1.05) {
    root.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(root);
    if (box.isEmpty()) return;
    const size = new THREE.Vector3();
    box.getSize(size);
    const maxDim = Math.max(size.x, size.y, size.z, 0.001);
    const scale = targetHeight / maxDim;
    root.scale.multiplyScalar(scale);
    root.updateMatrixWorld(true);
    const sb = new THREE.Box3().setFromObject(root);
    const c = new THREE.Vector3();
    sb.getCenter(c);
    root.position.x -= c.x;
    root.position.z -= c.z;
    root.position.y += targetBoxMinY - sb.min.y;
  }

  function attachGlbMeshes(sceneObj, prefix) {
    sceneObj.updateMatrixWorld(true);
    const rootBox = new THREE.Box3().setFromObject(sceneObj);
    const rootSize = new THREE.Vector3();
    rootBox.getSize(rootSize);
    const maxW = Math.max(rootSize.x * 0.5, 0.001);
    const maxH = Math.max(rootSize.y, 0.001);
    const maxD = Math.max(rootSize.z, 0.001);
    const centerX = (rootBox.min.x + rootBox.max.x) * 0.5;

    sceneObj.traverse((obj) => {
      if (!obj.isMesh) return;
      // Three.js sanitizes names (e.g. Curl.001), but Blender groups by the GLB node name.
      const rebuilt = ["hair_rebuild", "face_topology", "reduction"].includes(projectData.project.assets?.["parts_" + prefix + "_segmented"]?.source_meta?.stage);
      const rawName = rebuilt && obj.userData.name;
      const key = normalizePartKey(prefix, rawName || obj.name || `part_${obj.id}`);
      obj.userData.partKey = key;
      const origMaterial = cloneMaterialPreservingMaps(obj.material);
      const colorMaterial = new THREE.MeshStandardMaterial({ color: 0x9aa3b2, roughness: 0.65, metalness: 0.05 });
      const tris = countMeshTriangles(obj);

      const mbox = new THREE.Box3().setFromObject(obj);
      const mc = new THREE.Vector3();
      mbox.getCenter(mc);
      const bboxNorm = {
        relY: (mc.y - rootBox.min.y) / maxH,
        relZ: (mc.z - rootBox.min.z) / maxD,
        absX: Math.abs(mc.x - centerX) / maxW,
      };
      const basePosition = obj.position.clone();
      const parentInvLinear = new THREE.Matrix3();
      if (obj.parent) {
        const m3 = new THREE.Matrix3().setFromMatrix4(obj.parent.matrixWorld);
        if (Math.abs(m3.determinant()) > 1e-8) {
          parentInvLinear.copy(m3).invert();
        }
      }

      if (!partMap.has(key)) {
        partMap.set(key, {
          key,
          source: prefix,
          mesh: obj,
          basePosition,
          parentInvLinear,
          origMaterial,
          colorMaterial,
          tris,
          bboxNorm,
          texGroup: "unassigned",
          matGroup: "unassigned",
          phyGroup: "fixed",
        });
      } else {
        const rec = partMap.get(key);
        rec.mesh = obj;
        rec.basePosition = basePosition;
        rec.parentInvLinear = parentInvLinear;
        rec.origMaterial = origMaterial;
        rec.colorMaterial = colorMaterial;
        rec.tris = tris;
        rec.bboxNorm = bboxNorm;
      }
    });
  }

  async function ensureGlbsLoaded(forceReload = false) {
    if (!active || !projectId) return;
    const headUrl = projectFiles.parts_head_glb || "";
    const bodyUrl = projectFiles.parts_body_glb || "";
    const sig = `${projectId}|${headUrl}|${bodyUrl}`;
    if (!forceReload && loadedSig === sig) return;

    if (!headUrl && !bodyUrl) {
      loadedSig = sig;
      if (headRoot) while (headRoot.children.length) headRoot.remove(headRoot.children[0]);
      if (bodyRoot) while (bodyRoot.children.length) bodyRoot.remove(bodyRoot.children[0]);
      loadingBanner.textContent = "尚未生成或上传分件 GLB：请在右侧「获取分件」发起拆件或拖入 .glb";
      loadingBanner.classList.remove("hidden");
      renderStatsPanel();
      return;
    }

    initThree();
    while (headRoot.children.length) headRoot.remove(headRoot.children[0]);
    while (bodyRoot.children.length) bodyRoot.remove(bodyRoot.children[0]);
    errorBanner.classList.add("hidden");
    loadingBanner.textContent = "正在加载分件 GLB…";
    loadingBanner.classList.remove("hidden");
    const mySeq = ++loadSeq;

    try {
      const [hGltf, bGltf] = await Promise.all([
        headUrl ? new Promise((res, rej) => gltfLoader.load(`${headUrl}?t=${Date.now()}`, res, undefined, rej)) : Promise.resolve(null),
        bodyUrl ? new Promise((res, rej) => gltfLoader.load(`${bodyUrl}?t=${Date.now()}`, res, undefined, rej)) : Promise.resolve(null),
      ]);
      if (mySeq !== loadSeq) return;

      if (bGltf?.scene) {
        attachGlbMeshes(bGltf.scene, "body");
        normalizeSceneRoot(bGltf.scene, 0.0, 1.05);
        bodyRoot.add(bGltf.scene);
      }
      if (hGltf?.scene) {
        attachGlbMeshes(hGltf.scene, "head");
        normalizeSceneRoot(hGltf.scene, bGltf?.scene ? 0.94 : 0.15, 0.58);
        headRoot.add(hGltf.scene);
      }

      loadedSig = sig;
      loadingBanner.classList.add("hidden");
      applyYawRotation();
      applyAllPartNudges();
      populateDropdowns();
      if (!selectedPartKeys.size && partMap.size) {
        selectedPartKeys.add(partMap.keys().next().value);
      }
      syncSelectionUI(false);
    } catch (err) {
      if (mySeq !== loadSeq) return;
      loadingBanner.classList.add("hidden");
      errorBanner.textContent = `分件 GLB 加载失败：${err.message || err}`;
      errorBanner.classList.remove("hidden");
    }
  }

  function renderSourceStatus() {
    if (!sourceStatus) return;
    const sel = projectData?.project?.selected || {};
    comparison.update(projectId, sel, projectFiles);
    const hasHeadSeg = Boolean(projectFiles.parts_head_glb);
    const hasBodySeg = Boolean(projectFiles.parts_body_glb);
    const badgeH = hasHeadSeg ? "<span class='status-pill approved'>已拆件</span>" : "<span class='status-pill'>未拆件</span>";
    const badgeB = hasBodySeg ? "<span class='status-pill approved'>已拆件</span>" : "<span class='status-pill'>未拆件</span>";

    sourceStatus.innerHTML =
      `<div>头部定稿：<code>${sel.head || "未定稿"}</code> ${badgeH}</div>` +
      `<div>身体定稿：<code>${sel.body || "未定稿"}</code> ${badgeB}</div>`;

    if (acquireSummaryPill) {
      if (hasHeadSeg && hasBodySeg) {
        acquireSummaryPill.textContent = "双部位已就绪";
      } else if (hasHeadSeg || hasBodySeg) {
        acquireSummaryPill.textContent = "已就绪 1/2";
      } else {
        acquireSummaryPill.textContent = "待拆件";
      }
    }
    showGuide();
  }

  function setSegmentRoute(provider, mode) {
    const route = segmentRoute(provider, mode);
    segmentMode = route.mode;
    lastChannels[segmentMode] = route.provider;
    for (const button of methodButtons) button.setAttribute("aria-pressed", button.dataset.mode === segmentMode);
    providerSelect.replaceChildren();
    for (const [key, label] of Object.entries(segmentChannels)) {
      if (segmentMode === "agent" || isSegmentApi(key)) providerSelect.add(new Option(label, key));
    }
    providerSelect.value = route.provider;
    if (route.provider === "agent_local") copyMode.value = "";
    resetCopy();
    renderActiveProviderBanner();
  }

  function renderActiveProviderBanner() {
    const prov = providerSelect.value;
    const isApi = isSegmentApi(prov);
    const local = prov === "agent_local";
    const agent = segmentMode === "agent";
    apiPanel.classList.toggle("hidden", !isApi);
    agentPanel.classList.toggle("hidden", !agent);
    openSettingsBtn.hidden = !isApi;
    document.getElementById("grpDirectActions").classList.toggle("hidden", agent);
    document.getElementById("grpCopyOptions").hidden = local;
    document.getElementById("grpAgentHint").textContent = local
      ? "按连通块、材质和运动边界拆件，回读 GLB 并对照原件。任务包只提供指令，复制后发给 Agent 执行。"
      : "任务包不会上传或扣费。请交给 Agent 核对授权和已有任务。";
    tripoWebLink.hidden = local || isApi;
    tripoWebLink.href = prov === "tripo_web_global" ? "https://studio.tripo3d.ai" : "https://studio.tripo3d.com";
    tripoWebLink.textContent = prov === "tripo_web_global" ? "打开 Tripo 国际站 ↗" : "打开 Tripo 国内站 ↗";
    const st = projectData?.provider_status?.[prov];
    if (!isApi) {
      activeProviderInfo.textContent = local ? "本机处理 · 无需密钥，不上传、不扣费" : "Tripo 网页 · 可由 Agent 准备上传副本";
      return;
    }
    if (!st) {
      activeProviderInfo.textContent = "等待读取密钥状态…";
      return;
    }
    if (st.configured) {
      activeProviderInfo.innerHTML = `<span class="status-dot ok"></span><strong>已配置密钥</strong>（来源：${st.source}）`;
    } else {
      activeProviderInfo.innerHTML = `<span class="status-dot err"></span>未配置 <code>${st.env_var}</code>，请点右侧配置`;
    }
  }

  function renderSegmentJobs() {
    showGuide();
    if (!jobsTable) return;
    const jobs = Object.values(projectData?.project?.jobs || {}).filter((j) => j.stage === "segment");
    jobs.sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")));
    jobsTable.innerHTML = "";
    jobs.slice(0, 6).forEach((j) => {
      const row = document.createElement("div");
      row.className = "job-row";
      const role = j.params?.role || "?";
      const st = j.status || "running";
      const act = st === "success" ? "<span style='color:var(--ok);font-weight:700'>已完成</span>" : "<button type='button' class='link-mini-btn'>同步</button>";
      row.innerHTML = `<span>[${role}] <code>${j.job_id}</code> · ${st}</span><span>${act}</span>`;
      const btn = row.querySelector("button");
      if (btn) btn.addEventListener("click", () => pollSegmentJob(j.job_id));
      jobsTable.appendChild(row);
    });
  }

  function renderExportedList(items) {
    if (!exportedList) return;
    const list = items || projectData?.part_groups_exported || [];
    exportedList.innerHTML = "";
    list.forEach((it) => {
      const a = document.createElement("a");
      a.className = "grp-chip";
      a.style.textDecoration = "none";
      a.href = it.url;
      a.download = it.filename;
      a.textContent = `⬇ ${it.filename} (${(it.bytes / 1024).toFixed(0)} KB)`;
      exportedList.appendChild(a);
    });
  }

  function buildGroupsPayloadFromPartMap() {
    const nextTex = {};
    const nextMat = {};
    const nextPhy = {};
    Object.entries(rawGroups.texture_groups || {}).forEach(([k, meta]) => {
      nextTex[k] = { ...(meta || {}), parts: [], part_count: 0 };
    });
    Object.entries(rawGroups.material_groups || {}).forEach(([k, meta]) => {
      nextMat[k] = { ...(meta || {}), parts: [], part_count: 0 };
    });
    Object.entries(rawGroups.physics_groups || {}).forEach(([k, meta]) => {
      nextPhy[k] = { ...(meta || {}), parts: [], part_count: 0 };
    });
    partMap.forEach((rec) => {
      if (!nextTex[rec.texGroup]) nextTex[rec.texGroup] = { parts: [], part_count: 0 };
      nextTex[rec.texGroup].parts.push(rec.key);
      nextTex[rec.texGroup].part_count = nextTex[rec.texGroup].parts.length;

      const mg = rec.matGroup || defaultMaterialGroupForTexture(rec.texGroup);
      if (!nextMat[mg]) nextMat[mg] = { parts: [], part_count: 0 };
      nextMat[mg].parts.push(rec.key);
      nextMat[mg].part_count = nextMat[mg].parts.length;

      if (!nextPhy[rec.phyGroup]) nextPhy[rec.phyGroup] = { parts: [], part_count: 0 };
      nextPhy[rec.phyGroup].parts.push(rec.key);
      nextPhy[rec.phyGroup].part_count = nextPhy[rec.phyGroup].parts.length;
    });
    // A manual reassignment must not leave an old wing driving its ring.
    const wings = nextPhy.swing_wings;
    if (wings?.fixed_mounts) {
      wings.fixed_mounts = Object.fromEntries(Object.entries(wings.fixed_mounts).filter(
        ([wing, mount]) => wings.parts.includes(wing) && nextPhy.fixed?.parts.includes(mount)
      ));
    }
    const nudgesObj = {};
    partNudges.forEach((vec, k) => {
      const clean = sanitizeNudgeVec(vec);
      if (clean) nudgesObj[k] = clean;
    });
    return { texture_groups: nextTex, material_groups: nextMat, physics_groups: nextPhy, part_nudges: nudgesObj };
  }

  const copyMode = document.getElementById("grpCopyMode");
  const buildCopy = document.getElementById("grpBuildCopy");
  const copyStatus = document.getElementById("grpCopyStatus");
  let uploadCopy = null;
  let inputVersion = 0;

  function invalidateInput() {
    inputVersion++;
    acquireStatus.textContent = "";
    dryRunOutput.classList.add("hidden");
    agentOutput.classList.add("hidden");
    copyAgentBtn.classList.add("hidden");
  }

  function resetCopy() {
    invalidateInput();
    uploadCopy = null;
    copyStatus.replaceChildren();
    document.getElementById("grpCopyHint").textContent = copyMode.selectedOptions[0].dataset.hint;
    document.getElementById("grpCopyBox").hidden = !copyMode.value;
    document.getElementById("grpTriangulationNote").hidden = !["triangulated", "single"].includes(copyMode.value);
    inputModeSelect.value = copyMode.value ? "upload_file" : "auto";
    inputModeSelect.disabled = Boolean(copyMode.value);
    showGuide();
  }
  copyMode.addEventListener("change", resetCopy);
  roleSelect.addEventListener("change", resetCopy);
  for (const control of [inputModeSelect, splitConnCheck, granularitySelect]) {
    control.addEventListener("change", () => {
      invalidateInput();
      if (buildCopy.disabled && !uploadCopy) copyStatus.textContent = "";
    });
  }

  buildCopy.addEventListener("click", async () => {
    resetCopy();
    const slot = projectData?.project?.selected?.[roleSelect.value];
    if (!slot) {
      copyStatus.textContent = "请先在第 2 页选定该部位的候选。";
      return;
    }
    const revision = getRevision(), version = inputVersion;
    buildCopy.disabled = true;
    copyStatus.textContent = "正在转换并重新导入 FBX…";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/candidates/inspect`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ slot, copy: copyMode.value, expected_revision: revision }),
      });
      const out = await res.json();
      if (version !== inputVersion || revision !== getRevision()) {
        copyStatus.textContent = "";
        return;
      }
      if (!res.ok) throw new Error([out.error, out.detail].filter(Boolean).join("\n"));
      uploadCopy = out.copy_id;
      showGuide();
      const c = out.copy;
      copyStatus.textContent = `回读通过 · ${out.slot}\n${c.source.mesh_objects} → ${c.mesh_objects} 个对象 · ${c.vertices} 顶点\n` +
        `${c.source.polygons} → ${c.polygons} 面 · 排除 ${c.excluded.length} 面\n` +
        `最大偏移 ${c.max_vertex_delta.toExponential(2)} m · 绕序一致\n`;
      for (const [file, label] of [["upload.fbx", "下载 FBX"], ["report.json", "回读报告"]]) {
        const link = document.createElement("a");
        link.href = `/api/projects/${encodeURIComponent(projectId)}/files/${out.directory}/${file}`;
        link.textContent = label;
        link.target = "_blank";
        if (file === "upload.fbx") link.download = file;
        copyStatus.append(link, "　");
      }
    } catch (err) {
      if (version !== inputVersion) return;
      const details = document.createElement("details");
      const summary = document.createElement("summary");
      summary.textContent = "暂时没能生成可用副本，查看详情";
      details.append(summary, document.createTextNode(err.message));
      copyStatus.replaceChildren(details);
    } finally {
      buildCopy.disabled = false;
    }
  });

  function buildSegmentPayload() {
    const provider = providerSelect.value;
    const payload = {
      expected_revision: getRevision(),
      provider,
      role: roleSelect.value,
      confirmed: false,
    };
    if (provider === "agent_local") return payload;
    payload.copy_id = uploadCopy;
    if (!isSegmentApi(provider)) {
      return { ...payload, input_mode: "upload_file", web_copy_mode: copyMode.value || undefined };
    }
    if (copyMode.value && !uploadCopy) throw new Error("请先生成并回读当前副本。");
    return {
      ...payload,
      model: "v2.0-20260430",
      segmentation_granularity: granularitySelect.value,
      input_mode: inputModeSelect.value,
      split_by_connectivity: splitConnCheck.checked,
    };
  }

  async function requestSegment(payload, route = "segment") {
    const res = await studioOrder(`/api/projects/${encodeURIComponent(projectId)}/parts/${route}`, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const out = await res.json();
    if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
    return out;
  }

  function describeInput(out) {
    const src = out.input_check;
    const mode = src.mode === "task_id" ? "复用同源任务" : src.copy_id ? "上传已验证副本" : "上传本地定稿";
    return [
      `${out.provider} · mesh/segment · ${out.estimated_tasks} 个任务 · rev ${out.revision}`,
      `${out.model} · ${out.segmentation_granularity} · ${out.split_by_connectivity ? "按连通性拆分" : "保留连通分组"}`,
      `定稿　${src.slot} · ${src.local_sha256.slice(0, 10)}`,
      `来源　${src.source_slot || src.provider || "本地"} · ${src.provider_task_id || src.source_task_id || "无任务 ID"}`,
      `登记　${!src.registered_sha256 ? "未登记" : src.registered_sha256 === src.local_sha256 ? "文件与登记一致" : "登记后有改动"}`,
      `判断　${src.reason}`,
      `${mode}　${src.input}`,
      `SHA-256　${src.input_sha256}`,
    ].join("\n");
  }

  async function pollSegmentJob(jobId) {
    if (!projectId || !jobId) return;
    stopPolling();
    const turn = pollVersion;
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/jobs/sync`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ job_id: jobId, auto_download: true }),
      });
      const out = await res.json();
      if (turn !== pollVersion) return;
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      if (out.job && projectData?.project?.jobs) {
        projectData.project.jobs[jobId] = out.job;
        renderSegmentJobs();
      }
      const st = out.status || "running";
      if (st === "success") {
        if (out.files) projectFiles = out.files;
        if (typeof out.revision === "number") onMutated(out.revision, false);
        afterSplit();
        renderSourceStatus();
        acquireStatus.textContent = `分件任务 ${jobId} 完成并已加载：${Object.values(out.downloaded_slots || {}).join(", ")}`;
        acquireStatus.className = "save-status ok";
        await ensureGlbsLoaded(true);
      } else if (["failed", "error", "cancelled", "canceled", "unknown"].includes(st)) {
        acquireStatus.textContent = `分件任务 ${jobId} 失败 (${st})`;
        acquireStatus.className = "save-status err";
      } else {
        acquireStatus.textContent = `正在云端拆件 (${out.progress || 0}%)…`;
        acquireStatus.className = "save-status";
        pollTimer = setTimeout(() => pollSegmentJob(jobId), 3000);
      }
    } catch (err) {
      if (turn !== pollVersion) return;
      stopPolling();
      acquireStatus.textContent = `同步拆件状态失败：${err.message || err}`;
      acquireStatus.className = "save-status err";
    }
  }

  async function handleSegmentGlbUpload(fileList) {
    if (!projectId || !fileList?.length) return;
    const file = fileList[0];
    const role = roleSelect?.value || "head";
    acquireStatus.textContent = `正在上传 ${file.name} 为 ${role} 分件 GLB…`;
    acquireStatus.className = "save-status";
    try {
      const b64 = await readFileAsBase64(file);
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/parts/upload`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: getRevision(),
          role,
          filename: file.name,
          content_base64: b64,
        }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      if (out.files) projectFiles = out.files;
      onMutated(out.revision, false);
      afterSplit();
      renderSourceStatus();
      acquireStatus.textContent = `已导入 ${out.path} (rev ${out.revision})`;
      acquireStatus.className = "save-status ok";
      await ensureGlbsLoaded(true);
    } catch (err) {
      acquireStatus.textContent = `上传失败：${err.message || err}`;
      acquireStatus.className = "save-status err";
    }
  }

  // Toolbar listeners
  function showModel(value) {
    for (const button of modelButtons) {
      const selected = button.dataset.model === value;
      button.classList.toggle("active", selected);
      button.setAttribute("aria-pressed", selected);
    }
    if (headRoot) headRoot.visible = value !== "body";
    if (bodyRoot) bodyRoot.visible = value !== "head";
  }
  for (const button of modelButtons) button.onclick = () => showModel(button.dataset.model);
  colorModeSelect.addEventListener("change", () => {
    document.querySelector("#grpDisplay summary span").textContent = colorModeSelect.selectedOptions[0].textContent;
    applyMeshColors();
  });
  isolateToggle?.addEventListener("change", applyMeshColors);
  showAllBtn?.addEventListener("click", () => {
    hiddenTexGroups.clear();
    hiddenMatGroups.clear();
    hiddenPhyGroups.clear();
    applyMeshColors();
    renderStatsPanel();
  });
  yawSelect?.addEventListener("change", () => {
    const val = Number(yawSelect.value);
    modelYawDeg = [-90, 0, 90, 180].includes(val) ? val : -90;
    applyYawRotation();
    syncNudgeSlidersFromSelection();
    onViewPrefsChanged?.({ model_yaw_deg: modelYawDeg });
    if (projectId) {
      fetch(`/api/projects/${encodeURIComponent(projectId)}/view-prefs`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model_yaw_deg: modelYawDeg }),
      }).catch(() => {});
    }
  });
  resetCamBtn?.addEventListener("click", resetCamera);

  // Stats & Auto-pregroup / Agent Task Bundle listeners
  dimBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      statsDimension = ["texture", "material", "physics"].includes(btn.dataset.dim) ? btn.dataset.dim : "texture";
      dimBtns.forEach((b) => b.classList.toggle("active", b.dataset.dim === statsDimension));
      renderStatsPanel();
    });
  });

  function syncAutoModeUI() {
    const mode = autoModeSelect?.value || "agent";
    const isAgent = mode === "agent";
    if (autoGroupBtn) {
      autoGroupBtn.textContent = isAgent ? "准备 Agent 分组任务包" : "按规则预分组";
    }
    groupNotesInput?.classList.toggle("hidden", !isAgent);
    if (!isAgent) groupAgentBox?.classList.add("hidden");
  }

  autoModeSelect?.addEventListener("change", syncAutoModeUI);

  autoGroupBtn?.addEventListener("click", async () => {
    const mode = autoModeSelect?.value || "agent";
    if (mode === "heuristic") {
      if (!partMap.size) {
        saveStatus.textContent = "暂无已加载的分件模型，请先获取或上传分件 GLB。";
        saveStatus.className = "save-status err";
        return;
      }
      markEdited();
      const hasBodyMeshes = Array.from(partMap.values()).some((r) => r.source === "body");
      let count = 0;
      partMap.forEach((rec) => {
        const next = classifyPartHeuristic(rec, hasBodyMeshes);
        rec.texGroup = next.texGroup;
        rec.matGroup = next.matGroup || defaultMaterialGroupForTexture(next.texGroup);
        rec.phyGroup = next.phyGroup;
        count += 1;
      });
      populateDropdowns();
      syncSelectionUI(false);
      saveStatus.textContent = `已完成 ${count} 个零件的本地几何规则草稿分组（高精度建议改用「Agent 视觉分组任务包」），请微调后保存。`;
      saveStatus.className = "save-status ok";
      return;
    }

    if (!projectId) return;
    autoGroupBtn.disabled = true;
    if (groupAgentOutput) groupAgentOutput.textContent = "正在生成 Agent 视觉分组任务包…";
    groupAgentBox?.classList.remove("hidden");
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/parts/group-bundle`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...reviewOptions("groups"), notes: groupNotesInput?.value?.trim() || "" }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      issued("groups", out);
      if (groupAgentOutput) {
        groupAgentOutput.textContent = out.agent_instruction || JSON.stringify(out, null, 2);
      }
      saveStatus.textContent = "已生成 Agent 视觉分组任务包！复制给 Agent 完成后点击「更新进度」即可同步 3D 视图。";
      saveStatus.className = "save-status ok";
    } catch (err) {
      if (groupAgentOutput) groupAgentOutput.textContent = `生成失败：${err.message || err}`;
      saveStatus.textContent = `生成任务包失败：${err.message || err}`;
      saveStatus.className = "save-status err";
    } finally {
      autoGroupBtn.disabled = false;
    }
  });

  copyGroupAgentBtn?.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(groupAgentOutput?.textContent || "");
      copyGroupAgentBtn.textContent = "已复制 ✓";
      setTimeout(() => {
        copyGroupAgentBtn.textContent = "一键复制任务包";
      }, 1500);
    } catch {
      // Ignore clipboard failure in non-HTTPS contexts
    }
  });

  closeGroupAgentBtn?.addEventListener("click", () => {
    groupAgentBox?.classList.add("hidden");
  });

  reloadGroupsBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    if (dirty && !confirm("重新读取会替换未保存的分组和位置调整，继续吗？")) return;
    const id = projectId;
    reloadGroupsBtn.disabled = true;
    saveStatus.textContent = "正在从 parts/groups.json 读取最新分组…";
    saveStatus.className = "save-status";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}`);
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      if (id !== projectId) return;
      const changedHead = projectData.project.assets?.parts_head_segmented?.sha256 !== out.project.assets?.parts_head_segmented?.sha256;
      projectData = out;
      projectFiles = out.files || projectFiles;
      rawGroups = out.groups || { texture_groups: {}, material_groups: {}, physics_groups: {} };
      onMutated(out.project.revision, false);

      const texByPart = new Map();
      const matByPart = new Map();
      const phyByPart = new Map();
      Object.entries(rawGroups.texture_groups || {}).forEach(([gname, gmeta]) => {
        (gmeta?.parts || []).forEach((p) => texByPart.set(p, gname));
      });
      Object.entries(rawGroups.material_groups || {}).forEach(([gname, gmeta]) => {
        (gmeta?.parts || []).forEach((p) => matByPart.set(p, gname));
      });
      Object.entries(rawGroups.physics_groups || {}).forEach(([gname, gmeta]) => {
        (gmeta?.parts || []).forEach((p) => phyByPart.set(p, gname));
      });

      partMap.forEach((rec) => {
        const tg = texByPart.get(rec.key) || "unassigned";
        rec.texGroup = tg;
        rec.matGroup = matByPart.get(rec.key) || defaultMaterialGroupForTexture(tg);
        rec.phyGroup = phyByPart.get(rec.key) || "fixed";
      });
      new Set([...texByPart.keys(), ...matByPart.keys(), ...phyByPart.keys()]).forEach((key) => {
        if (!partMap.has(key)) {
          const tg = texByPart.get(key) || "unassigned";
          partMap.set(key, {
            key,
            source: key.startsWith("head__") ? "head" : key.startsWith("body__") ? "body" : "other",
            mesh: null,
            origMaterial: null,
            colorMaterial: null,
            tris: 0,
            bboxNorm: null,
            texGroup: tg,
            matGroup: matByPart.get(key) || defaultMaterialGroupForTexture(tg),
            phyGroup: phyByPart.get(key) || "fixed",
          });
        }
      });

      dirty = false;
      resetGuide();
      roleSelect.value = progress().role;
      groupAgentBox.classList.add("hidden");
      resetCopy();
      renderSourceStatus();
      renderSegmentJobs();
      onGroupsUpdated?.(rawGroups, out.stage4_textures);
      loadPartNudgesFromGroups(rawGroups);
      applyAllPartNudges();
      renderExportedList(out.part_groups_exported || []);
      populateDropdowns();
      const nextSig = `${projectId}|${projectFiles.parts_head_glb || ""}|${projectFiles.parts_body_glb || ""}`;
      if (changedHead || nextSig !== loadedSig) {
        selectedPartKeys.clear();
        rebuildPartMapFromGroups();
        await ensureGlbsLoaded(true);
      } else {
        syncSelectionUI(false);
      }
      saveStatus.textContent = `已从 parts/groups.json 同步最新分组 (rev ${out.project.revision})`;
      saveStatus.className = "save-status ok";
      onGroupsUpdated?.(rawGroups);
    } catch (err) {
      saveStatus.textContent = `刷新失败：${err.message || err}`;
      saveStatus.className = "save-status err";
    } finally {
      reloadGroupsBtn.disabled = false;
    }
  });

  // Batch assignment & search listeners
  searchInput?.addEventListener("input", () => renderPartList(false));
  groupFilterSelect?.addEventListener("change", () => {
    renderPartList(false);
    renderStatsPanel();
  });
  clearSelBtn?.addEventListener("click", () => selectSinglePart(null, false));
  clearSelListBtn?.addEventListener("click", () => selectSinglePart(null, false));
  selectFilteredBtn?.addEventListener("click", () => {
    getFilteredPartRecords().forEach((r) => selectedPartKeys.add(r.key));
    syncSelectionUI(false);
  });

  partTexSelect?.addEventListener("change", () => {
    markEdited();
    const nextTex = partTexSelect.value;
    selectedPartKeys.forEach((k) => {
      const rec = partMap.get(k);
      if (rec) {
        const prevDefaultMat = defaultMaterialGroupForTexture(rec.texGroup);
        rec.texGroup = nextTex;
        if (!rec.matGroup || rec.matGroup === prevDefaultMat) {
          rec.matGroup = defaultMaterialGroupForTexture(nextTex);
        }
      }
    });
    syncSelectionUI(false);
  });

  partMatSelect?.addEventListener("change", () => {
    markEdited();
    selectedPartKeys.forEach((k) => {
      const rec = partMap.get(k);
      if (rec) rec.matGroup = partMatSelect.value;
    });
    applyMeshColors();
    renderStatsPanel();
    renderPartList(false);
  });

  partPhySelect?.addEventListener("change", () => {
    markEdited();
    selectedPartKeys.forEach((k) => {
      const rec = partMap.get(k);
      if (rec) rec.phyGroup = partPhySelect.value;
    });
    applyMeshColors();
    renderStatsPanel();
    renderPartList(false);
  });

  function onNudgeSliderInput() {
    const keys = Array.from(selectedPartKeys).filter((k) => partMap.has(k));
    if (!keys.length) return;
    markEdited();
    const nextScreen = [
      Number(nudgeX?.value || 0),
      Number(nudgeY?.value || 0),
      Number(nudgeZ?.value || 0),
    ];
    const deltaScreen = [
      nextScreen[0] - lastSliderScreen[0],
      nextScreen[1] - lastSliderScreen[1],
      nextScreen[2] - lastSliderScreen[2],
    ];
    lastSliderScreen = nextScreen;
    const deltaGltf = screenToGltfVec(deltaScreen);

    keys.forEach((k) => {
      const cur = partNudges.get(k) || [0, 0, 0];
      const next = sanitizeNudgeVec([
        cur[0] + deltaGltf.x,
        cur[1] + deltaGltf.y,
        cur[2] + deltaGltf.z,
      ]);
      if (next) partNudges.set(k, next);
      else partNudges.delete(k);
      applyPartNudgeToMesh(partMap.get(k));
    });
    const fmt = (v) => `${Math.round(v * 1000)} mm`;
    if (nudgeXVal) nudgeXVal.textContent = fmt(nextScreen[0]);
    if (nudgeYVal) nudgeYVal.textContent = fmt(nextScreen[1]);
    if (nudgeZVal) nudgeZVal.textContent = fmt(nextScreen[2]);
    updateNudgeBadge();
  }

  [nudgeX, nudgeY, nudgeZ].forEach((el) => {
    el?.addEventListener("input", onNudgeSliderInput);
  });

  nudgeResetBtn?.addEventListener("click", () => {
    markEdited();
    selectedPartKeys.forEach((k) => {
      partNudges.delete(k);
      applyPartNudgeToMesh(partMap.get(k));
    });
    syncNudgeSlidersFromSelection();
  });

  nudgeClearAllBtn?.addEventListener("click", () => {
    markEdited();
    partNudges.clear();
    applyAllPartNudges();
    syncNudgeSlidersFromSelection();
  });

  // Acquisition listeners
  for (const button of methodButtons) {
    button.addEventListener("click", () => {
      const mode = button.dataset.mode;
      if (mode !== segmentMode) setSegmentRoute(lastChannels[mode] ||
        (mode === "agent" ? "agent_local" : providerSelect.value), mode);
    });
  }
  providerSelect.addEventListener("change", () => setSegmentRoute(providerSelect.value, segmentMode));
  openSettingsBtn?.addEventListener("click", () => openSettings?.());

  dryRunBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    dryRunOutput.textContent = "正在参数预检…";
    dryRunOutput.classList.remove("hidden");
    try {
      const version = inputVersion;
      const out = await requestSegment(buildSegmentPayload());
      if (version === inputVersion) dryRunOutput.textContent = describeInput(out);
    } catch (err) {
      dryRunOutput.textContent = `预检提示：${err.message || err}`;
    }
  });

  segmentBtn?.addEventListener("click", async () => {
    if (!projectId || segmentMode !== "studio") return;
    segmentBtn.disabled = true;
    acquireStatus.textContent = "正在核对拆件输入…";
    acquireStatus.className = "save-status";
    try {
      const payload = buildSegmentPayload();
      const version = inputVersion;
      const preview = await requestSegment(payload);
      if (version !== inputVersion || payload.expected_revision !== getRevision()) {
        throw new Error("输入已变化，请重新预检。");
      }
      const message = describeInput(preview);
      dryRunOutput.textContent = message;
      dryRunOutput.classList.remove("hidden");
      if (!preview.provider_configured) throw new Error("请先配置当前通道的密钥。");
      if (!window.confirm(message + "\n\n确认提交这项付费拆件任务？")) {
        acquireStatus.textContent = "已取消，未提交任务。";
        return;
      }
      acquireStatus.textContent = "正在向 Tripo v3 提交智能拆件任务…";
      const out = await requestSegment({ ...payload, confirmed: true, expected_input: preview.input_check });
      onMutated(out.revision, false);
      if (out.job && projectData?.project?.jobs) {
        projectData.project.jobs[out.job.job_id] = out.job;
        renderSegmentJobs();
        acquireStatus.textContent = `已提交拆件任务 ${out.job.job_id}，自动轮询下载中…`;
        pollSegmentJob(out.job.job_id);
      }
    } catch (err) {
      acquireStatus.textContent = `提交失败：${err.message || err}`;
      acquireStatus.className = "save-status err";
    } finally {
      segmentBtn.disabled = false;
    }
  });

  agentBundleBtn?.addEventListener("click", async () => {
    if (!projectId || segmentMode !== "agent") return;
    const version = ++inputVersion;
    acquireStatus.textContent = "";
    agentOutput.textContent = "正在生成 Agent 拆件任务包…";
    agentOutput.classList.remove("hidden");
    copyAgentBtn.classList.add("hidden");
    try {
      const payload = buildSegmentPayload();
      const out = await requestSegment({...payload, ...reviewOptions("segment")}, "agent-bundle");
      if (version !== inputVersion) return;
      if (out.revision !== getRevision()) throw new Error("项目版本已变化，请重新生成。");
      issued("segment", out);
      agentOutput.textContent = out.agent_instruction;
      copyAgentBtn.classList.remove("hidden");
      try {
        await navigator.clipboard.writeText(out.agent_instruction);
        if (version !== inputVersion) return;
        acquireStatus.textContent = "已复制，请发给 Agent。登记分件后点「更新进度」。";
        acquireStatus.className = "save-status ok";
      } catch {
        if (version !== inputVersion) return;
        acquireStatus.textContent = "浏览器未允许复制，请手动复制任务包。";
        acquireStatus.className = "save-status err";
      }
    } catch (err) {
      if (version !== inputVersion) return;
      agentOutput.classList.add("hidden");
      acquireStatus.textContent = `生成失败：${err.message || err}`;
      acquireStatus.className = "save-status err";
    }
  });

  copyAgentBtn?.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(agentOutput.textContent || "");
      copyAgentBtn.textContent = "已复制 ✓";
      setTimeout(() => {
        copyAgentBtn.textContent = "一键复制指令";
      }, 1500);
    } catch {
      acquireStatus.textContent = "浏览器未允许复制，请手动复制任务包。";
      acquireStatus.className = "save-status err";
    }
  });

  uploadInput?.addEventListener("change", async () => {
    await handleSegmentGlbUpload(uploadInput.files);
    uploadInput.value = "";
  });
  if (uploadDropzone) {
    uploadDropzone.addEventListener("dragover", (ev) => {
      ev.preventDefault();
      uploadDropzone.classList.add("dragover");
    });
    uploadDropzone.addEventListener("dragleave", () => uploadDropzone.classList.remove("dragover"));
    uploadDropzone.addEventListener("drop", (ev) => {
      ev.preventDefault();
      uploadDropzone.classList.remove("dragover");
      handleSegmentGlbUpload(ev.dataTransfer?.files);
    });
  }

  // Save & Export listeners
  saveBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    saveBtn.disabled = true;
    saveStatus.textContent = "正在保存分组配置到 parts/groups.json…";
    saveStatus.className = "save-status";
    const payload = buildGroupsPayloadFromPartMap();
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/groups`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_revision: getRevision(), ...payload }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      rawGroups = out.groups;
      dirty = false;
      renderStatsPanel();
      saveStatus.textContent = `已保存到 parts/groups.json (rev ${out.revision})`;
      saveStatus.className = "save-status ok";
      onMutated(out.revision, false);
      onGroupsUpdated?.(rawGroups);
    } catch (err) {
      saveStatus.textContent = `保存失败：${err.message || err}`;
      saveStatus.className = "save-status err";
    } finally {
      saveBtn.disabled = false;
    }
  });

  exportBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    exportBtn.disabled = true;
    saveStatus.textContent = "正在调用 Blender 合并导出分组 GLB（可能需要数秒）…";
    saveStatus.className = "save-status";
    const payload = buildGroupsPayloadFromPartMap();
    try {
      const res = await guardedFetch(`/api/projects/${encodeURIComponent(projectId)}/parts/export-groups`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: getRevision(),
          strict_coords: true,
          ...payload,
        }),
      });
      if (!res) {
        if (saveStatus) saveStatus.textContent = "已取消，未执行本次操作。";
        return;
      }
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      rawGroups = out.groups;
      dirty = changedSinceExport = partsPending = false;
      projectData.part_groups_exported = out.part_groups_exported || [];
      if (out.files) projectFiles = out.files;
      renderStatsPanel();
      renderExportedList(out.part_groups_exported);
      const warnSuffix = out.warnings?.length ? `（提示：${out.warnings.join(" ")}）` : "";
      saveStatus.textContent = `已导出 ${(out.exported || []).length} 个纹理组 GLB 并保存 work/parts_classified.blend (rev ${out.revision})${warnSuffix}`;
      saveStatus.className = out.warnings?.length ? "save-status" : "save-status ok";
      onMutated(out.revision, false);
      onGroupsUpdated?.(rawGroups, out.stage4_textures);
    } catch (err) {
      saveStatus.textContent = `导出失败：${err.message || err}`;
      saveStatus.className = "save-status err";
    } finally {
      exportBtn.disabled = false;
    }
  });

  return {
    loadProjectData(data) {
      comparison.close();
      stopPolling();
      projectData = data;
      projectId = data.project.id;
      step = null;
      copyMode.value = "";
      projectFiles = data.files || {};
      rawGroups = data.groups || { texture_groups: {}, physics_groups: {} };
      dirty = changedSinceExport = false;
      resetGuide();
      roleSelect.value = progress().role;
      showModel("both");
      lastChannels = {};
      setSegmentRoute(data.project.default_provider);
      loadPartNudgesFromGroups(rawGroups);
      const vpYaw = Number(data.view_prefs?.model_yaw_deg ?? -90);
      modelYawDeg = [-90, 0, 90, 180].includes(vpYaw) ? vpYaw : -90;
      if (yawSelect) yawSelect.value = String(modelYawDeg);
      applyYawRotation();
      loadedSig = null;
      selectedPartKeys.clear();
      hiddenTexGroups.clear();
      hiddenMatGroups.clear();
      hiddenPhyGroups.clear();
      saveStatus.textContent = "";
      acquireStatus.textContent = "";
      dryRunOutput?.classList.add("hidden");
      agentOutput?.classList.add("hidden");
      copyAgentBtn?.classList.add("hidden");
      groupAgentBox?.classList.add("hidden");
      syncAutoModeUI();

      rebuildPartMapFromGroups();
      populateDropdowns();
      renderSourceStatus();
      renderSegmentJobs();
      renderStatsPanel();
      renderExportedList(data.part_groups_exported || []);
      renderPartList();
      syncSelectionUI(false);
      if (active) ensureGlbsLoaded();
    },
    updateSelected(selected) {
      projectData.project.selected = selected;
      roleSelect.value = progress().role;
      resetCopy();
      renderSourceStatus();
    },
    updateProviderStatus(providers, defaults) {
      if (!projectData) projectData = {};
      if (providers) projectData.provider_status = providers;
      if (defaults) projectData.settings_defaults = defaults;
      renderActiveProviderBanner();
    },
    async saveState() {
      if (!projectId || partMap.size === 0) return;
      const payload = buildGroupsPayloadFromPartMap();
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/groups`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_revision: getRevision(), ...payload }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `保存分组失败 (HTTP ${res.status})`);
      rawGroups = out.groups;
      dirty = false;
      renderStatsPanel();
      if (typeof out.revision === "number") onMutated(out.revision, false);
      onGroupsUpdated?.(rawGroups);
    },
    applyViewPrefs(prefs) {
      const val = Number(prefs?.model_yaw_deg);
      if (![-90, 0, 90, 180].includes(val)) return;
      modelYawDeg = val;
      if (yawSelect) yawSelect.value = String(modelYawDeg);
      applyYawRotation();
      syncNudgeSlidersFromSelection();
    },
    setActive(nextActive) {
      active = Boolean(nextActive);
      if (!active) comparison.close();
      if (active) {
        initThree();
        resizeRenderer();
        if (!rafId) animate();
        ensureGlbsLoaded();
      } else if (rafId) {
        cancelAnimationFrame(rafId);
        rafId = null;
      }
    },
  };
}
