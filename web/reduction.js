// SPDX-License-Identifier: Apache-2.0
const fmt = n => n.toLocaleString("en-US");
const ui = name => document.getElementById("reduce" + name);

export function partSelector(value, priority, change) {
  const select = document.createElement("select");
  select.add(new Option("自动", "auto"));
  if (priority) select.add(new Option("重点", "priority"));
  select.add(new Option("锁定", "keep"));
  select.value = value;
  select.onchange = () => change(select.value);
  return select;
}

export function estimate(plan, row, mode, value, protectedKeys) {
  const n = row.triangles;
  const target = mode === "uv" ? plan.uv_target : mode === "ratio" ? Math.round(n * value / 100) : value;
  const min = Object.entries(row.parts).reduce((sum, [key, count]) =>
    sum + (protectedKeys.has(key) ? count : Math.min(12, count)), 0);
  let reason = "";
  if (!row.role) reason = "此组跨头部与身体，暂不支持合并试减。";
  else if (mode === "uv" && n <= plan.uv_limit) reason = "此组已满足 Smart UV 面数要求，无需试减。";
  else if (mode === "ratio" && (!Number.isInteger(value) || value < 1 || value > 99)) reason = "保留比例请填 1–99 的整数。";
  else if (!Number.isInteger(target) || target <= 0 || target >= n) reason = "目标必须为小于当前面数的正整数。";
  else if (target < min) reason = "保护件和基础网格至少需要 " + fmt(min) + " 面。可调高目标或取消部分保护。";
  return { target, total: plan.total - n + target, reason };
}

export function setupReduction(getProject, request, openReview) {
  const dialog = ui("Dialog");
  let session, plan, row, keep, priority, busy;
  const adaptive = () => ui("Strategy").value === "adaptive";
  const matches = key => key.toLowerCase().includes(ui("Search").value.trim().toLowerCase());
  const group = ui("Group"), mode = ui("Mode"), value = ui("Value");
  function update() {
    const {target, total, reason} = estimate(plan, row, mode.value, value.valueAsNumber, keep);
    ui("Submit").disabled = !!reason;
    ui("Count").textContent = "零件保护 · 锁定 " + keep.size +
      (adaptive() ? " · 重点 " + priority.size : "") + " / 共 " + Object.keys(row.parts).length + " 件";
    ui("Forecast").textContent = reason || fmt(row.triangles) + " → " + fmt(target) +
      " 面　保留 " + (100 * target / row.triangles).toFixed(1) + "%";
    ui("Total").textContent = reason ? "" : (Object.keys(plan.sources).length === 2 ? "头部与身体" : "已载入分件") +
      "合计约 " + fmt(total) + " 面" + (target > plan.uv_limit ? " · 本组仍超过 Smart UV 上限" : "");
    ui("Message").textContent = "";
  }
  function changeMode() {
    const ratio = mode.value === "ratio";
    ui("Custom").hidden = mode.value === "uv";
    ui("Unit").textContent = ratio ? "保留原面数的百分比" : "目标三角面数";
    value.max = ratio ? 99 : row.triangles - 1;
    const percent = Math.min(99, Math.max(1, Math.round(100 * row.recommended / row.triangles)));
    value.value = ratio ? percent : row.recommended;
    ui("Hint").textContent = mode.value === "uv"
      ? "单次上限 " + fmt(plan.uv_limit) + " 面，目标 " + fmt(plan.uv_target) + " 面，预留 5% 余量。"
      : row.recommended >= row.triangles ? "按当前推荐保护已没有可减空间，请先核对零件。"
      : ratio ? "建议先保留 " + percent + "%，即减少约 " + (100 - percent) + "%。" : "建议从 " + fmt(row.recommended) + " 面开始，优先保留轮廓。";
    update();
  }
  function drawParts() {
    const list = ui("Parts");
    list.replaceChildren();
    for (const [key, count] of Object.entries(row.parts)) {
      if (!matches(key)) continue;
      const label = document.createElement("label");
      const state = keep.has(key) ? "keep" : adaptive() && priority.has(key) ? "priority" : "auto";
      const select = partSelector(state, adaptive(), value => {
        keep.delete(key);
        priority.delete(key);
        if (value === "keep") keep.add(key);
        if (value === "priority") priority.add(key);
        update();
      });
      label.append(key + " · " + fmt(count) + (row.moving?.includes(key) ? " · 活动" : ""), select);
      list.append(label);
    }
  }
  function changeStrategy() {
    ui("Priority").hidden = ui("Measure").hidden = !adaptive();
    ui("StrategyHint").textContent = adaptive()
      ? "从八个角度观察轮廓与遮挡，给转折、活动件和指定重点多留面数。需本机 Node.js 22+。"
      : "按各件原面数分配，给小件多留一些。无需 Node.js。";
    drawParts();
    update();
  }
  function changeGroup() {
    row = plan.groups[group.selectedIndex];
    keep = new Set(row.protected);
    priority = new Set();
    ui("Observation").value = "";
    mode.value = row.triangles > plan.uv_limit ? "uv" : "target";
    ui("Search").value = "";
    changeMode();
    changeStrategy();
  }
  ui("Strategy").onchange = changeStrategy;
  ui("Remove").onclick = () => { ui("Observation").value = ""; };
  ui("Priority").onclick = () => {
    for (const key of Object.keys(row.parts)) if (matches(key) && !keep.has(key)) priority.add(key);
    drawParts();
    update();
  };
  group.onchange = changeGroup;
  mode.onchange = changeMode;
  value.oninput = update;
  ui("Search").oninput = drawParts;
  ui("Clear").onclick = () => { keep.clear(); priority.clear(); drawParts(); update(); };
  ui("Default").onclick = () => { keep = new Set(row.protected); priority.clear(); drawParts(); update(); };
  function loading(text) {
    busy = !!text;
    ui("Fields").disabled = busy;
    ui("Message").textContent = text;
  }
  ui("Close").onclick = () => dialog.close();
  document.getElementById("grpReduce").onclick = async () => {
    session = getProject();
    ui("Fields").hidden = true;
    ui("Protection").open = ui("Measure").open = false;
    ui("Strategy").value = "adaptive";
    dialog.showModal();
    loading("正在读取已保存分件的三角面数…");
    const active = session;
    try {
      const data = await request(active, "reduction-plan");
      if (active !== session) return;
      plan = data;
      group.replaceChildren(...plan.groups.map(r => new Option(r.group + " · " + fmt(r.triangles) + " 面", r.group)));
      group.selectedIndex = plan.groups.reduce((i, r, j) => r.triangles > plan.groups[i].triangles ? j : i, 0);
      changeGroup();
      ui("Fields").hidden = false;
      loading("");
    } catch (e) { if (active === session) ui("Message").textContent = e.message; }
  };
  ui("Submit").onclick = async () => {
    if (busy) return;
    const active = session;
    loading("正在本地观察并试减。关闭后可在「局部返工」查看结果。");
    try {
      let observation;
      const file = adaptive() && ui("Observation").files[0];
      if (file) {
        if (file.size > 4*1024*1024) throw Error("观察方案超过 4 MiB，请只保留需要的机位。");
        try { observation = JSON.parse(await file.text()); }
        catch { throw Error("无法读取建模观察 JSON。"); }
        if (!observation?.views) throw Error("观察方案缺少机位。");
        if (session !== active || !dialog.open) return;
      }
      const data = await request(active, "reduce", { reduction: {
        strategy: ui("Strategy").value, priority: adaptive() ? [...priority] : [], observation,
        token: plan.token, group: row.group, mode: mode.value, value: value.valueAsNumber, protected: [...keep],
      }});
      if (active !== session || !dialog.open || getProject().id !== active.id) return;
      dialog.close();
      openReview(data.task.workspace);
    } catch (e) {
      if (active === session) { loading(""); ui("Message").textContent = e.message; }
    }
  };
}

