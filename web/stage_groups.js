// SPDX-License-Identifier: Apache-2.0
import * as THREE from "three";
import { OrbitControls } from "three/addons/controls/OrbitControls.js";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";

const PALETTE = [
  0x5b5fe0, 0xec4899, 0x10b981, 0xf59e0b, 0x06b6d4, 0x8b5cf6,
  0xf97316, 0x84cc16, 0x3b82f6, 0xef4444, 0x14b8a6, 0xa855f7,
];

function colorForKey(key, indexMap) {
  if (!key) return 0x9aa3b2;
  if (!indexMap.has(key)) {
    indexMap.set(key, PALETTE[indexMap.size % PALETTE.length]);
  }
  return indexMap.get(key);
}

function normalizePartKey(prefix, rawName) {
  if (rawName.startsWith("head__") || rawName.startsWith("body__")) {
    return rawName;
  }
  return `${prefix}__${rawName}`;
}

export function createGroupsController({ getRevision, onMutated }) {
  const stageContainer = document.getElementById("grpStageContainer");
  const loadingBanner = document.getElementById("grpLoadingBanner");
  const errorBanner = document.getElementById("grpErrorBanner");

  const modelSelect = document.getElementById("grpModelSelect");
  const colorModeSelect = document.getElementById("grpColorMode");
  const isolateToggle = document.getElementById("grpIsolateToggle");

  const countsSummary = document.getElementById("grpCountsSummary");
  const saveBtn = document.getElementById("grpSaveBtn");
  const saveStatus = document.getElementById("grpSaveStatus");

  const activePartEmpty = document.getElementById("grpActivePartEmpty");
  const activePartBox = document.getElementById("grpActivePartBox");
  const activePartName = document.getElementById("grpActivePartName");
  const activePartMeta = document.getElementById("grpActivePartMeta");
  const partTexSelect = document.getElementById("grpPartTexSelect");
  const partPhySelect = document.getElementById("grpPartPhySelect");

  const searchInput = document.getElementById("grpSearchInput");
  const groupFilterSelect = document.getElementById("grpGroupFilterSelect");
  const partList = document.getElementById("grpPartList");

  let renderer = null;
  let scene = null;
  let camera = null;
  let controls = null;
  let headRoot = null;
  let bodyRoot = null;
  let rafId = null;
  let active = false;
  let glbLoadedForProject = null;
  let loadSeq = 0;

  const gltfLoader = new GLTFLoader();
  const raycaster = new THREE.Raycaster();
  const pointerDownPos = new THREE.Vector2();

  let projectId = null;
  let projectFiles = {};
  let rawGroups = { texture_groups: {}, physics_groups: {} };
  let partMap = new Map(); // partKey -> { key, source, mesh, texGroup, phyGroup }
  let selectedPartKey = null;

  function initThree() {
    if (renderer) return;
    renderer = new THREE.WebGLRenderer({ antialias: true });
    renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    stageContainer.appendChild(renderer.domElement);

    scene = new THREE.Scene();
    scene.background = new THREE.Color(0xf1f3f9);

    camera = new THREE.PerspectiveCamera(34, 1, 0.05, 40);
    camera.position.set(0, 0.88, 2.9);

    controls = new OrbitControls(camera, renderer.domElement);
    controls.enableDamping = true;
    controls.target.set(0, 0.78, 0);

    scene.add(new THREE.AmbientLight(0xffffff, 1.5));
    const dir = new THREE.DirectionalLight(0xffffff, 1.0);
    dir.position.set(2.0, 3.5, 3.0);
    scene.add(dir);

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
      if (dist > 5) return;
      pickMeshAtEvent(ev);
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
    const first = hits.find((h) => h.object?.isMesh && h.object.userData?.partKey);
    if (first) {
      selectPart(first.object.userData.partKey, true);
    }
  }

  function getGroupKeys(dim) {
    const src = dim === "texture" ? rawGroups.texture_groups || {} : rawGroups.physics_groups || {};
    const keys = new Set(Object.keys(src));
    partMap.forEach((rec) => {
      const k = dim === "texture" ? rec.texGroup : rec.phyGroup;
      if (k) keys.add(k);
    });
    return Array.from(keys);
  }

  function rebuildPartMapFromGroups() {
    partMap.clear();
    const texByPart = new Map();
    const phyByPart = new Map();

    Object.entries(rawGroups.texture_groups || {}).forEach(([gname, gmeta]) => {
      (gmeta?.parts || []).forEach((p) => texByPart.set(p, gname));
    });
    Object.entries(rawGroups.physics_groups || {}).forEach(([gname, gmeta]) => {
      (gmeta?.parts || []).forEach((p) => phyByPart.set(p, gname));
    });

    const allKeys = new Set([...texByPart.keys(), ...phyByPart.keys()]);
    Array.from(allKeys)
      .sort()
      .forEach((key) => {
        partMap.set(key, {
          key,
          source: key.startsWith("head__") ? "head" : key.startsWith("body__") ? "body" : "other",
          mesh: null,
          texGroup: texByPart.get(key) || "unassigned",
          phyGroup: phyByPart.get(key) || "rigid",
        });
      });
  }

  function populateDropdowns() {
    const texKeys = getGroupKeys("texture");
    const phyKeys = getGroupKeys("physics");
    if (!texKeys.length) texKeys.push("hair", "head", "upper_body", "lower_body", "accessories");
    if (!phyKeys.length) phyKeys.push("rigid", "hair_front", "hair_side", "hair_back", "skirt", "ribbon");

    partTexSelect.innerHTML = "";
    texKeys.forEach((k) => {
      const opt = document.createElement("option");
      opt.value = k;
      opt.textContent = k;
      partTexSelect.appendChild(opt);
    });

    partPhySelect.innerHTML = "";
    phyKeys.forEach((k) => {
      const opt = document.createElement("option");
      opt.value = k;
      opt.textContent = k;
      partPhySelect.appendChild(opt);
    });

    const prevFilter = groupFilterSelect.value;
    groupFilterSelect.innerHTML = `<option value="all">全部分组</option>`;
    texKeys.forEach((k) => {
      const opt = document.createElement("option");
      opt.value = `tex:${k}`;
      opt.textContent = `纹理组: ${k}`;
      groupFilterSelect.appendChild(opt);
    });
    phyKeys.forEach((k) => {
      const opt = document.createElement("option");
      opt.value = `phy:${k}`;
      opt.textContent = `物理组: ${k}`;
      groupFilterSelect.appendChild(opt);
    });
    if (Array.from(groupFilterSelect.options).some((o) => o.value === prevFilter)) {
      groupFilterSelect.value = prevFilter;
    }
  }

  function updateSummary() {
    const texCnt = Object.keys(rawGroups.texture_groups || {}).length;
    const phyCnt = Object.keys(rawGroups.physics_groups || {}).length;
    countsSummary.innerHTML = `<div>已载入零件总数：<strong>${partMap.size}</strong></div><div>纹理组 (texture_groups)：<strong>${texCnt}</strong> 组 · 物理组 (physics_groups)：<strong>${phyCnt}</strong> 组</div>`;
  }

  function applyMeshColors() {
    const mode = colorModeSelect.value;
    const isolate = isolateToggle.checked;
    const activeRec = selectedPartKey ? partMap.get(selectedPartKey) : null;
    const idxMap = new Map();

    partMap.forEach((rec) => {
      if (!rec.mesh) return;
      const isSelected = rec.key === selectedPartKey;
      const groupKey = mode === "texture" ? rec.texGroup : mode === "physics" ? rec.phyGroup : rec.key;
      const hex = colorForKey(groupKey, idxMap);

      let dimOut = false;
      if (isolate && activeRec) {
        if (mode === "physics") dimOut = rec.phyGroup !== activeRec.phyGroup;
        else if (mode === "texture") dimOut = rec.texGroup !== activeRec.texGroup;
        else dimOut = !isSelected;
      }

      const mat = rec.mesh.material;
      if (mat && mat.isMaterial) {
        mat.color.setHex(hex);
        mat.emissive.setHex(isSelected ? 0xffffff : 0x000000);
        mat.emissiveIntensity = isSelected ? 0.35 : 0.0;
        mat.transparent = dimOut;
        mat.opacity = dimOut ? 0.14 : 1.0;
        mat.needsUpdate = true;
      }
    });
  }

  function selectPart(partKey, scrollList = false) {
    selectedPartKey = partKey;
    const rec = partMap.get(partKey);
    if (!rec) {
      activePartEmpty.classList.remove("hidden");
      activePartBox.classList.add("hidden");
    } else {
      activePartEmpty.classList.add("hidden");
      activePartBox.classList.remove("hidden");
      activePartName.textContent = rec.key;
      activePartMeta.textContent = rec.source === "head" ? "头部组件" : rec.source === "body" ? "身体组件" : "其他";
      partTexSelect.value = rec.texGroup;
      partPhySelect.value = rec.phyGroup;
    }
    applyMeshColors();
    renderPartList(scrollList);
  }

  function renderPartList(scrollActive = false) {
    const q = searchInput.value.trim().toLowerCase();
    const gf = groupFilterSelect.value;
    partList.innerHTML = "";
    const recs = Array.from(partMap.values()).filter((rec) => {
      if (q && !rec.key.toLowerCase().includes(q)) return false;
      if (gf.startsWith("tex:") && rec.texGroup !== gf.slice(4)) return false;
      if (gf.startsWith("phy:") && rec.phyGroup !== gf.slice(4)) return false;
      return true;
    });

    recs.forEach((rec) => {
      const row = document.createElement("div");
      row.className = `grp-part-row ${rec.key === selectedPartKey ? "active" : ""}`;
      const nameEl = document.createElement("span");
      nameEl.textContent = rec.key;
      nameEl.style.overflow = "hidden";
      nameEl.style.textOverflow = "ellipsis";
      const chips = document.createElement("div");
      chips.className = "grp-chips";
      chips.innerHTML = `<span class="grp-chip">${rec.texGroup}</span><span class="grp-chip">${rec.phyGroup}</span>`;
      row.appendChild(nameEl);
      row.appendChild(chips);
      row.addEventListener("click", () => selectPart(rec.key, false));
      partList.appendChild(row);
      if (scrollActive && rec.key === selectedPartKey) {
        row.scrollIntoView({ block: "nearest" });
      }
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
    sceneObj.traverse((obj) => {
      if (!obj.isMesh) return;
      const key = normalizePartKey(prefix, obj.name || `part_${obj.id}`);
      obj.userData.partKey = key;
      obj.material = new THREE.MeshStandardMaterial({ color: 0x9aa3b2, roughness: 0.65, metalness: 0.05 });
      if (!partMap.has(key)) {
        partMap.set(key, {
          key,
          source: prefix,
          mesh: obj,
          texGroup: "unassigned",
          phyGroup: "rigid",
        });
      } else {
        partMap.get(key).mesh = obj;
      }
    });
  }

  async function ensureGlbsLoaded() {
    if (!active || !projectId || glbLoadedForProject === projectId) return;
    const headUrl = projectFiles.parts_head_glb;
    const bodyUrl = projectFiles.parts_body_glb;
    if (!headUrl && !bodyUrl) {
      loadingBanner.textContent = "未找到 parts_head_segmented.glb 或 parts_body_segmented.glb（仅展示 groups.json 列表）";
      loadingBanner.classList.remove("hidden");
      glbLoadedForProject = projectId;
      return;
    }

    initThree();
    while (headRoot.children.length) headRoot.remove(headRoot.children[0]);
    while (bodyRoot.children.length) bodyRoot.remove(bodyRoot.children[0]);
    errorBanner.classList.add("hidden");
    loadingBanner.textContent = "正在加载 Tripo 分件 GLB…";
    loadingBanner.classList.remove("hidden");
    const mySeq = ++loadSeq;

    try {
      const tasks = [
        headUrl ? new Promise((res, rej) => gltfLoader.load(`${headUrl}?t=${Date.now()}`, res, undefined, rej)) : Promise.resolve(null),
        bodyUrl ? new Promise((res, rej) => gltfLoader.load(`${bodyUrl}?t=${Date.now()}`, res, undefined, rej)) : Promise.resolve(null),
      ];
      const [hGltf, bGltf] = await Promise.all(tasks);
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

      glbLoadedForProject = projectId;
      loadingBanner.classList.add("hidden");
      populateDropdowns();
      updateSummary();
      applyMeshColors();
      renderPartList();
      if (!selectedPartKey && partMap.size) {
        selectPart(partMap.keys().next().value, false);
      }
    } catch (err) {
      if (mySeq !== loadSeq) return;
      loadingBanner.classList.add("hidden");
      errorBanner.textContent = `分件 GLB 加载失败：${err.message || err}`;
      errorBanner.classList.remove("hidden");
    }
  }

  modelSelect.addEventListener("change", () => {
    const v = modelSelect.value;
    if (headRoot) headRoot.visible = v === "both" || v === "head";
    if (bodyRoot) bodyRoot.visible = v === "both" || v === "body";
  });
  colorModeSelect.addEventListener("change", applyMeshColors);
  isolateToggle.addEventListener("change", applyMeshColors);
  searchInput.addEventListener("input", () => renderPartList(false));
  groupFilterSelect.addEventListener("change", () => renderPartList(false));

  partTexSelect.addEventListener("change", () => {
    const rec = partMap.get(selectedPartKey);
    if (!rec) return;
    rec.texGroup = partTexSelect.value;
    applyMeshColors();
    renderPartList(false);
  });

  partPhySelect.addEventListener("change", () => {
    const rec = partMap.get(selectedPartKey);
    if (!rec) return;
    rec.phyGroup = partPhySelect.value;
    applyMeshColors();
    renderPartList(false);
  });

  saveBtn.addEventListener("click", async () => {
    if (!projectId) return;
    saveBtn.disabled = true;
    saveStatus.textContent = "正在保存分组配置到 parts/groups.json…";
    saveStatus.className = "save-status";

    const nextTex = {};
    Object.entries(rawGroups.texture_groups || {}).forEach(([k, meta]) => {
      nextTex[k] = { ...(meta || {}), parts: [], part_count: 0 };
    });
    const nextPhy = {};
    Object.entries(rawGroups.physics_groups || {}).forEach(([k, meta]) => {
      nextPhy[k] = { ...(meta || {}), parts: [], part_count: 0 };
    });

    partMap.forEach((rec) => {
      if (!nextTex[rec.texGroup]) nextTex[rec.texGroup] = { parts: [], part_count: 0 };
      nextTex[rec.texGroup].parts.push(rec.key);
      nextTex[rec.texGroup].part_count = nextTex[rec.texGroup].parts.length;

      if (!nextPhy[rec.phyGroup]) nextPhy[rec.phyGroup] = { parts: [], part_count: 0 };
      nextPhy[rec.phyGroup].parts.push(rec.key);
      nextPhy[rec.phyGroup].part_count = nextPhy[rec.phyGroup].parts.length;
    });

    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/groups`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: getRevision(),
          texture_groups: nextTex,
          physics_groups: nextPhy,
        }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      rawGroups = out.groups;
      updateSummary();
      saveStatus.textContent = `已成功保存到 parts/groups.json (rev ${out.revision})`;
      saveStatus.className = "save-status ok";
      onMutated(out.revision, false);
    } catch (err) {
      saveStatus.textContent = `保存失败：${err.message || err}`;
      saveStatus.className = "save-status err";
    } finally {
      saveBtn.disabled = false;
    }
  });

  return {
    loadProjectData(data) {
      projectId = data.project.id;
      projectFiles = data.files || {};
      rawGroups = data.groups || { texture_groups: {}, physics_groups: {} };
      glbLoadedForProject = null;
      selectedPartKey = null;
      saveStatus.textContent = "";
      rebuildPartMapFromGroups();
      populateDropdowns();
      updateSummary();
      renderPartList();
      if (partMap.size) {
        selectPart(partMap.keys().next().value, false);
      } else {
        activePartEmpty.classList.remove("hidden");
        activePartBox.classList.add("hidden");
      }
      if (active) {
        ensureGlbsLoaded();
      }
    },
    setActive(nextActive) {
      active = Boolean(nextActive);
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
