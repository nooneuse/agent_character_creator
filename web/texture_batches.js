// SPDX-License-Identifier: Apache-2.0
const el = id => document.getElementById("tb" + id);

export function taskLabel(row) {
  return row?.name ? row.parent + " / " + row.name : row?.group;
}

export function openBatches(project, revision, groups, rows, selected, saved) {
  const dialog = el("Dialog"), parent = el("Parent");
  // A removed parent can still have a stale plan. Keep its reset action reachable.
  const targets = [...new Set(Object.values(rows)
    .filter(r => r.parent || (r.group_glb.exists && groups.texture_groups[r.group]?.parts?.length > 1))
    .map(r => r.parent || r.group))];
  parent.replaceChildren(...targets.map(g => new Option(g, g)));
  const current = rows[selected]?.parent || selected;
  if (targets.includes(current)) parent.value = current;
  let names, parts, active, assignment;
  const roles = new Map();
  for (const field of ["material_groups", "physics_groups"]) {
    for (const [key, meta] of Object.entries(groups[field] || {})) {
      for (const part of meta.parts || []) roles.set(part, [...(roles.get(part) || []), key]);
    }
  }

  function summary() {
    const total = names.length, extra = total - 1;
    el("Count").textContent = parts.length + " 件 · " + total + " 张图";
    el("Cost").textContent = "从头制作 · UV " + total + " 次，贴图 " + total + " 次" +
      (extra ? "（比整组各多 " + extra + " 次）" : "");
    el("Names").querySelectorAll("span").forEach((span, i) => {
      span.textContent = assignment.filter(n => n === i).length + " 件";
    });
    const invalid = new Set(names.map(s => s.trim())).size !== total
      || names.some((s,i) => !s.trim() || !assignment.includes(i));
    el("Save").disabled = total === 1 ? !active.length : invalid;
    el("Add").disabled = total >= parts.length;
    el("Save").textContent = total === 1 ? "恢复整组" : "保存并导出分图模型";
  }

  function render() {
    el("Names").replaceChildren();
    names.forEach((name, index) => {
      const line = document.createElement("div"), input = document.createElement("input");
      input.value = name;
      input.maxLength = 40;
      input.disabled = names.length === 1;
      input.setAttribute("aria-label", "贴图 " + (index+1));
      input.oninput = () => {
        names[index] = input.value;
        for (const sel of el("Parts").querySelectorAll("select")) sel.options[index].text = input.value;
        summary();
      };
      const remove = document.createElement("button");
      remove.className = "ghost-btn";
      remove.textContent = "移除";
      remove.disabled = names.length === 1;
      remove.onclick = () => {
        names.splice(index, 1);
        assignment = assignment.map(i => i === index ? 0 : i > index ? i-1 : i);
        if (names.length === 1) names[0] = "整组";
        render();
      };
      line.append(input, document.createElement("span"), remove);
      el("Names").append(line);
    });
    el("Parts").replaceChildren();
    parts.forEach((part, i) => {
      const line = document.createElement("label"), sel = document.createElement("select");
      const role = document.createElement("small");
      role.textContent = roles.get(part)?.join(" · ") || "";
      sel.replaceChildren(...names.map((s,j) => new Option(s,j)));
      sel.selectedIndex = assignment[i];
      sel.disabled = names.length === 1;
      sel.onchange = () => { assignment[i] = sel.selectedIndex; summary(); };
      line.append(part, role, sel);
      el("Parts").append(line);
    });
    summary();
  }

  function reset(whole) {
    active = Object.values(rows).filter(r => r.parent === parent.value);
    parts = groups.texture_groups[parent.value]?.parts || [];
    const split = !whole && active.length > 1;
    names = split ? active.map(r => r.name) : ["整组"];
    assignment = parts.map(p => split ? active.findIndex(r => r.parts.includes(p)) : 0);
    el("Status").textContent = rows[parent.value]?.problem || (targets.length ?
      "每张图至少分配一件，名称不能重复。保存仅生成本地模型，保留原文件。" : "请先在阶段 3 导出含多个零件的纹理组。");
    render();
  }

  parent.onchange = () => reset(false);
  el("Add").onclick = () => {
    if (names.length === 1) names[0] = "主体";
    names.push("独立贴图 " + names.length);
    render();
  };
  el("Whole").onclick = () => reset(true);
  el("Close").onclick = () => dialog.close();
  dialog.oncancel = e => { if (el("Controls").disabled) e.preventDefault(); };
  el("Save").onclick = async () => {
    const batches = names.length === 1 ? [] : names.map((name, i) => ({
      name, parts: parts.filter((_, j) => assignment[j] === i),
    }));
    el("Controls").disabled = true;
    el("Status").textContent = "正在核对分件并导出…";
    try {
      const res = await fetch("/api/projects/" + encodeURIComponent(project) + "/textures/batches", {
        method: "POST", headers: {"Content-Type":"application/json"},
        body: JSON.stringify({expected_revision: revision, group: parent.value, batches}),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "保存失败");
      dialog.close();
      saved(data, data.batches[0]?.group || parent.value);
    } catch (err) { el("Status").textContent = err.message; }
    finally { el("Controls").disabled = false; }
  };
  reset(false);
  dialog.showModal();
}