export function reductionReport(panel, data) {
  if (!data) return;
  panel.hidden = false;
  const title = document.createElement("strong"), note = document.createElement("p");
  const details = document.createElement("details"), summary = document.createElement("summary");
  const {before, after, total, target, protected: keep} = data;
  title.textContent = fmt(before) + " → " + fmt(after) + " 面 · 减少 " + (100 - 100 * after / before).toFixed(1) + "%";
  note.textContent = "已载入分件合计 " + fmt(total - before + after) + " 面 · " +
    (after > target ? "超目标 " + fmt(after - target) + " 面" : "已达目标") +
    (after > data.uv_limit ? " · 本组超出 Smart UV 上限，请再试减或拆组" : " · 导出后请复核每个 UV 文件");
  summary.textContent = "逐件结果与保护原因 · 已锁定 " + keep.length + " 件";
  details.append(summary);
  for (const key of keep) {
    const line = document.createElement("div");
    line.textContent = key + " · 已锁定";
    details.append(line);
  }
  for (const [key, part] of Object.entries(data.details)) {
    const line = document.createElement("div");
    const obs = part.observed;
    const signals = obs ? [
      data.priority.includes(key) && "重点", data.moving.includes(key) && "活动",
      obs.opening && "开口邻域", "预算 " + fmt(data.budgets[key]),
      "可见顶点 " + Math.round(100*obs.visible) + "%",
    ].filter(Boolean).join(" · ") + " · " : "";
    line.textContent = key + " · " + signals + fmt(part.before) + " → " + fmt(part.after) + (part.reason ? " · " + part.reason : "");
    details.append(line);
  }
  panel.replaceChildren(title, note);
  if (data.review) {
    const {angles, gaps, skipped} = data.review;
    const row = text => {
      const el = document.createElement("p");
      el.textContent = text;
      panel.append(el);
    };
    const worst = angles.reduce((a,b) => b.changed / (b.union || 1) > a.changed / (a.union || 1) ? b : a);
    row("观察分配 · " + data.priority.length + " 件重点 · " + data.moving.length +
      " 件活动 · 八个角度中轮廓变化占比最高为" + worst.camera[0] + " " +
      (100*worst.changed/(worst.union||1)).toFixed(2) + "%（整份分件投影）");
    const byView = document.createElement("details"), caption = document.createElement("summary");
    caption.textContent = "逐角度复测 · 轮廓与遮挡";
    byView.append(caption);
    for (const {camera,changed,union,switched} of angles) {
      const line = document.createElement("div");
      const rate = count => union && Number.isFinite(count) ? (100 * count / union).toFixed(2) + "%" : "未测";
      line.textContent = camera[0] + " · 轮廓 " + rate(changed) + " · 可见件切换 " + rate(switched);
      byView.append(line);
    }
    panel.append(byView);
    for (const gap of gaps) row(gap.camera[0] + " · 两侧边界位移 " +
      gap.shiftMm.map(n=>n.toFixed(2)).join(" / ") + " mm" + (gap.hidden ? " · 有隐藏件" : ""));
    if (skipped) row(skipped + " 个选件机位未命中开口，未按开口保护。");
    row("仍需检查亮面、接缝和动态穿插。");
  }
  panel.append(details);
}
