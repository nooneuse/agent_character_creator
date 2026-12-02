// SPDX-License-Identifier: Apache-2.0

const SLOT_LABELS = {
  concept_three_view: "全身三视图参考",
  head_front: "头部正视图",
  head_left: "头部左视图",
  head_back: "头部背视图",
  head_right: "头部右视图",
  body_front: "身体正视图 (T-Pose)",
  body_left: "身体左视图",
  body_back: "身体背视图",
  body_right: "身体右视图",
};

const STATUS_LABELS = {
  approved: "已通过",
  needs_fix: "需修图",
  pending: "待审校",
};

function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("读取本地文件失败"));
    reader.readAsDataURL(file);
  });
}

export function createRefsController({ getRevision, onMutated }) {
  const refsGrid = document.getElementById("refsGrid");
  const summaryPill = document.getElementById("refsSummaryPill");
  const progressSummary = document.getElementById("refProgressSummary");
  const activeSlotLabel = document.getElementById("refActiveSlotLabel");
  const slotStatusSelect = document.getElementById("refSlotStatusSelect");
  const slotNoteInput = document.getElementById("refSlotNoteInput");
  const mirrorBtn = document.getElementById("refMirrorBtn");
  const uploadInput = document.getElementById("refUploadInput");
  const saveReviewBtn = document.getElementById("refSaveReviewBtn");
  const saveStatus = document.getElementById("refSaveStatus");

  const defectSlot = document.getElementById("refDefectSlot");
  const defectSeverity = document.getElementById("refDefectSeverity");
  const defectText = document.getElementById("refDefectText");
  const addDefectBtn = document.getElementById("refAddDefectBtn");
  const defectList = document.getElementById("refDefectList");

  const lightbox = document.getElementById("refLightbox");
  const lightboxTitle = document.getElementById("refLightboxTitle");
  const lightboxImg = document.getElementById("refLightboxImg");
  const lightboxCloseBtn = document.getElementById("refLightboxCloseBtn");

  const filterBtns = Array.from(document.querySelectorAll(".ref-filter-btn"));

  let projectId = null;
  let images = [];
  let reviewState = { slots: {}, defects: [], updated_at: null };
  let activeFilter = "all";
  let selectedSlot = null;
  let cacheBust = Date.now();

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

  function updateSummary() {
    const counts = { approved: 0, needs_fix: 0, pending: 0 };
    images.forEach((img) => {
      const st = reviewState.slots[img.slot]?.status || "pending";
      counts[st] = (counts[st] || 0) + 1;
    });
    const present = images.filter((i) => Boolean(i.url)).length;
    summaryPill.textContent = `已就绪 ${present}/${images.length} · 通过 ${counts.approved} · 待修 ${counts.needs_fix}`;
    progressSummary.textContent = `共 ${images.length} 个标准参考槽位（已上传 ${present} 张）。${
      reviewState.updated_at ? `上次保存：${reviewState.updated_at}` : "尚未保存审图记录。"
    }`;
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

  function renderActiveEditor() {
    const img = images.find((i) => i.slot === selectedSlot);
    if (!img) {
      activeSlotLabel.textContent = "未选择视图";
      slotStatusSelect.disabled = true;
      slotNoteInput.disabled = true;
      mirrorBtn.disabled = true;
      return;
    }
    const rev = ensureSlotReview(img.slot);
    activeSlotLabel.textContent = `${SLOT_LABELS[img.slot] || img.slot} (${img.slot})`;
    slotStatusSelect.disabled = false;
    slotNoteInput.disabled = false;
    slotStatusSelect.value = rev.status || "pending";
    slotNoteInput.value = rev.note || "";
    mirrorBtn.disabled = !img.url;
    defectSlot.value = img.slot;
  }

  function renderGrid() {
    refsGrid.innerHTML = "";
    const filtered = images.filter((img) => activeFilter === "all" || slotGroup(img.slot) === activeFilter);
    filtered.forEach((img) => {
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
        selectedSlot = img.slot;
        renderGrid();
        renderActiveEditor();
      });
      tile.addEventListener("dblclick", () => openLightbox(img));
      refsGrid.appendChild(tile);
    });
    updateSummary();
  }

  function renderDefects() {
    defectList.innerHTML = "";
    if (!reviewState.defects.length) {
      const empty = document.createElement("div");
      empty.className = "hint-text";
      empty.style.margin = "0";
      empty.textContent = "暂无待修复的参考图瑕疵。";
      defectList.appendChild(empty);
      return;
    }
    reviewState.defects.forEach((d, idx) => {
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
      txt.textContent = `[${d.slot} · ${d.severity}] ${d.description}`;
      left.appendChild(cb);
      left.appendChild(txt);

      const del = document.createElement("button");
      del.className = "defect-del-btn";
      del.textContent = "✕";
      del.title = "删除该条瑕疵";
      del.addEventListener("click", () => {
        reviewState.defects.splice(idx, 1);
        renderDefects();
      });

      row.appendChild(left);
      row.appendChild(del);
      defectList.appendChild(row);
    });
  }

  filterBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      activeFilter = btn.dataset.filter || "all";
      filterBtns.forEach((b) => b.classList.toggle("active", b === btn));
      renderGrid();
    });
  });

  slotStatusSelect.addEventListener("change", () => {
    if (!selectedSlot) return;
    ensureSlotReview(selectedSlot).status = slotStatusSelect.value;
    renderGrid();
  });

  slotNoteInput.addEventListener("input", () => {
    if (!selectedSlot) return;
    ensureSlotReview(selectedSlot).note = slotNoteInput.value;
  });

  addDefectBtn.addEventListener("click", () => {
    const desc = defectText.value.trim();
    if (!desc) return;
    reviewState.defects.push({
      id: `def_${Date.now()}`,
      slot: defectSlot.value,
      severity: defectSeverity.value,
      description: desc,
      resolved: false,
    });
    defectText.value = "";
    renderDefects();
  });

  saveReviewBtn.addEventListener("click", async () => {
    if (!projectId) return;
    saveReviewBtn.disabled = true;
    saveStatus.textContent = "正在保存审图记录…";
    saveStatus.className = "save-status";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/ref-review`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: getRevision(),
          slots: reviewState.slots,
          defects: reviewState.defects,
        }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      reviewState = out.ref_review;
      saveStatus.textContent = `已保存至 work/ref_review.json (rev ${out.revision})`;
      saveStatus.className = "save-status ok";
      updateSummary();
      onMutated(out.revision, false);
    } catch (err) {
      saveStatus.textContent = `保存失败：${err.message || err}`;
      saveStatus.className = "save-status err";
    } finally {
      saveReviewBtn.disabled = false;
    }
  });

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
    const targetSlot = selectedSlot || defectSlot.value || "concept_three_view";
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

  return {
    loadProjectData(data) {
      projectId = data.project.id;
      images = data.reference_images || [];
      const rr = data.ref_review || {};
      reviewState = {
        slots: rr.slots ? structuredClone(rr.slots) : {},
        defects: Array.isArray(rr.defects) ? structuredClone(rr.defects) : [],
        updated_at: rr.updated_at || null,
      };
      cacheBust = Date.now();
      selectedSlot = images.find((i) => i.url)?.slot || images[0]?.slot || null;
      saveStatus.textContent = "";
      renderGrid();
      renderActiveEditor();
      renderDefects();
    },
    setActive() {
      // Pure DOM workspace, no RAF loop needed
    },
  };
}
