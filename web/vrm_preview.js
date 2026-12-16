// SPDX-License-Identifier: Apache-2.0
import { createSkirtInspection } from "./skirt_weights.js";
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
    motionButtons,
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
    vrmRelDownloadVrm: relDownloadVrm,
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
  let latestStage56 = null;
  let vrmaMixer = null;
  let vrmaAction = null;
  let activeProjectId = null;
  let activeProjectRevision = null;
  let hipsRestY = 0;
  let activeMotion = "walk";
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
  scene.background = new THREE.Color(0xe5e7ef);

  const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.NoToneMapping;
  container.appendChild(renderer.domElement);
  const skirtInspection = createSkirtInspection(renderer, els.getProject);
  const gaze = createGazePanel(document.getElementById("gazePanel"), renderer.domElement);

  try {
    const pmrem = new THREE.PMREMGenerator(renderer);
    scene.environment = pmrem.fromScene(new RoomEnvironment(), 0.04).texture;
    scene.environmentIntensity = 0.72;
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

  // Neutral lighting tuned so VRMC_materials_mtoon shading renders cleanly
  scene.add(new THREE.HemisphereLight(0xffffff, 0xcfd4e3, 0.95));
  const keyLight = new THREE.DirectionalLight(0xffffff, 1.35);
  keyLight.position.set(1.2, 2.4, 3.0);
  scene.add(keyLight);
  const rimLight = new THREE.DirectionalLight(0xffffff, 0.35);
  rimLight.position.set(-1.2, 1.6, -2.5);
  scene.add(rimLight);

  const grid = new THREE.GridHelper(3.4, 34, 0xb8bed0, 0xd4d8e4);
  grid.position.y = 0.0;
  scene.add(grid);

  const vrmRoot = new THREE.Group();
  scene.add(vrmRoot);

  const helperRoot = new THREE.Group();
  helperRoot.visible = false;
  scene.add(helperRoot);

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
      hips.position.y = hipsRestY;
    }
  }

  function setRot(name, rx, ry, rz) {
    const n = getBone(name);
    if (n) n.rotation.set(rx, ry, rz);
  }

  function applyProceduralMotion(t) {
    if (!currentVrm?.humanoid) return;
    resetAllHumanoidBones();

    const hips = getBone("hips");

    if (activeMotion === "tpose") {
      return;
    }

    if (activeMotion === "idle") {
      const breath = Math.sin(t * 2.1);
      setRot("leftUpperArm", 0.06, -0.20, -0.96);
      setRot("rightUpperArm", 0.06, 0.20, 0.96);
      setRot("leftLowerArm", 0.62, -0.18, -0.04);
      setRot("rightLowerArm", 0.62, 0.18, 0.04);
      setRot("chest", breath * 0.025, 0.0, 0.0);
      setRot("head", breath * 0.015, Math.sin(t * 0.9) * 0.05, 0.0);
      return;
    }

    if (activeMotion === "walk") {
      const phase = t * 4.4;
      const s = Math.sin(phase);
      const c = Math.cos(phase);
      // Left leg forward (-rx), Right leg backward (+rx)
      const lThigh = -0.36 * s;
      const rThigh = 0.36 * s;
      const lKnee = Math.max(0, c) * 0.58 + 0.06;
      const rKnee = Math.max(0, -c) * 0.58 + 0.06;

      setRot("leftUpperLeg", lThigh, 0.0, 0.02);
      setRot("rightUpperLeg", rThigh, 0.0, -0.02);
      setRot("leftLowerLeg", lKnee, 0.0, 0.0);
      setRot("rightLowerLeg", rKnee, 0.0, 0.0);
      setRot("leftFoot", -lThigh * 0.35 - lKnee * 0.25, 0.0, 0.0);
      setRot("rightFoot", -rThigh * 0.35 - rKnee * 0.25, 0.0, 0.0);

      // Keep bare UpperArm gentle (ry=+-0.22) and carry sleeve back-sweep roll on LowerArm
      setRot("leftUpperArm", 0.08 + 0.24 * s, -0.22, -0.94);
      setRot("rightUpperArm", 0.08 - 0.24 * s, 0.22, 0.94);
      setRot("leftLowerArm", 0.72, -0.20 - Math.max(0, -s) * 0.20, -0.04);
      setRot("rightLowerArm", 0.72, 0.20 + Math.max(0, s) * 0.20, 0.04);

      // Hips bob + counter torso twist
      if (hips) {
        hips.position.y = hipsRestY + Math.abs(c) * 0.024 - 0.012;
      }
      setRot("hips", 0.02, 0.07 * s, 0.03 * s);
      setRot("spine", 0.03, -0.06 * s, -0.02 * s);
      setRot("chest", 0.02, -0.04 * s, 0.0);
      setRot("head", -0.02, 0.03 * s, 0.0);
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
      // Bring forearms forward (-ry on left, +ry on right) and supinate palms (+rx) toward camera
      setRot("leftUpperArm", 0.15, -0.30, -0.95);
      setRot("rightUpperArm", 0.15, 0.30, 0.95);
      setRot("leftLowerArm", 0.0, -0.55, 0.10);
      setRot("rightLowerArm", 0.0, 0.55, -0.10);
      setRot("leftHand", 0.75, 0.0, 0.0);
      setRot("rightHand", 0.75, 0.0, 0.0);

      // Smooth Open-Palm <-> Full-Fist cycle
      const fist = Math.pow(0.5 - 0.5 * Math.cos(t * 2.2), 1.25);
      const curlAngles = [1.35, 1.50, 1.15];

      ["Index", "Middle", "Ring", "Little"].forEach((finger) => {
        ["Proximal", "Intermediate", "Distal"].forEach((seg, sIdx) => {
          const ang = fist * curlAngles[sIdx];
          setRot(`left${finger}${seg}`, 0.0, 0.0, -ang);
          setRot(`right${finger}${seg}`, 0.0, 0.0, ang);
        });
      });

      // Sweep thumb across (+X) and toward (-Z) over curled index & middle fingers
      setRot("leftThumbMetacarpal", 0.58 * fist, 0.72 * fist, -0.20 * fist);
      setRot("leftThumbProximal", 0.25 * fist, 0.48 * fist, -0.32 * fist);
      setRot("leftThumbDistal", 0.15 * fist, 0.38 * fist, -0.42 * fist);
      setRot("rightThumbMetacarpal", 0.58 * fist, -0.72 * fist, 0.20 * fist);
      setRot("rightThumbProximal", 0.25 * fist, -0.48 * fist, 0.32 * fist);
      setRot("rightThumbDistal", 0.15 * fist, -0.38 * fist, 0.42 * fist);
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
        hips.position.y = hipsRestY + yOff;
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
    if (preset === "front") {
      camera.position.set(rootOffset.x, 0.90, rootOffset.z + 2.75);
      orbit.target.set(rootOffset.x, 0.80, rootOffset.z);
      orbit.update();
      return;
    }
    if (preset === "back") {
      camera.position.set(rootOffset.x, 0.90, rootOffset.z - 2.75);
      orbit.target.set(rootOffset.x, 0.80, rootOffset.z);
      orbit.update();
      return;
    }
    if (preset === "side") {
      camera.position.set(rootOffset.x + 2.65, 0.90, rootOffset.z + 0.25);
      orbit.target.set(rootOffset.x, 0.80, rootOffset.z);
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
    gaze.load(null);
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

  function syncReleaseUi(data) {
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
    if (relThumbPreview) {
      if (files.release_thumbnail) {
        relThumbPreview.src = `${files.release_thumbnail}?t=${ts}`;
        relThumbPreview.classList.remove("hidden");
      } else {
        relThumbPreview.classList.add("hidden");
      }
    }
  }

  async function loadProjectData(data, forceReload = false) {
    showError("");
    if (data?.project?.id) {
      activeProjectId = data.project.id;
    }
    if (data?.project?.revision !== undefined) {
      activeProjectRevision = data.project.revision;
    }
    if (data?.stage56_vrm) {
      latestStage56 = data.stage56_vrm;
    }
    syncReleaseUi(data);

    const vrmUrl = data?.files?.vrm_preview;
    skirtInspection.setSource(vrmUrl);
    if (!vrmUrl) {
      disposeCurrentVrm();
      metaSummary.textContent = "尚未生成预览 VRM，请先在第 5 页「绑骨物理」完成装配导出。";
      if (downloadLink) downloadLink.classList.add("hidden");
      loadingBanner.textContent =
        viewMode === "expressions"
          ? "尚未生成 VRM 预览：请先在第 5 页完成绑骨物理装配后再进入第 6 页制作表情。"
          : viewMode === "vrm"
          ? "尚未生成 VRM 预览：请先完成第 5 页绑骨物理后即可总检并发布。"
          : "尚未生成预览 VRM：请在右侧 ① 选「Agent 任务包」或「Tripo 绑骨 + 本地装配」生成！";
      loadingBanner.classList.remove("hidden");
      return;
    }

    if (downloadLink) {
      downloadLink.href = `${vrmUrl}?t=${Date.now()}`;
      downloadLink.download = data.files.vrm_filename || "avatar_preview.vrm";
      downloadLink.classList.remove("hidden");
    }

    if (!forceReload && currentVrmUrl === vrmUrl && currentVrm) {
      loadingBanner.classList.add("hidden");
      return;
    }

    loadingBanner.classList.remove("hidden");
    try {
      let springsMeta = null;
      if (data?.files?.springs_json) {
        try {
          const sr = await fetch(`${data.files.springs_json}?t=${Date.now()}`);
          if (sr.ok) springsMeta = await sr.json();
        } catch (_ignored) {
          springsMeta = null;
        }
      }

      const nextHelperRoot = new THREE.Group();
      const loader = new GLTFLoader();
      loader.register((parser) => new VRMLoaderPlugin(parser, { helperRoot: nextHelperRoot }));

      const gltf = await new Promise((resolve, reject) => {
        loader.load(`${vrmUrl}?t=${Date.now()}`, resolve, undefined, reject);
      });

      const vrm = gltf.userData.vrm;
      if (!vrm) {
        throw new Error("未能从文件解析出 VRM 1.0 数据");
      }

      VRMUtils.removeUnnecessaryVertices(gltf.scene);
      VRMUtils.combineSkeletons(gltf.scene);
      VRMUtils.rotateVRM0(vrm);

      vrm.scene.traverse((obj) => {
        obj.frustumCulled = false;
      });

      disposeCurrentVrm();
      currentVrm = vrm;
      gaze.load(vrm, gltf.parser.json.extensions?.VRMC_vrm?.lookAt);
      currentVrmUrl = vrmUrl;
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
      hipsRestY = hipsNode ? hipsNode.position.y : 0;

      // Reset pose & spring state cleanly on first frame
      animTime = 0;
      applyProceduralMotion(0);
      applyExpressions(0);
      vrm.update(0);
      vrm.springBoneManager?.reset();

      const meta = vrm.meta || {};
      const boneCount = Object.keys(vrm.humanoid?.humanBones || {}).length;
      const mgrSprings = vrm.springBoneManager?.springs;
      const springCount =
        mgrSprings?.size ?? mgrSprings?.length ?? springsMeta?.springs?.length ?? 0;
      const colliderCount = springsMeta?.colliders?.length ?? "--";
      const exprMap = vrm.expressionManager?.expressionMap || {};
      const exprCount = Object.entries(exprMap).filter(([k, expr]) => {
        if (!expr) return false;
        const binds = expr._binds || expr.binds;
        if (Array.isArray(binds)) return binds.length > 0;
        if (typeof binds?.size === "number") return binds.size > 0;
        return !["neutral", "lookUp", "lookDown", "lookLeft", "lookRight"].includes(k);
      }).length;

      const chk = latestStage56?.vrm_check || {};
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
      const shownMtoon = chk.mtoon_material_count ?? mtoonMatCount;
      const totalMats = chk.material_count ?? totalMatSet.size;
      const shownPbr = Math.max(0, totalMats - shownMtoon);

      metaSummary.innerHTML =
        `<div><strong>名称：</strong>${meta.name || data.project?.name || "VRM Avatar"}</div>` +
        `<div><strong>规范：</strong>VRM ${meta.metaVersion || "1.0"} · ` +
        `<strong>人形骨：</strong>${boneCount} · ` +
        `<strong>表情：</strong>${exprCount}</div>` +
        `<div><strong>物理链：</strong>${springCount} · ` +
        `<strong>碰撞体：</strong>${colliderCount} · ` +
        `<strong>MToon：</strong>${shownMtoon} · ` +
        `<strong>PBR：</strong>${shownPbr}</div>`;

      focusCamera(viewMode === "expressions" ? "head" : "front");
    } catch (err) {
      showError(`VRM 加载失败：${err.message || err}`);
    } finally {
      loadingBanner.classList.add("hidden");
    }
  }

  // Bind UI controls
  motionButtons.forEach((btn) => {
    btn.addEventListener("click", () => {
      stopExternalVrma();
      if (vrmaStatus) vrmaStatus.textContent = "正在使用内置动作检验";
      activeMotion = btn.dataset.motion || "walk";
      motionButtons.forEach((b) => b.classList.toggle("active", b === btn));
      animTime = 0;
      applyProceduralMotion(0);
    });
  });

  clearVrmaBtn?.addEventListener("click", () => {
    stopExternalVrma();
    if (vrmaStatus) vrmaStatus.textContent = "已切回内置动作";
    animTime = 0;
    applyProceduralMotion(0);
  });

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
      motionButtons.forEach((b) => b.classList.remove("active"));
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
    pauseBtn.textContent = paused ? "继续动作" : "暂停动作（方便静态拖拽）";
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

    exportReleaseBtn.disabled = true;
    if (exportStatus) {
      exportStatus.textContent = "正在渲染 512×512 头像缩略图并打包正式 VRM + Blend + ZIP…";
      exportStatus.className = "save-status";
    }

    try {
      const payload = {
        expected_revision: activeProjectRevision,
        ...metaForm,
      };

      const res = await fetch(`/api/projects/${encodeURIComponent(activeProjectId)}/export-release`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const out = await res.json();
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

      const chk = out.release_check || {};
      if (exportStatus) {
        exportStatus.textContent =
          `正式发布导出成功（rev ${out.revision} · 表情 ${chk.bound_expression_count ?? 13} · ` +
          `物理 ${chk.spring_count ?? 20} · MToon ${chk.mtoon_material_count ?? "--"}）！`;
        exportStatus.className = "save-status ok";
      }
    } catch (err) {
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

    const dt = Math.min(clock.getDelta(), 0.05);
    if (currentVrm) {
      if (vrmaMixer) {
        if (!paused) {
          vrmaMixer.update(dt * animSpeed);
        }
      } else {
        if (!paused) {
          animTime += dt * animSpeed;
        }
        applyProceduralMotion(animTime);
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
    viewMode = nextMode === "expressions" || nextMode === "vrm" ? nextMode : "rig";
    document.getElementById("skInspect").hidden = viewMode !== "rig";
    rigPanel?.classList.toggle("hidden", viewMode !== "rig");
    exprPanel?.classList.toggle("hidden", viewMode !== "expressions");
    releasePanel?.classList.toggle("hidden", viewMode !== "vrm");
    bodyCamGroup?.classList.toggle("hidden", viewMode === "expressions");
    faceCamGroup?.classList.toggle("hidden", viewMode !== "expressions");

    const defaultFocus = viewMode === "expressions" ? "head" : "front";
    cameraButtons.forEach((b) => b.classList.toggle("active", b.dataset.focus === defaultFocus));
    if (currentVrm) {
      focusCamera(defaultFocus);
    } else {
      loadingBanner.textContent =
        viewMode === "expressions"
          ? "尚未生成 VRM 预览：请先在第 5 页完成绑骨物理装配后再进入第 6 页制作表情。"
          : viewMode === "vrm"
          ? "尚未生成 VRM 预览：请先完成第 5 页绑骨物理后即可总检并发布。"
          : "尚未生成预览 VRM：请在右侧 ① 选「Agent 任务包」或「Tripo 绑骨 + 本地装配」生成！";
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
    setActive,
    setMode,
    loadProjectData,
    focusCamera,
    saveReleaseMetaDraft,
  };
}
