// SPDX-License-Identifier: Apache-2.0
import {resetReview, reviewOptions} from "./agent_review.js";

const el = id => document.getElementById("fr" + id);
const count = n => n.toLocaleString("zh-CN");

export function budget(info, selected, target) {
  const rows = selected.map(key => info.parts[key]);
  const before = rows.reduce((sum, row) => sum + row.before, 0);
  const minimum = rows.reduce((sum, row) => sum + row.minimum, 0);
  const suggested = before - 2 * Math.min(Math.floor((before-minimum)/2), Math.max(1, Math.floor(before/10)));
  const valid = rows.length > 0 && rows.every(r => !r.reason) && Number.isSafeInteger(target)
    && target >= minimum && target < before && (before-target)%2 === 0;
  return {before, minimum, suggested, valid, total:info.total - before + target};
}

export function setupExpressionReduction(getProject, request, open) {
  const dialog = el("Dialog"), list = el("Parts"), target = el("Target");
  let session, info, busy = false;
  const current = s => {
    const p = getProject();
    return p.id === s.id && p.revision === s.revision && p.tab === "expressions";
  };
  const selected = () => Array.from(list.querySelectorAll("input:checked"), input => input.value);

  function update(reset = false) {
    const names = selected();
    if (reset) {
      const limits = budget(info, names, 0);
      target.min = limits.minimum;
      target.max = limits.before-2;
      target.value = names.length ? limits.suggested : "";
    }
    const b = budget(info, names, target.valueAsNumber);
    target.disabled = !names.length;
    el("Run").disabled = busy || !b.valid;
    el("Estimate").textContent = !names.length ? "至少选择一件。已优化件默认保留。" :
      b.valid ? `选中 ${names.length} 件，共 ${count(b.before)} 面。整身预计 ${count(info.total)} → ${count(b.total)} 面，减少 ${count(info.total-b.total)} 面。` :
      `选中件共 ${count(b.before)} 面，请从 ${count(b.minimum)} 至 ${count(b.before-2)} 按两面递减。`;
  }

  function fill(data) {
    info = data;
    for (const [key, row] of Object.entries(info.parts)) {
      const label = document.createElement("label"), box = document.createElement("input");
      const title = document.createElement("span"), small = document.createElement("small");
      box.type = "checkbox";
      box.value = key;
      box.disabled = !!row.reason;
      box.checked = row.suggested;
      title.textContent = key;
      small.textContent = row.reason || [row.optimized ? "已优化" : "", row.roles.join(" · ")].filter(Boolean).join(" · ");
      title.append(small);
      label.append(box, title, count(row.before));
      list.append(label);
    }
    el("Status").textContent = !list.children.length ? "未找到带形态键的网格，请先完成表情制作。" :
      info.missing.length ? "未检出有效绑定 · " + info.missing.join("、") : "";
    update(true);
  }

  async function trial(s, face_reduction, options, automatic) {
    if (busy || !current(s)) return;
    const status = automatic ? document.getElementById("exprStatus") : el("Status");
    busy = true;
    el("Open").disabled = el("Run").disabled = el("Cancel").disabled = el("Fields").disabled = true;
    status.textContent = "正在副本上采样表情并核对导出的 VRM…";
    try {
      const data = await request(s, "expression-reduce", {face_reduction, ...options});
      if (!current(s)) return;
      resetReview(automatic ? "expressions" : "faceTrial");
      if (!automatic) dialog.close();
      document.getElementById("exprStatus").textContent = "试减副本已保存，当前模型未替换。可在表情返工中找回。";
      await open(data.task.workspace);
    } catch (error) {
      if (current(s)) {
        status.textContent = (automatic ? "基础表情已生成。试减未完成，" : "") + error.message;
        status.className = "save-status err";
      }
    } finally {
      busy = false;
      el("Open").disabled = el("Cancel").disabled = el("Fields").disabled = false;
      if (dialog.open && info) update();
    }
  }

  el("Open").onclick = async () => {
    const s = session = getProject();
    resetReview("faceTrial");
    info = null;
    list.replaceChildren();
    el("Estimate").textContent = target.value = "";
    el("Run").disabled = target.disabled = true;
    el("Status").className = "save-status";
    el("Status").textContent = "正在读取当前场景和表情绑定…";
    dialog.showModal();
    try {
      const data = await request(s, "expression-plan");
      if (s !== session || !dialog.open) return;
      if (!current(s)) throw Error("项目已变化，请关闭后重新读取。");
      fill(data);
    } catch (error) {
      if (s === session) el("Status").textContent = error.message;
    }
  };
  el("Cancel").onclick = () => dialog.close();
  dialog.oncancel = e => { if (busy) e.preventDefault(); };
  list.onchange = () => update(true);
  target.oninput = () => update();
  el("Run").onclick = () => {
    if (!current(session)) {
      el("Status").textContent = "项目已变化，请关闭后重新读取。";
      return;
    }
    return trial(session, {token:info.token, parts:selected(), target:target.valueAsNumber},
      reviewOptions("faceTrial"), false);
  };
  return s => trial(s, {automatic:true}, s.review, true);
}

export function trialSummary(trial) {
  return `选中件 ${count(trial.before)} → ${count(trial.actual)} 面 · 整身 ${count(trial.total_before)} → ${count(trial.total_after)} 面，减少 ${count(trial.total_before-trial.total_after)} 面`;
}

export function partDetails(trial) {
  return Object.entries(trial.parts).map(([name, row]) => {
    const hint = row.peak_pose ? ` · ${row.poses} 个姿态 · 峰值 ${row.peak_pose}（${(1000*row.peak_error).toFixed(3)} mm）`
      : " · " + (row.locked || "原样保留");
    return `${name}　${count(row.before)} → ${count(row.actual)}${hint}`;
  });
}

export function renderTrial(host, trial) {
  host.replaceChildren();
  host.hidden = !trial;
  if (!trial) return;
  const line = (tag, text) => {
    const node = document.createElement(tag);
    node.textContent = text;
    return node;
  };
  host.append(line("strong", trialSummary(trial)));
  if (!trial.met) host.append(line("p", `保护限制下未达到目标 ${count(trial.target)} 面。此稿仅供对照，可调高保留面数再试。`));
  if (trial.missing.length) host.append(line("p", "原件未检出有效绑定 · " + trial.missing.join("、")));
  const detail = document.createElement("details");
  detail.append(line("summary", `查看分件与误差峰值 · ${trial.changed.length} 件有变化`));
  for (const text of partDetails(trial)) detail.append(line("p", text));
  host.append(detail, line("p", "打开只读验收 → 表情结构检查。按变化部位核对原件、过渡、峰值和回正，确认后再采用。"));
}
