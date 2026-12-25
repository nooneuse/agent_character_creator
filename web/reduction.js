// SPDX-License-Identifier: Apache-2.0
const fmt = n => n.toLocaleString("en-US");
const ui = name => document.getElementById("reduce" + name);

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
  let session, plan, row, keep, busy;
  const group = ui("Group"), mode = ui("Mode"), value = ui("Value");
  function update() {
    const {target, total, reason} = estimate(plan, row, mode.value, value.valueAsNumber, keep);
    ui("Submit").disabled = !!reason;
    ui("Count").textContent = "保护零件 · " + keep.size + " / " + Object.keys(row.parts).length;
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
      if (!key.toLowerCase().includes(ui("Search").value.toLowerCase())) continue;
      const label = document.createElement("label"), input = document.createElement("input");
      input.type = "checkbox";
      input.checked = keep.has(key);
      input.onchange = () => { if (input.checked) keep.add(key); else keep.delete(key); update(); };
      label.append(input, key + " · " + fmt(count));
      list.append(label);
    }
  }
  function changeGroup() {
    row = plan.groups[group.selectedIndex];
    keep = new Set(row.protected);
    mode.value = row.triangles > plan.uv_limit ? "uv" : "target";
    ui("Search").value = "";
    drawParts();
    changeMode();
  }
  group.onchange = changeGroup;
  mode.onchange = changeMode;
  value.oninput = update;
  ui("Search").oninput = drawParts;
  ui("Clear").onclick = () => { keep.clear(); drawParts(); update(); };
  ui("Default").onclick = () => { keep = new Set(row.protected); drawParts(); update(); };
  function loading(text) {
    busy = !!text;
    ui("Fields").disabled = busy;
    ui("Message").textContent = text;
  }
  ui("Close").onclick = () => dialog.close();
  document.getElementById("grpReduce").onclick = async () => {
    session = getProject();
    ui("Fields").hidden = true;
    ui("Protection").open = false;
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
    loading("Blender 正在副本上试减。关闭后可在「局部返工」查看结果。");
    try {
      const data = await request(active, "reduce", { reduction: {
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
    line.textContent = key + " · " + fmt(part.before) + " → " + fmt(part.after) + (part.reason ? " · " + part.reason : "");
    details.append(line);
  }
  panel.replaceChildren(title, note, details);
}
