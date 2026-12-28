// SPDX-License-Identifier: Apache-2.0
import {partSelector} from "./reduction.js";

const el = name => document.getElementById("av" + name);
const fmt = n => n.toLocaleString("en-US");
const signed = n => (n > 0 ? "+" : "") + fmt(n);
const actions = {head:"头颈", face:"表情口型", gaze:"八向视线", raise:"抬臂", grasp:"握拳", hands:"袖口",
  squat:"半蹲", crouch:"深蹲", run:"跑步", pickup:"搬取", walk:"行走", recover:"收脚", drag:"横拖", brake:"急停", stop:"回落"};
const reasons = {contact:"邻件接触", "uv-coverage":"UV 覆盖", normal:"法线", seam:"接缝",
  link:"拓扑", "uv-fold":"UV 翻折", "pose-error":"表情误差", "pose-flip":"姿态翻面"};

export function allocation(info, choices, mode, value, previous) {
  const old = previous?.plan.brief || {};
  const brief = previous ? {...old, mode:"exact", target:previous.actual} : {mode, target:value};
  const locked = new Set(old.locked), focus = new Set(old.focus);
  const morphs = [];
  let minimum = info.total;
  for (const [key, part] of Object.entries(info.parts)) {
    const choice = choices.get(key);
    if (choice === "keep") locked.add(key);
    if (locked.has(key) || (old.editable && !old.editable.includes(key))) continue;
    if (part.morph) {
      if (!part.eligible || (previous ? !old.morphs?.includes(key) : !choice)) continue;
      morphs.push(key);
    } else if (part.protected) continue;
    minimum -= Math.floor((part.triangles-12)/2)*2;
    if (choice === "priority") focus.add(key);
  }
  if (locked.size) brief.locked = [...locked];
  if (focus.size) brief.focus = [...focus];
  if (morphs.length || old.morphs) brief.morphs = previous ? old.morphs.filter(k => !locked.has(k)) : morphs;
  const total = brief.mode === "percent" ? Math.round(info.total*brief.target/100) : brief.target;
  let reason;
  if (!Number.isSafeInteger(brief.target) || total < 1 || total >= info.total) reason = "请填写比母版更少的正整数目标。";
  else if (total < minimum) reason = "当前保护下至少需要 " + fmt(minimum) + " 面，请调高目标或调整保护。";
  else if (brief.mode !== "limit" && (info.total-total)%2)
    reason = "按内部边成对减面，精确目标需与母版奇偶性相同。可改用上限。";
  return {brief, total, minimum, reason};
}

export function resultText(result) {
  const {plan, actual} = result;
  const limit = (plan.original_brief || plan.brief).mode === "limit";
  const base = plan.original_brief || plan.brief;
  const remaining = limit ? base.target - actual : 0;
  const moved = Object.values(result.parts).reduce((n,p) => n + Math.max(0,p.delta || 0), 0);
  const face = (plan.brief.morphs || []).reduce((n,k) => n + result.parts[k].before-result.parts[k].actual, 0);
  const labels = [result.met ? "已达标" : "未达标", "目标 " + fmt(plan.target), "实得 " + fmt(actual),
    "比母版减少 " + fmt(plan.before-actual)];
  if (limit) labels.push("原上限 " + fmt(base.target) + (remaining >= 0 ? "，余 " : "，超 ") + fmt(Math.abs(remaining)));
  if (plan.previous) labels.push("较前稿恢复 " + fmt(moved) + " 面");
  if (face) labels.push("形态键网格净减 " + fmt(face) + " 面");
  if (result.missed.length) labels.push("未达到定额 · " + result.missed.join("、"));
  return labels.join(" · ");
}

