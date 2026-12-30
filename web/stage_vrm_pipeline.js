// SPDX-License-Identifier: Apache-2.0
import { studioOrder } from "./approvals.js";
import { issued, reviewOptions } from "./agent_review.js";

import { createVrmGuide } from "./vrm_guide.js";
import { setupPoses } from "./poses.js";
import { setupRigTrials } from "./rig_trials.js";

const footNotes = {
  tip_below_ground: "趾端低于地面",
  pivot_above_upper: "转轴高于采样上沿",
  pivot_below_sole: "转轴低于采样下沿",
  tall_section: "上下沿跨度大，核对脚底实际位置",
  near_ankle: "采样靠近脚踝",
  insufficient_surface: "上下沿采样不足",
  multiple_layers: "采样穿过多层表面",
  uneven_surface: "附近轮廓高差较大",
  missing_chain: "足部骨链不完整",
};

function footReadout(sample) {
  const box = document.createElement("div");
  box.className = "rig-foot-readout";
  const mm = v => Number.isFinite(v) ? (v * 1000).toFixed(1).replace(/^-0\.0$/, "0.0") : "—";
  for (const [label, value] of [
    ["转轴高度", mm(sample.pivot_m)],
    ["下沿 ～ 上沿", [sample.lower_m, sample.upper_m].map(mm).join(" ～ ")],
    ["趾端高度", mm(sample.tip_m)],
  ]) {
    const cell = document.createElement("div");
    const number = document.createElement("strong");
    number.textContent = value;
    cell.append(label, number);
    box.append(cell);
  }
  for (const codes of [sample.flags, sample.limitations]) {
    if (!codes?.length) continue;
    const note = document.createElement("span");
    if (codes === sample.flags) note.className = "foot-warning";
    note.textContent = codes.map(code => footNotes[code] || code).join(" · ");
    box.append(note);
  }
  return box;
}

function readFileAsBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(String(reader.result || ""));
    reader.onerror = () => reject(new Error("读取文件失败"));
    reader.readAsDataURL(file);
  });
}

