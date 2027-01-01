// SPDX-License-Identifier: Apache-2.0
import { studioOrder } from "./approvals.js";
import { issued, reviewOptions } from "./agent_review.js";

import { approvableSlots, createFlow, referenceProgress, roleName } from "./flow_guide.js";

const SLOT_LABELS = {
  concept_three_view: "全身三视图参考",
  head_front: "头部正视图",
  head_left: "头部左视图",
  head_back: "头部背视图",
  head_right: "头部右视图",
  body_front: "身体正视图",
  body_left: "身体左视图",
  body_back: "身体背视图",
  body_right: "身体右视图",
};

const STATUS_LABELS = {
  approved: "已通过",
  needs_fix: "需修图",
  pending: "待审校",
};

const ALL_SLOTS = [
  "concept_three_view",
  "head_front",
  "head_left",
  "head_back",
  "head_right",
  "body_front",
  "body_left",
  "body_back",
  "body_right",
];

const MODELS_BY_PROVIDER = {
  tripo_cn: [
    ["seedream_v5", "seedream_v5 (强一致性)"],
    ["banana_pro", "banana_pro (精绘)"],
    ["banana2", "banana2 (快速)"],
    ["chat_image_2.5_sunburst", "chat_image_2.5_sunburst"],
    ["chat_image_2.5_flare", "chat_image_2.5_flare"],
    ["chat_image_2", "chat_image_2"],
  ],
  tripo_global: [
    ["seedream_v5", "seedream_v5 (强一致性)"],
    ["banana_pro", "banana_pro (精绘)"],
    ["banana2", "banana2 (快速)"],
    ["chat_image_2.5_sunburst", "chat_image_2.5_sunburst"],
    ["chat_image_2.5_flare", "chat_image_2.5_flare"],
    ["chat_image_2", "chat_image_2"],
  ],
  gemini: [
    ["gemini-2.5-flash-image", "gemini-2.5-flash-image (标准快图)"],
    ["gemini-3-pro-image-preview", "gemini-3-pro-image-preview (高精细节)"],
  ],
  openai: [
    ["gpt-image-2.6-sunburst", "GPT Image 2.6 Sunburst"],
    ["gpt-image-2.6-flare", "GPT Image 2.6 Flare"],
    ["gpt-image-2.5-sunburst", "GPT Image 2.5 Sunburst"],
    ["gpt-image-2.5-flare", "GPT Image 2.5 Flare"],
    ["gpt-image-2", "GPT Image 2"],
    ["gpt-image-1.5", "GPT Image 1.5"],
    ["gpt-image-1", "GPT Image 1"],
    ["gpt-image-1-mini", "GPT Image 1 Mini"],
  ],
  manual_web: [["agent-workflow", "Agent / 手动指令生成（免 API 计费）"]],
};

const SINGLE_IMAGE_PROVIDERS = { gemini: "Gemini", openai: "OpenAI GPT Image" };

const DEFAULT_SLOT_PROMPTS = {
  concept_three_view:
    "Full-body character turnaround with front, side and back views on pure #FFFFFF white. Match the intended style, scale and pose. Keep asymmetric details on the character's correct side.",
  head_front:
    "Orthographic front view of the head and hair only. Preserve the reference style, silhouette, eye colors and accessories. Neutral closed mouth, no neck, shoulders or clothing. Pure #FFFFFF white background.",
  head_left:
    "90-degree orthographic LEFT profile of the head and hair only, facing LEFT (character's own left side toward camera). Match the designed jawline, hair silhouette and visible accessories. No neck, shoulders or clothing. Pure #FFFFFF white background.",
  head_back:
    "Orthographic back view of the head and hair only. Preserve the silhouette, colors and rear details. No neck, shoulders or clothing. Pure #FFFFFF white background.",
  head_right:
    "90-degree orthographic RIGHT profile of the head and hair only, facing RIGHT (character's own right side toward camera). Match the designed jawline, hair silhouette and visible accessories. No neck, shoulders or clothing. Pure #FFFFFF white background.",
  body_front:
    "Orthographic front view of the complete headless body. Match the agreed modeling pose, proportions, outfit and accessories. Clean flat neck cut, no hair, clear limb separation. Pure #FFFFFF white background.",
  body_left:
    "90-degree orthographic LEFT profile of the complete headless body, facing LEFT (character's own left side toward camera). Project the same arm pose as the front and back. Match proportions, outfit and visible accessories. Clean flat neck cut, no hair. Pure #FFFFFF white background.",
  body_back:
    "Orthographic back view of the complete headless body. Match the front pose and proportions. Preserve rear details, attachment points and limb separation. Clean flat neck cut, no hair. Pure #FFFFFF white background.",
  body_right:
    "90-degree orthographic RIGHT profile of the complete headless body, facing RIGHT (character's own right side toward camera). Project the same arm pose as the front and back. Match proportions, outfit and visible accessories. Clean flat neck cut, no hair. Pure #FFFFFF white background.",
};

function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("读取本地文件失败"));
    reader.readAsDataURL(file);
  });
}