export function agentTask(session, data, notes) {
  const {directory, template} = data;
  return [
    "第七页 · 本地整身试减 · " + session.id + " · rev " + session.revision,
    "分配要求 · " + (notes.trim() || "结合角色造型安排预算，复查受益和让面区域。"),
    "读取 " + directory + " 内的 parts.json 和 template.json。"
      + (data.views.length ? "对照 shape.png 与 ids.png。" : data.warning),
    "面部和头发不参加通用减面。只有预算中明确启用的形态键件可按多姿态试减。",
    "核对当前原材质、动作和同预算前稿。遵循 docs/avatar-reduction.md，复制模板，只修改 edits。保留 token、brief 和 previous。给出分件选择与理由，其余自动补齐。",
    "本次模板 " + template.token + " · 目标 " + fmt(data.plan.target) + " 面",
    "通过 rework 的 avatar-reduce 传完整 avatar 对象和 expected_revision " + session.revision + "。只生成候选，不改母版、不发布、不派审。",
    "回报工作区、实得面数、保护限制、让面件以及静态和同帧验收链接。回第七页刷新清单查看。达标且经用户选定后，才可用完整工作区 ID 作为 geometry 试压或发布，导出另需确认署名和许可。",
  ].join("\n");
}

function link(host, label, url) {
  const a = document.createElement("a");
  a.textContent = label;
  a.href = url;
  a.target = "_blank";
  a.rel = "noopener";
  host.append(a);
}