export function createVrmPipelineController({
  navigate,
  guardedFetch,
  getRevision,
  onMutated,
  openSettings,
  onVrmUpdated,
  reduceExpressions,
}) {
  const rigStatusPills = document.getElementById("rigStatusPills");
  const rigReloadBtn = document.getElementById("rigReloadBtn");
  const rigChannelSelect = document.getElementById("rigChannelSelect");
  const rigAgentPanel = document.getElementById("rigAgentPanel");
  const rigApiPanel = document.getElementById("rigApiPanel");
  const rigUploadPanel = document.getElementById("rigUploadPanel");

  const rigAgentNotesInput = document.getElementById("rigAgentNotesInput");
  const rigAgentBundleBtn = document.getElementById("rigAgentBundleBtn");

  const rigExportInputBtn = document.getElementById("rigExportInputBtn");
  const rigExportInputBtn2 = document.getElementById("rigExportInputBtn2");
  const rigProviderSelect = document.getElementById("rigProviderSelect");
  const rigActiveProviderInfo = document.getElementById("rigActiveProviderInfo");
  const rigOpenSettingsBtn = document.getElementById("rigOpenSettingsBtn");
  const rigDryRunBtn = document.getElementById("rigDryRunBtn");
  const rigRunApiBtn = document.getElementById("rigRunApiBtn");
  const rigDryRunOutput = document.getElementById("rigDryRunOutput");
  const rigJobsTable = document.getElementById("rigJobsTable");
  const rigUploadFbxInput = document.getElementById("rigUploadFbxInput");
  const rigBuildVrmBtn = document.getElementById("rigBuildVrmBtn");
  const rigInspectBtn = document.getElementById("rigInspectBtn");
  const rigToggleBtn = document.getElementById("rigToggleBtn");
  const rigView = document.getElementById("rigView");
  const rigFixBundleBtn = document.getElementById("rigFixBundleBtn");
  const rigStatus = document.getElementById("rigStatus");

  const exprStatusPills = document.getElementById("exprStatusPills");
  const exprReloadBtn = document.getElementById("exprReloadBtn");
  const exprAgentNotesInput = document.getElementById("exprAgentNotesInput");
  const exprAgentBundleBtn = document.getElementById("exprAgentBundleBtn");
  const exprBuildLocalBtn = document.getElementById("exprBuildLocalBtn");
  const exprStatus = document.getElementById("exprStatus");

  const releaseReloadBtn = document.getElementById("releaseReloadBtn");

  let projectId = null;
  let projectData = null;
  let stage56 = {};
  let pollTimer = null, pollGeneration = 0;

  const guide = document.getElementById("rigGuide") && createVrmGuide(navigate, pollRigJob, clearBundles);
  const rigTrialMode = document.getElementById("rigTrialMode");

  function stopPolling() {
    pollGeneration++;
    if (pollTimer) {
      clearTimeout(pollTimer);
      pollTimer = null;
    }
  }

  function syncRigChannelVisibility() {
    const ch = rigChannelSelect?.value || "agent_bundle";
    rigAgentPanel?.classList.toggle("hidden", ch !== "agent_bundle");
    rigApiPanel?.classList.toggle("hidden", ch !== "tripo_api");
    rigUploadPanel?.classList.toggle("hidden", ch !== "manual_upload");
  }

  function renderProviderBanner() {
    if (!rigActiveProviderInfo) return;
    const prov = rigProviderSelect?.value || "tripo_cn";
    const st = projectData?.provider_status?.[prov];
    if (!st) {
      rigActiveProviderInfo.textContent = "正在读取密钥配置…";
      return;
    }
    if (st.configured) {
      rigActiveProviderInfo.innerHTML = `<span class="status-dot ok"></span><strong>已配置密钥</strong>（来源：${st.source}）`;
    } else {
      rigActiveProviderInfo.innerHTML = `<span class="status-dot err"></span>未配置 <code>${st.env_var}</code>，请先点「⚙ 设置密钥」`;
    }
  }

  function renderInspection() {
    if (!rigInspectBtn) return;
    const info = stage56.rig_inspection || {};
    const ready = stage56.character_blend_exists && stage56.rig_input_meta_exists && stage56.rig_fbx_exists;
    document.getElementById("rigInspection").classList.toggle("hidden", !ready);
    rigToggleBtn.classList.toggle("hidden", !info.saved || !!info.unreadable);
    rigToggleBtn.textContent = info.enabled ? "停用校正" : "启用校正";
    const summary = document.getElementById("rigInspectionSummary");
    const status = info.unreadable ? "校正文件损坏，请重新提交" :
      info.saved ? (info.enabled ? "已启用校正" : "已停用校正") : "使用原骨架";
    summary.textContent = status + (info.stale ? " · 输入已变化，请重新检查。" : " · 检查不会修改当前预览。");
    document.getElementById("rigComparison").classList.toggle("hidden", !info.counts);
    const sheets = document.getElementById("rigSheets");
    sheets.replaceChildren();
    if (!info.counts) return;
    const messages = [status];
    if (info.correction.state === "invalid" && !info.unreadable) {
      messages[0] = "校正无效，重建前请停用或重新校正";
    }
    const used = stage56.weight_report?.rig_corrections;
    if (stage56.preview_vrm_exists && used?.edits_sha256 !== info.correction.edits_sha256) {
      messages.push("当前预览与校正配置不同，需重新装配");
    }
    const coverage = info.rig_group_coverage;
    if (coverage?.requested) {
      messages.push(`阶段 3 绑骨标注匹配 ${coverage.matched}/${coverage.requested}`);
      if (coverage.waist_chain_unresolved) {
        messages.push("腰饰同组有分件无法独立匹配，请检查腰饰和相邻衣片是否合并");
      }
      if (coverage.matched !== coverage.requested) {
        messages.push(`缺失 ${coverage.missing.length} 件，归属不明 ${coverage.ambiguous.length} 件，请查看诊断 JSON 并在传权重前修正`);
      }
    }
    if (info.mesh_issues.length) messages.push(`有 ${info.mesh_issues.length} 处远离主体的碎片，需单独检查`);
    if (!info.hand_vertices.left || !info.hand_vertices.right) messages.push("手部缺少可用标注时跳过该侧网格距离检查");
    const active = info.feet?.corrected || info.feet?.raw;
    for (const option of rigView.querySelectorAll('option[value$="_foot"]')) {
      const foot = option.value.split("_")[0];
      const sample = active?.[foot];
      option.hidden = !sample;
      const label = foot === "left" ? "左脚" : "右脚";
      if (sample?.flags?.length) messages.push(label + "需复核");
      else if (sample && !Number.isFinite(sample.upper_m)) messages.push(label + "采样不足");
    }
    if (!active) {
      if (rigView.value.endsWith("_foot")) rigView.value = "skeleton_4view";
      messages.push("重新生成对照图可查看足部");
    }
    const side = rigView.value.endsWith("_foot") ? rigView.value.split("_")[0] : null;
    document.getElementById("rigFootHint").hidden = !side;
    summary.textContent = messages.join(" · ");
    const base = `/api/projects/${encodeURIComponent(projectId)}/files/work/rig_`;
    document.getElementById("rigReport").href = base + "diagnostics.json?v=" + info.stamp;
    for (const [key, count] of Object.entries(info.counts)) {
      const raw = key === "raw";
      const link = document.createElement("a");
      link.href = base + rigView.value + (raw ? "" : "_corrected") + ".png?v=" + info.stamp;
      link.target = "_blank";
      link.rel = "noopener";
      link.textContent = `${raw ? "原始骨架" : "校正后"} · ${count} 根骨骼需复核`;
      const sample = info.feet?.[key]?.[side];
      if (sample) link.textContent = (raw ? "原始骨架" : "校正后") + " · 高度（mm）";
      const image = document.createElement("img");
      image.src = link.href;
      image.alt = link.textContent + rigView.selectedOptions[0].textContent;
      link.append(image);
      sheets.append(link);
      if (sample) sheets.append(footReadout(sample));
    }
  }

  async function inspectRig(change = {}) {
    const id = projectId;
    rigBuildVrmBtn.disabled = rigToggleBtn.disabled = rigInspectBtn.disabled = true;
    rigStatus.className = "save-status";
    rigStatus.textContent = "正在检查骨架与本地网格，生成全身和双手对照图…";
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(id)}/rig/inspect`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_revision: getRevision(), ...change }),
      });
      const out = await res.json();
      if (projectId !== id) return;
      if (!res.ok) throw new Error([out.error, out.detail].filter(Boolean).join(" ") || `HTTP ${res.status}`);
      stage56 = out.stage56_vrm;
      onMutated(out.revision, false);
      renderStatusPills();
      rigStatus.className = "save-status ok";
      rigStatus.textContent = "检查完成。校正将在下次本地装配时生效。";
    } catch (err) {
      if (projectId !== id) return;
      rigStatus.className = "save-status err";
      rigStatus.textContent = err.message;
    } finally {
      rigBuildVrmBtn.disabled = rigToggleBtn.disabled = rigInspectBtn.disabled = false;
    }
  }

  rigView?.addEventListener("change", renderInspection);
  rigInspectBtn?.addEventListener("click", () => inspectRig());
  rigToggleBtn?.addEventListener("click", () => inspectRig({ enabled: !stage56.rig_inspection.enabled }));

  function renderStatusPills(reset = false) {
    clearBundles();
    guide?.update(stage56, projectData?.project?.jobs, reset);
    renderInspection();
    const s = stage56 || {};
    if (rigStatusPills) {
      rigStatusPills.innerHTML = [
        `<span class="mat-pill${s.character_blend_exists ? " ok" : ""}">character.blend</span>`,
        `<span class="mat-pill${s.rig_input_glb_exists ? " ok" : ""}">无发体</span>`,
        `<span class="mat-pill${s.rig_fbx_exists ? " ok" : ""}">骨骼FBX</span>`,
        `<span class="mat-pill${s.preview_vrm_exists ? " ok" : ""}">预览VRM</span>`,
      ].join("");
    }
    if (exprStatusPills) {
      const check = s.vrm_check;
      const exprCnt = Number(check?.base_expression_count ?? check?.bound_expression_count ?? 0);
      const countLabel = check?.base_expression_count == null && exprCnt > 13
        ? `绑定 ${exprCnt} 项` : `表情 ${exprCnt}/13`;
      const mouth = s.vrm_check?.mouth_aa;
      let mouthLabel = "";
      if (mouth?.status === "sampled" && Number.isInteger(mouth.sampled_faces) && mouth.sampled_faces > 0
          && Number.isInteger(mouth.stretched_faces)) {
        mouthLabel = `aa 采样 ${mouth.sampled_faces} 面 · 疑似拉伸 ${mouth.stretched_faces} 面`;
      } else if (mouth) {
        mouthLabel = "aa 唇缘覆盖未确认，请复核";
      }
      exprStatusPills.innerHTML = [
        `<span class="mat-pill${s.vrm_ready_blend_exists ? " ok" : ""}">已绑骨VRM</span>`,
        `<span class="mat-pill${s.pre_expressions_backup_exists ? " ok" : ""}">表情前备份</span>`,
        `<span class="mat-pill${exprCnt === 13 ? " ok" : ""}">${countLabel}</span>`,
        mouthLabel ? `<span class="mat-pill">${mouthLabel}</span>` : "",
      ].join("");
    }
  }

  function renderRigJobs() {
    if (!rigJobsTable) return;
    const jobs = Object.values(projectData?.project?.jobs || {}).filter((j) => j.stage === "rig");
    jobs.sort((a, b) => String(b.created_at || "").localeCompare(String(a.created_at || "")));
    rigJobsTable.innerHTML = "";
    jobs.slice(0, 5).forEach((j) => {
      const row = document.createElement("div");
      row.className = "job-row";
      const st = j.status || "running";
      const act =
        st === "success"
          ? "<span style='color:var(--ok);font-weight:700'>完成</span>"
          : "<button type='button' class='link-mini-btn'>同步</button>";
      row.innerHTML = `<span>[rig] <code>${j.job_id}</code> · ${st}</span><span>${act}</span>`;
      const btn = row.querySelector("button");
      if (btn) btn.addEventListener("click", () => pollRigJob(j.job_id));
      rigJobsTable.appendChild(row);
    });
  }

  async function reloadState(triggerBtn, statusEl) {
    if (!projectId) return;
    if (triggerBtn) triggerBtn.disabled = true;
    if (statusEl) {
      statusEl.textContent = "正在刷新最新状态与 VRM 3D 预览…";
      statusEl.className = "save-status";
    }
    const id = projectId;
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(id)}`);
      const out = await res.json();
      if (id !== projectId) return;
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      projectData = out;
      trials.reset();
      resetPoses();
      if (out.stage56_vrm) stage56 = out.stage56_vrm;
      renderStatusPills(true);
      renderRigJobs();
      onMutated(out.project.revision, false);
      await onVrmUpdated?.(out, true);
      if (id !== projectId) return;
      if (statusEl) {
        statusEl.textContent = `已刷新最新状态 (rev ${out.project.revision})`;
        statusEl.className = "save-status ok";
      }
    } catch (err) {
      if (id !== projectId) return;
      if (statusEl) {
        statusEl.textContent = `刷新失败：${err.message || err}`;
        statusEl.className = "save-status err";
      }
    } finally {
      if (triggerBtn) triggerBtn.disabled = false;
    }
  }

  async function pollRigJob(jobId) {
    if (!projectId || !jobId) return;
    stopPolling();
    const id = projectId, turn = pollGeneration;
    try {
      const res = await fetch(`/api/projects/${encodeURIComponent(id)}/jobs/sync`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ job_id: jobId, auto_download: true }),
      });
      const out = await res.json();
      if (id !== projectId || turn !== pollGeneration) return;
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      if (out.job && projectData?.project?.jobs) {
        projectData.project.jobs[jobId] = out.job;
        renderRigJobs();
      }
      if (out.stage56_vrm) stage56 = out.stage56_vrm;
      renderStatusPills();
      if (typeof out.revision === "number") onMutated(out.revision, false);

      const st = out.status || "running";
      if (st === "success") {
        stopPolling();
        if (stage56.rig_input_meta_exists && stage56.rig_fbx_exists) guide?.selectRig("inspect");
        rigStatus.textContent = "骨架已下载。请核对关节位置再绑定。";
        rigStatus.className = "save-status ok";
      } else if (st === "failed" || st === "cancelled" || st === "canceled" || st === "error") {
        stopPolling();
        rigStatus.textContent = `绑骨任务 ${jobId} 失败 (${st})`;
        rigStatus.className = "save-status err";
      } else {
        rigStatus.textContent = `正在执行云端绑骨 ${jobId} (${out.progress || 0}%)…`;
        rigStatus.className = "save-status";
        pollTimer = setTimeout(() => pollRigJob(jobId), 3500);
      }
    } catch (err) {
      if (id !== projectId || turn !== pollGeneration) return;
      stopPolling();
      rigStatus.textContent = `同步失败：${err.message || err}`;
      rigStatus.className = "save-status err";
    }
  }

  async function prepareRigInput({ id, revision }) {
    const res = await guardedFetch(`/api/projects/${encodeURIComponent(id)}/rig/export-input`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ expected_revision: revision }),
    });
    if (!res) return null;
    const out = await res.json();
    if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
    if (id === projectId && out.stage56_vrm) {
      stage56 = out.stage56_vrm;
      renderStatusPills();
    }
    return out;
  }

  async function exportRigInput(btn) {
    if (!projectId) return;
    const id = projectId;
    btn.disabled = true;
    rigStatus.textContent = "正在调用 Blender 导出无发/无饰绑骨体 rig_input_hairless.glb…";
    rigStatus.className = "save-status";
    try {
      const out = await prepareRigInput({ id, revision: getRevision() });
      if (id !== projectId) return;
      if (!out) {
        rigStatus.textContent = "已取消，未执行本次操作。";
        return;
      }
      rigStatus.textContent = `已导出 ${out.path}，可提交 Tripo 绑骨或直接上传 FBX。`;
      rigStatus.className = "save-status ok";
    } catch (err) {
      if (id !== projectId) return;
      rigStatus.textContent = `导出失败：${err.message || err}`;
      rigStatus.className = "save-status err";
    } finally {
      btn.disabled = false;
    }
  }

  async function buildRigAndSprings(btn, options = {}) {
    if (!projectId) return;
    rigToggleBtn.disabled = rigInspectBtn.disabled = true;
    if (btn) btn.disabled = true;
    rigStatus.textContent = "正在执行权重传递、SpringBone 物理装配与预览 VRM 导出（约 10~25 秒）…";
    rigStatus.className = "save-status";
    const id = projectId;
    try {
      const res = await guardedFetch(`/api/projects/${encodeURIComponent(id)}/rig/build-vrm`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_revision: getRevision(), ...options }),
      });
      if (id !== projectId) return;
      if (!res) {
        if (rigStatus) rigStatus.textContent = "已取消，未执行本次操作。";
        return;
      }
      const out = await res.json();
      if (id !== projectId) return;
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      if (out.stage56_vrm) stage56 = out.stage56_vrm;
      renderStatusPills(true);
      onMutated(out.revision, false);
      await onVrmUpdated?.(out, true);
      if (id !== projectId) return;
      rigStatus.textContent = `绑骨、物理与预览 VRM 装配完成！(rev ${out.revision})`;
      rigStatus.className = "save-status ok";
    } catch (err) {
      if (id !== projectId) return;
      rigStatus.textContent = `本地装配失败：${err.message || err}`;
      rigStatus.className = "save-status err";
    } finally {
      if (btn) btn.disabled = false;
      rigToggleBtn.disabled = rigInspectBtn.disabled = false;
    }
  }

  const resetPoses = setupPoses(() => ({id:projectId, revision:getRevision()}));
  const trials = setupRigTrials(() => projectId, getRevision, buildRigAndSprings);
  rigChannelSelect?.addEventListener("change", () => {
    clearBundles();
    syncRigChannelVisibility();
    guide?.renderRig();
  });
  rigProviderSelect?.addEventListener("change", renderProviderBanner);
  rigOpenSettingsBtn?.addEventListener("click", () => openSettings?.());

  rigReloadBtn?.addEventListener("click", () => reloadState(rigReloadBtn, rigStatus));
  exprReloadBtn?.addEventListener("click", () => reloadState(exprReloadBtn, exprStatus));
  releaseReloadBtn?.addEventListener("click", () => reloadState(releaseReloadBtn, null));

  rigExportInputBtn?.addEventListener("click", () => exportRigInput(rigExportInputBtn));
  rigExportInputBtn2?.addEventListener("click", () => exportRigInput(rigExportInputBtn2));
  rigBuildVrmBtn?.addEventListener("click", () => buildRigAndSprings(rigBuildVrmBtn));

  // A task can only be copied for the same project, revision and options.
  function bundlePanel(prefix, notes, status) {
    const ui = name => document.getElementById(prefix + name);
    const box = ui("AgentBox"), output = ui("AgentOutput");
    const copy = ui("CopyAgentBtn"), close = ui("CloseAgentBtn");
    const stage = prefix === "rig" ? "rig" : "expressions";
    let generation = 0, version;
    function clear() {
      generation++;
      if (!box) return;
      if (!box.classList.contains("hidden")) status.textContent = "";
      box.classList.add("hidden");
      output.textContent = "";
      copy.disabled = true;
    }
    close?.addEventListener("click", clear);
    notes?.addEventListener("input", clear);
    copy?.addEventListener("click", async () => {
      if (version !== getRevision()) {
        clear();
        status.textContent = "项目版本已变化，请重新生成任务包。";
        return;
      }
      try {
        await navigator.clipboard.writeText(output.textContent);
        status.textContent = "已复制。交给 Agent 制作后，点「更新进度」查看结果。";
      } catch {
        status.textContent = "请手动选择上方任务包文字复制。";
      }
    });
    async function generate(options = {}) {
      const id = projectId, rev = getRevision(), turn = ++generation;
      if (!id) return;
      copy.disabled = true;
      box.classList.remove("hidden");
      output.textContent = "正在准备任务包…";
      status.textContent = "";
      try {
        const res = await fetch(`/api/projects/${encodeURIComponent(id)}/${stage}/agent-bundle`, {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ ...(!options.trial && !options.inspection_only ? reviewOptions(stage) : {}), notes: notes.value, ...options, expected_revision: rev }),
        });
        const out = await res.json();
        if (turn !== generation || id !== projectId) return;
        if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
        if (rev !== getRevision() || rev !== out.revision) throw new Error("项目版本已变化，请更新进度再生成。");
        issued(stage, out);
        version = rev;
        output.textContent = out.agent_instruction;
        copy.disabled = false;
        status.className = "save-status ok";
        status.textContent = options.trial ? "试做后点「更新进度」，再查看试做版本。" : "任务包已准备好。制作后点「更新进度」。";
      } catch (err) {
        if (turn !== generation || id !== projectId) return;
        clear();
        status.className = "save-status err";
        status.textContent = `生成失败：${err.message || err}`;
      }
    }
    return { clear, generate };
  }

  const rigBundle = bundlePanel("rig", rigAgentNotesInput, rigStatus);
  const exprBundle = bundlePanel("expr", exprAgentNotesInput, exprStatus);
  function clearBundles() {
    rigBundle.clear();
    exprBundle.clear();
  }
  rigTrialMode?.addEventListener("change", () => { rigBundle.clear(); guide?.renderRig(); });
  rigAgentBundleBtn?.addEventListener("click", () => rigBundle.generate({ trial: rigTrialMode.checked }));
  rigFixBundleBtn?.addEventListener("click", () => rigBundle.generate({ inspection_only: true }));
  exprAgentBundleBtn?.addEventListener("click", () => exprBundle.generate());

  rigDryRunBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    rigDryRunOutput.textContent = "正在参数预检…";
    rigDryRunOutput.classList.remove("hidden");
    const id = projectId;
    try {
      const res = await studioOrder(`/api/projects/${encodeURIComponent(id)}/rig/run-api`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: getRevision(),
          provider: rigProviderSelect?.value || "tripo_cn",
          confirmed: false,
        }),
      });
      const out = await res.json();
      if (id !== projectId) return;
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      rigDryRunOutput.textContent = JSON.stringify(out, null, 2);
    } catch (err) {
      if (id !== projectId) return;
      rigDryRunOutput.textContent = `预检失败：${err.message || err}`;
    }
  });

  rigRunApiBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    rigRunApiBtn.disabled = true;
    rigStatus.textContent = "正在提交 Tripo VRM 绑骨任务…";
    rigStatus.className = "save-status";
    const id = projectId;
    try {
      const res = await studioOrder(`/api/projects/${encodeURIComponent(id)}/rig/run-api`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: getRevision(),
          provider: rigProviderSelect?.value || "tripo_cn",
          confirmed: true,
        }),
      });
      const out = await res.json();
      if (id !== projectId) return;
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      onMutated(out.revision, false);
      if (out.job && projectData?.project?.jobs) {
        projectData.project.jobs[out.job.job_id] = out.job;
        renderRigJobs();
        renderStatusPills();
        pollRigJob(out.job.job_id);
      }
    } catch (err) {
      if (id !== projectId) return;
      rigStatus.textContent = `提交失败：${err.message || err}`;
      rigStatus.className = "save-status err";
    } finally {
      rigRunApiBtn.disabled = false;
    }
  });

  rigUploadFbxInput?.addEventListener("change", async () => {
    const file = rigUploadFbxInput.files?.[0];
    rigUploadFbxInput.value = "";
    if (!file || !projectId) return;
    rigStatus.textContent = `正在上传 ${file.name}…`;
    rigStatus.className = "save-status";
    const id = projectId;
    try {
      const b64 = await readFileAsBase64(file);
      if (id !== projectId) return;
      const res = await fetch(`/api/projects/${encodeURIComponent(id)}/rig/upload-fbx`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          expected_revision: getRevision(),
          filename: file.name,
          content_base64: b64,
        }),
      });
      const out = await res.json();
      if (id !== projectId) return;
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      if (out.stage56_vrm) stage56 = out.stage56_vrm;
      renderStatusPills();
      onMutated(out.revision, false);
      if (stage56.rig_input_meta_exists) guide?.selectRig("inspect");
      rigStatus.textContent = `已导入 ${out.path}，请核对关节位置再绑定。`;
      rigStatus.className = "save-status ok";
    } catch (err) {
      if (id !== projectId) return;
      rigStatus.textContent = `上传失败：${err.message || err}`;
      rigStatus.className = "save-status err";
    }
  });

  exprBuildLocalBtn?.addEventListener("click", async () => {
    if (!projectId) return;
    exprBuildLocalBtn.disabled = true;
    const optimize = document.getElementById("frFirst")?.checked;
    const review = reviewOptions("expressions");
    exprStatus.textContent = "正在备份并调用 Blender 生成 13 套 VRM 1.0 面部表情（约 10~20 秒）…";
    exprStatus.className = "save-status";
    const id = projectId;
    try {
      const res = await guardedFetch(`/api/projects/${encodeURIComponent(id)}/expressions/build`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expected_revision: getRevision() }),
      });
      if (id !== projectId) return;
      if (!res) {
        if (exprStatus) exprStatus.textContent = "已取消，未执行本次操作。";
        return;
      }
      const out = await res.json();
      if (id !== projectId) return;
      if (!res.ok) throw new Error(out.error || `HTTP ${res.status}`);
      if (out.stage56_vrm) stage56 = out.stage56_vrm;
      renderStatusPills(true);
      onMutated(out.revision, false);
      await onVrmUpdated?.(out, true);
      if (id !== projectId) return;
      exprStatus.textContent = `本地生成完成（rev ${out.revision}），请试演表情和口型。`;
      exprStatus.className = "save-status ok";
      if (optimize && getRevision() === out.revision) {
        await reduceExpressions({id, revision:out.revision, review});
      }
    } catch (err) {
      if (id !== projectId) return;
      exprStatus.textContent = `生成失败：${err.message || err}`;
      exprStatus.className = "save-status err";
    } finally {
      exprBuildLocalBtn.disabled = false;
    }
  });

  return {
    prepareRigInput,
    loadProjectData(data) {
      stopPolling();
      projectData = data;
      projectId = data.project.id;
      const head = data.project.assets?.parts_head_segmented;
      const regions = Object.values(head?.source_meta?.face_topology?.regions || {});
      const card = document.getElementById("exprFace");
      if (card) {
        card.hidden = !regions.length;
        const exported = data.project.assets?.work_parts_classified_blend?.source_meta?.head_sha256;
        document.getElementById("exprFaceNotes").textContent = [
          ...(exported !== head?.sha256 || regions.some(r => r.stale) ? ["分件或导出有变化，请先核对绑骨场景来源。"] : []),
          ...regions.map(r => r.label + " · " + r.parts.join("、") + " · " + r.preserve),
          "打开「表情结构检查」，对照原貌、过渡、满幅与回正。复查眼线闭合、嘴角和斜仰视下的唇缘。",
        ].join("\n");
      }
      trials.reset();
      resetPoses();
      if (guide) {
        rigChannelSelect.value = "agent_bundle";
        rigTrialMode.checked = false;
        document.getElementById("frFirst").checked = false;
        rigAgentNotesInput.value = exprAgentNotesInput.value = "";
        document.getElementById("rigMethod").open = document.getElementById("exprMethod").open = false;
      }
      stage56 = data.stage56_vrm || {};
      if (rigStatus) rigStatus.textContent = "";
      if (exprStatus) exprStatus.textContent = "";
      rigDryRunOutput?.classList.add("hidden");
      syncRigChannelVisibility();
      renderProviderBanner();
      renderStatusPills(true);
      renderRigJobs();
    },
    updateStage(data) {
      if (!data.stage56_vrm || !projectId || (data.project && data.project.id !== projectId)) return;
      if (data.project) projectData = data;
      stage56 = data.stage56_vrm;
      renderStatusPills(true);
      renderRigJobs();
    },
    updateProviderStatus(providers) {
      if (!projectData) projectData = {};
      if (providers) projectData.provider_status = providers;
      renderProviderBanner();
    },
  };
}
