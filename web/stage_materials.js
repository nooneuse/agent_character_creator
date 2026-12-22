// SPDX-License-Identifier: Apache-2.0
import { openBatches, taskLabel } from "./texture_batches.js";
import { createTextureCheck } from "./texture_check.js";
import { guardedFetch } from "./impact.js";

const GROUP_LABELS = {
  head: "head 头部 / 脸部",
  hair: "hair 头发",
  upper_clothes: "upper_clothes 上半身衣着",
  upper_accessories: "upper_accessories 上半身饰品",
  upper_skin: "upper_skin 上半身皮肤",
  lower_clothes: "lower_clothes 下半身衣着",
  lower_accessories: "lower_accessories 下半身饰品",
  lower_skin: "lower_skin 下半身皮肤",
  accessories: "accessories 独立大件配饰",
};

const CANONICAL_MAT_STYLE_ORDER = [
  "head",
  "hair",
  "upper_clothes",
  "upper_accessories",
  "upper_skin",
  "lower_clothes",
  "lower_accessories",
  "lower_skin",
  "accessories",
];

const MATERIAL_PRESETS = {
  all_mtoon: {
    label: "全员卡通 MToon",
    groups: {
      head: { mode: "mtoon_matte", roughness: 0.90, metallic: 0.0 },
      hair: { mode: "mtoon_matte", roughness: 0.80, metallic: 0.0 },
      upper_clothes: { mode: "mtoon_matte", roughness: 0.85, metallic: 0.0 },
      upper_accessories: { mode: "mtoon_matte", roughness: 0.78, metallic: 0.0 },
      upper_skin: { mode: "mtoon_matte", roughness: 0.90, metallic: 0.0 },
      lower_clothes: { mode: "mtoon_matte", roughness: 0.85, metallic: 0.0 },
      lower_accessories: { mode: "mtoon_matte", roughness: 0.78, metallic: 0.0 },
      lower_skin: { mode: "mtoon_matte", roughness: 0.90, metallic: 0.0 },
      accessories: { mode: "mtoon_matte", roughness: 0.78, metallic: 0.0 },
    },
  },
  hybrid_pbr_clothes: {
    label: "脸/发/皮肤卡通 + 衣着/饰品 PBR 亮光",
    groups: {
      head: { mode: "mtoon_matte", roughness: 0.90, metallic: 0.0 },
      hair: { mode: "mtoon_gloss", roughness: 0.65, metallic: 0.0 },
      upper_clothes: { mode: "pbr_gloss", roughness: 0.34, metallic: 0.06 },
      upper_accessories: { mode: "pbr_gloss", roughness: 0.20, metallic: 0.30 },
      upper_skin: { mode: "mtoon_matte", roughness: 0.90, metallic: 0.0 },
      lower_clothes: { mode: "pbr_gloss", roughness: 0.30, metallic: 0.08 },
      lower_accessories: { mode: "pbr_gloss", roughness: 0.20, metallic: 0.30 },
      lower_skin: { mode: "mtoon_matte", roughness: 0.90, metallic: 0.0 },
      accessories: { mode: "pbr_gloss", roughness: 0.20, metallic: 0.28 },
    },
  },
  all_pbr: {
    label: "全员 PBR 亮光",
    groups: {
      head: { mode: "pbr_gloss", roughness: 0.58, metallic: 0.0 },
      hair: { mode: "pbr_gloss", roughness: 0.40, metallic: 0.02 },
      upper_clothes: { mode: "pbr_gloss", roughness: 0.32, metallic: 0.06 },
      upper_accessories: { mode: "pbr_gloss", roughness: 0.18, metallic: 0.35 },
      upper_skin: { mode: "pbr_gloss", roughness: 0.55, metallic: 0.0 },
      lower_clothes: { mode: "pbr_gloss", roughness: 0.28, metallic: 0.08 },
      lower_accessories: { mode: "pbr_gloss", roughness: 0.18, metallic: 0.35 },
      lower_skin: { mode: "pbr_gloss", roughness: 0.55, metallic: 0.0 },
      accessories: { mode: "pbr_gloss", roughness: 0.18, metallic: 0.35 },
    },
  },
};

const RECOVERY_LABELS = { head: "头部", hair: "头发", upper_body: "上身", lower_body: "下身", accessories: "配饰" };