export function setupAvatarReduction(getProject, request, openTrial, chooseRelease, onCandidates) {
  const panel = el("Panel"), choice = el("Choice"), mode = el("Mode"), target = el("Target");
  let session, info, prepared, trial, previous, choices, epoch = 0;
  const current = () => session && session.id === getProject().id && session.revision === getProject().revision;
  const status = text => { el("Status").textContent = text; };
  const agent = () => el("Method").value === "agent";
  const budget = () => allocation(info, choices, mode.value, target.valueAsNumber, previous);
  function busy(flag) {
    el("Fields").disabled = el("Reload").disabled = flag;
  }
  async function run(message, work) {
    const seq = ++epoch;
    busy(true);
    status(message);
    try {
      const result = await work();
      if (seq !== epoch) return;
      if (!current()) throw Error("项目已变化，请刷新清单。");
      status("");
      return result;
    } catch (e) {
      if (seq === epoch) status(e.message);
    } finally {
      if (seq === epoch) busy(false);
    }
  }
  function drawParts() {
    const list = el("Parts"), filter = el("Search").value.toLowerCase();
    const last = previous?.plan.brief;
    const rows = Object.entries(info.parts);
    if (trial) rows.sort(([a],[b]) => {
      const score = k => Math.abs(trial.parts[k].delta ?? trial.parts[k].actual - trial.parts[k].before);
      return score(b) - score(a);
    });
    list.replaceChildren();
    for (const [key, part] of rows) {
      if (!key.toLowerCase().includes(filter)) continue;
      const label = document.createElement("label"), text = document.createElement("span");
      const detail = document.createElement("small");
      const count = part.triangles, r = trial?.parts[key];
      const disabled = (part.protected && !part.eligible) || last?.locked?.includes(key)
        || (last?.editable && !last.editable.includes(key)) || (last && part.morph && !last.morphs?.includes(key));
      const state = choices.get(key) || (disabled ? "keep" : last?.focus?.includes(key) ? "priority" :
        part.morph && !last ? "keep" : "auto");
      const hints = [part.optimized ? "第六页已优化" : part.protected, fmt(count)];
      if (!trial && part.eligible) hints.push("多姿态减面");
      if (r) {
        hints.push("计划 " + fmt(r.planned), "实得 " + fmt(r.actual));
        if (r.delta != null) hints.push("较前稿 " + signed(r.delta));
        if (r.locked) hints.push(r.locked);
        if (trial.plan.brief.locked?.includes(key)) hints.push("用户锁定");
        if (trial.plan.brief.focus?.includes(key)) hints.push("重点");
        if (trial.plan.reasons[key]) hints.push(trial.plan.reasons[key]);
        if (r.peak_pose) hints.push("峰值 " + r.peak_pose);
        if (r.actual > r.planned && r.rejected) hints.push("折叠受限 " + Object.entries(r.rejected)
          .map(([k,n]) => (reasons[k] || k) + " ×" + n).join("、"));
      } else {
        if (previous) hints.push("前稿 " + fmt(previous.parts[key].actual));
        if (prepared) {
          const n = prepared.plan.budgets[key];
          hints.push("预计 " + fmt(n) + "（" + signed(n-(previous?.parts[key].actual ?? count)) + "）");
        }
      }
      text.textContent = key;
      detail.textContent = hints.filter(Boolean).join(" · ");
      text.append(detail);
      label.append(text);
      if (!trial) {
        const select = partSelector(state, true, value => { choices.set(key,value); invalidate(); });
        select.disabled = !!disabled;
        if (last?.focus?.includes(key)) select.options[0].disabled = true;
        label.append(select);
      }
      list.append(label);
    }
  }
  function invalidate() {
    const redraw = !!prepared;
    prepared = null;
    el("Prepared").hidden = true;
    el("Notes").hidden = !agent();
    if (!info || trial) return;
    const b = budget();
    el("Unit").textContent = mode.value === "percent" ? "保留百分比" : "三角面数";
    el("Forecast").textContent = b.reason || "母版 " + fmt(info.total) + " → " + fmt(b.total) + " 面 · 保护下限 " + fmt(b.minimum);
    el("Plan").disabled = !!b.reason;
    el("Plan").textContent = agent() ? "准备分配任务包" : "试算分配";
    if (redraw) drawParts();
    status("");
  }
  function edit(base = null) {
    trial = null;
    previous = base;
    choices = new Map();
    mode.disabled = target.disabled = !!base;
    mode.value = base ? "exact" : "limit";
    target.value = base?.actual ?? Math.floor(info.total * .8);
    el("Origin").textContent = base ? "从母版重做 · 保持前稿实得 " + fmt(base.actual) + " 面。请点选或搜索想改善的部位。" : "";
    el("Inherit").hidden = !base?.plan.edits.length;
    el("Carry").checked = true;
    el("Form").hidden = el("Actions").hidden = el("Hint").hidden = false;
    el("Result").hidden = true;
    el("Count").textContent = "分件与保护 · " + Object.keys(info.parts).length;
    el("Search").value = "";
    invalidate();
    drawParts();
  }
  function show(data) {
    trial = data.task.avatar;
    prepared = previous = null;
    el("Form").hidden = el("Actions").hidden = el("Hint").hidden = true;
    el("Result").hidden = false;
    el("Actual").textContent = resultText(trial);
    el("Use").hidden = !trial.met;
    el("Use").onclick = () => {
      if (!current()) return status("项目已变化，请刷新清单。");
      if (trial?.met) chooseRelease(data.task.workspace, trial.actual, data.viewer);
    };
    el("Reason").textContent = data.previous_warning || (trial.met ? "请同时复看恢复细节和让出面数的部位。" :
      "查看分件定额、保护和折叠限制。可以调整目标再试，或按本稿实得数重新分配。");
    el("Count").textContent = "分件实得与差额 · " + Object.keys(trial.parts).length;
    const host = el("Review");
    host.replaceChildren();
    if (data.static_comparison) link(host,"静态对照 ↗",data.static_comparison.url);
    link(host, data.previous ? "三稿验收 ↗" : "只读验收 ↗",data.viewer);
    link(host, "表情与眼神",data.viewer.replace("tab=rig","tab=expressions"));
    for (const key of trial.checks || ["walk","drag","brake","face","gaze"])
      link(host,actions[key],data.viewer + "&compare=" + key);
    el("Search").value = "";
    drawParts();
  }
  async function select() {
    el("Form").hidden = el("Actions").hidden = el("Details").hidden = el("Result").hidden = true;
    if (!choice.value) edit();
    else {
      const data = await run("正在核对母版与候选…", () => request(session,"inspect",{workspace:choice.value}));
      if (!data) return;
      if (data.problems.length) return status(data.problems.join("、"));
      show(data);
    }
    el("Details").hidden = false;
  }
  async function refresh(key = "") {
    session = getProject();
    el("Fields").hidden = true;
    const result = await run("正在核对已登记场景、预览和历史试减稿…", () => request(session,"avatar-list"));
    if (!result) return;
    info = result;
    onCandidates?.(info.candidates);
    el("Info").textContent = "母版 " + fmt(info.total) + " 面 · " + fmt(Object.keys(info.parts).length) +
      " 件 · " + fmt(Object.values(info.parts).reduce((n,p) => n+p.vertices,0)) + " 个导出顶点 · VRM " +
      (info.size/1048576).toFixed(1) + " MiB（内嵌贴图 " + (info.textures/1048576).toFixed(1) + " MiB）";
    choice.replaceChildren(new Option("母版 · 新建试减", ""));
    for (const row of info.candidates) {
      const option = new Option(row.workspace.slice(0,8) + " · " + fmt(row.actual) + " 面" +
        (row.stale ? " · 已过期" : row.met ? "" : " · 未达标"), row.workspace);
      option.disabled = row.stale;
      choice.add(option);
    }
    choice.value = key;
    el("Fields").hidden = false;
    await select();
  }
  el("Plan").onclick = async () => {
    const avatar = {brief:budget().brief};
    if (previous) {
      avatar.previous = choice.value;
      avatar.edits = el("Carry").checked ? previous.plan.edits.filter(r =>
        !avatar.brief.locked?.includes(r.part) && (!info.parts[r.part].protected || avatar.brief.morphs?.includes(r.part))) : [];
    }
    const result = await run("正在采样视角并分配面数…", () => request(session,"avatar-plan",{avatar}));
    if (!result) return;
    prepared = result;
    el("Prepared").hidden = false;
    const same = previous && Object.entries(result.plan.budgets).every(([k,n]) => previous.plan.budgets[k] === n);
    el("Estimate").textContent = "预计 " + fmt(result.plan.planned) + " 面。" +
      (same ? "预算与前稿相同，可调整重点或保护再试。" : "可展开分件查看分配。") + result.warning;
    el("Build").hidden = agent();
    el("Agent").hidden = !agent();
    el("Task").value = agentTask(session,result,el("Notes").value);
    drawParts();
  };
  el("Build").onclick = async () => {
    const result = await run("正在副本上试减并回读 VRM。关闭面板后可刷新清单找回。", () =>
      request(session,"avatar-reduce",{avatar:prepared.template}));
    if (result) await refresh(result.task.workspace);
  };
  el("Copy").onclick = async () => {
    try { await navigator.clipboard.writeText(el("Task").value); status("已复制。生成后刷新清单查看。"); }
    catch { el("Task").select(); status("请手动复制任务包。"); }
  };
  el("Retry").onclick = () => edit(trial);
  el("Diff").onclick = () => openTrial(choice.value);
  el("Reload").onclick = () => refresh();
  choice.onchange = select;
  mode.onchange = () => { target.value = mode.value === "percent" ? 80 : Math.floor(info.total*.8); invalidate(); };
  target.oninput = el("Method").onchange = el("Carry").onchange = el("Notes").oninput = invalidate;
  el("Search").oninput = drawParts;
  panel.ontoggle = () => { if (panel.open && !current()) refresh(); };
  return {
    reset() {
      ++epoch;
      session = info = prepared = previous = trial = null;
      el("Fields").hidden = true;
      panel.open = false;
      el("Info").textContent = el("Notes").value = "";
      busy(false);
      status("");
    },
    pick(name) {
      if (!panel.open || panel.hidden || !current() || !info || el("Fields").disabled || !Object.hasOwn(info.parts,name)) return;
      el("Details").open = true;
      el("Search").value = name;
      drawParts();
      el("Details").scrollIntoView({block:"nearest"});
    },
  };
}
