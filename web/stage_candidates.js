// SPDX-License-Identifier: Apache-2.0
import { candidateLabel, comparisonSlots, comparisonGroups, chooseSlot } from "./candidate_comparison.js";
import { createFlow, candidateProgress, roleName, unfinishedJob } from "./flow_guide.js";
import { setupVisualInspection } from "/visual_inspection.js";
import { connectLights } from "/preview_lighting.js";
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { FBXLoader } from "three/addons/loaders/FBXLoader.js";
import { candidateChannels, candidateRoute, candidateRequest, isCandidateApi } from "./candidate_channels.js";

const MODELS_BY_3D_PROVIDER = {
  tripo_cn: [
    ["P2-20260801", "P2-20260801 (推荐四边面拓扑)"],
    ["v3.1-20260211", "v3.1-20260211 (H3.1 高精)"],
    ["v3.5-20261108", "v3.5-20261108 (H3.5 细节)"],
  ],
  tripo_global: [
    ["P2-20260801", "P2-20260801 (推荐四边面拓扑)"],
    ["v3.1-20260211", "v3.1-20260211 (H3.1 高精)"],
    ["v3.5-20261108", "v3.5-20261108 (H3.5 细节)"],
  ],
  tokenhub: [
    ["tripo3d-v3.1-fast", "tripo3d-v3.1-fast (快速)"],
    ["tripo3d-v3.1", "tripo3d-v3.1 (标准)"],
  ],
};

function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("读取模型文件失败"));
    reader.readAsDataURL(file);
  });
}

function fitObjectNormalized(root) {
  root.updateMatrixWorld(true);
  const box = new THREE.Box3().setFromObject(root);
  if (box.isEmpty()) return;
  const size = new THREE.Vector3();
  box.getSize(size);
  const maxDim = Math.max(size.x, size.y, size.z, 0.001);
  const scale = 1.6 / maxDim;
  root.scale.multiplyScalar(scale);
  root.updateMatrixWorld(true);
  const scaledBox = new THREE.Box3().setFromObject(root);
  const scaledCenter = new THREE.Vector3();
  scaledBox.getCenter(scaledCenter);
  root.position.x -= scaledCenter.x;
  root.position.z -= scaledCenter.z;
  root.position.y -= scaledBox.min.y;
}

function makeSubScene() {
  const s = new THREE.Scene();
  connectLights(s, "candidates");
  s.add(new THREE.GridHelper(2.6, 10, 0xcfd5e6, 0xe4e8f2));
  const root = new THREE.Group();
  s.add(root);
  s.userData.root = root;
  return s;
}

function clearGroup(group) {
  if (!group) return;
  while (group.children.length > 0) {
    group.remove(group.children[0]);
  }
}