export function renderPartRecovery(params) {
  const panel = document.getElementById("matRecovery");
  const groups = Object.entries(params?.part_recovery || {});
  panel.replaceChildren();
  panel.hidden = !groups.length;
  if (!groups.length) return false;

  function append(parent, tag, text, className = "") {
    const child = document.createElement(tag);
    child.className = className;
    child.textContent = text;
    parent.append(child);
    return child;
  }
  const summary = append(panel, "summary", "上次组装 · 分件恢复");
  const notes = [];
  const table = append(panel, "table", "");
  const head = table.createTHead().insertRow();
  for (const title of ["纹理组", "返回 → 输出", "三角面匹配", "结果"]) append(head, "th", title);
  const body = table.createTBody();
  let total = 0, attention = 0;
  for (const [group, r] of groups) {
    const label = r.parent ? (RECOVERY_LABELS[r.parent] || r.parent) + " / " + r.name
      : RECOVERY_LABELS[group] || group;
    const clay = params.clay_fallback_groups?.includes(group);
    const issues = [];
    if (r.reason) {
      const action = r.status === "local_edit" ? "沿用局部修模结果" : "保留了返回网格";
      issues.push(r.reason + "，" + action);
    }
    if (!clay && r.uv_parts < r.output_parts) issues.push("缺少 UV");
    if (!clay && r.missing_base_color) issues.push("未找到部分底色贴图");
    if (clay) issues.push("灰模占位");
    const review = issues.length || !["restored", "retained"].includes(r.status);
    const row = body.insertRow();
    const matched = r.matched_triangles === r.source_triangles && r.source_triangles === r.returned_triangles;
    const coverage = r.topology_changed ? "面数变化" : matched
      ? r.matched_triangles.toLocaleString() : r.matched_triangles + "/" + r.source_triangles;
    const result = review ? "复核" : r.status === "restored" ? "已恢复" : "已保留";
    append(row, "th", label).title = group;
    append(row, "td", r.input_meshes + " → " + r.output_parts);
    append(row, "td", coverage);
    append(row, "td", result, review ? "pr-review" : "pr-ok");
    if (review) {
      attention++;
      notes.push(label + " · " + (issues.join("，") || "检查归属") + "。阶段 3 共 " + r.expected_parts + " 件。");
    }
    total += r.output_parts;
  }
  append(summary, "span", attention ? attention + " 组待复核" : total + " 件", attention ? "pr-review" : "pr-ok");
  append(panel, "p", attention ? "请对照阶段 3 分件与贴图检查下列组。" : "各组三角面均一一对应，已检测到 UV 和底色贴图。");
  for (const text of notes) append(panel, "p", text, "pr-review");
  append(panel, "p", "详细记录保存在 assembly_params.json。");
  panel.open = true;
  return attention > 0;
}

function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("读取文件失败"));
    reader.readAsDataURL(file);
  });
}

