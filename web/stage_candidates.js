// SPDX-License-Identifier: Apache-2.0
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { FBXLoader } from "three/addons/loaders/FBXLoader.js";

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
  const center = new THREE.Vector3();
  box.getSize(size);
  box.getCenter(center);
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

export function createCandidatesController({ getRevision, onMutated }) {
  const stageContainer = document.getElementById("candStageContainer");
  const loadingBanner = document.getElementById("candLoadingBanner");
  const errorBanner = document.getElementById("candErrorBanner");
  const filmstrip = document.getElementById("candFilmstrip");
  const filterBtns = Array.from(document.querySelectorAll(".cand-filter-btn"));
  const wireframeToggle = document.getElementById("candWireframeToggle");
  const resetCamBtn = document.getElementById("candResetCamBtn");
  const togglePreviewBtn = document.getElementById("candTogglePreviewBtn");
  const previewDrawer = document.getElementById("candPreviewDrawer");
  const previewDrawerImg = document.getElementById("candPreviewDrawerImg");

  const selectedSummary = document.getElementById("candSelectedSummary");
  const adoptBtn = document.getElementById("candAdoptBtn");
  const uploadSlotInput = document.getElementById("candUploadSlotInput");
  const uploadInput = document.getElementById("candUploadInput");
  const selectStatus = document.getElementById("candSelectStatus");

  const providerStatusList = document.getElementById("candProviderStatusList");
  const providerSelect = document.getElementById("candProviderSelect");
  const saveProviderBtn = document.getElementById("candSaveProviderBtn");

  const jobStageSelect = document.getElementById("candJobStage");
  const jobModelInput = document.getElementById("candJobModel");
  const jobParamsInput = document.getElementById("candJobParams");
  const dryRunBtn = document.getElementById("candDryRunBtn");
  const dryRunOutput = document.getElementById("candDryRunOutput");
  const jobsTable = document.getElementById("candJobsTable");

  let renderer = null;
  let scene = null;
  let camera = null;
  let controls = null;
  let modelRoot = null;
  let rafId = null;
  let active = false;

  const gltfLoader = new GLTFLoader();
  const fbxLoader = new FBXLoader();

  let projectId = null;
  let projectData = null;
  let candidates = [];
  let roleFilter = "all";
  let currentSlot = null;
  let loadedSlot = null;
  let loadSeq = 0;

  function initThree() {
    if (renderer) return;
    renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    stageContainer.appendChild(renderer.domElement);

    scene = new THREE.Scene();
    scene.background = new THREE.Color(0xf1f3f9);

    camera = new THREE.PerspectiveCamera(34, 1, 0.05, 40);
    camera.position.set(0, 1.05, 2.9);

    controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.target.set(0, 0.8, 0);

    scene.add(new THREE.AmbientLight(0xffffff, 1.55));
    const dir = new THREE.DirectionalLight(0xffffff, 1.1);
    dir.position.set(2.2, 3.2, 3.0);
    scene.add(dir);

    const grid = new THREE.GridHelper(3.0, 12, 0xcfd5e6, 0xe4e8f2);
    scene.add(grid);

    modelRoot = new THREE.Group();
    scene.add(modelRoot);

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

  function clearModel() {
    if (!modelRoot) return;
    while (modelRoot.children.length > 0) {
      modelRoot.remove(modelRoot.children[0]);
    }
  }

  function applyWireframe() {
    if (!modelRoot) return;
    const wf = wireframeToggle.checked;
    modelRoot.traverse((obj) => {
      if (!obj.isMesh) return;
      const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
      mats.forEach((m) => {
        if (m) m.wireframe = wf;
      });
    });
  }

  async function loadCandidateMesh(cand) {
    currentSlot = cand?.slot || null;
    renderFilmstrip();
    updateAdoptBtn();
    errorBanner.classList.add("hidden");

    if (!cand) {
      loadingBanner.textContent = "当前角色暂无候选 3D 文件，请先生成或上传 .fbx / .glb";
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
    clearModel();
    loadingBanner.textContent = `正在加载 ${cand.filename} (${(cand.bytes / (1024 * 1024)).toFixed(2)} MB)…`;
    loadingBanner.classList.remove("hidden");
    const mySeq = ++loadSeq;

    try {
      const url = `${cand.url}?t=${Date.now()}`;
      let obj;
      if (cand.ext === ".fbx") {
        obj = await new Promise((resolve, reject) => fbxLoader.load(url, resolve, undefined, reject));
      } else {
        const gltf = await new Promise((resolve, reject) => gltfLoader.load(url, resolve, undefined, reject));
        obj = gltf.scene;
      }
      if (mySeq !== loadSeq) return;
      fitObjectNormalized(obj);
      modelRoot.add(obj);
      loadedSlot = cand.slot;
      applyWireframe();
      loadingBanner.classList.add("hidden");
    } catch (err) {
      if (mySeq !== loadSeq) return;
      loadingBanner.classList.add("hidden");
      errorBanner.textContent = `加载 3D 候选失败：${err.message || err}`;
      errorBanner.classList.remove("hidden");
    }
  }

  function updateAdoptBtn() {
    const cand = candidates.find((c) => c.slot === currentSlot);
    if (!cand) {
      adoptBtn.disabled = true;
      adoptBtn.textContent = "采纳当前预览候选为定稿";
      return;
    }
    const roleLabel = cand.role === "head" ? "头部 (head)" : cand.role === "body" ? "身体 (body)" : "通用";
    adoptBtn.disabled = cand.selected;
    adoptBtn.textContent = cand.selected
      ? `已选为当前 ${roleLabel} 定稿`
      : `采纳 ${cand.slot} 为 ${roleLabel} 定稿`;
  }

  function renderSelectedSummary() {
    const sel = projectData?.project?.selected || {};
    const headTxt = sel.head ? `<code>${sel.head}</code>` : "<span style='color:#c93b3b'>未定稿</span>";
    const bodyTxt = sel.body ? `<code>${sel.body}</code>` : "<span style='color:#c93b3b'>未定稿</span>";
    selectedSummary.innerHTML = `<div>头部定稿：${headTxt}</div><div>身体定稿：${bodyTxt}</div><div>当前候选总数：${candidates.length} 个</div>`;
  }

  function renderFilmstrip() {
    filmstrip.innerHTML = "";
    const filtered = candidates.filter((c) => roleFilter === "all" || c.role === roleFilter);
    if (!filtered.length) {
      const empty = document.createElement("div");
      empty.className = "hint-text";
      empty.style.margin = "auto 8px";
      empty.textContent = "该分类下暂无候选模型。";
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
      card.appendChild(meta);
      card.addEventListener("click", () => loadCandidateMesh(cand));
      filmstrip.appendChild(card);
    });
  }

  function renderProviders() {
    const pstatus = projectData?.provider_status || {};
    providerStatusList.innerHTML = "";
    Object.entries(pstatus).forEach(([key, info]) => {
      const row = document.createElement("div");
      row.className = "provider-row";
      const left = document.createElement("span");
      left.textContent = info.label || key;
      const badge = document.createElement("span");
      badge.className = `status-pill ${info.configured ? "approved" : "pending"}`;
      badge.textContent = info.configured ? "已配置" : "未配置";
      row.appendChild(left);
      row.appendChild(badge);
      providerStatusList.appendChild(row);
    });
    const defProv = projectData?.project?.default_provider || "tokenhub";
    if (Array.from(providerSelect.options).some((o) => o.value === defProv)) {
      providerSelect.value = defProv;
    }
  }

  function renderJobs() {
    const jobs = projectData?.project?.jobs || {};
    const entries = Object.values(jobs);
    jobsTable.innerHTML = "";
    if (!entries.length) {
      const empty = document.createElement("div");
      empty.className = "hint-text";
      empty.style.margin = "4px 0 0";
      empty.textContent = "当前项目暂无云端任务提交记录。";
      jobsTable.appendChild(empty);
      return;
    }
    entries
      .slice(-8)
      .reverse()
      .forEach((j) => {
        const row = document.createElement("div");
        row.className = "job-row";
        row.innerHTML = `<span><strong>${j.stage || "-"}</strong> · ${j.provider || "-"}</span><span class="badge">${j.status || "submitted"}</span>`;
        jobsTable.appendChild(row);
      });
  }

  filterBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      roleFilter = btn.dataset.role || "all";
      filterBtns.forEach((b) => b.classList.toggle("active", b === btn));
      renderFilmstrip();
    });
  });

  wireframeToggle.addEventListener("change", applyWireframe);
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

  adoptBtn.addEventListener("click", async () => {
    const cand = candidates.find((c) => c.slot === currentSlot);
    if (!cand || !projectId) return;
    const role = cand.role === "other" ? "head" : cand.role;
    adoptBtn.disabled = true;
    selectStatus.textContent = `正在保存选定结果 ${role} = ${cand.slot}…`;
    selectStatus.className = "save-status";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/candidates/select`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: getRevision(),
          selections: { [role]: cand.slot },
        }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      candidates = out.candidates || candidates;
      projectData.project.selected = out.selected;
      renderSelectedSummary();
      renderFilmstrip();
      updateAdoptBtn();
      selectStatus.textContent = `已将 ${cand.slot} 设为 ${role} 定稿 (rev ${out.revision})`;
      selectStatus.className = "save-status ok";
      onMutated(out.revision, false);
    } catch (err) {
      selectStatus.textContent = `选定失败：${err.message || err}`;
      selectStatus.className = "save-status err";
    } finally {
      updateAdoptBtn();
    }
  });

  uploadInput.addEventListener("change", async () => {
    const file = uploadInput.files?.[0];
    uploadInput.value = "";
    if (!file || !projectId) return;
    const slot = uploadSlotInput.value.trim() || `candidate_${Date.now()}`;
    selectStatus.textContent = `正在上传模型 ${file.name}…`;
    selectStatus.className = "save-status";
    try {
      const b64 = await readFileAsBase64(file);
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/assets/upload`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: getRevision(),
          slot,
          filename: file.name,
          content_base64: b64,
        }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      candidates = out.candidates || candidates;
      renderSelectedSummary();
      const inserted = candidates.find((c) => c.slot === slot);
      await loadCandidateMesh(inserted || candidates[0]);
      selectStatus.textContent = `已上传 ${file.name} -> ${slot} (rev ${out.revision})`;
      selectStatus.className = "save-status ok";
      onMutated(out.revision, false);
    } catch (err) {
      selectStatus.textContent = `上传失败：${err.message || err}`;
      selectStatus.className = "save-status err";
    }
  });

  saveProviderBtn.addEventListener("click", async () => {
    if (!projectId) return;
    saveProviderBtn.disabled = true;
    selectStatus.textContent = "正在更新默认 API 提供商…";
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

  dryRunBtn.addEventListener("click", async () => {
    if (!projectId) return;
    dryRunBtn.disabled = true;
    dryRunOutput.classList.remove("hidden");
    dryRunOutput.textContent = "正在校验参数 (Safe Dry-Run)…";
    try {
      const parsedParams = JSON.parse(jobParamsInput.value || "{}");
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/jobs/submit`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          stage: jobStageSelect.value,
          provider: providerSelect.value,
          model: jobModelInput.value.trim(),
          params: parsedParams,
          confirmed: false,
        }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      dryRunOutput.textContent = `# 安全预检成功（未调用远端 API / 未扣费）\n# 凭据就绪: ${out.provider_configured ? "YES" : "NO"}\n${out.cli_command}\n\n${JSON.stringify(out.params, null, 2)}`;
    } catch (err) {
      dryRunOutput.textContent = `参数预检出错：${err.message || err}`;
    } finally {
      dryRunBtn.disabled = false;
    }
  });

  return {
    loadProjectData(data) {
      projectData = data;
      projectId = data.project.id;
      candidates = data.candidates || [];
      selectStatus.textContent = "";
      dryRunOutput.classList.add("hidden");
      renderSelectedSummary();
      renderProviders();
      renderJobs();
      const initial = candidates.find((c) => c.selected) || candidates[0] || null;
      currentSlot = initial?.slot || null;
      loadedSlot = null;
      renderFilmstrip();
      updateAdoptBtn();
      if (active) {
        loadCandidateMesh(initial);
      }
    },
    setActive(nextActive) {
      active = Boolean(nextActive);
      if (active) {
        initThree();
        resizeRenderer();
        if (!rafId) animate();
        const cand = candidates.find((c) => c.slot === currentSlot) || candidates[0] || null;
        if (cand && cand.slot !== loadedSlot) {
          loadCandidateMesh(cand);
        }
      } else if (rafId) {
        cancelAnimationFrame(rafId);
        rafId = null;
      }
    },
  };
}