export function createCandidatesController({ navigate, onSelected, getRevision, onMutated, openSettings, onViewPrefsChanged }) {
  const stageContainer = document.getElementById("candStageContainer");
  const loadingBanner = document.getElementById("candLoadingBanner");
  const errorBanner = document.getElementById("candErrorBanner");
  const quadOverlay = document.getElementById("candQuadOverlay");
  const filmstrip = document.getElementById("candFilmstrip");
  const filterBtns = Array.from(document.querySelectorAll(".cand-filter-btn"));
  const modeSingleBtn = document.getElementById("candModeSingleBtn");
  const modeQuadBtn = document.getElementById("candModeQuadBtn");
  const wireBtns = Array.from(document.querySelectorAll(".cand-wire-btn"));
  const yawSelect = document.getElementById("candYawSelect");
  const visual = document.getElementById("candVisual");
  let inspecting = () => false;
  const resetCamBtn = document.getElementById("candResetCamBtn");
  const togglePreviewBtn = document.getElementById("candTogglePreviewBtn");
  const previewDrawer = document.getElementById("candPreviewDrawer");
  const previewDrawerImg = document.getElementById("candPreviewDrawerImg");

  const selectedSummary = document.getElementById("candSelectedSummary");
  const adoptBtn = document.getElementById("candAdoptBtn");
  const roleSelect = document.getElementById("candRoleSelect");
  const providerSelect = document.getElementById("candProviderSelect");
  const saveProviderBtn = document.getElementById("candSaveProviderBtn");
  const activeProviderInfo = document.getElementById("candActiveProviderInfo");
  const openSettingsBtn = document.getElementById("candOpenSettingsBtn");

  const methodBtns = document.querySelectorAll(".cand-method button");
  const agentPanel = document.getElementById("candAgentPanel");
  const directPanel = document.getElementById("candDirectPanel");
  const apiHint = document.getElementById("candApiHint");
  const importTitle = document.getElementById("candImportTitle");
  let generationMode, lastProvider, previewed;
  let submitting = false;

  const webPanel = document.getElementById("candWebPanel");
  const exportViewsBtn = document.getElementById("candExportViewsBtn");
  const tripoWebLink = document.getElementById("candTripoWebLink");
  const agentBundleBtn = document.getElementById("candAgentBundleBtn");
  const copyAgentBtn = document.getElementById("candCopyAgentBtn");
  const agentOutput = document.getElementById("candAgentOutput");
  const dropzone = document.getElementById("candDropzone");
  const batchInput = document.getElementById("candBatchInput");

  const apiPanel = document.getElementById("candApiPanel");
  const apiModelSelect = document.getElementById("candApiModelSelect");
  const faceLimitInput = document.getElementById("candFaceLimitInput");
  const seedInput = document.getElementById("candSeedInput");
  const quadCheck = document.getElementById("candQuadCheck");
  const textureCheck = document.getElementById("candTextureCheck");
  const tokenhubUrlsField = document.getElementById("candTokenhubUrlsField");
  const tokenhubUrlsInput = document.getElementById("candTokenhubUrlsInput");
  const dryRunBtn = document.getElementById("candDryRunBtn");
  const generateBtn = document.getElementById("candGenerateBtn");
  const dryRunOutput = document.getElementById("candDryRunOutput");
  const jobsTable = document.getElementById("candJobsTable");

  const selectStatus = document.getElementById("candSelectStatus");

  let renderer = null;
  let singleScene = null;
  let quadScenes = [];
  let camera = null;
  let controls = null;
  let rafId = null;
  let active = false;

  const gltfLoader = new GLTFLoader();
  const fbxLoader = new FBXLoader();
  const meshCache = new Map();
  const comparisons = new Map();
  const ranges = document.getElementById("candRanges");
  const focusLabel = document.getElementById("candFocus");
  const display = document.getElementById("candDisplay");
  const reference = document.getElementById("candReference");
  const refSelect = document.getElementById("candRefSelect");
  let lastImport = [];
  let picture = "";

  let projectId = null;
  let projectData = null;
  let candidates = [];
  let roleFilter = "all";
  let viewMode = "single";
  let modelYawDeg = -90;
  let wireframeMode = "off"; // "off" | "solid" | "xray"
  const wireOverlayMat = new THREE.MeshBasicMaterial({
    color: 0x1e2438,
    wireframe: true,
    transparent: true,
    opacity: 0.45,
    depthTest: true,
    depthWrite: false,
  });
  let currentSlot = null;
  let loadSeq = 0;
  let pollTimer = null, pollVersion = 0;

  const draw = createFlow(document.getElementById("candidatesFlow"), "候选步骤",
    { make: "获取候选", compare: "对照定稿", next: "准备拆件" }, visit);
  let step, request = 0;
  const progress = () => candidateProgress(candidates, projectData?.project?.selected);

  function visit(next) {
    step = next;
    showGuide();
  }

  function recordRevision(revision) {
    onMutated(revision, false);
    invalidateGeneration();
  }

  function invalidateGeneration() {
    request++;
    previewed = null;
    generateBtn.hidden = true;
    agentBundleBtn.disabled = dryRunBtn.disabled = submitting;
    agentOutput.textContent = dryRunOutput.textContent = "";
    agentOutput.classList.add("hidden");
    copyAgentBtn.classList.add("hidden");
    copyAgentBtn.textContent = "复制任务包";
    dryRunOutput.classList.add("hidden");
    showGuide();
  }

  function changeRole(role) {
    tokenhubUrlsInput.value = "";
    roleSelect.value = role;
    invalidateGeneration();
  }
  roleSelect.addEventListener("change", () => changeRole(roleSelect.value));

  function continuePicking() {
    const next = progress();
    changeRole(next.role);
    step = next.step;
    if (step === "compare") setRoleFilter(next.role);
    showGuide();
  }

  function showGuide() {
    if (!projectId || !step) return;
    const { chosen, role, step: suggested } = progress();
    const current = candidates.find(c => c.slot === currentSlot);
    const done = candidates.length ? ["make"] : [];
    if (chosen.length === 2) done.push("compare");
    const status = `已定稿 ${chosen.length} / 2 个部位`;
    const get = ["获取更多候选", () => {
      changeRole(current && current.role !== "other" ? current.role : role);
      visit("make");
    }];
    const next = suggested === "next" ? ["去拆件与分组 →", () => navigate("groups")]
      : [`${suggested === "compare" ? "对照" : "获取"}${roleName(role)}候选`, continuePicking];
    if (step === "make") {
      const part = roleName(roleSelect.value);
      const job = unfinishedJob(projectData.project.jobs, ["candidates", "generation"], roleSelect.value);
      const agent = generationMode === "agent";
      const channel = candidateChannels[providerSelect.value];
      importTitle.textContent = "已有" + part + "模型？直接导入";
      generateBtn.hidden = !!job || agent || !previewed;
      agentBundleBtn.hidden = dryRunBtn.hidden = !!job;
      draw(step, { done, progress: status, title: job ? "先同步" + part + "候选" : "准备" + part + "候选",
        hint: job ? "已记录云端任务，先查看结果，避免重复付费。"
          : agent ? "Agent 将使用 " + channel + "。生成任务包不上传、不扣费。"
          : "使用 " + channel + "。预检后核对输入和设置，再决定是否付费生成。",
        action: job ? ["同步已有任务", () => pollCandidateJob(job.job_id)]
          : agent ? "candAgentBundleBtn" : "candDryRunBtn",
        more: [["返回参考图", () => navigate("refs")], candidates.length && ["对照已有候选", () => visit("compare")]] });
    } else if (step === "compare") {
      const quad = viewMode === "quad";
      const pick = !quad && current && !current.selected;
      adoptBtn.hidden = quad || !current;
      inspectBtn.hidden = quad || !current;
      draw(step, { done, progress: status,
        title: quad ? "同步对比候选" : current ? "查看" + candidateLabel(current.slot) : "选择候选模型",
        hint: quad ? "点击画面选中一格，再点下方候选添加或替换。旋转、缩放会同步所有视角。"
          : current ? "旋转模型查看侧面和背面。定稿只记录选择，可随时换成另一版。"
          : "切换左侧筛选或先导入模型，再分别选定头部和身体。",
        action: quad && current ? ["单看" + candidateLabel(current.slot), () => setViewMode("single", current)]
          : pick ? "candAdoptBtn" : next, more: [get] });
    } else {
      draw(step, { done, progress: status, title: chosen.length === 2 ? "头部和身体都选好了" : "核对要拆件的版本",
        hint: "拆件会使用下方定稿。已有拆好的模型时，可直接到下一页导入。",
        action: next, more: [chosen.length < 2 && ["直接导入分件 →", () => navigate("groups")], get] });
    }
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

    singleScene = makeSubScene();
    quadScenes = [makeSubScene(), makeSubScene(), makeSubScene(), makeSubScene()];

    camera = new THREE.PerspectiveCamera(34, 1, 0.05, 40);
    camera.position.set(0, 1.1, 3.5);
    inspecting = setupVisualInspection(visual, renderer, singleScene, () => ({
      camera, roots: [singleScene.userData.root], profile: "candidates",
      id: projectId, revision: getRevision(), label: currentSlot,
    }));

    controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.target.set(0, 0.86, 0);

    // OrbitControls owns drag gestures. Only a stationary click selects a cell.
    const canvas = renderer.domElement;
    let down;
    canvas.addEventListener("pointerdown", e => { down = e.isPrimary && e.button === 0 ? e : null; });
    canvas.addEventListener("pointerup", e => {
      if (viewMode !== "quad" || down?.pointerId !== e.pointerId ||
          Math.hypot(e.clientX - down.clientX, e.clientY - down.clientY) > 4) return;
      const rect = canvas.getBoundingClientRect();
      const index = (e.clientX - rect.left >= rect.width / 2 ? 1 : 0)
        + (e.clientY - rect.top >= rect.height / 2 ? 2 : 0);
      const slot = currentBoard().slots[index];
      if (slot) focusCell(slot);
    });
    new ResizeObserver(resizeRenderer).observe(stageContainer);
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
    if (inspecting()) return;
    controls?.update();
    if (!renderer || !camera) return;

    const w = Math.max(200, stageContainer.clientWidth);
    const h = Math.max(200, stageContainer.clientHeight);

    if (viewMode === "quad") {
      const cw = Math.max(100, Math.floor(w / 2));
      const ch = Math.max(100, Math.floor(h / 2));
      renderer.setScissorTest(true);
      for (let i = 0; i < 4; i++) {
        const col = i % 2;
        const row = Math.floor(i / 2);
        const vx = col * cw;
        const vw = col === 1 ? w - cw : cw;
        const vh = row === 1 ? h - ch : ch;
        const vy = row === 0 ? h - vh : 0;
        camera.aspect = vw / vh;
        camera.updateProjectionMatrix();
        renderer.setViewport(vx, vy, vw, vh);
        renderer.setScissor(vx, vy, vw, vh);
        renderer.render(quadScenes[i], camera);
      }
    } else {
      renderer.setScissorTest(false);
      camera.aspect = w / h;
      camera.updateProjectionMatrix();
      renderer.setViewport(0, 0, w, h);
      renderer.render(singleScene, camera);
    }
  }

  function applyWireframeToRoot(root, mode) {
    if (!root) return;
    const meshes = [];
    root.traverse((obj) => {
      if (obj.isMesh && !obj.userData?.__wireOverlay) {
        meshes.push(obj);
      }
    });
    meshes.forEach((obj) => {
      const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
      mats.forEach((m) => {
        if (!m) return;
        const nextWf = mode === "xray";
        const nextOffset = mode === "solid";
        if (m.wireframe !== nextWf) {
          m.wireframe = nextWf;
          m.needsUpdate = true;
        }
        if (m.polygonOffset !== nextOffset) {
          m.polygonOffset = nextOffset;
          m.polygonOffsetFactor = nextOffset ? 1 : 0;
          m.polygonOffsetUnits = nextOffset ? 1 : 0;
          m.needsUpdate = true;
        }
      });

      let overlay = obj.children.find((c) => c.userData?.__wireOverlay);
      if (mode === "solid") {
        if (!overlay) {
          if (obj.isSkinnedMesh && obj.skeleton) {
            overlay = new THREE.SkinnedMesh(obj.geometry, wireOverlayMat);
            overlay.bind(obj.skeleton, obj.bindMatrix);
          } else {
            overlay = new THREE.Mesh(obj.geometry, wireOverlayMat);
          }
          overlay.name = "__wireOverlay";
          overlay.userData.__wireOverlay = true;
          overlay.renderOrder = 2;
          overlay.raycast = () => {};
          obj.add(overlay);
        }
        overlay.visible = true;
      } else if (overlay) {
        overlay.visible = false;
      }
    });
  }

  function applyWireframe() {
    applyWireframeToRoot(singleScene?.userData?.root, wireframeMode);
    quadScenes.forEach((qs) => applyWireframeToRoot(qs.userData.root, wireframeMode));
  }

  function applyYawRotation() {
    const rad = THREE.MathUtils.degToRad(modelYawDeg);
    if (singleScene?.userData?.root) singleScene.userData.root.rotation.y = rad;
    quadScenes.forEach((qs) => {
      if (qs?.userData?.root) qs.userData.root.rotation.y = rad;
    });
  }

  function setWireframeMode(nextMode) {
    wireframeMode = nextMode === "solid" || nextMode === "xray" ? nextMode : "off";
    visual.hidden = viewMode === "quad" || wireframeMode !== "off";
    wireBtns.forEach(btn => {
      const selected = btn.dataset.wire === wireframeMode;
      btn.classList.toggle("active", selected);
      btn.setAttribute("aria-pressed", selected);
      if (selected) display.querySelector("summary span").textContent = wireframeMode === "off" ? "显示" : btn.textContent;
    });
    applyWireframe();
  }

  function getFilteredCandidates() {
    return candidates.filter((c) => roleFilter === "all" || c.role === roleFilter);
  }

  async function fetchNormalizedObject(cand) {
    if (meshCache.has(cand.slot)) {
      return meshCache.get(cand.slot).clone();
    }
    const url = `${cand.url}?t=${Date.now()}`;
    let obj;
    if (cand.ext === ".fbx") {
      obj = await new Promise((resolve, reject) => fbxLoader.load(url, resolve, undefined, reject));
    } else {
      const gltf = await new Promise((resolve, reject) => gltfLoader.load(url, resolve, undefined, reject));
      obj = gltf.scene;
    }
    fitObjectNormalized(obj);
    if (candidates.includes(cand)) meshCache.set(cand.slot, obj);
    return obj.clone();
  }

  async function adoptCandidateSlot(slot, role) {
    if (!projectId || !slot) return;
    const context = projectData;
    const normRole = role === "other" ? "head" : role;
    adoptBtn.disabled = true;
    selectStatus.textContent = `正在保存选定结果 ${normRole} = ${slot}…`;
    selectStatus.className = "save-status";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/candidates/select`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: getRevision(),
          selections: { [normRole]: slot },
        }),
      });
      const out = await res.json();
      if (context !== projectData) return;
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      candidates = out.candidates || candidates;
      projectData.project.selected = out.selected;
      onSelected(out.selected);
      step = progress().step === "next" ? "next" : "compare";
      renderSelectedSummary();
      renderFilmstrip();
      if (viewMode === "quad") renderQuadOverlay();
      updateAdoptBtn();
      selectStatus.textContent = `已将${candidateLabel(slot)}设为定稿`;
      selectStatus.className = "save-status ok";
      recordRevision(out.revision);
    } catch (err) {
      if (context !== projectData) return;
      selectStatus.textContent = `选定失败：${err.message || err}`;
      selectStatus.className = "save-status err";
    } finally {
      updateAdoptBtn();
    }
  }

  async function deleteCandidateSlot(slot) {
    if (!projectId || !slot) return;
    const context = projectData;
    if (!window.confirm(`确定删除候选模型 ${slot}？（将从磁盘与列表移除，不可恢复）`)) return;
    selectStatus.textContent = `正在删除候选 ${slot}…`;
    selectStatus.className = "save-status";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/candidates/delete`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: getRevision(),
          slot,
        }),
      });
      const out = await res.json();
      if (context !== projectData) return;
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      meshCache.delete(slot);
      delete projectData.project.assets?.[slot];
      candidates = out.candidates || [];
      projectData.project.selected = out.selected;
      onSelected(out.selected);
      lastImport = lastImport.filter(s => s !== slot);
      for (const board of comparisons.values()) board.slots = board.slots.filter(s => s !== slot);
      if (currentSlot === slot) currentSlot = currentBoard().focus;
      renderSelectedSummary();
      renderFilmstrip();
      updateAdoptBtn();
      await refreshActiveViewport();
      selectStatus.textContent = `已移除 ${slot} (rev ${out.revision})`;
      selectStatus.className = "save-status ok";
      recordRevision(out.revision);
    } catch (err) {
      if (context !== projectData) return;
      selectStatus.textContent = `删除失败：${err.message || err}`;
      selectStatus.className = "save-status err";
    }
  }

  function currentBoard() {
    const previous = comparisons.get(roleFilter);
    const slots = comparisonSlots(getFilteredCandidates().map(c => c.slot), previous?.slots, currentSlot);
    const focus = slots.includes(currentSlot) ? currentSlot
      : slots.includes(previous?.focus) ? previous.focus : slots[0] || null;
    const board = { slots, focus };
    comparisons.set(roleFilter, board);
    return board;
  }

  function selectCandidate(cand) {
    if (viewMode === "single") return setViewMode("single", cand);
    const board = currentBoard();
    if (board.slots.includes(cand.slot)) return focusCell(cand.slot);
    board.slots = chooseSlot(board.slots, board.focus, cand.slot);
    setViewMode("quad", cand);
  }

  function focusCell(slot) {
    currentSlot = slot;
    step = "compare";
    renderQuadOverlay();
    renderFilmstrip();
    updateAdoptBtn();
  }

  function showGroup(slots) {
    comparisons.set(roleFilter, { slots, focus: slots[0] });
    currentSlot = slots[0];
    setViewMode("quad");
  }

  function showIncoming(imported) {
    lastImport = imported.filter(slot => candidates.some(c => c.slot === slot));
    const first = candidates.find(c => c.slot === lastImport[0]);
    renderSelectedSummary();
    if (!first) return setRoleFilter(roleFilter);
    roleFilter = first.role === "other" ? "all" : first.role;
    if (lastImport.length > 1) return showGroup(lastImport.slice(-4));
    setViewMode("single", first);
  }

  function addElement(parent, tag, className, text) {
    const el = document.createElement(tag);
    el.className = className;
    if (text) el.textContent = text;
    if (tag === "button") el.type = "button";
    parent.appendChild(el);
    return el;
  }

  function renderQuadOverlay() {
    quadOverlay.replaceChildren();
    const { slots, focus } = currentBoard();
    for (let i = 0; i < 4; i++) {
      const cell = addElement(quadOverlay, "div", "cand-quad-cell");
      const cand = candidates.find(c => c.slot === slots[i]);
      if (!cand) {
        if (slots.length) addElement(cell, "span", "cand-quad-empty", "从下方添加候选");
        continue;
      }
      const label = candidateLabel(cand.slot);
      const active = cand.slot === focus;
      cell.classList.toggle("active", active);
      const badge = addElement(cell, "button", "cand-quad-badge", (i + 1) + " · " + label);
      badge.setAttribute("aria-pressed", active);
      badge.onclick = () => focusCell(cand.slot);
      const actions = addElement(cell, "div", "cand-quad-actions");
      const single = addElement(actions, "button", "", "单看");
      single.onclick = () => setViewMode("single", cand);
      const adopt = addElement(actions, "button", "", cand.selected ? "已定稿" : "定稿");
      adopt.disabled = cand.selected;
      adopt.onclick = () => adoptCandidateSlot(cand.slot, cand.role);
      if (slots.length > 1) {
        const minus = addElement(actions, "button", "", "−");
        minus.title = "从对比中移出" + label + "，保留文件";
        minus.setAttribute("aria-label", minus.title);
        minus.onclick = () => {
          const board = currentBoard();
          board.slots = slots.filter(slot => slot !== cand.slot);
          if (active) currentSlot = board.slots[Math.min(i, board.slots.length - 1)];
          setViewMode("quad");
        };
      }
    }
  }

  async function loadSingleMesh(cand) {
    const mySeq = ++loadSeq;
    visual.disabled = true;
    errorBanner.classList.add("hidden");

    if (!cand) {
      clearGroup(singleScene?.userData?.root);
      loadingBanner.textContent = "当前暂无候选 3D 文件，请在右侧拖入网页导出的模型，或直接调用 API 生成";
      loadingBanner.classList.remove("hidden");
      return;
    }

    if (!active) return;
    initThree();
    clearGroup(singleScene.userData.root);
    loadingBanner.textContent = `正在加载 ${cand.filename} (${(cand.bytes / (1024 * 1024)).toFixed(2)} MB)…`;
    loadingBanner.classList.remove("hidden");

    try {
      const obj = await fetchNormalizedObject(cand);
      if (mySeq !== loadSeq) return;
      singleScene.userData.root.add(obj);
      visual.disabled = false;
      applyYawRotation();
      applyWireframe();
      loadingBanner.classList.add("hidden");
    } catch (err) {
      if (mySeq !== loadSeq) return;
      loadingBanner.classList.add("hidden");
      errorBanner.textContent = `加载 3D 候选失败：${err.message || err}`;
      errorBanner.classList.remove("hidden");
    }
  }

  async function loadQuadMeshes() {
    errorBanner.classList.add("hidden");
    renderQuadOverlay();
    const mySeq = ++loadSeq;
    const items = currentBoard().slots.map(slot => candidates.find(c => c.slot === slot));
    quadScenes.forEach(qs => clearGroup(qs.userData.root));
    loadingBanner.textContent = items.length ? "正在加载对比模型…" : "当前筛选下暂无候选模型";
    loadingBanner.classList.remove("hidden");
    if (!items.length) return;
    await Promise.all(items.map(async (cand, i) => {
      try {
        const obj = await fetchNormalizedObject(cand);
        if (mySeq === loadSeq) quadScenes[i].userData.root.add(obj);
      } catch (err) {
        if (mySeq !== loadSeq) return;
        errorBanner.textContent = candidateLabel(cand.slot) + " 加载失败：" + err.message;
        errorBanner.classList.remove("hidden");
      }
    }));
    if (mySeq !== loadSeq) return;
    applyYawRotation();
    applyWireframe();
    loadingBanner.classList.add("hidden");
  }

  async function refreshActiveViewport() {
    if (!active) return;
    if (viewMode === "quad") {
      quadOverlay.classList.remove("hidden");
      await loadQuadMeshes();
    } else {
      quadOverlay.classList.add("hidden");
      const target = candidates.find(c => c.slot === currentSlot);
      await loadSingleMesh(target);
    }
  }

  function setViewMode(nextMode, focusCand = null) {
    viewMode = nextMode === "quad" ? "quad" : "single";
    if (focusCand) currentSlot = focusCand.slot;
    if (focusCand || viewMode === "quad") step = "compare";
    if (viewMode === "single") {
      const board = comparisons.get(roleFilter);
      if (board?.slots.includes(currentSlot)) board.focus = currentSlot;
    } else {
      const board = currentBoard();
      board.slots = chooseSlot(board.slots, board.focus, currentSlot);
      currentSlot = currentSlot || board.focus;
    }
    renderFilmstrip();
    updateAdoptBtn();
    refreshActiveViewport();
  }

  const inspectBtn = document.getElementById("candInspectBtn");
  const checkStatus = document.getElementById("candCheckStatus");
  const dialog = document.getElementById("candCheckDialog");
  const sheetButtons = dialog.querySelectorAll("[data-sheet]");
  const sheetHint = {
    culling: "上排双面显示，下排开启背面剔除。对照薄片、裙摆和接缝是否消失。",
    oblique: "从四个斜角略微俯视，检查附着点和遮挡。",
    components: "按共边连通片着色，颜色可重复。红圈标出最多 10 处单点连接，优先展示两侧面数都较多的位置。请结合设计判断。",
  };
  function showSheet(key) {
    for (const button of sheetButtons) {
      button.className = (button.dataset.sheet === key ? "primary-btn" : "ghost-btn") + " small-btn";
      button.setAttribute("aria-pressed", String(button.dataset.sheet === key));
    }
    const link = document.getElementById("candCheckFull");
    link.href = dialog.dataset.base + key + ".png";
    link.querySelector("img").src = link.href;
    document.getElementById("candCheckHint").textContent = sheetHint[key] + " 点击查看原图。";
  }
  sheetButtons.forEach(btn => btn.addEventListener("click", () => showSheet(btn.dataset.sheet)));

  function showInspection(out) {
    dialog.dataset.base = `/api/projects/${encodeURIComponent(projectId)}/files/${out.directory}/`;
    document.getElementById("candCheckTitle").textContent = `${out.slot} · ${out.source_sha256.slice(0, 10)}`;
    document.getElementById("candCheckReport").href = dialog.dataset.base + "report.json";
    const { corners, opposed, grazing, unknown } = out.normals;
    sheetHint.normals = `共 ${corners.toLocaleString()} 个多边形面角。红色反向 ${opposed.toLocaleString()}，橙色近切向 ${grazing.toLocaleString()}，紫色未测 ${unknown.toLocaleString()}。` +
      "用实体预览的「同帧诊断」对照底色与实际着色。浏览器按三角面计数，数值可能不同。风格化法线也可能被标出。";
    const stats = document.getElementById("candCheckStats");
    stats.replaceChildren();
    for (const [label, count] of [
      ["网格对象", out.mesh_objects], ["顶点", out.vertices], ["多边形", out.polygons],
      ["连通片", out.components], ["单点连接", out.single_vertex_links],
      ["边界边", out.boundary_edges], ["多面共边 (>2)", out.nonmanifold_edges], ["含退化三角形的面", out.degenerate_faces],
    ]) {
      const item = document.createElement("span");
      const number = document.createElement("b");
      number.textContent = count.toLocaleString();
      item.append(label, number);
      stats.append(item);
    }
    showSheet("culling");
    dialog.showModal();
  }

  let checking = false;
  let checkedSlot = null;
  inspectBtn.addEventListener("click", async () => {
    checking = true;
    checkedSlot = currentSlot;
    const slot = currentSlot, id = projectId, revision = getRevision();
    inspectBtn.disabled = true;
    checkStatus.textContent = "Blender 正在检查网格并渲染视图…";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(id)}/candidates/inspect`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ slot, expected_revision: revision }),
      });
      const out = await res.json();
      if (slot !== currentSlot || id !== projectId || revision !== getRevision()) {
        checkStatus.textContent = "";
        return;
      }
      if (!res.ok) throw new Error([out.error, out.detail].filter(Boolean).join("\n"));
      checkStatus.textContent = "";
      showInspection(out);
    } catch (err) {
      if (slot === currentSlot && id === projectId) checkStatus.textContent = err.message;
    } finally {
      checking = false;
      updateAdoptBtn();
    }
  });

  function updateAdoptBtn() {
    showGuide();
    inspectBtn.disabled = checking || !currentSlot;
    if (currentSlot !== checkedSlot) checkStatus.textContent = "";
    const cand = candidates.find((c) => c.slot === currentSlot);
    if (!cand) {
      adoptBtn.disabled = true;
      adoptBtn.textContent = "采纳当前预览候选为定稿";
      return;
    }
    const roleLabel = cand.role === "head" ? "头部" : cand.role === "body" ? "身体" : "通用";
    adoptBtn.disabled = cand.selected;
    adoptBtn.textContent = cand.selected
      ? `已选为当前 ${roleLabel} 定稿`
      : `选为${roleLabel}定稿`;
  }

  function renderSelectedSummary() {
    const sel = projectData?.project?.selected || {};
    selectedSummary.textContent = [sel.head ? candidateLabel(sel.head) : "头部未定稿",
      sel.body ? candidateLabel(sel.body) : "身体未定稿"].join("  ·  ");
  }

  function syncPicture() {
    const cand = candidates.find(c => c.slot === currentSlot);
    const views = { front: "正面", left: "左侧", right: "右侧", back: "背面" };
    const refs = (projectData?.reference_images || []).filter(r => r.url && r.slot &&
      (r.slot === "concept_three_view" || r.slot.startsWith((cand?.role || roleSelect.value) + "_")));
    const prev = refSelect.value;
    refSelect.replaceChildren(...refs.map(r => new Option(r.slot === "concept_three_view"
      ? "原画三视图" : views[r.slot.split("_").at(-1)] || r.slot, r.slot)));
    const preferred = refs.find(r => r.slot === prev)
      || refs.find(r => r.slot.endsWith("_front"));
    if (preferred) refSelect.value = preferred.slot;
    reference.hidden = !refs.length;
    togglePreviewBtn.hidden = !cand?.preview_url;
    const url = picture === "reference" ? refs.find(r => r.slot === refSelect.value)?.url
      : picture === "thumb" ? cand?.preview_url : null;
    if (!url) picture = "";
    reference.setAttribute("aria-pressed", picture === "reference");
    togglePreviewBtn.setAttribute("aria-pressed", picture === "thumb");
    refSelect.hidden = picture !== "reference";
    previewDrawer.hidden = !url;
    if (!url) {
      previewDrawerImg.removeAttribute("src");
      return;
    }
    const title = picture === "reference" ? "角色参考图" : candidateLabel(cand.slot) + " 缩略图";
    document.getElementById("candImageLabel").textContent = title;
    previewDrawerImg.alt = title;
    if (previewDrawerImg.getAttribute("src") !== url) previewDrawerImg.src = url;
  }

  function renderFilmstrip() {
    const filtered = getFilteredCandidates();
    const quad = viewMode === "quad";
    const slots = quad ? currentBoard().slots : [];
    visual.hidden = quad || wireframeMode !== "off";
    for (const [btn, active] of [[modeSingleBtn, !quad], [modeQuadBtn, quad],
      ...filterBtns.map(b => [b, b.dataset.role === roleFilter])]) {
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-pressed", active);
    }
    syncPicture();
    const groups = comparisonGroups(filtered, lastImport);
    ranges.hidden = filtered.length <= 4;
    ranges.replaceChildren(new Option("快速对比", ""), ...groups.map((g, i) => new Option(g.label, i)));
    ranges.onchange = () => {
      if (ranges.value !== "") showGroup(groups[Number(ranges.value)].slots);
    };
    focusLabel.textContent = !currentSlot ? "" : quad
      ? "第 " + (slots.indexOf(currentSlot) + 1) + " 格 · " + (slots.length === 4 ? "点其他候选替换" : "点其他候选添加")
      : "共 " + filtered.length + " 个候选";
    const keepFocus = filmstrip.contains(document.activeElement);
    filmstrip.replaceChildren();
    if (!filtered.length) addElement(filmstrip, "span", "hint-text", "暂无候选，可在右栏导入或生成。");
    for (const cand of filtered) {
      const name = candidateLabel(cand.slot);
      const active = currentSlot === cand.slot;
      const index = slots.indexOf(cand.slot);
      const card = addElement(filmstrip, "div", "cand-card");
      card.classList.toggle("active", active);
      card.classList.toggle("included", index >= 0);
      const pick = addElement(card, "button", "cand-card-select");
      pick.setAttribute("aria-pressed", active);
      pick.title = cand.filename || cand.slot;
      pick.onclick = () => selectCandidate(cand);
      if (cand.preview_url) {
        const img = addElement(pick, "img", "cand-card-thumb");
        img.src = cand.preview_url;
        img.alt = "";
      }
      const meta = addElement(pick, "span", "cand-card-meta");
      const title = addElement(meta, "span", "cand-card-title");
      if (index >= 0) addElement(title, "span", "cand-number", String(index + 1));
      addElement(title, "span", "", name);
      if (cand.selected) addElement(title, "span", "cand-picked", "定稿");
      const info = [(cand.bytes / 1048576).toFixed(1) + " MB", cand.ext.slice(1).toUpperCase()];
      const source = projectData?.project?.assets?.[cand.slot]?.source_meta;
      if (typeof source?.source_slot === "string" && source.source_slot) {
        const from = candidateLabel(source.source_slot).replace(/^(头部|身体) /, "");
        info.push(source.repair ? "基于 " + from + " 修复" : "源自 " + from);
      }
      addElement(meta, "span", "cand-card-sub", info.join(" · "));
      const del = addElement(card, "button", "cand-card-del", "×");
      del.title = "删除" + name + "文件";
      del.setAttribute("aria-label", del.title);
      del.onclick = () => deleteCandidateSlot(cand.slot);
    }
    const selected = filmstrip.querySelector(".active .cand-card-select");
    if (keepFocus) selected?.focus({ preventScroll: true });
    if (selected && filmstrip.clientWidth) {
      const card = selected.parentElement;
      const left = card.offsetLeft, right = left + card.offsetWidth;
      if (left < filmstrip.scrollLeft) filmstrip.scrollLeft = left;
      if (right > filmstrip.scrollLeft + filmstrip.clientWidth) filmstrip.scrollLeft = right - filmstrip.clientWidth;
    }
  }

  function renderActiveProviderBanner() {
    const provider = providerSelect.value;
    const api = isCandidateApi(provider);
    const configured = projectData?.provider_status?.[provider]?.configured;
    activeProviderInfo.textContent = !api ? "网页账号登录" : configured ? "密钥已配置" : "尚未配置密钥";
    openSettingsBtn.hidden = !api;
  }

  function setRoute(provider, mode) {
    const route = candidateRoute(provider, mode);
    generationMode = route.mode;
    const agent = generationMode === "agent";
    const api = isCandidateApi(route.provider);
    for (const button of methodBtns) button.setAttribute("aria-pressed", button.dataset.mode === generationMode);
    providerSelect.replaceChildren();
    for (const [key, label] of Object.entries(candidateChannels)) {
      if (agent || isCandidateApi(key)) providerSelect.add(new Option(label, key));
    }
    providerSelect.value = route.provider;
    lastProvider[generationMode] = route.provider;
    webPanel.hidden = api;
    apiPanel.hidden = !api;
    agentPanel.hidden = !agent;
    directPanel.hidden = agent;
    const tokenhub = route.provider === "tokenhub";
    tokenhubUrlsField.hidden = agent || !tokenhub;
    if (tokenhubUrlsField.hidden) tokenhubUrlsInput.value = "";
    generateBtn.textContent = tokenhub ? "确认使用链接并付费生成 1 个候选" : "确认上传并付费生成 1 个候选";
    if (api) {
      const previous = apiModelSelect.value;
      const models = MODELS_BY_3D_PROVIDER[route.provider];
      apiModelSelect.replaceChildren(...models.map(([value, title]) => new Option(title, value)));
      if (models.some(([value]) => value === previous)) apiModelSelect.value = previous;
      apiHint.textContent = tokenhub
        ? agent ? "执行时由 Agent 核对公开或预签名图片链接。任务包不包含链接，TokenHub 需逐次确认。"
          : "请按视图顺序提供对应链接。TokenHub 使用这些链接生成，不上传本地图片。"
        : agent ? "每个任务生成 1 个候选。阶段预授权适用于 P2、四边面、25,000 面、贴图与 PBR、随机种子留空。"
          : "每次生成 1 个候选。确认后上传当前部位的参考图。";
    } else {
      const global = route.provider === "tripo_web_global";
      tripoWebLink.href = global ? "https://studio.tripo3d.ai" : "https://studio.tripo3d.com";
      tripoWebLink.textContent = global ? "打开 Tripo 国际站 ↗" : "打开 Tripo 国内站 ↗";
    }
    renderActiveProviderBanner();
    invalidateGeneration();
  }

  function renderProviders() {
    const project = projectData.project;
    lastProvider = {};
    tokenhubUrlsInput.value = "";
    apiModelSelect.replaceChildren();
    setRoute(project.default_provider || projectData.settings_defaults?.model_provider, project.candidate_mode);
  }

  for (const button of methodBtns) {
    button.onclick = () => {
      const mode = button.dataset.mode;
      if (mode !== generationMode) setRoute(lastProvider[mode] || providerSelect.value, mode);
    };
  }
  providerSelect.onchange = () => setRoute(providerSelect.value, generationMode);
  apiPanel.addEventListener("input", invalidateGeneration);
  openSettingsBtn.onclick = () => openSettings?.();

  function renderJobs() {
    showGuide();
    const jobs = projectData?.project?.jobs || {};
    const stage2Jobs = Object.values(jobs).filter((j) =>
      j.stage === "candidates" || j.stage === "generation"
    );
    jobsTable.innerHTML = "";
    if (!stage2Jobs.length) {
      const empty = document.createElement("div");
      empty.className = "hint-text";
      empty.style.margin = "4px 0 0";
      empty.textContent = "暂无第 2 步 3D 候选 API 任务记录。";
      jobsTable.appendChild(empty);
      return;
    }
    stage2Jobs
      .slice(-6)
      .reverse()
      .forEach((j) => {
        const row = document.createElement("div");
        row.className = "job-row";
        const target = j.params?.target_slot || j.params?.role || "-";
        row.innerHTML = `<span><strong>${target}</strong> · ${j.provider} (${j.model})</span><span class="badge">${j.status || "submitted"}</span>`;
        if (j.status !== "success" && j.status !== "failed") {
          const syncBtn = document.createElement("button");
          syncBtn.type = "button";
          syncBtn.className = "link-mini-btn";
          syncBtn.textContent = "同步";
          syncBtn.addEventListener("click", () => pollCandidateJob(j.job_id));
          row.appendChild(syncBtn);
        }
        jobsTable.appendChild(row);
      });
  }

  function setRoleFilter(nextRole) {
    roleFilter = nextRole;
    const items = getFilteredCandidates();
    const fallback = items.find(c => c.selected) || items[0];
    currentSlot = items.find(c => c.slot === comparisons.get(roleFilter)?.focus)?.slot
      || items.find(c => c.slot === currentSlot)?.slot || fallback?.slot || null;
    if (items.length) step = "compare";
    setViewMode(viewMode);
  }

  filterBtns.forEach((btn) => {
    btn.addEventListener("click", () => setRoleFilter(btn.dataset.role || "all"));
  });

  modeSingleBtn?.addEventListener("click", () => setViewMode("single"));
  modeQuadBtn?.addEventListener("click", () => setViewMode("quad"));

  wireBtns.forEach((btn) => {
    btn.addEventListener("click", () => setWireframeMode(btn.dataset.wire || "off"));
  });
  yawSelect?.addEventListener("change", () => {
    const val = Number(yawSelect.value);
    modelYawDeg = [-90, 0, 90, 180].includes(val) ? val : -90;
    applyYawRotation();
    onViewPrefsChanged?.({ model_yaw_deg: modelYawDeg });
    if (projectId) {
      fetch(`/api/projects/${encodeURIComponent(projectId)}/view-prefs`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ model_yaw_deg: modelYawDeg }),
      }).catch(() => {});
    }
  });
  resetCamBtn.addEventListener("click", () => {
    if (!camera || !controls) return;
    camera.position.set(0, 1.1, 3.5);
    controls.target.set(0, 0.86, 0);
    controls.update();
  });
  for (const [button, kind] of [[reference, "reference"], [togglePreviewBtn, "thumb"],
    [document.getElementById("candHideImage"), ""]]) {
    button.onclick = () => {
      picture = picture === kind ? "" : kind;
      syncPicture();
    };
  }
  refSelect.onchange = syncPicture;
  document.addEventListener("pointerdown", e => {
    if (!display.contains(e.target)) display.open = false;
  });
  display.addEventListener("keydown", e => {
    if (e.key === "Escape") {
      display.open = false;
      display.querySelector("summary").focus();
    }
  });

  adoptBtn.addEventListener("click", () => {
    const cand = candidates.find((c) => c.slot === currentSlot);
    if (cand) adoptCandidateSlot(cand.slot, cand.role);
  });

  exportViewsBtn?.addEventListener("click", () => {
    if (!projectId) return;
    const role = roleSelect?.value || "head";
    const link = document.createElement("a");
    link.href = `/api/projects/${encodeURIComponent(projectId)}/candidates/export-views?role=${encodeURIComponent(role)}`;
    link.download = `${projectId}_${role}_4views.zip`;
    document.body.appendChild(link);
    link.click();
    link.remove();
  });

  function generationPayload() {
    return candidateRequest(generationMode, providerSelect.value, roleSelect.value, getRevision(), {
      model: apiModelSelect.value, quad: quadCheck.checked, texture: textureCheck.checked,
      faceLimit: faceLimitInput.value, seed: seedInput.value.trim(), urls: tokenhubUrlsInput.value,
    });
  }

  async function prepareGeneration() {
    if (!projectId || submitting) return;
    if (isCandidateApi(providerSelect.value) &&
        (!faceLimitInput.reportValidity() || !seedInput.reportValidity())) return;
    invalidateGeneration();
    const serial = request;
    const agent = generationMode === "agent";
    const button = agent ? agentBundleBtn : dryRunBtn;
    const output = agent ? agentOutput : dryRunOutput;
    const payload = generationPayload();
    button.disabled = true;
    output.classList.remove("hidden");
    output.textContent = agent ? "正在准备任务包…" : "正在预检参数…";
    try {
      const endpoint = agent ? "agent-bundle" : "generate";
      const res = await fetch("/api/projects/" + encodeURIComponent(projectId) + "/candidates/" + endpoint, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const out = await res.json();
      if (serial !== request) return;
      if (!res.ok) throw new Error(out.error || "HTTP " + res.status);
      if (out.revision !== getRevision()) throw new Error("项目版本有变化，请重新准备。");
      if (agent) {
        output.textContent = out.agent_instruction;
        copyAgentBtn.classList.remove("hidden");
        return;
      }
      const urls = payload.public_urls;
      const problem = out.direct_blocked || (!out.provider_configured ? "请先配置密钥，再预检。"
        : urls && (urls.length !== out.source_slots.length || urls.some(url => !/^https?:\/\/\S+$/i.test(url)))
          ? "请按输入视图的顺序逐张填写对应图片链接，再预检。" : "");
      output.textContent = [
        candidateChannels[out.provider] + " · " + out.model + " · 1 个任务",
        out.provider === "tokenhub" ? "/v1/api/3d/submit" : "/generation/multiview-to-model",
        "rev " + out.revision + " · " + roleName(out.role) + " · " + out.source_slots.map(slot =>
          ({ front: "正", left: "左", back: "背", right: "右" })[slot.split("_").at(-1)]).join("、"),
        "预计写入 " + out.target_slot,
        [out.params.quad ? "四边面" : "三角面", out.params.face_limit + " 面",
          out.params.texture ? "贴图与 PBR" : "无贴图", "种子 " + (out.params.model_seed ?? "随机")].join(" · "),
        problem || "预检通过，尚未提交。费用未知，以供应商账单为准。",
      ].join("\n");
      if (!problem && !unfinishedJob(projectData.project.jobs, ["candidates", "generation"], payload.role)) {
        previewed = payload;
        generateBtn.hidden = false;
      }
    } catch (err) {
      if (serial === request) output.textContent = (agent ? "生成任务包失败：" : "预检失败：") + err.message;
    } finally {
      if (serial === request) button.disabled = false;
    }
  }

  agentBundleBtn.onclick = prepareGeneration;
  dryRunBtn.onclick = prepareGeneration;
  copyAgentBtn.onclick = async () => {
    const serial = request;
    try {
      await navigator.clipboard.writeText(agentOutput.textContent);
      if (serial === request) copyAgentBtn.textContent = "已复制，可交给 Agent";
    } catch {
      if (serial === request) copyAgentBtn.textContent = "请手动复制下方任务包";
    }
  };

  async function pollCandidateJob(jobId) {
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
        renderJobs();
      }

      const st = out.status || "running";
      if (st === "success") {
        candidates = out.candidates || candidates;
        const dlKeys = Object.keys(out.downloaded_slots || {});
        showIncoming(dlKeys);
        if (turn !== pollVersion) return;
        selectStatus.textContent = `3D 候选生成并自动入库：${dlKeys.join(", ") || "已同步"} (rev ${out.revision})`;
        selectStatus.className = "save-status ok";
        if (generateBtn) generateBtn.disabled = false;
        recordRevision(out.revision);
        return;
      }
      if (["failed", "error", "cancelled", "canceled", "unknown"].includes(st)) {
        selectStatus.textContent = `云端 3D 生成未成功 (${st})`;
        selectStatus.className = "save-status err";
        if (generateBtn) generateBtn.disabled = false;
        return;
      }
      selectStatus.textContent = `Tripo 3D 云端建模中：${st} (${out.progress ?? 0}%)…`;
      selectStatus.className = "save-status";
      pollTimer = setTimeout(() => pollCandidateJob(jobId), 3000);
    } catch (err) {
      if (turn !== pollVersion) return;
      stopPolling();
      selectStatus.textContent = `同步状态出错：${err.message || err}`;
      selectStatus.className = "save-status err";
      if (generateBtn) generateBtn.disabled = false;
    }
  }

  generateBtn.addEventListener("click", async () => {
    if (!projectId || submitting || generationMode !== "studio" || generateBtn.hidden || !previewed) return;
    if (JSON.stringify(previewed) !== JSON.stringify(generationPayload())) {
      invalidateGeneration();
      selectStatus.textContent = "版本或参数已变化，请重新预检。";
      return;
    }
    const context = projectData;
    const payload = { ...previewed, confirmed: true };
    submitting = true;
    invalidateGeneration();
    stopPolling();
    generateBtn.disabled = true;
    selectStatus.textContent = "正在提交云端 3D 候选生成任务…";
    selectStatus.className = "save-status";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/candidates/generate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const out = await res.json();
      if (context !== projectData) return;
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      if (out.job && projectData?.project?.jobs) {
        projectData.project.jobs[out.job.job_id] = out.job;
        renderJobs();
      }
      recordRevision(out.revision);
      const jobId = out.job?.job_id;
      selectStatus.textContent = `任务已提交 (${out.target_slot} · ${jobId})，正在等待出模并自动下载…`;
      pollTimer = setTimeout(() => pollCandidateJob(jobId), 3000);
    } catch (err) {
      if (context !== projectData) return;
      selectStatus.textContent = `提交失败：${err.message || err}`;
      selectStatus.className = "save-status err";
      generateBtn.disabled = false;
    } finally {
      if (context === projectData) {
        submitting = false;
        agentBundleBtn.disabled = dryRunBtn.disabled = false;
      }
    }
  });

  async function handleBatchFiles(fileList) {
    if (!projectId || !fileList?.length) return;
    const role = roleSelect?.value || "head";
    const modelExts = new Set([".fbx", ".glb", ".gltf", ".obj"]);
    const imageExts = new Set([".png", ".jpg", ".jpeg", ".webp"]);

    const allFiles = Array.from(fileList);
    const models = allFiles.filter((f) => modelExts.has("." + f.name.split(".").pop().toLowerCase()));
    const imgs = allFiles.filter((f) => imageExts.has("." + f.name.split(".").pop().toLowerCase()));

    if (!models.length) {
      selectStatus.textContent = "请至少选择 1 个 .fbx / .glb / .gltf / .obj 3D 模型文件。";
      selectStatus.className = "save-status err";
      return;
    }

    const imgByStem = new Map();
    imgs.forEach((img) => {
      const stem = img.name.replace(/\.[^.]+$/, "").toLowerCase();
      imgByStem.set(stem, img);
    });

    const context = projectData;
    const importedSlots = [];
    for (let i = 0; i < models.length; i++) {
      const m = models[i];
      const stem = m.name.replace(/\.[^.]+$/, "").toLowerCase();
      selectStatus.textContent = `正在批量导入 ${i + 1}/${models.length} (${m.name})…`;
      selectStatus.className = "save-status";

      const batchPayload = [
        { filename: m.name, content_base64: await readFileAsBase64(m) },
      ];
      const paired =
        imgByStem.get(stem) ||
        imgByStem.get(`${stem}_tripo_preview`) ||
        imgByStem.get(`${stem}_preview`) ||
        (imgs.length === models.length ? imgs[i] : null);
      if (paired) {
        batchPayload.push({ filename: paired.name, content_base64: await readFileAsBase64(paired) });
      }

      if (projectData !== context) return;
      try {
        const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/candidates/batch-upload`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            expected_revision: getRevision(),
            role,
            files: batchPayload,
          }),
        });
        const out = await res.json();
        if (projectData !== context) return;
        if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
        candidates = out.candidates || candidates;
        if (out.imported?.[0]?.slot) importedSlots.push(out.imported[0].slot);
        recordRevision(out.revision);
      } catch (err) {
        if (projectData !== context) return;
        if (importedSlots.length) showIncoming(importedSlots);
        selectStatus.textContent = `导入 ${m.name} 失败：${err.message || err}`;
        selectStatus.className = "save-status err";
        return;
      }
    }

    selectStatus.textContent = `已批量导入 ${importedSlots.length} 个${role === "head" ? "头部" : "身体"}候选：${importedSlots.join(", ")}`;
    selectStatus.className = "save-status ok";

    showIncoming(importedSlots);
  }

  batchInput?.addEventListener("change", async () => {
    await handleBatchFiles(batchInput.files);
    batchInput.value = "";
  });

  if (dropzone) {
    dropzone.addEventListener("dragover", (ev) => {
      ev.preventDefault();
      dropzone.classList.add("dragover");
    });
    dropzone.addEventListener("dragleave", () => {
      dropzone.classList.remove("dragover");
    });
    dropzone.addEventListener("drop", (ev) => {
      ev.preventDefault();
      dropzone.classList.remove("dragover");
      handleBatchFiles(ev.dataTransfer?.files);
    });
  }

  saveProviderBtn.addEventListener("click", async () => {
    if (!projectId) return;
    saveProviderBtn.disabled = true;
    const context = projectData;
    selectStatus.textContent = "正在保存生成方式和通道…";
    selectStatus.className = "save-status";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/provider`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: getRevision(),
          provider: providerSelect.value, candidate_mode: generationMode,
        }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      if (context !== projectData) return;
      projectData.project.default_provider = out.default_provider;
      projectData.project.candidate_mode = out.candidate_mode;
      selectStatus.textContent = "项目默认已保存 · " + (out.candidate_mode === "agent" ? "Agent" : "Studio") +
        " · " + candidateChannels[out.default_provider];
      selectStatus.className = "save-status ok";
      recordRevision(out.revision);
    } catch (err) {
      if (context !== projectData) return;
      selectStatus.textContent = `保存失败：${err.message || err}`;
      selectStatus.className = "save-status err";
    } finally {
      saveProviderBtn.disabled = false;
    }
  });

  return {
    loadProjectData(data) {
      stopPolling();
      loadSeq++;
      submitting = false;
      const sameProject = projectId === data.project.id;
      if (!sameProject) {
        comparisons.clear();
        lastImport = [];
        picture = "";
        faceLimitInput.value = faceLimitInput.defaultValue;
        seedInput.value = "";
        quadCheck.checked = textureCheck.checked = true;
        viewMode = "single";
      }
      display.open = false;
      projectData = data;
      projectId = data.project.id;
      candidates = data.candidates || [];
      const available = new Set(candidates.map(c => c.slot));
      lastImport = lastImport.filter(slot => available.has(slot));
      for (const board of comparisons.values()) board.slots = board.slots.filter(slot => available.has(slot));
      step = progress().step;
      roleSelect.value = progress().role;
      const vpYaw = Number(data.view_prefs?.model_yaw_deg ?? -90);
      modelYawDeg = [-90, 0, 90, 180].includes(vpYaw) ? vpYaw : -90;
      if (yawSelect) yawSelect.value = String(modelYawDeg);
      applyYawRotation();
      meshCache.clear();
      selectStatus.textContent = "";
      if (generateBtn) generateBtn.disabled = false;
      renderSelectedSummary();
      renderProviders();
      renderJobs();
      const initial = candidates.find(c => c.role === roleSelect.value && (step === "next" ? c.selected : !c.selected))
        || candidates.find(c => c.selected) || candidates[0] || null;
      if (!sameProject || !available.has(currentSlot)) {
        currentSlot = initial?.slot || null;
        roleFilter = initial && initial.role !== "other" ? initial.role : "all";
      }
      if (viewMode === "quad") currentSlot = currentBoard().focus;
      renderFilmstrip();
      updateAdoptBtn();
      if (active) {
        refreshActiveViewport();
      }
    },
    chooseRole(role) {
      changeRole(role);
      if (candidates.some(c => c.role === role)) setRoleFilter(role);
      else visit("make");
    },
    updateProviderStatus(providers, defaults) {
      if (!projectData) projectData = {};
      if (providers) projectData.provider_status = providers;
      if (defaults) projectData.settings_defaults = defaults;
      renderActiveProviderBanner();
      invalidateGeneration();
    },
    applyViewPrefs(prefs) {
      const val = Number(prefs?.model_yaw_deg);
      if (![-90, 0, 90, 180].includes(val)) return;
      modelYawDeg = val;
      if (yawSelect) yawSelect.value = String(modelYawDeg);
      applyYawRotation();
    },
    setActive(nextActive) {
      active = Boolean(nextActive);
      if (active) {
        initThree();
        renderFilmstrip();
        resizeRenderer();
        if (!rafId) animate();
        refreshActiveViewport();
      } else if (rafId) {
        cancelAnimationFrame(rafId);
        rafId = null;
      }
    },
  };
}