export function createMaterialsController({
  getRevision,
  onMutated,
  openSettings,
  onMaterialsChanged,
  onAssembled,
  onReloaded,
  onVrmMaterialsHotSwapped,
}) {
  const check = createTextureCheck(getRevision);
  const checkBtn = document.getElementById("matCheckRefsBtn");
  checkBtn.addEventListener("click", () => check.open(projectId, stage4Textures.groups, groupSelect.value));
  document.getElementById("matBatchesBtn").onclick = () => {
    if (!projectId || !projectData?.groups?.texture_groups) return;
    openBatches(projectId, getRevision(), projectData.groups, stage4Textures.groups, groupSelect.value, (data, next) => {
      stage4Textures = data.stage4_textures;
      onMutated(data.revision, false);
      syncGroupSelectOptions();
      groupSelect.value = uploadGroupSelect.value = next;
      renderGroupMatrix();
      if (agentOutput) agentOutput.textContent = "";
      if (copyAgentBtn) copyAgentBtn.disabled = true;
      agentBox?.classList.add("hidden");
      texStatus.textContent = "分图已更新。请重新生成贴图任务包，按新编号准备引导图、参考图和贴图。";
    });
  };
  const texDetails = document.getElementById("matTexDetails");
  const texSummaryPill = document.getElementById("matTexSummaryPill");
  const genGuidesBtn = document.getElementById("matGenGuidesBtn");
  const reloadBtn = document.getElementById("matReloadBtn");
  const openSettingsBtn = document.getElementById("matOpenSettingsBtn");
  const groupMatrix = document.getElementById("matGroupMatrix");
  const channelSelect = document.getElementById("matChannelSelect");
  const agentPanel = document.getElementById("matAgentPanel");
  const agentUvProviderSelect = document.getElementById("matAgentUvProviderSelect");
  const apiPanel = document.getElementById("matApiPanel");
  const uploadPanel = document.getElementById("matUploadPanel");

  const agentNotesInput = document.getElementById("matAgentNotesInput");
  const agentBundleBtn = document.getElementById("matAgentBundleBtn");
  const agentBox = document.getElementById("matAgentBox");
  const copyAgentBtn = document.getElementById("matCopyAgentBtn");
  const closeAgentBtn = document.getElementById("matCloseAgentBtn");
  const agentOutput = document.getElementById("matAgentOutput");

  const groupSelect = document.getElementById("matGroupSelect");
  const stageSelect = document.getElementById("matStageSelect");
  const providerSelect = document.getElementById("matProviderSelect");
  const reuseUvCheck = document.getElementById("matReuseUvCheck");
  const activeProviderInfo = document.getElementById("matActiveProviderInfo");
  const dryRunBtn = document.getElementById("matDryRunBtn");
  const runApiBtn = document.getElementById("matRunApiBtn");
  const dryRunOutput = document.getElementById("matDryRunOutput");
  const jobsTable = document.getElementById("matJobsTable");
  const uploadGroupSelect = document.getElementById("matUploadGroupSelect");
  const uploadKindSelect = document.getElementById("matUploadKindSelect");
  const uploadInput = document.getElementById("matUploadInput");
  const texStatus = document.getElementById("matTexStatus");
  const staleBanner = document.getElementById("matPreviewStaleBanner");

  const presetBtns = Array.from(document.querySelectorAll(".mat-preset-btn"));
  const styleList = document.getElementById("matStyleList");
  const saveStylesBtn = document.getElementById("matSaveStylesBtn");
  const assembleBtn = document.getElementById("matAssembleBtn");
  const applyMaterialsBtn = document.getElementById("matApplyMaterialsBtn");
  const hotSwapVrmBtn = document.getElementById("matHotSwapVrmBtn");
  const assembleStatus = document.getElementById("matAssembleStatus");
  const styleStatus = document.getElementById("matStyleStatus");

  let projectId = null;
  let projectData = null;
  let stage4Textures = { groups: {}, classified_blend_exists: false, character_blend_exists: false, vrm_ready_blend_exists: false };
  let materialStyles = structuredClone({
    preset: "all_mtoon",
    groups: MATERIAL_PRESETS.all_mtoon.groups,
    part_overrides: {},
  });
  let pollTimer = null;

  function stopPolling() {
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function renderProviderBanner() {
    if (!activeProviderInfo) return;
    const prov = providerSelect?.value || "tripo_cn";
    const st = projectData?.provider_status?.[prov];
    if (!st) {
      activeProviderInfo.textContent = "正在读取密钥配置…";
      return;
    }
    if (st.configured) {
      activeProviderInfo.innerHTML = `<span class="status-dot ok"></span><strong>已配置密钥</strong>（来源：${st.source}）`;
    } else {
      activeProviderInfo.innerHTML = `<span class="status-dot err"></span>未配置 <code>${st.env_var}</code>，请先点击「⚙ 设置密钥」`;
    }
  }

  function syncChannelVisibility() {
    const ch = channelSelect.value;
    const isAgent = ch === "agent_bundle";
    const webUv = isAgent && agentUvProviderSelect.value.startsWith("tripo_web_");
    agentPanel?.classList.toggle("hidden", !isAgent);
    apiPanel?.classList.toggle("hidden", ch !== "tripo_api");
    uploadPanel?.classList.toggle("hidden", ch !== "manual_upload" && !webUv);
    if (webUv && uploadKindSelect) uploadKindSelect.value = "uv_glb";
    renderStaleBanner();
  }

  function renderStaleBanner() {
    if (!staleBanner) return;
    staleBanner.textContent = "贴图已更新。点击「一键组装并刷新 3D 预览」查看最新全彩模型。";
    staleBanner.classList.toggle("hidden", !stage4Textures?.preview_stale);
  }

  function syncGroupSelectOptions() {
    const keys = Object.keys(stage4Textures.groups || {});
    if (!keys.length) return;
    [groupSelect, uploadGroupSelect].forEach((sel) => {
      if (!sel) return;
      const prev = sel.value;
      sel.innerHTML = "";
      keys.forEach((k) => {
        const opt = document.createElement("option");
        opt.value = k;
        opt.textContent = GROUP_LABELS[k] || taskLabel(stage4Textures.groups[k]);
        sel.appendChild(opt);
      });
      if (keys.includes(prev)) sel.value = prev;
    });
  }

  function renderGroupMatrix(collapseCompleted = false) {
    renderStaleBanner();
    if (!groupMatrix) return;
    const groupsObj = stage4Textures.groups || {};
    const rows = Object.values(groupsObj);
    const activeGroup = groupSelect?.value || "head";
    const exportedCount = rows.filter((r) => r.group_glb?.exists).length;
    const texturedCount = rows.filter((r) => r.group_glb?.exists && r.texture_glb?.exists).length;
    checkBtn.disabled = !exportedCount;

    if (texSummaryPill) {
      texSummaryPill.textContent = `${texturedCount}/${exportedCount} 已贴图`;
      texSummaryPill.className = texturedCount > 0 && texturedCount >= exportedCount ? "badge" : "status-pill";
    }
    if (
      collapseCompleted && texDetails
      && stage4Textures.character_blend_exists
      && !rows.some(r => r.problem)
      && !stage4Textures.preview_stale
      && texturedCount >= exportedCount
      && exportedCount > 0
    ) {
      texDetails.open = false;
    }

    groupMatrix.innerHTML = "";
    rows.forEach((r) => {
      const row = document.createElement("div");
      row.className = `mat-matrix-row${r.group === activeGroup ? " active" : ""}`;
      const left = document.createElement("div");
      left.style.fontWeight = "600";
      left.textContent = r.problem || taskLabel(r);
      left.title = r.group;
      left.style.overflowWrap = "anywhere";
      const pills = document.createElement("div");
      pills.className = "mat-pills";
      const pillHtml = [
        `<span class="mat-pill${r.group_glb?.exists ? " ok" : ""}">GLB</span>`,
        `<span class="mat-pill${r.guide_front ? " ok" : ""}">引导</span>`,
        `<span class="mat-pill${r.ref_front ? " ok" : ""}">参考</span>`,
        `<span class="mat-pill${r.uv_glb?.exists ? " ok" : ""}">UV</span>`,
        `<span class="mat-pill${r.texture_glb?.exists ? " ok" : ""}">4K贴图</span>`,
      ];
      pills.innerHTML = pillHtml.join("");
      row.appendChild(left);
      row.appendChild(pills);
      row.addEventListener("click", () => {
        if (groupSelect) groupSelect.value = r.group;
        if (uploadGroupSelect) uploadGroupSelect.value = r.group;
        renderGroupMatrix();
      });
      groupMatrix.appendChild(row);
    });
  }

  function renderJobs() {
    if (!jobsTable) return;
    const jobs = Object.values(projectData?.project?.jobs || {}).filter(
      (j) => j.stage === "uv" || j.stage === "texture"
    );
    jobs.sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")));
    jobsTable.innerHTML = "";
    jobs.slice(0, 6).forEach((j) => {
      const row = document.createElement("div");
      row.className = "job-row";
      const grp = j.params?.group || "?";
      const st = j.status || "running";
      const act =
        st === "success"
          ? "<span style='color:var(--ok);font-weight:700'>完成</span>"
          : "<button type='button' class='link-mini-btn'>同步</button>";
      row.innerHTML = `<span>[${j.stage}:${grp}] <code>${j.job_id}</code> · ${st}</span><span>${act}</span>`;
      const btn = row.querySelector("button");
      if (btn) btn.addEventListener("click", () => pollStage4Job(j.job_id));
      jobsTable.appendChild(row);
    });
  }

  function getEffectiveMaterialGroupCounts() {
    const counts = {};
    const matGroupMeta = projectData?.groups?.material_groups || {};
    const matKeys = Object.keys(matGroupMeta);
    if (matKeys.length) {
      matKeys.forEach((k) => {
        const meta = matGroupMeta[k] || {};
        counts[k] = typeof meta.part_count === "number" ? meta.part_count : (meta.parts || []).length;
      });
      return counts;
    }
    const texGroupMeta = projectData?.groups?.texture_groups || {};
    Object.entries(texGroupMeta).forEach(([tg, meta]) => {
      const mg = tg === "upper_body" ? "upper_clothes" : tg === "lower_body" ? "lower_clothes" : tg;
      const cnt = typeof meta?.part_count === "number" ? meta.part_count : (meta?.parts || []).length;
      counts[mg] = (counts[mg] || 0) + cnt;
    });
    return counts;
  }

  function renderStyleControls() {
    if (!styleList) return;
    presetBtns.forEach((btn) => {
      const isMatch = btn.dataset.preset === materialStyles.preset;
      btn.className = `mat-preset-btn small-btn ${isMatch ? "secondary-btn" : "ghost-btn"}`;
    });

    const matGroupMeta = projectData?.groups?.material_groups || {};
    const effectiveCounts = getEffectiveMaterialGroupCounts();
    const hasAnyParts = Object.values(effectiveCounts).some((n) => n > 0);
    const extraKeys = Object.keys(matGroupMeta).filter(
      (k) => k !== "unassigned" && !CANONICAL_MAT_STYLE_ORDER.includes(k)
    );
    const keys = [...CANONICAL_MAT_STYLE_ORDER, ...extraKeys];
    if (hotSwapVrmBtn) {
      hotSwapVrmBtn.classList.toggle("hidden", !stage4Textures.vrm_ready_blend_exists);
    }
    styleList.innerHTML = "";

    keys.forEach((grp) => {
      const cur = materialStyles.groups[grp] || { mode: "mtoon_matte", roughness: 0.85, metallic: 0.0 };
      materialStyles.groups[grp] = { ...cur };
      const partCnt = Object.prototype.hasOwnProperty.call(effectiveCounts, grp) ? effectiveCounts[grp] : 0;

      const item = document.createElement("div");
      item.className = "mat-style-item";
      if (hasAnyParts && partCnt === 0) {
        item.style.opacity = "0.72";
      }

      const head = document.createElement("div");
      head.className = "mat-style-head";
      const lbl = document.createElement("span");
      const baseTitle = GROUP_LABELS[grp] || grp;
      if (!hasAnyParts) {
        lbl.textContent = baseTitle;
      } else if (partCnt === 0) {
        lbl.innerHTML = `${baseTitle} <span style="color:var(--muted); font-size:11px; font-weight:400;">(0件 · 需先在第3页分配)</span>`;
      } else {
        lbl.textContent = `${baseTitle} (${partCnt}件)`;
      }
      const sel = document.createElement("select");
      [
        ["mtoon_matte", "卡通柔光 (MToon)"],
        ["mtoon_gloss", "卡通微高光 (MToon Rim)"],
        ["pbr_gloss", "PBR 亮光 / 金属高光"],
      ].forEach(([val, txt]) => {
        const opt = document.createElement("option");
        opt.value = val;
        opt.textContent = txt;
        sel.appendChild(opt);
      });
      sel.value = cur.mode;
      head.appendChild(lbl);
      head.appendChild(sel);
      item.appendChild(head);

      const pbrWrap = document.createElement("div");
      pbrWrap.className = `mat-pbr-sliders${cur.mode === "pbr_gloss" ? "" : " hidden"}`;

      const rLbl = document.createElement("label");
      rLbl.className = "mat-mini-slider";
      const rSpan = document.createElement("span");
      rSpan.textContent = `粗糙度 Roughness: ${Number(cur.roughness).toFixed(2)}`;
      const rInput = document.createElement("input");
      rInput.type = "range";
      rInput.min = "0.06";
      rInput.max = "0.95";
      rInput.step = "0.02";
      rInput.value = String(cur.roughness);
      rLbl.appendChild(rSpan);
      rLbl.appendChild(rInput);

      const mLbl = document.createElement("label");
      mLbl.className = "mat-mini-slider";
      const mSpan = document.createElement("span");
      mSpan.textContent = `金属度 Metallic: ${Number(cur.metallic).toFixed(2)}`;
      const mInput = document.createElement("input");
      mInput.type = "range";
      mInput.min = "0.00";
      mInput.max = "1.00";
      mInput.step = "0.02";
      mInput.value = String(cur.metallic);
      mLbl.appendChild(mSpan);
      mLbl.appendChild(mInput);

      pbrWrap.appendChild(rLbl);
      pbrWrap.appendChild(mLbl);
      item.appendChild(pbrWrap);

      sel.addEventListener("change", () => {
        materialStyles.preset = "custom";
        materialStyles.groups[grp].mode = sel.value;
        if (sel.value === "pbr_gloss" && materialStyles.groups[grp].roughness > 0.7) {
          materialStyles.groups[grp].roughness = 0.30;
          rInput.value = "0.30";
          rSpan.textContent = "粗糙度 Roughness: 0.30";
        }
        pbrWrap.classList.toggle("hidden", sel.value !== "pbr_gloss");
        presetBtns.forEach((b) => (b.className = "mat-preset-btn small-btn ghost-btn"));
        onMaterialsChanged?.(materialStyles);
      });

      rInput.addEventListener("input", () => {
        const v = Number(rInput.value);
        materialStyles.preset = "custom";
        materialStyles.groups[grp].roughness = v;
        rSpan.textContent = `粗糙度 Roughness: ${v.toFixed(2)}`;
        onMaterialsChanged?.(materialStyles);
      });

      mInput.addEventListener("input", () => {
        const v = Number(mInput.value);
        materialStyles.preset = "custom";
        materialStyles.groups[grp].metallic = v;
        mSpan.textContent = `金属度 Metallic: ${v.toFixed(2)}`;
        onMaterialsChanged?.(materialStyles);
      });

      styleList.appendChild(item);
    });
  }

  async function pollStage4Job(jobId) {
    if (!projectId || !jobId) return;
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/jobs/sync`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ job_id: jobId, auto_download: true }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      if (out.job && projectData?.project?.jobs) {
        projectData.project.jobs[jobId] = out.job;
        renderJobs();
      }
      const st = out.status || "running";
      if (st === "success") {
        stopPolling();
        if (out.stage4_textures) stage4Textures = out.stage4_textures;
        if (typeof out.revision === "number") onMutated(out.revision, false);
        renderGroupMatrix();
        texStatus.textContent = `任务 ${jobId} 完成：${Object.values(out.downloaded_slots || {}).join(", ")}`;
        texStatus.className = "save-status ok";
      } else if (st === "failed" || st === "cancelled" || st === "error") {
        stopPolling();
        texStatus.textContent = `任务 ${jobId} 失败 (${st})`;
        texStatus.className = "save-status err";
      } else {
        texStatus.textContent = `正在执行云端任务 ${jobId} (${out.progress || 0}%)…`;
        texStatus.className = "save-status";
        pollTimer = setTimeout(() => pollStage4Job(jobId), 3500);
      }
    } catch (err) {
      stopPolling();
      texStatus.textContent = `同步失败：${err.message || err}`;
      texStatus.className = "save-status err";
    }
  }

  channelSelect?.addEventListener("change", syncChannelVisibility);
  agentUvProviderSelect.addEventListener("change", () => {
    agentBox?.classList.add("hidden");
    syncChannelVisibility();
  });
  groupSelect?.addEventListener("change", () => {
    if (uploadGroupSelect) uploadGroupSelect.value = groupSelect.value;
    renderGroupMatrix();
  });
  uploadGroupSelect?.addEventListener("change", () => {
    if (groupSelect) groupSelect.value = uploadGroupSelect.value;
    renderGroupMatrix();
  });
  providerSelect?.addEventListener("change", renderProviderBanner);
  openSettingsBtn?.addEventListener("click", () => openSettings?.());

  reloadBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    reloadBtn.disabled = true;
    texStatus.textContent = "正在刷新第 4 步贴图、比例与 3D 预览状态…";
    texStatus.className = "save-status";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}`);
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      projectData = out;
      if (out.stage4_textures) stage4Textures = out.stage4_textures;
      if (out.material_styles) materialStyles = out.material_styles;
      syncGroupSelectOptions();
      renderGroupMatrix();
      renderJobs();
      renderStyleControls();
      onMutated(out.project.revision, false);
      await onReloaded?.(out);
      texStatus.textContent = `已刷新最新状态 (rev ${out.project.revision})`;
      texStatus.className = "save-status ok";
    } catch (err) {
      texStatus.textContent = `刷新失败：${err.message || err}`;
      texStatus.className = "save-status err";
    } finally {
      reloadBtn.disabled = false;
    }
  });

  genGuidesBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    genGuidesBtn.disabled = true;
    texStatus.textContent = "正在调用 Blender 渲染分组灰模白底正交引导图…";
    texStatus.className = "save-status";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/textures/guides`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      if (out.stage4_textures) stage4Textures = out.stage4_textures;
      renderGroupMatrix();
      texStatus.textContent = `已导出 ${(out.generated || []).length} 组灰模白底引导图到 textures/guides/`;
      texStatus.className = "save-status ok";
    } catch (err) {
      texStatus.textContent = `引导图导出失败：${err.message || err}`;
      texStatus.className = "save-status err";
    } finally {
      genGuidesBtn.disabled = false;
    }
  });

  agentBundleBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    const requestedProject = projectId;
    agentBundleBtn.disabled = true;
    agentUvProviderSelect.disabled = true;
    if (copyAgentBtn) copyAgentBtn.disabled = true;
    if (agentOutput) agentOutput.textContent = "正在核对现有结果、估算待展开组的分图收益…";
    agentBox?.classList.remove("hidden");
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/textures/agent-bundle`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ notes: agentNotesInput?.value || "", uv_provider: agentUvProviderSelect.value }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      if (requestedProject !== projectId || out.revision !== getRevision())
        throw new Error("项目或版本已变化，请刷新状态后重新生成。");
      if (agentOutput) agentOutput.textContent = out.agent_instruction || JSON.stringify(out, null, 2);
      if (copyAgentBtn) copyAgentBtn.disabled = false;
      texStatus.textContent = "已生成 Agent 贴图任务包！完成后点「↻ 刷新状态」即可预览。";
      texStatus.className = "save-status ok";
    } catch (err) {
      if (agentOutput) agentOutput.textContent = `生成失败：${err.message || err}`;
      texStatus.textContent = `生成失败：${err.message || err}`;
      texStatus.className = "save-status err";
    } finally {
      agentBundleBtn.disabled = false;
      agentUvProviderSelect.disabled = false;
    }
  });

  copyAgentBtn?.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(agentOutput?.textContent || "");
      copyAgentBtn.textContent = "已复制 ✓";
      setTimeout(() => {
        copyAgentBtn.textContent = "一键复制任务包";
      }, 1500);
    } catch {
      // Ignore clipboard failure
    }
  });

  closeAgentBtn?.addEventListener("click", () => agentBox?.classList.add("hidden"));

  function buildTextureApiPayload(confirmed) {
    return {
      expected_revision: getRevision(),
      provider: providerSelect?.value || "tripo_cn",
      group: groupSelect?.value || "head",
      stage: stageSelect?.value || "uv",
      reuse_uv: Boolean(reuseUvCheck?.checked ?? true),
      confirmed,
    };
  }

  dryRunBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    dryRunOutput.textContent = "正在参数预检…";
    dryRunOutput.classList.remove("hidden");
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/textures/run-api`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildTextureApiPayload(false)),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      dryRunOutput.textContent = JSON.stringify(out, null, 2);
    } catch (err) {
      dryRunOutput.textContent = `预检提示：${err.message || err}`;
    }
  });

  runApiBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    runApiBtn.disabled = true;
    texStatus.textContent = "正在提交云端 UV / 贴图任务…";
    texStatus.className = "save-status";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/textures/run-api`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(buildTextureApiPayload(true)),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      onMutated(out.revision, false);
      if (out.job && projectData?.project?.jobs) {
        projectData.project.jobs[out.job.job_id] = out.job;
        renderJobs();
        texStatus.textContent = `已提交 ${out.job.stage}:${out.job.params?.group}，轮询下载中…`;
        pollStage4Job(out.job.job_id);
      }
    } catch (err) {
      texStatus.textContent = `提交失败：${err.message || err}`;
      texStatus.className = "save-status err";
    } finally {
      runApiBtn.disabled = false;
    }
  });

  uploadInput?.addEventListener("change", async () => {
    const file = uploadInput.files?.[0];
    uploadInput.value = "";
    if (!file || !projectId) return;
    const grp = uploadGroupSelect?.value || groupSelect?.value || "head";
    const kind = uploadKindSelect?.value || "texture_glb";
    texStatus.textContent = `正在上传 ${file.name} 到 ${grp} (${kind})…`;
    texStatus.className = "save-status";
    try {
      const b64 = await readFileAsBase64(file);
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/textures/upload`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: getRevision(),
          group: grp,
          kind,
          filename: file.name,
          content_base64: b64,
        }),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      if (out.stage4_textures) stage4Textures = out.stage4_textures;
      renderGroupMatrix();
      if (typeof out.revision === "number") onMutated(out.revision, false);
      texStatus.textContent = `已导入 ${out.path}`;
      texStatus.className = "save-status ok";
    } catch (err) {
      texStatus.textContent = `上传失败：${err.message || err}`;
      texStatus.className = "save-status err";
    }
  });

  presetBtns.forEach((btn) => {
    btn.addEventListener("click", () => {
      const pkey = btn.dataset.preset;
      const preset = MATERIAL_PRESETS[pkey];
      if (!preset) return;
      materialStyles.preset = pkey;
      Object.entries(preset.groups).forEach(([grp, cfg]) => {
        materialStyles.groups[grp] = { ...cfg };
      });
      renderStyleControls();
      onMaterialsChanged?.(materialStyles);
      if (styleStatus) {
        styleStatus.textContent = `已切换预设「${preset.label}」（预览已实时响应，点击应用即可写入 Blend）。`;
        styleStatus.className = "save-status";
      }
    });
  });

  saveStylesBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    saveStylesBtn.disabled = true;
    if (styleStatus) {
      styleStatus.textContent = "正在保存材质配置到 work/material_styles.json…";
      styleStatus.className = "save-status";
    }
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/material-styles`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(materialStyles),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      materialStyles = out.material_styles || materialStyles;
      renderStyleControls();
      if (styleStatus) {
        styleStatus.textContent = "材质风格配置已保存（点击「应用材质到 character.blend」即可烘焙写入）。";
        styleStatus.className = "save-status ok";
      }
    } catch (err) {
      if (styleStatus) {
        styleStatus.textContent = `保存失败：${err.message || err}`;
        styleStatus.className = "save-status err";
      }
    } finally {
      saveStylesBtn.disabled = false;
    }
  });

  async function runAssemble(triggerBtn, statusEl) {
    if (!projectId) return;
    if (triggerBtn) triggerBtn.disabled = true;
    if (assembleBtn && assembleBtn !== triggerBtn) assembleBtn.disabled = true;
    if (applyMaterialsBtn && applyMaterialsBtn !== triggerBtn) applyMaterialsBtn.disabled = true;
    if (statusEl) {
      statusEl.textContent = "正在调用 Blender 组装模型、应用材质并刷新 3D 预览（约 3~12 秒）…";
      statusEl.className = "save-status";
    }
    try {
      const res = await guardedFetch(`/api/projects/${encodeURIComponent(projectId)}/assemble`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: getRevision(),
          material_styles: materialStyles,
        }),
      });
      if (!res) {
        if (statusEl) statusEl.textContent = "已取消，未执行本次操作。";
        return;
      }
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      if (out.material_styles) materialStyles = out.material_styles;
      if (out.stage4_textures) stage4Textures = out.stage4_textures;
      renderGroupMatrix();
      renderStyleControls();
      onMutated(out.revision, false);
      const texCnt = (out.textured_groups || []).length;
      const clayCnt = (out.clay_fallback_groups || []).length;
      const review = renderPartRecovery(out.assembly_params);
      const vrmMissing = out.assembly_params && out.assembly_params.vrm_addon_available === false;
      const warnSuffix = vrmMissing
        ? " · ⚠️ 未检测到 Blender VRM Add-on，卡通组已暂用哑光预览占位（导出 VRM 前需先安装插件）"
        : "";
      if (statusEl) {
        statusEl.textContent = `组装并刷新完成！(${texCnt} 组已贴图 / ${clayCnt} 组灰模占位 · rev ${out.revision})${warnSuffix}`;
        statusEl.className = vrmMissing || review ? "save-status" : "save-status ok";
      }
      await onAssembled?.(out);
    } catch (err) {
      if (statusEl) {
        statusEl.textContent = `组装失败：${err.message || err}`;
        statusEl.className = "save-status err";
      }
    } finally {
      if (assembleBtn) assembleBtn.disabled = false;
      if (applyMaterialsBtn) applyMaterialsBtn.disabled = false;
    }
  }

  async function runReapplyMaterials(target, triggerBtn, statusEl) {
    if (!projectId) return;
    if (triggerBtn) triggerBtn.disabled = true;
    if (assembleBtn && assembleBtn !== triggerBtn) assembleBtn.disabled = true;
    if (applyMaterialsBtn && applyMaterialsBtn !== triggerBtn) applyMaterialsBtn.disabled = true;
    if (hotSwapVrmBtn && hotSwapVrmBtn !== triggerBtn) hotSwapVrmBtn.disabled = true;
    if (statusEl) {
      statusEl.textContent =
        target === "character"
          ? "正在无损热更新材质到 character.blend 并刷新预览（保留当前比例与修复）…"
          : "正在无损热更新材质到已绑骨 VRM（免重做第 5~6 步绑骨与表情）…";
      statusEl.className = "save-status";
    }
    try {
      const res = await guardedFetch(`/api/projects/${encodeURIComponent(projectId)}/materials/reapply`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: getRevision(),
          material_styles: materialStyles,
          target,
        }),
      });
      if (!res) {
        if (statusEl) statusEl.textContent = "已取消，未执行本次操作。";
        return;
      }
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      if (out.material_styles) materialStyles = out.material_styles;
      if (out.stage4_textures) stage4Textures = out.stage4_textures;
      renderGroupMatrix();
      renderStyleControls();
      if (typeof out.revision === "number") onMutated(out.revision, false);
      if (statusEl) {
        statusEl.textContent = `热更新成功 (${(out.updated_targets || []).join(" + ")} · rev ${out.revision})！`;
        statusEl.className = "save-status ok";
      }
      await onVrmMaterialsHotSwapped?.(out);
    } catch (err) {
      if (statusEl) {
        statusEl.textContent = `热更新失败：${err.message || err}`;
        statusEl.className = "save-status err";
      }
    } finally {
      if (assembleBtn) assembleBtn.disabled = false;
      if (applyMaterialsBtn) applyMaterialsBtn.disabled = false;
      if (hotSwapVrmBtn) hotSwapVrmBtn.disabled = false;
    }
  }

  assembleBtn?.addEventListener("click", () => runAssemble(assembleBtn, assembleStatus));
  applyMaterialsBtn?.addEventListener("click", () => {
    if (stage4Textures.character_blend_exists) {
      runReapplyMaterials("character", applyMaterialsBtn, styleStatus);
    } else {
      runAssemble(applyMaterialsBtn, styleStatus);
    }
  });
  hotSwapVrmBtn?.addEventListener("click", () => {
    const target = stage4Textures.character_blend_exists ? "both" : "vrm";
    runReapplyMaterials(target, hotSwapVrmBtn, styleStatus);
  });

  return {
    inspectUV(group, name) {
      const row = Object.values(stage4Textures.groups).find(r => r.parent === group && r.parts?.includes(name))
        || stage4Textures.groups[group];
      if (!row?.group_glb?.exists) return false;
      const source = row.texture_glb?.exists ? "texture" : row.uv_glb?.exists ? "uv" : "model";
      return () => check.open(projectId, stage4Textures.groups, row.group, source, name);
    },
    loadProjectData(data) {
      check.close();
      stopPolling();
      projectData = data;
      projectId = data.project.id;
      stage4Textures = data.stage4_textures || { groups: {}, classified_blend_exists: false, character_blend_exists: false };
      materialStyles = data.material_styles ? structuredClone(data.material_styles) : structuredClone({
        preset: "all_mtoon",
        groups: MATERIAL_PRESETS.all_mtoon.groups,
        part_overrides: {},
      });
      if (texStatus) texStatus.textContent = "";
      if (assembleStatus) assembleStatus.textContent = "";
      renderPartRecovery(data.assembly_params);
      if (styleStatus) styleStatus.textContent = "";
      dryRunOutput?.classList.add("hidden");
      agentBox?.classList.add("hidden");
      syncChannelVisibility();
      syncGroupSelectOptions();
      renderProviderBanner();
      renderGroupMatrix(true);
      renderJobs();
      renderStyleControls();
    },
    updateProviderStatus(providers) {
      if (!projectData) projectData = {};
      if (providers) projectData.provider_status = providers;
      renderProviderBanner();
    },
    updateGroups(nextGroups) {
      if (!projectData) projectData = {};
      projectData.groups = nextGroups || { texture_groups: {}, material_groups: {}, physics_groups: {} };
      renderStyleControls();
    },
    async saveState() {
      if (!projectId) return;
      const res = await fetch(`/api/projects/${encodeURIComponent(projectId)}/material-styles`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(materialStyles),
      });
      const out = await res.json();
      if (!res.ok) throw new Error(out.error || `保存材质配置失败 (HTTP ${res.status})`);
      if (out.material_styles) materialStyles = out.material_styles;
      renderStyleControls();
    },
    getMaterialStyles() {
      return materialStyles;
    },
  };
}
