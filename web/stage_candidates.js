// SPDX-License-Identifier: Apache-2.0
import { createFlow, candidateProgress, roleName, unfinishedJob } from "./flow_guide.js";
import { setupVisualInspection } from "/visual_inspection.js";
import { connectLights } from "/preview_lighting.js";
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { FBXLoader } from "three/addons/loaders/FBXLoader.js";

const API_PROVIDERS = new Set(["tripo_cn", "tripo_global", "tokenhub"]);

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

  // Conditional Panel A: Web 4-for-1 + Agent + Dropzone
  const webPanel = document.getElementById("candWebPanel");
  const exportViewsBtn = document.getElementById("candExportViewsBtn");
  const tripoWebLink = document.getElementById("candTripoWebLink");
  const agentBundleBtn = document.getElementById("candAgentBundleBtn");
  const copyAgentBtn = document.getElementById("candCopyAgentBtn");
  const agentOutput = document.getElementById("candAgentOutput");
  const dropzone = document.getElementById("candDropzone");
  const batchInput = document.getElementById("candBatchInput");

  // Conditional Panel B: API 3D candidate generation + ledger
  const apiPanel = document.getElementById("candApiPanel");
  const apiLocalInput = document.getElementById("candApiLocalInput");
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

  function changeRole(role) {
    roleSelect.value = role;
    request++;
    agentOutput.classList.add("hidden");
    copyAgentBtn.classList.add("hidden");
    dryRunOutput.classList.add("hidden");
    showGuide();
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
      const api = API_PROVIDERS.has(providerSelect.value);
      generateBtn.hidden = !!job;
      draw(step, { done, progress: status, title: job ? `先同步${part}候选` : `准备${part}候选`,
        hint: job ? "已记录云端任务，先查看结果，避免重复付费。"
          : api ? "先检查参数。下方付费按钮会提交一次生成任务。已有模型也可直接导入。"
          : "任务包交给 Agent 在网页制作，生成任务包本身不扣费。已有模型可以直接拖入下方。",
        action: job ? ["同步已有任务", () => pollCandidateJob(job.job_id)]
          : api ? "candDryRunBtn" : "candAgentBundleBtn",
        more: [["返回参考图", () => navigate("refs")], candidates.length && ["对照已有候选", () => visit("compare")]] });
    } else if (step === "compare") {
      const quad = viewMode === "quad";
      const pick = !quad && current && !current.selected;
      adoptBtn.hidden = quad || !current;
      inspectBtn.hidden = quad || !current;
      draw(step, { done, progress: status,
        title: quad ? "比较同一部位的轮廓" : current ? `查看${roleName(current.role)} · ${current.slot}` : "选择候选模型",
        hint: quad ? "点击画面上的「精看」检查细节，或直接采纳对应格的候选。"
          : current ? "旋转模型查看侧面和背面。定稿只记录选择，可随时换成另一版。"
          : "切换左侧筛选或先导入模型，再分别选定头部和身体。",
        action: quad && getFilteredCandidates().length ? ["精看第一版", () => setViewMode("single", getFilteredCandidates()[0])]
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
    camera.position.set(0, 1.05, 2.9);
    inspecting = setupVisualInspection(visual, renderer, singleScene, () => ({
      camera, roots: [singleScene.userData.root], profile: "candidates",
      id: projectId, revision: getRevision(), label: currentSlot,
    }));

    controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.target.set(0, 0.8, 0);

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
    wireBtns.forEach((btn) => btn.classList.toggle("active", btn.dataset.wire === wireframeMode));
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
    meshCache.set(cand.slot, obj);
    return obj.clone();
  }

  async function adoptCandidateSlot(slot, role) {
    if (!projectId || !slot) return;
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
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      candidates = out.candidates || candidates;
      projectData.project.selected = out.selected;
      onSelected(out.selected);
      step = progress().step === "next" ? "next" : "compare";
      renderSelectedSummary();
      renderFilmstrip();
      if (viewMode === "quad") renderQuadOverlay();
      updateAdoptBtn();
      selectStatus.textContent = `已将 ${slot} 设为${roleName(normRole)}定稿 (rev ${out.revision})`;
      selectStatus.className = "save-status ok";
      onMutated(out.revision, false);
    } catch (err) {
      selectStatus.textContent = `选定失败：${err.message || err}`;
      selectStatus.className = "save-status err";
    } finally {
      updateAdoptBtn();
    }
  }

  async function deleteCandidateSlot(slot) {
    if (!projectId || !slot) return;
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
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      meshCache.delete(slot);
      candidates = out.candidates || [];
      projectData.project.selected = out.selected;
      onSelected(out.selected);
      if (currentSlot === slot) {
        currentSlot = candidates[0]?.slot || null;
      }
      renderSelectedSummary();
      renderFilmstrip();
      updateAdoptBtn();
      await refreshActiveViewport();
      selectStatus.textContent = `已移除 ${slot} (rev ${out.revision})`;
      selectStatus.className = "save-status ok";
      onMutated(out.revision, false);
    } catch (err) {
      selectStatus.textContent = `删除失败：${err.message || err}`;
      selectStatus.className = "save-status err";
    }
  }

  function renderQuadOverlay() {
    if (!quadOverlay) return;
    quadOverlay.innerHTML = "";
    const top4 = getFilteredCandidates().slice(0, 4);
    for (let i = 0; i < 4; i++) {
      const cand = top4[i];
      const cell = document.createElement("div");
      cell.className = "cand-quad-cell";
      if (!cand) {
        const empty = document.createElement("div");
        empty.className = "cand-quad-empty";
        empty.textContent = `空槽位 #${i + 1}`;
        cell.appendChild(empty);
        quadOverlay.appendChild(cell);
        continue;
      }

      const badge = document.createElement("div");
      badge.className = "cand-quad-badge";
      badge.innerHTML = `<span>#${i + 1} ${cand.slot}</span>${
        cand.selected ? `<span class="status-pill approved">定稿</span>` : ""
      }`;

      const acts = document.createElement("div");
      acts.className = "cand-quad-actions";
      const focusBtn = document.createElement("button");
      focusBtn.type = "button";
      focusBtn.className = "ghost-btn small-btn";
      focusBtn.textContent = "精看";
      focusBtn.addEventListener("click", () => setViewMode("single", cand));
      const pickBtn = document.createElement("button");
      pickBtn.type = "button";
      pickBtn.className = "secondary-btn small-btn";
      pickBtn.textContent = cand.selected ? "已采纳" : "采纳";
      pickBtn.disabled = cand.selected;
      pickBtn.addEventListener("click", () => adoptCandidateSlot(cand.slot, cand.role));

      acts.appendChild(focusBtn);
      acts.appendChild(pickBtn);
      cell.appendChild(badge);
      cell.appendChild(acts);
      quadOverlay.appendChild(cell);
    }
  }

  async function loadSingleMesh(cand) {
    const mySeq = ++loadSeq;
    visual.disabled = true;
    currentSlot = cand?.slot || null;
    renderFilmstrip();
    updateAdoptBtn();
    errorBanner.classList.add("hidden");

    if (!cand) {
      clearGroup(singleScene?.userData?.root);
      loadingBanner.textContent = "当前暂无候选 3D 文件，请在右侧拖入网页导出的模型，或直接调用 API 生成";
      loadingBanner.classList.remove("hidden");
      previewDrawerImg.src = "";
      previewDrawer.classList.add("hidden");
      return;
    }

    if (cand.preview_url) {
      previewDrawerImg.src = cand.preview_url;
    } else {
      previewDrawer.classList.add("hidden");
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
    const top4 = getFilteredCandidates().slice(0, 4);
    if (!top4.length) {
      quadScenes.forEach((qs) => clearGroup(qs.userData.root));
      loadingBanner.textContent = "当前筛选下暂无候选 3D 模型（可拖入 1~4 个 .fbx / .glb 并排对比）";
      loadingBanner.classList.remove("hidden");
      return;
    }
    if (!active) return;
    initThree();
    quadScenes.forEach((qs) => clearGroup(qs.userData.root));
    loadingBanner.textContent = `正在同步加载 ${top4.length} 个候选 3D 网格进行 2×2 对比…`;
    loadingBanner.classList.remove("hidden");
    const mySeq = ++loadSeq;

    try {
      const objs = await Promise.all(top4.map((c) => fetchNormalizedObject(c)));
      if (mySeq !== loadSeq) return;
      objs.forEach((obj, idx) => {
        quadScenes[idx].userData.root.add(obj);
      });
      applyYawRotation();
      applyWireframe();
      loadingBanner.classList.add("hidden");
    } catch (err) {
      if (mySeq !== loadSeq) return;
      loadingBanner.classList.add("hidden");
      errorBanner.textContent = `四宫格加载出错：${err.message || err}`;
      errorBanner.classList.remove("hidden");
    }
  }

  async function refreshActiveViewport() {
    if (!active) return;
    if (viewMode === "quad") {
      quadOverlay.classList.remove("hidden");
      previewDrawer.classList.add("hidden");
      await loadQuadMeshes();
    } else {
      quadOverlay.classList.add("hidden");
      const target = getFilteredCandidates().find((c) => c.slot === currentSlot) || getFilteredCandidates()[0] || null;
      await loadSingleMesh(target);
    }
  }

  function setViewMode(nextMode, focusCand = null) {
    viewMode = nextMode === "quad" ? "quad" : "single";
    visual.hidden = viewMode === "quad" || wireframeMode !== "off";
    modeSingleBtn?.classList.toggle("active", viewMode === "single");
    modeQuadBtn?.classList.toggle("active", viewMode === "quad");
    if (focusCand) currentSlot = focusCand.slot;
    if (focusCand || viewMode === "quad") step = "compare";
    showGuide();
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
    const headTxt = sel.head ? `<code>${sel.head}</code>` : "<span style='color:var(--err)'>未定稿</span>";
    const bodyTxt = sel.body ? `<code>${sel.body}</code>` : "<span style='color:var(--err)'>未定稿</span>";
    selectedSummary.innerHTML = `<div>头部定稿：${headTxt}</div><div>身体定稿：${bodyTxt}</div><div>当前候选总数：${candidates.length} 个</div>`;
  }

  function renderFilmstrip() {
    filmstrip.innerHTML = "";
    const filtered = getFilteredCandidates();
    if (!filtered.length) {
      const empty = document.createElement("div");
      empty.className = "hint-text";
      empty.style.margin = "auto 8px";
      empty.textContent = "该分类下暂无候选模型，可在右栏拖入或点击生成。";
      filmstrip.appendChild(empty);
      return;
    }
    filtered.forEach((cand) => {
      const card = document.createElement("div");
      card.className = `cand-card ${cand.slot === currentSlot ? "active" : ""}`;
      if (cand.preview_url) {
        const img = document.createElement("img");
        img.className = "cand-card-thumb";
        img.src = cand.preview_url;
        img.alt = cand.slot;
        card.appendChild(img);
      } else {
        const ph = document.createElement("div");
        ph.className = "cand-card-thumb";
        ph.style.display = "flex";
        ph.style.alignItems = "center";
        ph.style.justifyContent = "center";
        ph.style.fontSize = "11px";
        ph.textContent = cand.ext.toUpperCase();
        card.appendChild(ph);
      }
      const meta = document.createElement("div");
      meta.className = "cand-card-meta";
      const title = document.createElement("div");
      title.className = "cand-card-title";
      title.textContent = cand.slot;
      const sub = document.createElement("div");
      sub.className = "cand-card-sub";
      sub.textContent = `${cand.role} · ${(cand.bytes / (1024 * 1024)).toFixed(1)} MB`;
      meta.appendChild(title);
      meta.appendChild(sub);
      if (cand.selected) {
        const pill = document.createElement("span");
        pill.className = "status-pill approved";
        pill.style.alignSelf = "flex-start";
        pill.textContent = "当前采用";
        meta.appendChild(pill);
      }
      const delBtn = document.createElement("button");
      delBtn.type = "button";
      delBtn.className = "cand-card-del";
      delBtn.textContent = "✕";
      delBtn.title = `删除 ${cand.slot}`;
      delBtn.addEventListener("click", (ev) => {
        ev.stopPropagation();
        deleteCandidateSlot(cand.slot);
      });

      card.appendChild(meta);
      card.appendChild(delBtn);
      card.addEventListener("click", () => {
        step = "compare";
        if (viewMode === "quad") {
          setViewMode("single", cand);
        } else {
          loadSingleMesh(cand);
        }
      });
      filmstrip.appendChild(card);
    });
  }

  function renderActiveProviderBanner() {
    if (!activeProviderInfo) return;
    const pstatus = projectData?.provider_status || {};
    const selectedKey = providerSelect.value;
    const info = pstatus[selectedKey];
    if (!info) {
      activeProviderInfo.textContent = "请在设置中心配置对应通道的密钥文件。";
      return;
    }
    if (info.builtin) {
      activeProviderInfo.innerHTML = `<span class="status-pill approved">免密钥</span> 无需 API Key`;
      return;
    }
    if (info.configured) {
      const src = info.resolved_path ? `${info.source_detail}` : `ENV ${info.source_detail}`;
      activeProviderInfo.innerHTML = `<span class="status-pill approved">已就绪</span> <code>${src}</code>`;
      return;
    }
    activeProviderInfo.innerHTML = `<span class="status-pill ${info.file_exists === false ? "needs_fix" : "pending"}">未就绪</span> 请先设置密钥`;
  }

  function populateApiModels(provider) {
    if (!apiModelSelect) return;
    const items = MODELS_BY_3D_PROVIDER[provider] || MODELS_BY_3D_PROVIDER.tripo_cn;
    apiModelSelect.innerHTML = "";
    items.forEach(([val, label]) => {
      const opt = document.createElement("option");
      opt.value = val;
      opt.textContent = label;
      apiModelSelect.appendChild(opt);
    });
  }

  function syncProviderModeUi() {
    const prov = providerSelect.value;
    const isApi = API_PROVIDERS.has(prov);
    webPanel?.classList.toggle("hidden", isApi);
    apiPanel?.classList.toggle("hidden", !isApi);
    tokenhubUrlsField?.classList.toggle("hidden", prov !== "tokenhub");

    if (tripoWebLink) {
      const isGlobal = prov === "tripo_web_global";
      tripoWebLink.href = isGlobal ? "https://studio.tripo3d.ai" : "https://studio.tripo3d.com";
      tripoWebLink.textContent = isGlobal ? "打开 Tripo 国际站 ↗" : "打开 Tripo 国内站 ↗";
    }
    if (isApi) {
      populateApiModels(prov);
    }
    renderActiveProviderBanner();
  }

  function renderProviders() {
    const defProv =
      projectData?.project?.default_provider || projectData?.settings_defaults?.model_provider || "tripo_web_cn";
    if (Array.from(providerSelect.options).some((o) => o.value === defProv)) {
      providerSelect.value = defProv;
    }
    syncProviderModeUi();
  }

  providerSelect.addEventListener("change", () => {
    syncProviderModeUi();
    changeRole(roleSelect.value);
  });
  openSettingsBtn?.addEventListener("click", () => openSettings?.());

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
    roleFilter = nextRole || "all";
    if (getFilteredCandidates().length) step = "compare";
    showGuide();
    filterBtns.forEach((b) => b.classList.toggle("active", b.dataset.role === roleFilter));
    renderFilmstrip();
    refreshActiveViewport();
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
    camera.position.set(0, 1.05, 2.9);
    controls.target.set(0, 0.8, 0);
    controls.update();
  });
  togglePreviewBtn.addEventListener("click", () => {
    if (!previewDrawerImg.src) return;
    previewDrawer.classList.toggle("hidden");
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

  function buildGeneratePayload(confirmed) {
    const prov = providerSelect.value;
    const urlsRaw = (tokenhubUrlsInput?.value || "")
      .split(/\r?\n/)
      .map((s) => s.trim())
      .filter(Boolean);
    const seedRaw = seedInput?.value?.trim();
    return {
      expected_revision: getRevision(),
      provider: prov,
      role: roleSelect?.value || "head",
      model: apiModelSelect?.value || undefined,
      quad: Boolean(quadCheck?.checked ?? true),
      face_limit: Number(faceLimitInput?.value || 25000),
      texture: Boolean(textureCheck?.checked ?? true),
      pbr: Boolean(textureCheck?.checked ?? true),
      model_seed: seedRaw ? Number(seedRaw) : null,
      public_urls: prov === "tokenhub" ? urlsRaw : [],
      confirmed,
    };
  }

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
        if (dlKeys.length) {
          step = "compare";
          currentSlot = dlKeys[0];
          roleFilter = "all";
          filterBtns.forEach(b => b.classList.toggle("active", b.dataset.role === roleFilter));
        }
        renderSelectedSummary();
        renderFilmstrip();
        updateAdoptBtn();
        await refreshActiveViewport();
        if (turn !== pollVersion) return;
        selectStatus.textContent = `3D 候选生成并自动入库：${dlKeys.join(", ") || "已同步"} (rev ${out.revision})`;
        selectStatus.className = "save-status ok";
        if (generateBtn) generateBtn.disabled = false;
        onMutated(out.revision, false);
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

  agentBundleBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    if (API_PROVIDERS.has(providerSelect.value)) return;
    const serial = ++request;
    agentBundleBtn.disabled = true;
    agentOutput.classList.remove("hidden");
    agentOutput.textContent = "正在组装 Agent / Tripo 网页端多候选任务包…";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/candidates/generate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildGeneratePayload(true)),
      });
      const out = await res.json();
      if (serial !== request) return;
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      agentOutput.textContent = out.agent_instruction || "";
      copyAgentBtn?.classList.remove("hidden");
      selectStatus.textContent = "已生成网页端多候选任务包，可点击「一键复制指令」交给 Agent 或对照操作。";
      selectStatus.className = "save-status ok";
    } catch (err) {
      if (serial !== request) return;
      agentOutput.textContent = `生成任务包失败：${err.message || err}`;
      copyAgentBtn?.classList.add("hidden");
    } finally {
      agentBundleBtn.disabled = false;
    }
  });

  copyAgentBtn?.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(agentOutput?.textContent || "");
      selectStatus.textContent = "已复制 Agent 浏览器任务包到剪贴板！";
      selectStatus.className = "save-status ok";
    } catch {
      selectStatus.textContent = "请直接选中文本框内容手动复制。";
    }
  });

  dryRunBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    const serial = ++request;
    dryRunBtn.disabled = true;
    dryRunOutput.classList.remove("hidden");
    dryRunOutput.textContent = "正在校验 3D 候选生成参数 (Safe Dry-Run)…";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/candidates/generate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildGeneratePayload(false)),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      if (serial !== request) return;
      dryRunOutput.textContent = `# 预检通过（未发起计费请求）\n# 目标槽位: ${out.target_slot} | 凭据就绪: ${out.provider_configured ? "YES" : "NO"}\n# 输入视图: ${(out.source_slots || []).join(", ")}\n# ${out.provider} · ${out.model} · rev ${out.revision} · ${out.estimated_tasks} 个任务\n\n${JSON.stringify(out.params, null, 2)}`;
    } catch (err) {
      if (serial !== request) return;
      dryRunOutput.textContent = `参数预检出错：${err.message || err}`;
    } finally {
      dryRunBtn.disabled = false;
    }
  });

  generateBtn?.addEventListener("click", async () => {
    if (!projectId || !API_PROVIDERS.has(providerSelect.value)) return;
    stopPolling();
    generateBtn.disabled = true;
    selectStatus.textContent = "正在上传四视图并提交云端 3D 候选生成任务…";
    selectStatus.className = "save-status";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/candidates/generate`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildGeneratePayload(true)),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      if (out.job && projectData?.project?.jobs) {
        projectData.project.jobs[out.job.job_id] = out.job;
        renderJobs();
      }
      onMutated(out.revision, false);
      const jobId = out.job?.job_id;
      selectStatus.textContent = `任务已提交 (${out.target_slot} · ${jobId})，正在等待出模并自动下载…`;
      pollTimer = setTimeout(() => pollCandidateJob(jobId), 3000);
    } catch (err) {
      selectStatus.textContent = `提交失败：${err.message || err}`;
      selectStatus.className = "save-status err";
      generateBtn.disabled = false;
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
        if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
        candidates = out.candidates || candidates;
        if (out.imported?.[0]?.slot) importedSlots.push(out.imported[0].slot);
        onMutated(out.revision, false);
      } catch (err) {
        selectStatus.textContent = `导入 ${m.name} 失败：${err.message || err}`;
        selectStatus.className = "save-status err";
        return;
      }
    }

    renderSelectedSummary();
    selectStatus.textContent = `已批量导入 ${importedSlots.length} 个${role === "head" ? "头部" : "身体"}候选：${importedSlots.join(", ")}`;
    selectStatus.className = "save-status ok";

    step = "compare";
    currentSlot = importedSlots[0] || currentSlot;
    roleFilter = role;
    filterBtns.forEach((b) => b.classList.toggle("active", b.dataset.role === roleFilter));
    renderFilmstrip();

    const roleCount = candidates.filter((c) => c.role === role).length;
    setViewMode(roleCount >= 2 ? "quad" : "single");
  }

  batchInput?.addEventListener("change", async () => {
    await handleBatchFiles(batchInput.files);
    batchInput.value = "";
  });

  apiLocalInput?.addEventListener("change", async () => {
    await handleBatchFiles(apiLocalInput.files);
    apiLocalInput.value = "";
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
    selectStatus.textContent = "正在更新默认 3D 通道…";
    selectStatus.className = "save-status";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/provider`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: getRevision(),
          provider: providerSelect.value,
        }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      projectData.project.default_provider = out.default_provider;
      selectStatus.textContent = `默认生成通道已保存为 ${out.default_provider} (rev ${out.revision})`;
      selectStatus.className = "save-status ok";
      onMutated(out.revision, false);
    } catch (err) {
      selectStatus.textContent = `保存失败：${err.message || err}`;
      selectStatus.className = "save-status err";
    } finally {
      saveProviderBtn.disabled = false;
    }
  });

  return {
    loadProjectData(data) {
      stopPolling();
      projectData = data;
      projectId = data.project.id;
      candidates = data.candidates || [];
      step = progress().step;
      roleSelect.value = progress().role;
      request++;
      roleFilter = "all";
      filterBtns.forEach(b => b.classList.toggle("active", b.dataset.role === roleFilter));
      viewMode = "single";
      visual.hidden = wireframeMode !== "off";
      modeSingleBtn.classList.add("active");
      modeQuadBtn.classList.remove("active");
      const vpYaw = Number(data.view_prefs?.model_yaw_deg ?? -90);
      modelYawDeg = [-90, 0, 90, 180].includes(vpYaw) ? vpYaw : -90;
      if (yawSelect) yawSelect.value = String(modelYawDeg);
      applyYawRotation();
      meshCache.clear();
      selectStatus.textContent = "";
      dryRunOutput?.classList.add("hidden");
      agentOutput?.classList.add("hidden");
      copyAgentBtn?.classList.add("hidden");
      if (generateBtn) generateBtn.disabled = false;
      renderSelectedSummary();
      renderProviders();
      renderJobs();
      const initial = candidates.find(c => c.role === roleSelect.value && (step === "next" ? c.selected : !c.selected))
        || candidates.find(c => c.selected) || candidates[0] || null;
      currentSlot = initial?.slot || null;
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