export function createRefsController({ navigate, getRevision, onMutated, openSettings }) {
  const refsGrid = document.getElementById("refsGrid");
  const summaryPill = document.getElementById("refsSummaryPill");
  const activeProviderText = document.getElementById("refsActiveProviderText");
  const openSettingsBtn = document.getElementById("refsOpenSettingsBtn");
  const progressSummary = document.getElementById("refProgressSummary");
  const activeSlotLabel = document.getElementById("refActiveSlotLabel");
  const slotStatusSelect = document.getElementById("refSlotStatusSelect");
  const slotNoteInput = document.getElementById("refSlotNoteInput");
  const mirrorBtn = document.getElementById("refMirrorBtn");
  const uploadInput = document.getElementById("refUploadInput");
  const openGenModalBtn = document.getElementById("refOpenGenModalBtn");
  const approveAll = document.getElementById("refApproveAll");
  const saveReviewBtn = document.getElementById("refSaveReviewBtn");
  const saveStatus = document.getElementById("refSaveStatus");

  const activeDefectsSection = document.getElementById("refActiveDefectsSection");
  const defectSeverity = document.getElementById("refDefectSeverity");
  const defectText = document.getElementById("refDefectText");
  const addDefectBtn = document.getElementById("refAddDefectBtn");
  const activeDefectList = document.getElementById("refActiveDefectList");
  const otherDefectsWrap = document.getElementById("refOtherDefectsWrap");
  const otherDefectsToggle = document.getElementById("refOtherDefectsToggle");
  const otherDefectsList = document.getElementById("refOtherDefectsList");

  // Character Profile Extraction UI
  const profileDetails = document.getElementById("refProfileDetails");
  const profileStatusBadge = document.getElementById("refProfileStatusBadge");
  const extractProfileBtn = document.getElementById("refExtractProfileBtn");
  const reloadProfileBtn = document.getElementById("refReloadProfileBtn");
  const clearProfileBtn = document.getElementById("refClearProfileBtn");
  const profileAgentBox = document.getElementById("refProfileAgentBox");
  const copyProfileAgentBtn = document.getElementById("refCopyProfileAgentBtn");
  const closeProfileAgentBtn = document.getElementById("refCloseProfileAgentBtn");
  const profileAgentOutput = document.getElementById("refProfileAgentOutput");
  const profileSummaryInput = document.getElementById("refProfileSummaryInput");
  const profileHeadInput = document.getElementById("refProfileHeadInput");
  const profileBodyInput = document.getElementById("refProfileBodyInput");
  const profileStyleInput = document.getElementById("refProfileStyleInput");
  const profileGroupHintsInput = document.getElementById("refProfileGroupHintsInput");
  const saveProfileBtn = document.getElementById("refSaveProfileBtn");
  const profileStatus = document.getElementById("refProfileStatus");

  const lightbox = document.getElementById("refLightbox");
  const lightboxTitle = document.getElementById("refLightboxTitle");
  const lightboxImg = document.getElementById("refLightboxImg");
  const lightboxCloseBtn = document.getElementById("refLightboxCloseBtn");

  // Modal UI elements
  const genModal = document.getElementById("refGenModal");
  const genModalTitle = document.getElementById("refGenModalTitle");
  const genModalCloseBtn = document.getElementById("refGenModalCloseBtn");
  const genCancelBtn = document.getElementById("refGenCancelBtn");
  const genShortcutBanner = document.getElementById("refGenShortcutBanner");
  const genShortcutText = document.getElementById("refGenShortcutText");
  const genShortcutBtn = document.getElementById("refGenShortcutBtn");
  const genProviderSelect = document.getElementById("refGenProviderSelect");
  const genModeSelect = document.getElementById("refGenModeSelect");
  const openaiModelInput = document.getElementById("refGenOpenaiModel");
  const openaiModels = document.getElementById("refGenOpenaiModels");
  for (const [id, label] of MODELS_BY_PROVIDER.openai) {
    openaiModels.appendChild(new Option(label, id));
  }
  openaiModelInput.value = MODELS_BY_PROVIDER.openai[0][0];
  const genModelSelect = document.getElementById("refGenModelSelect");
  const genTargetSelect = document.getElementById("refGenTargetSelect");
  const genSourceField = document.getElementById("refGenSourceField");
  const genSourceSelect = document.getElementById("refGenSourceSelect");
  const genPromptField = document.getElementById("refGenPromptField");
  const genResetPromptBtn = document.getElementById("refGenResetPromptBtn");
  const genInjectDefectsBtn = document.getElementById("refGenInjectDefectsBtn");
  const genPromptInput = document.getElementById("refGenPromptInput");
  const genDryRunBtn = document.getElementById("refGenDryRunBtn");
  const genSubmitBtn = document.getElementById("refGenSubmitBtn");
  const genCopyBtn = document.getElementById("refGenCopyBtn");
  const genStatus = document.getElementById("refGenStatus");
  const genPreviewOutput = document.getElementById("refGenPreviewOutput");

  const filterBtns = Array.from(document.querySelectorAll(".ref-filter-btn"));

  let projectId = null;
  const artStatus = document.getElementById("expressionArtStatus");
  document.getElementById("copyExpressionArt")?.addEventListener("click", async () => {
    if (!projectId) return;
    const id = projectId, revision = getRevision();
    const task = [
      `第一阶段 · 表情设定图 · ${id} · rev ${revision}`,
      "按 .agents/skills/character-multiview-refs/SKILL.md 和 docs/expression-art.md，先用 expression-art status 查现有目标。",
      "以我确认的正面头图为准，用宿主内置生图或我给的原图，先补自然闭眼、闭眼张口大笑，再补生气、难过、惊讶、放松四格。",
      "原图交给我判断结构和选图，别代审、修图、重画或代为确认。保留已确认格，禁止外发和付费。",
    ].join("\n");
    try {
      await navigator.clipboard.writeText(task);
      if (id === projectId) artStatus.textContent = "已复制，发给 Agent 后在对话里选图。";
    } catch {
      if (id === projectId) artStatus.textContent = task;
    }
  });
  let images = [];
  let reviewState = { slots: {}, defects: [], updated_at: null };
  let savedPrompts = {};
  let characterProfile = {};
  let activeFilter = "all";
  let selectedSlot = null;
  let cacheBust = Date.now();
  let providerStatusMap = {};
  let settingsDefaults = {};
  let pollTimer = null;
  let otherDefectsExpanded = false;
  let shortcutConfig = null;
  let promptSaveTimer = null;

  openSettingsBtn?.addEventListener("click", () => openSettings?.());

  function stopPolling() {
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function hasImage(slot) {
    return Boolean(images.find((i) => i.slot === slot)?.url);
  }

  function slotGroup(slot) {
    if (slot === "concept_three_view") return "three_view";
    if (slot.startsWith("head_")) return "head";
    if (slot.startsWith("body_")) return "body";
    return "other";
  }

  function ensureSlotReview(slot) {
    if (!reviewState.slots[slot]) {
      reviewState.slots[slot] = { status: "pending", note: "" };
    }
    return reviewState.slots[slot];
  }

  function getUnresolvedDefects(slot) {
    return reviewState.defects.filter((d) => d.slot === slot && !d.resolved);
  }

  function persistSlotPrompt(slot, promptText) {
    if (!projectId || !slot || !ALL_SLOTS.includes(slot)) return;
    if (promptText.trim()) savedPrompts[slot] = promptText;
    else delete savedPrompts[slot];
    if (promptSaveTimer) clearTimeout(promptSaveTimer);
    promptSaveTimer = setTimeout(() => {
      fetch(`/api/projects/${encodeURIComponent(projectId)}/ref-prompts`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ slot, prompt: promptText }),
      }).catch(() => {});
    }, 350);
  }

  function renderProviderStrip() {
    if (!activeProviderText) return;
    const defImg = settingsDefaults.image_provider || "tripo_cn";
    const info = providerStatusMap[defImg];
    if (!info) {
      activeProviderText.textContent = `默认生图通道：${defImg}`;
      return;
    }
    const state = info.builtin ? "免密钥" : info.configured ? "已就绪" : "未配置密钥";
    activeProviderText.textContent = info.builtin ? "默认由 Agent 或手动制作" : `默认生图：${info.label || defImg}（${state}）`;
    openSettingsBtn.textContent = info.builtin ? "更改设置" : "设置密钥";
  }

  const draw = createFlow(document.getElementById("refsFlow"), "参考图步骤",
    { make: "制作视图", review: "逐张审图", next: "准备建模" }, visit);
  let step;
  function visit(next, image) {
    step = next;
    if (next === "review" && !image && !hasImage(selectedSlot)) {
      image = referenceProgress(images, reviewState).pending[0] || images.find(i => i.url);
    }
    if (image) {
      selectedSlot = image.slot;
      if (activeFilter !== "all" && slotGroup(selectedSlot) !== activeFilter) {
        activeFilter = "all";
        filterBtns.forEach(b => b.classList.toggle("active", b.dataset.filter === "all"));
      }
    }
    renderActiveEditor();
    renderGrid();
  }

  function visibleImages() {
    return images.filter(img => activeFilter === "all" || slotGroup(img.slot) === activeFilter);
  }

  function syncBatchButton() {
    const count = approvableSlots(visibleImages(), reviewState).length;
    approveAll.disabled = saveReviewBtn.disabled || !count;
    approveAll.textContent = `一键通过并保存 · ${count} 张`;
  }

  function updateSummary() {
    syncBatchButton();
    const { count, pending, fixes, ready, missing } = referenceProgress(images, reviewState);
    const current = SLOT_LABELS[selectedSlot] || "参考图";
    const unfinished = pending.find(i => i.slot !== selectedSlot);
    const progress = `已有 ${count} / ${images.length} 张`;
    const done = missing || !count ? [] : ["make"];
    if (count && !missing && !pending.length) done.push("review");
    summaryPill.textContent = `${progress} · 通过 ${count - pending.length} · 待修 ${fixes.length}`;
    progressSummary.textContent = step === "next"
      ? `头部和身体各用四张图。已齐备的部位：${ready.map(roleName).join("、") || "暂无"}。`
      : "单击左图切换视图，双击放大。";
    const go = ["去选 3D 候选 →", () => navigate("candidates")];
    if (step === "make") {
      openGenModalBtn.textContent = `选择生图方式 · ${current}`;
      draw(step, { progress, done, disabled: count ? [] : ["review"], title: count ? "补齐角色的不同视角" : "先准备角色参考图",
        hint: count ? "选中左侧视图后生成或上传。头部和身体分别准备正、左、背、右四个方向。"
          : "建议从全身三视图开始。可以上传手里的图，也可以打开生图设置，选择 Agent 或付费通道。",
        action: "refOpenGenModalBtn",
        more: [count && ["开始审图", () => visit("review", pending[0] || images.find(i => i.url))],
          missing && missing.slot !== selectedSlot && ["查看下一张缺图", () => visit("make", missing)],
          ["已有模型，直接导入 →", () => navigate("candidates")]] });
    } else if (step === "review") {
      openGenModalBtn.textContent = "选择生图方式";
      draw(step, { progress: `待审 ${pending.length - fixes.length} 张 · 待修 ${fixes.length} 张`, done,
        title: current, hint: "对照发型、服装和配饰。下方可标记通过或待修，保存会记录所有视图的标记与备注。",
        action: "refSaveReviewBtn", more: [
          unfinished && ["下一张待处理", () => visit("review", unfinished)],
          ["查看建模准备情况 →", () => visit("next")]] });
    } else {
      const issues = [missing && `缺 ${images.length - count} 张图`,
        pending.length > fixes.length && `${pending.length - fixes.length} 张待审`,
        fixes.length && `${fixes.length} 张待修`].filter(Boolean);
      draw(step, { progress, done, disabled: count ? [] : ["review"],
        title: ready.length === 2 ? "头部和身体四视图已齐" : "核对四视图",
        hint: (issues.length ? issues.join("，") + "。" : "已标记通过全部视图。") +
          "进入下一步不会自动保存标记或提交生成任务。已有模型可直接导入。",
        action: ready.length ? go : ["继续准备参考图", () => visit("make", missing)],
        more: [!ready.length && go, fixes.length && ["查看待修图", () => visit("review", fixes[0])]] });
    }
  }

  function openLightbox(img) {
    if (!img?.url) return;
    lightboxTitle.textContent = `${SLOT_LABELS[img.slot] || img.slot} (${img.path || img.slot})`;
    lightboxImg.src = `${img.url}?t=${cacheBust}`;
    lightbox.classList.remove("hidden");
  }

  lightboxCloseBtn.addEventListener("click", () => lightbox.classList.add("hidden"));
  lightbox.addEventListener("click", (ev) => {
    if (ev.target === lightbox) lightbox.classList.add("hidden");
  });

  function createDefectRow(d, includeSlotTag = false) {
    const row = document.createElement("div");
    row.className = `defect-item ${d.resolved ? "resolved" : ""}`;

    const left = document.createElement("label");
    left.style.display = "flex";
    left.style.gap = "7px";
    left.style.alignItems = "flex-start";
    left.style.cursor = "pointer";

    const cb = document.createElement("input");
    cb.type = "checkbox";
    cb.checked = Boolean(d.resolved);
    cb.addEventListener("change", () => {
      d.resolved = cb.checked;
      renderDefects();
    });

    const txt = document.createElement("span");
    txt.textContent = includeSlotTag
      ? `[${d.slot} · ${d.severity}] ${d.description}`
      : `[${d.severity}] ${d.description}`;
    left.appendChild(cb);
    left.appendChild(txt);

    row.appendChild(left);

    if (includeSlotTag) {
      const jump = document.createElement("button");
      jump.className = "link-mini-btn";
      jump.type = "button";
      jump.textContent = "跳转";
      jump.addEventListener("click", () => {
        visit("review", images.find(i => i.slot === d.slot));
      });
      row.appendChild(jump);
    } else {
      const del = document.createElement("button");
      del.className = "defect-del-btn";
      del.type = "button";
      del.textContent = "✕";
      del.title = "删除该条瑕疵";
      del.addEventListener("click", () => {
        const idx = reviewState.defects.indexOf(d);
        if (idx >= 0) reviewState.defects.splice(idx, 1);
        renderDefects();
      });
      row.appendChild(del);
    }
    return row;
  }

  function renderDefects() {
    syncBatchButton();
    const slotStatus = selectedSlot ? ensureSlotReview(selectedSlot).status : "pending";
    const showActive = Boolean(selectedSlot && slotStatus === "needs_fix");
    activeDefectsSection.classList.toggle("hidden", !showActive);

    activeDefectList.innerHTML = "";
    if (showActive) {
      const mine = reviewState.defects.filter((d) => d.slot === selectedSlot);
      if (!mine.length) {
        const empty = document.createElement("div");
        empty.className = "hint-text";
        empty.style.margin = "0";
        empty.textContent = "暂无当前视图的瑕疵备注，可在上方补充（AI 生图返修时可一键带入）。";
        activeDefectList.appendChild(empty);
      } else {
        mine.forEach((d) => activeDefectList.appendChild(createDefectRow(d, false)));
      }
    }

    const othersUnresolved = reviewState.defects.filter((d) => !d.resolved && d.slot !== selectedSlot);
    if (!othersUnresolved.length) {
      otherDefectsWrap.classList.add("hidden");
      otherDefectsExpanded = false;
    } else {
      otherDefectsWrap.classList.remove("hidden");
      otherDefectsToggle.textContent = `其他视图待修瑕疵 (${othersUnresolved.length}) ${otherDefectsExpanded ? "▴" : "▾"}`;
      otherDefectsList.classList.toggle("hidden", !otherDefectsExpanded);
      otherDefectsList.innerHTML = "";
      othersUnresolved.forEach((d) => otherDefectsList.appendChild(createDefectRow(d, true)));
    }
  }

  function renderActiveEditor() {
    const img = images.find((i) => i.slot === selectedSlot);
    if (!img) {
      activeSlotLabel.textContent = "未选择视图";
      slotStatusSelect.disabled = true;
      slotNoteInput.disabled = true;
      mirrorBtn.disabled = true;
      openGenModalBtn.disabled = true;
      renderDefects();
      return;
    }
    const rev = ensureSlotReview(img.slot);
    activeSlotLabel.textContent = SLOT_LABELS[img.slot] || img.slot;
    slotStatusSelect.disabled = !img.url;
    slotNoteInput.disabled = false;
    openGenModalBtn.disabled = false;
    slotStatusSelect.value = rev.status || "pending";
    slotNoteInput.value = rev.note || "";
    mirrorBtn.disabled = !img.url;
    renderDefects();
  }

  function renderGrid() {
    refsGrid.innerHTML = "";
    visibleImages().forEach((img) => {
      const st = reviewState.slots[img.slot]?.status || "pending";
      const tile = document.createElement("div");
      tile.className = `ref-card-tile ${selectedSlot === img.slot ? "selected" : ""}`;

      const thumb = document.createElement("div");
      thumb.className = `ref-card-thumb ${img.slot === "concept_three_view" ? "wide" : ""}`;
      if (img.url) {
        const imageEl = document.createElement("img");
        imageEl.src = `${img.url}?t=${cacheBust}`;
        imageEl.alt = img.slot;
        imageEl.loading = "lazy";
        thumb.appendChild(imageEl);
      } else {
        const miss = document.createElement("span");
        miss.className = "ref-card-missing";
        miss.textContent = "尚未生成或上传";
        thumb.appendChild(miss);
      }

      const foot = document.createElement("div");
      foot.className = "ref-card-foot";
      const nameSpan = document.createElement("span");
      nameSpan.className = "ref-slot-name";
      nameSpan.title = SLOT_LABELS[img.slot] || img.slot;
      nameSpan.textContent = `${SLOT_LABELS[img.slot] || img.slot}`;

      const pill = document.createElement("span");
      pill.className = `status-pill ${st}`;
      pill.textContent = STATUS_LABELS[st] || st;

      foot.appendChild(nameSpan);
      foot.appendChild(pill);
      tile.appendChild(thumb);
      tile.appendChild(foot);

      tile.addEventListener("click", () => {
        // Keep the tile mounted so the browser can still deliver a double click.
        selectedSlot = img.slot;
        if (!img.url) step = "make";
        else if (step === "next") step = "review";
        refsGrid.querySelector(".selected")?.classList.remove("selected");
        tile.classList.add("selected");
        renderActiveEditor();
        updateSummary();
      });
      tile.addEventListener("dblclick", () => openLightbox(img));
      refsGrid.appendChild(tile);
    });
    updateSummary();
  }

  // ---- Contextual AI Image Generation Modal ----

  function populateModelOptions(provider, mode) {
    const isOpenai = provider === "openai";
    document.getElementById("refGenModelLabel").htmlFor = isOpenai ? openaiModelInput.id : genModelSelect.id;
    genModelSelect.classList.toggle("hidden", isOpenai);
    openaiModelInput.classList.toggle("hidden", !isOpenai);
    if (isOpenai) return;
    genModelSelect.innerHTML = "";
    if (mode === "image_to_multiview") {
      const opt = document.createElement("option");
      opt.value = "";
      opt.textContent = provider === "manual_web" ? "Agent / 手动指令" : "Tripo Multiview 默认引擎";
      genModelSelect.appendChild(opt);
      genModelSelect.disabled = true;
      return;
    }
    const items = MODELS_BY_PROVIDER[provider] || MODELS_BY_PROVIDER.tripo_cn;
    items.forEach(([val, label]) => {
      const opt = document.createElement("option");
      opt.value = val;
      opt.textContent = label;
      genModelSelect.appendChild(opt);
    });
    genModelSelect.disabled = provider === "manual_web";
  }

  function populateSourceOptions(preferredSource) {
    genSourceSelect.innerHTML = "";
    const available = images.filter((i) => Boolean(i.url));
    const list = available.length ? available : images;
    list.forEach((img) => {
      const opt = document.createElement("option");
      opt.value = img.slot;
      opt.textContent = `${img.slot}${img.url ? "" : " (尚未上传)"}`;
      genSourceSelect.appendChild(opt);
    });
    if (preferredSource && Array.from(genSourceSelect.options).some((o) => o.value === preferredSource)) {
      genSourceSelect.value = preferredSource;
    }
  }

  function populateTargetOptions(mode, preferredTarget) {
    genTargetSelect.innerHTML = "";
    if (mode === "image_to_multiview") {
      [
        ["head", "头部四视图 (head_front/left/back/right)"],
        ["body", "身体四视图 (body_front/left/back/right)"],
      ].forEach(([val, text]) => {
        const opt = document.createElement("option");
        opt.value = val;
        opt.textContent = text;
        genTargetSelect.appendChild(opt);
      });
      genTargetSelect.value = String(preferredTarget || "").startsWith("body") ? "body" : "head";
    } else {
      ALL_SLOTS.forEach((slot) => {
        const opt = document.createElement("option");
        opt.value = slot;
        opt.textContent = `${SLOT_LABELS[slot] || slot} (${slot})`;
        genTargetSelect.appendChild(opt);
      });
      genTargetSelect.value = ALL_SLOTS.includes(preferredTarget) ? preferredTarget : selectedSlot || "head_front";
    }
  }

  function syncGenModalControls({ preferredTarget = null, preferredSource = null } = {}) {
    const provider = genProviderSelect.value;
    const mvOption = genModeSelect.querySelector('option[value="image_to_multiview"]');
    if (mvOption) {
      mvOption.disabled = Boolean(SINGLE_IMAGE_PROVIDERS[provider]);
      if (mvOption.disabled && genModeSelect.value === "image_to_multiview") {
        genModeSelect.value = "image_to_image";
      }
    }
    const mode = genModeSelect.value;
    populateModelOptions(provider, mode);
    const previousTarget = genTargetSelect.value;
    populateTargetOptions(mode, preferredTarget);
    populateSourceOptions(preferredSource);

    genSourceField.classList.toggle("hidden", mode === "text_to_image");
    const multiview = mode === "image_to_multiview";
    genPromptField.classList.toggle("hidden", multiview && provider !== "manual_web");
    genResetPromptBtn.classList.toggle("hidden", multiview);
    document.getElementById("refGenPromptLabel").textContent = multiview
      ? "四视图补充要求（可选）" : "生图 / 返修提示词（按槽位自动记忆）";
    // A single-slot default can ask for just one view. Carry only the artist's edits into a four-view brief.
    if (ALL_SLOTS.includes(previousTarget) && multiview && genPromptInput.value === computePromptForSlot(previousTarget, false)) {
      genPromptInput.value = "";
    } else if ((previousTarget === "head" || previousTarget === "body") && !multiview) {
      genPromptInput.value = computePromptForSlot(genTargetSelect.value);
    }

    const singleSlot = mode !== "image_to_multiview" ? genTargetSelect.value : null;
    const unresolved = singleSlot ? getUnresolvedDefects(singleSlot) : [];
    genInjectDefectsBtn.classList.toggle("hidden", !unresolved.length);

    if (provider === "manual_web") {
      genSubmitBtn.textContent = "生成 Agent 指令包";
      genDryRunBtn.classList.add("hidden");
    } else if (SINGLE_IMAGE_PROVIDERS[provider]) {
      genSubmitBtn.textContent = `确认调用 ${SINGLE_IMAGE_PROVIDERS[provider]} 生图`;
      genDryRunBtn.classList.remove("hidden");
    } else {
      genSubmitBtn.textContent = "确认调用 Tripo 生图";
      genDryRunBtn.classList.remove("hidden");
    }
  }

  function buildProfilePromptSuffix(slot) {
    if (!characterProfile || typeof characterProfile !== "object") return "";
    const parts = [];
    if (characterProfile.summary) parts.push(`Character summary: ${characterProfile.summary}`);
    if (slot.startsWith("head_") && characterProfile.head_features) {
      parts.push(`Key head & hair features: ${characterProfile.head_features}`);
    } else if (slot.startsWith("body_") && characterProfile.body_features) {
      parts.push(`Key body & outfit features: ${characterProfile.body_features}`);
    } else if (slot === "concept_three_view") {
      if (characterProfile.head_features) parts.push(`Head: ${characterProfile.head_features}`);
      if (characterProfile.body_features) parts.push(`Outfit: ${characterProfile.body_features}`);
    }
    if (characterProfile.style_notes) parts.push(`Style & materials: ${characterProfile.style_notes}`);
    return parts.join("\n");
  }

  function computePromptForSlot(slot, includeSaved = true) {
    if (includeSaved && savedPrompts[slot]) {
      return savedPrompts[slot];
    }
    const base = DEFAULT_SLOT_PROMPTS[slot] || "";
    const profSuffix = buildProfilePromptSuffix(slot);
    const composed = profSuffix ? `${base}\n\n[Character Profile]\n${profSuffix}` : base;
    const status = ensureSlotReview(slot).status;
    const unresolved = getUnresolvedDefects(slot);
    if (status === "needs_fix" && unresolved.length) {
      const fixList = unresolved.map((d) => d.description).join("; ");
      return `${composed}\n\nFix the following specific defects while preserving character identity and pose: ${fixList}`;
    }
    return composed;
  }

  function updateShortcutBannerForSlot(slot) {
    shortcutConfig = null;
    if (!slot) {
      genShortcutBanner.classList.add("hidden");
      return;
    }
    if ((slot === "head_front" || slot === "body_front") && hasImage(slot)) {
      const group = slot.startsWith("body") ? "body" : "head";
      const label = group === "head" ? "头部" : "身体";
      shortcutConfig = { mode: "image_to_multiview", target: group, source: slot };
      genShortcutText.textContent = `已有 ${slot}，可直接一键衍生全套${label}四视图 (Tripo Multiview)`;
      genShortcutBanner.classList.remove("hidden");
      return;
    }
    if ((slot.startsWith("head_") || slot.startsWith("body_")) && slot !== "head_front" && slot !== "body_front") {
      const group = slot.startsWith("body_") ? "body" : "head";
      const frontSlot = `${group}_front`;
      if (hasImage(frontSlot)) {
        const label = group === "head" ? "头部" : "身体";
        shortcutConfig = { mode: "image_to_multiview", target: group, source: frontSlot };
        genShortcutText.textContent = `已有 ${frontSlot}，也可以直接从正视图一键生成全套${label}四视图`;
        genShortcutBanner.classList.remove("hidden");
        return;
      }
    }
    genShortcutBanner.classList.add("hidden");
  }

  function openGenModalForSlot(slot) {
    if (!slot || !projectId) return;
    stopPolling();
    genStatus.textContent = "";
    genPreviewOutput.classList.add("hidden");
    genCopyBtn.classList.add("hidden");
    genSubmitBtn.disabled = false;

    const defImg = settingsDefaults.image_provider || "tripo_cn";
    if (Array.from(genProviderSelect.options).some((o) => o.value === defImg)) {
      genProviderSelect.value = defImg;
    }

    let mode = "image_to_image";
    let preferredSource = "concept_three_view";

    if (slot === "concept_three_view") {
      if (hasImage("concept_three_view")) {
        mode = "image_to_image";
        preferredSource = "concept_three_view";
      } else {
        mode = "text_to_image";
      }
    } else if (hasImage("concept_three_view")) {
      mode = "image_to_image";
      preferredSource = "concept_three_view";
    } else if (hasImage(slot)) {
      mode = "image_to_image";
      preferredSource = slot;
    } else {
      mode = "text_to_image";
    }

    genModeSelect.value = mode;
    genModalTitle.textContent = `✨ AI 生图 — ${SLOT_LABELS[slot] || slot} (${slot})`;
    syncGenModalControls({ preferredTarget: slot, preferredSource });
    genPromptInput.value = computePromptForSlot(slot, true);
    updateShortcutBannerForSlot(slot);
    genModal.classList.remove("hidden");
  }

  function closeGenModal() {
    genModal.classList.add("hidden");
  }

  genShortcutBtn?.addEventListener("click", () => {
    if (!shortcutConfig) return;
    if (SINGLE_IMAGE_PROVIDERS[genProviderSelect.value]) {
      genProviderSelect.value = settingsDefaults.image_provider === "tripo_global" ? "tripo_global" : "tripo_cn";
    }
    genModeSelect.value = shortcutConfig.mode;
    syncGenModalControls({
      preferredTarget: shortcutConfig.target,
      preferredSource: shortcutConfig.source,
    });
    genShortcutBanner.classList.add("hidden");
  });

  genProviderSelect?.addEventListener("change", () => {
    syncGenModalControls({
      preferredTarget: genTargetSelect.value,
      preferredSource: genSourceSelect.value,
    });
    genCopyBtn.classList.add("hidden");
  });

  genModeSelect?.addEventListener("change", () => {
    const mode = genModeSelect.value;
    const prevTarget = genTargetSelect.value;
    const target = mode === "image_to_multiview" ? (prevTarget.startsWith("body") ? "body" : "head") : selectedSlot || prevTarget;
    syncGenModalControls({ preferredTarget: target, preferredSource: genSourceSelect.value });
  });

  genTargetSelect?.addEventListener("change", () => {
    if (genModeSelect.value !== "image_to_multiview") {
      genPromptInput.value = computePromptForSlot(genTargetSelect.value, true);
      syncGenModalControls({ preferredTarget: genTargetSelect.value, preferredSource: genSourceSelect.value });
    }
  });

  genResetPromptBtn?.addEventListener("click", () => {
    const target = genTargetSelect.value;
    delete savedPrompts[target];
    genPromptInput.value = computePromptForSlot(target, false);
    persistSlotPrompt(target, "");
    genStatus.textContent = `已恢复 ${target} 的默认规范提示词`;
    genStatus.className = "save-status";
  });

  genInjectDefectsBtn?.addEventListener("click", () => {
    const target = genTargetSelect.value;
    const unresolved = getUnresolvedDefects(target);
    if (!unresolved.length) return;
    const fixText = `Fix issues: ${unresolved.map((d) => d.description).join("; ")}`;
    if (!genPromptInput.value.includes(unresolved[0].description)) {
      genPromptInput.value = `${genPromptInput.value.trim()}\n\n${fixText}`;
      persistSlotPrompt(target, genPromptInput.value);
    }
  });

  genPromptInput?.addEventListener("input", () => {
    if (genModeSelect.value !== "image_to_multiview") {
      persistSlotPrompt(genTargetSelect.value, genPromptInput.value);
    }
  });

  openGenModalBtn?.addEventListener("click", () => openGenModalForSlot(selectedSlot));
  genModalCloseBtn?.addEventListener("click", closeGenModal);
  genCancelBtn?.addEventListener("click", closeGenModal);
  genModal?.addEventListener("click", (ev) => {
    if (ev.target === genModal) closeGenModal();
  });

  function buildGeneratePayload(confirmed) {
    const mode = genModeSelect.value;
    const model = genProviderSelect.value === "openai" ? openaiModelInput.value.trim() : genModelSelect.value;
    return {
      expected_revision: getRevision(),
      provider: genProviderSelect.value,
      mode,
      model: mode === "image_to_multiview" ? "" : model,
      target_slot: genTargetSelect.value,
      source_slots: mode === "text_to_image" ? [] : [genSourceSelect.value],
      prompt: genPromptInput.value.trim(),
      confirmed,
    };
  }

  async function pollImageJob(jobId) {
    if (!projectId || !jobId) return;
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/jobs/sync`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ job_id: jobId, auto_download: true }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);

      const st = out.status || "running";
      if (st === "success") {
        stopPolling();
        images = out.reference_images || images;
        cacheBust = Date.now();
        const dlKeys = Object.keys(out.downloaded_slots || {});
        if (dlKeys.length) selectedSlot = dlKeys[0];
        renderGrid();
        renderActiveEditor();
        genStatus.textContent = `生图完成并入库：${dlKeys.join(", ") || "已同步"} (rev ${out.revision})`;
        genStatus.className = "save-status ok";
        genSubmitBtn.disabled = false;
        onMutated(out.revision, dlKeys.includes("concept_three_view"));
        return;
      }
      if (st === "failed" || st === "cancelled" || st === "unknown") {
        stopPolling();
        genStatus.textContent = `生图任务未成功 (${st})`;
        genStatus.className = "save-status err";
        genSubmitBtn.disabled = false;
        return;
      }
      genStatus.textContent = `Tripo 云端生成中：${st} (${out.progress ?? 0}%)…`;
      genStatus.className = "save-status";
      pollTimer = setTimeout(() => pollImageJob(jobId), 2500);
    } catch (err) {
      stopPolling();
      genStatus.textContent = `同步状态出错：${err.message || err}`;
      genStatus.className = "save-status err";
      genSubmitBtn.disabled = false;
    }
  }

  async function requestImageGeneration(id, payload) {
    const res = await studioOrder(`/api/projects/${encodeURIComponent(id)}/images/generate`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    const out = await res.json();
    if (!res.ok) {
      if (payload.provider === "openai" && projectId === id) {
        const revision = out.current_revision ?? out.revision;
        if (typeof revision === "number") onMutated(revision, false);
      }
      const requestId = out.client_request_id ? `（请求 ID ${out.client_request_id}）` : "";
      throw new Error(`${out.error || `HTTP ${res.status}`}${requestId}`);
    }
    return out;
  }

  genDryRunBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    genCopyBtn.classList.add("hidden");
    genPreviewOutput.classList.remove("hidden");
    genPreviewOutput.textContent = "正在预检生图参数 (Safe Dry-Run)…";
    try {
      const out = await requestImageGeneration(projectId, buildGeneratePayload(false));
      genPreviewOutput.textContent = `# 预检通过（未发送计费请求）\n# 密钥就绪: ${out.provider_configured ? "YES" : "NO"} | 目标: ${out.target_description}\n${JSON.stringify(out, null, 2)}`;
    } catch (err) {
      genPreviewOutput.textContent = `预检失败：${err.message || err}`;
    }
  });

  genCopyBtn?.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(genPreviewOutput.textContent || "");
      genStatus.textContent = "已复制 Agent 生图指令包到剪贴板！";
      genStatus.className = "save-status ok";
    } catch {
      genStatus.textContent = "请直接选中下方文本框内容手动复制。";
    }
  });

  genSubmitBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    stopPolling();
    const id = projectId;
    const prov = genProviderSelect.value;
    const payload = buildGeneratePayload(false);
    genSubmitBtn.disabled = true;
    genCopyBtn.classList.add("hidden");
    genStatus.textContent =
      prov === "manual_web"
        ? "正在生成 Agent / 手动生图指令包…"
        : prov === "openai"
          ? "正在预检 OpenAI GPT Image 生图参数…"
          : prov === "gemini"
            ? "正在调用 Gemini 生图并同步入库（请稍候）…"
            : "正在上传参考底图并向 Tripo 提交生图任务…";
    genStatus.className = "save-status";

    try {
      if (prov === "openai") {
        const preview = await requestImageGeneration(id, payload);
        if (!preview.provider_configured) throw new Error("请先在「设置」中配置 OpenAI API 密钥。");
        const summary = [
          "供应商  OpenAI GPT Image",
          `模型  ${preview.model}`,
          `接口  ${preview.endpoint}`,
          `输入版本  ${preview.project_id} rev ${preview.revision}`,
          `输出  ${preview.target_slot} · ${preview.size}`,
          `任务数  ${preview.estimated_tasks}`,
        ].join("\n");
        if (id !== projectId || genModal.classList.contains("hidden") || !window.confirm(`确认提交付费生图任务？\n\n${summary}`)) {
          genStatus.textContent = "";
          genSubmitBtn.disabled = false;
          return;
        }
        genStatus.textContent = "正在调用 OpenAI GPT Image 生图并同步入库（请稍候）…";
      }
      const out = await requestImageGeneration(id, { ...payload, ...(prov === "manual_web" ? reviewOptions("refs") : {}), confirmed: true });
      if (id !== projectId) return;

      if (out.agent_workflow) {
        genPreviewOutput.classList.remove("hidden");
        issued("refs", out);
        genPreviewOutput.textContent = out.agent_instruction || "";
        genCopyBtn.classList.remove("hidden");
        genStatus.textContent = "已生成 Agent 生图指令包，可一键复制给 Codex / Antigravity 或外部工具执行。";
        genStatus.className = "save-status ok";
        genSubmitBtn.disabled = false;
        return;
      }

      if (out.completed && out.status === "success") {
        images = out.reference_images || images;
        cacheBust = Date.now();
        const dlKeys = Object.keys(out.downloaded_slots || {});
        if (dlKeys.length) selectedSlot = dlKeys[0];
        renderGrid();
        renderActiveEditor();
        genStatus.textContent = `${SINGLE_IMAGE_PROVIDERS[prov]} 生图完成并入库：${dlKeys.join(", ")} (rev ${out.revision})`;
        genStatus.className = "save-status ok";
        genSubmitBtn.disabled = false;
        onMutated(out.revision, dlKeys.includes("concept_three_view"));
        return;
      }

      onMutated(out.revision, false);
      const jobId = out.job?.job_id;
      genStatus.textContent = `任务已提交 (${jobId})，正在等待 Tripo 出图并自动下载…`;
      pollTimer = setTimeout(() => pollImageJob(jobId), 2500);
    } catch (err) {
      genStatus.textContent = `提交失败：${err.message || err}`;
      genStatus.className = "save-status err";
      genSubmitBtn.disabled = false;
    }
  });

  // ---- Review, Defect List, Mirror & Upload Events ----

  filterBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      activeFilter = btn.dataset.filter || "all";
      if (activeFilter !== "all" && slotGroup(selectedSlot || "") !== activeFilter) {
        const first = images.find(i => slotGroup(i.slot) === activeFilter);
        if (first) visit(first.url ? "review" : "make", first);
      }
      filterBtns.forEach((b) => b.classList.toggle("active", b === btn));
      renderGrid();
    });
  });

  slotStatusSelect.addEventListener("change", () => {
    if (!selectedSlot) return;
    ensureSlotReview(selectedSlot).status = slotStatusSelect.value;
    step = "review";
    renderGrid();
    renderDefects();
  });

  slotNoteInput.addEventListener("input", () => {
    if (!selectedSlot) return;
    ensureSlotReview(selectedSlot).note = slotNoteInput.value;
  });

  addDefectBtn.addEventListener("click", () => {
    const desc = defectText.value.trim();
    if (!desc || !selectedSlot) return;
    reviewState.defects.push({
      id: `def_${Date.now()}`,
      slot: selectedSlot,
      severity: defectSeverity.value,
      description: desc,
      resolved: false,
    });
    defectText.value = "";
    renderDefects();
  });

  otherDefectsToggle?.addEventListener("click", () => {
    otherDefectsExpanded = !otherDefectsExpanded;
    renderDefects();
  });

  saveReviewBtn.addEventListener("click", () => saveReview());
  approveAll.addEventListener("click", () => saveReview(approvableSlots(visibleImages(), reviewState)));

  async function saveReview(batch = []) {
    if (!projectId || saveReviewBtn.disabled) return;
    const original = reviewState;
    const slots = structuredClone(original.slots);
    for (const key of batch) slots[key] = { ...slots[key], status: "approved" };
    saveReviewBtn.disabled = approveAll.disabled = true;
    saveStatus.textContent = "正在保存审图记录…";
    saveStatus.className = "save-status";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/ref-review`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_revision: getRevision(), slots, defects: original.defects }),
      });
      const out = await res.json();
      if (reviewState !== original) return;
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      // Keep edits made while saving. Apply batch badges only after a successful write.
      const eligible = new Set(approvableSlots(images, reviewState));
      for (const key of batch) if (eligible.has(key)) ensureSlotReview(key).status = "approved";
      reviewState.updated_at = out.ref_review.updated_at;
      saveStatus.textContent = batch.length ? `已通过并保存 ${batch.length} 张，保留待修记录与备注。`
        : `已保存审图标记和备注 (rev ${out.revision})`;
      saveStatus.className = "save-status ok";
      if (batch.length) {
        renderActiveEditor();
        renderGrid();
      }
      onMutated(out.revision, false);
    } catch (err) {
      if (reviewState !== original) return;
      saveStatus.textContent = `保存失败：${err.message || err}`;
      saveStatus.className = "save-status err";
    } finally {
      saveReviewBtn.disabled = false;
      syncBatchButton();
    }
  }

  mirrorBtn.addEventListener("click", async () => {
    if (!projectId || !selectedSlot) return;
    mirrorBtn.disabled = true;
    saveStatus.textContent = `正在调用 Blender 水平镜像 ${selectedSlot}…`;
    saveStatus.className = "save-status";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/images/mirror`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: getRevision(),
          slot: selectedSlot,
        }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      images = out.reference_images || images;
      cacheBust = Date.now();
      renderGrid();
      renderActiveEditor();
      saveStatus.textContent = `已完成水平镜像并更新 ${selectedSlot} (rev ${out.revision})`;
      saveStatus.className = "save-status ok";
      onMutated(out.revision, false);
    } catch (err) {
      saveStatus.textContent = `镜像失败：${err.message || err}`;
      saveStatus.className = "save-status err";
    } finally {
      mirrorBtn.disabled = false;
    }
  });

  uploadInput.addEventListener("change", async () => {
    const file = uploadInput.files?.[0];
    uploadInput.value = "";
    if (!file || !projectId) return;
    const targetSlot = selectedSlot || "concept_three_view";
    saveStatus.textContent = `正在上传并覆盖 ${targetSlot}…`;
    saveStatus.className = "save-status";
    try {
      const b64 = await readFileAsBase64(file);
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/assets/upload`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: getRevision(),
          slot: targetSlot,
          filename: file.name,
          content_base64: b64,
        }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      images = out.reference_images || images;
      cacheBust = Date.now();
      selectedSlot = targetSlot;
      renderGrid();
      renderActiveEditor();
      saveStatus.textContent = `已上传 ${file.name} 到槽位 ${targetSlot} (rev ${out.revision})`;
      saveStatus.className = "save-status ok";
      onMutated(out.revision, targetSlot === "concept_three_view");
    } catch (err) {
      saveStatus.textContent = `上传失败：${err.message || err}`;
      saveStatus.className = "save-status err";
    }
  });

  function renderProfileForm() {
    const prof = characterProfile && typeof characterProfile === "object" ? characterProfile : {};
    const hasData = Boolean(
      prof.summary || prof.head_features || prof.body_features || prof.style_notes ||
      (prof.grouping_hints && Object.keys(prof.grouping_hints).length)
    );
    if (profileStatusBadge) {
      profileStatusBadge.textContent = hasData ? "已提取" : "未提取";
      profileStatusBadge.className = hasData ? "badge" : "status-pill";
    }
    if (profileSummaryInput) profileSummaryInput.value = prof.summary || "";
    if (profileHeadInput) profileHeadInput.value = prof.head_features || "";
    if (profileBodyInput) profileBodyInput.value = prof.body_features || "";
    if (profileStyleInput) profileStyleInput.value = prof.style_notes || "";
    if (profileGroupHintsInput) {
      const gh = prof.grouping_hints;
      if (gh && typeof gh === "object" && Object.keys(gh).length) {
        profileGroupHintsInput.value = gh.physics_notes && Object.keys(gh).length === 1 ? gh.physics_notes : JSON.stringify(gh, null, 2);
      } else {
        profileGroupHintsInput.value = "";
      }
    }
  }

  function readProfileFormPayload() {
    const rawHints = (profileGroupHintsInput?.value || "").trim();
    let groupingHints = {};
    if (rawHints) {
      if (rawHints.startsWith("{")) {
        try {
          const parsed = JSON.parse(rawHints);
          if (parsed && typeof parsed === "object") groupingHints = parsed;
        } catch {
          groupingHints = { physics_notes: rawHints };
        }
      } else {
        groupingHints = { physics_notes: rawHints };
      }
    }
    return {
      summary: (profileSummaryInput?.value || "").trim(),
      head_features: (profileHeadInput?.value || "").trim(),
      body_features: (profileBodyInput?.value || "").trim(),
      style_notes: (profileStyleInput?.value || "").trim(),
      grouping_hints: groupingHints,
    };
  }

  extractProfileBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    extractProfileBtn.disabled = true;
    profileStatus.textContent = "正在生成角色视觉特征提取任务包…";
    profileStatus.className = "save-status";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/profile/extract-bundle`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      if (profileAgentOutput) profileAgentOutput.textContent = out.agent_instruction || "";
      profileAgentBox?.classList.remove("hidden");
      if (profileDetails) profileDetails.open = true;
      profileStatus.textContent = "已生成特征提取任务包！复制给 Agent 写完 character_profile.json 后点击「↻ 刷新特征」即可。";
      profileStatus.className = "save-status ok";
    } catch (err) {
      profileStatus.textContent = `生成失败：${err.message || err}`;
      profileStatus.className = "save-status err";
    } finally {
      extractProfileBtn.disabled = false;
    }
  });

  copyProfileAgentBtn?.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(profileAgentOutput?.textContent || "");
      copyProfileAgentBtn.textContent = "已复制 ✓";
      setTimeout(() => {
        copyProfileAgentBtn.textContent = "一键复制任务包";
      }, 1500);
    } catch {
      // Ignore clipboard failure
    }
  });

  closeProfileAgentBtn?.addEventListener("click", () => {
    profileAgentBox?.classList.add("hidden");
  });

  reloadProfileBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    reloadProfileBtn.disabled = true;
    profileStatus.textContent = "正在读取 work/character_profile.json…";
    profileStatus.className = "save-status";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}`);
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      characterProfile = out.character_profile || {};
      renderProfileForm();
      profileStatus.textContent = Object.keys(characterProfile).length
        ? "已刷新角色特征档案并注入第 1~3 页提示词与任务包！"
        : "当前尚未写入特征档案，将使用通用去角色化提示词。";
      profileStatus.className = "save-status ok";
    } catch (err) {
      profileStatus.textContent = `刷新失败：${err.message || err}`;
      profileStatus.className = "save-status err";
    } finally {
      reloadProfileBtn.disabled = false;
    }
  });

  saveProfileBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    saveProfileBtn.disabled = true;
    profileStatus.textContent = "正在保存特征档案…";
    profileStatus.className = "save-status";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/profile`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(readProfileFormPayload()),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      characterProfile = out.character_profile || {};
      renderProfileForm();
      profileStatus.textContent = "特征档案已保存，后续各页生成与任务包将自动携带这些特征！";
      profileStatus.className = "save-status ok";
    } catch (err) {
      profileStatus.textContent = `保存失败：${err.message || err}`;
      profileStatus.className = "save-status err";
    } finally {
      saveProfileBtn.disabled = false;
    }
  });

  clearProfileBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    clearProfileBtn.disabled = true;
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/profile`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ summary: "", head_features: "", body_features: "", style_notes: "", grouping_hints: {} }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      characterProfile = out.character_profile || {};
      renderProfileForm();
      profileAgentBox?.classList.add("hidden");
      profileStatus.textContent = "已清空特征档案，将回退为通用去角色化模板。";
      profileStatus.className = "save-status ok";
    } catch (err) {
      profileStatus.textContent = `清空失败：${err.message || err}`;
      profileStatus.className = "save-status err";
    } finally {
      clearProfileBtn.disabled = false;
    }
  });

  return {
    loadProjectData(data) {
      stopPolling();
      projectId = data.project.id;
      if (artStatus) artStatus.textContent = "";
      images = data.reference_images || [];
      const rr = data.ref_review || {};
      reviewState = {
        slots: rr.slots ? structuredClone(rr.slots) : {},
        defects: Array.isArray(rr.defects) ? structuredClone(rr.defects) : [],
        updated_at: rr.updated_at || null,
      };
      savedPrompts = data.ref_prompts ? { ...data.ref_prompts } : {};
      characterProfile = data.character_profile ? structuredClone(data.character_profile) : {};
      cacheBust = Date.now();
      const progress = referenceProgress(images, reviewState);
      step = progress.step;
      selectedSlot = (progress.missing || progress.pending[0] || images[0])?.slot || null;
      activeFilter = "all";
      filterBtns.forEach(b => b.classList.toggle("active", b.dataset.filter === "all"));
      providerStatusMap = data.provider_status || providerStatusMap;
      settingsDefaults = data.settings_defaults || settingsDefaults;
      saveStatus.textContent = "";
      if (profileStatus) profileStatus.textContent = "";
      profileAgentBox?.classList.add("hidden");
      if (genStatus) genStatus.textContent = "";
      if (genPreviewOutput) genPreviewOutput.classList.add("hidden");
      if (genSubmitBtn) genSubmitBtn.disabled = false;
      renderProfileForm();
      renderProviderStrip();
      renderGrid();
      renderActiveEditor();
    },
    updateProviderStatus(providers, defaults) {
      if (providers) providerStatusMap = providers;
      if (defaults) settingsDefaults = defaults;
      renderProviderStrip();
    },
    async saveState() {
      if (!projectId) return;
      const r1 = await fetch(`/api/projects/${encodeURIComponent(projectId)}/ref-review`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: getRevision(),
          slots: reviewState.slots,
          defects: reviewState.defects,
        }),
      });
      const o1 = await r1.json();
      if (!r1.ok) throw new Error(o1.error || `保存审图记录失败 (HTTP ${r1.status})`);
      if (o1.ref_review) reviewState = o1.ref_review;
      if (typeof o1.revision === "number") onMutated(o1.revision, false);

      const r2 = await fetch(`/api/projects/${encodeURIComponent(projectId)}/profile`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(readProfileFormPayload()),
      });
      const o2 = await r2.json();
      if (!r2.ok) throw new Error(o2.error || `保存特征档案失败 (HTTP ${r2.status})`);
      if (o2.character_profile) characterProfile = o2.character_profile;

      if (savedPrompts && Object.keys(savedPrompts).length > 0) {
        const r3 = await fetch(`/api/projects/${encodeURIComponent(projectId)}/ref-prompts`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ prompts: savedPrompts }),
        });
        const o3 = await r3.json();
        if (!r3.ok) throw new Error(o3.error || `保存参考图提示词失败 (HTTP ${r3.status})`);
      }
    },
    setActive() {
      // Pure DOM workspace, no RAF loop needed
    },
  };
}
