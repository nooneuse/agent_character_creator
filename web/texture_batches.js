// SPDX-License-Identifier: Apache-2.0
const el = id => document.getElementById("tb" + id);

export function taskLabel(row) {
  return row?.name ? row.parent + " / " + row.name : row?.group;
}

const titles = {
  swing_skirt: "裙摆物理组", swing_wings: "翅膀", swing_ribbons: "飘带与配饰", swing_tail: "尾巴",
  swing_hair: "头发物理组", upper_clothes: "上装", lower_clothes: "下装", upper_skin: "上身皮肤",
  lower_skin: "下身皮肤", upper_accessories: "上身饰品", lower_accessories: "下身饰品",
  hair: "头发", head: "头部", accessories: "配饰",
};
const title = tag => Object.hasOwn(titles, tag) ? titles[tag] : tag;
const percent = share => (100 * share).toFixed(1) + "%";
const gain = ratio => "+" + Math.round(100 * ratio) + "%";
const density = value => value.toFixed(2) + " px/mm";

// Import drafts only. The existing save endpoint revalidates the entire partition.
export function readPlan(text, project, revision, group, parts) {
  let plan;
  try { plan = JSON.parse(text.trim().replace(/^```(?:json)?\s*|\s*```$/gi, "")); }
  catch { throw new Error("请粘贴完整的分图 JSON。"); }
  if (plan?.project !== project || plan.revision !== revision || plan.group !== group)
    throw new Error("项目、版本或原组不一致，请重新生成方案。");
  const batches = plan.batches;
  if (!Array.isArray(batches) || batches.length === 1 || batches.length > parts.length)
    throw new Error("至少分成两张图，或使用空数组恢复整组。");
  if (!batches.length) return [];
  const names = new Set(), left = new Set(parts);
  for (const row of batches) {
    const name = typeof row?.name === "string" && row.name.trim();
    if (!name || name.length > 40 || names.has(name) || !Array.isArray(row.parts) || !row.parts.length)
      throw new Error("每张图至少一件，名称须唯一且不超过 40 字。");
    names.add(name);
    if (!row.parts.every(p => left.delete(p))) throw new Error("有重复或不在当前组的零件。");
  }
  if (left.size) throw new Error("方案遗漏了 " + left.size + " 件。");
  return batches;
}

function showEstimate(report) {
  const choice = el("Option");
  el("Base").textContent = report.warning || "整组约 " + density(report.density);
  el("Note").textContent = report.warning ? "" : "按单张 4K、利用率 65% 估算。条长表示表面积占比，增幅为相对整组的线性纹素密度。";
  el("Compare").hidden = !report.options?.length;
  if (report.warning) return;
  if (!report.options.length) {
    el("Note").textContent += " 没有合适的标签边界，可以手动分图或交给 Agent。";
    return;
  }
  choice.replaceChildren(...report.options.map((o,i) => new Option("单列" + title(o.label), i)));
  choice.onchange = () => {
    const option = report.options[choice.selectedIndex];
    el("Bar").firstElementChild.style.width = percent(option.share);
    el("Hint").textContent = option.hint || (choice.selectedIndex === 0 ?
      "优先展示两张图都能受益的方案。请结合原画细节和接缝判断。" : "");
    el("Pair").replaceChildren(...[option.gain, option.rest_gain].map((ratio,i) => {
      const card = document.createElement("div"), number = document.createElement("b");
      const share = i ? 1-option.share : option.share;
      number.textContent = density(report.density*(1+ratio)) + "  " + gain(ratio);
      card.append((i ? "其余零件" : title(option.label)) + " · " + percent(share), number);
      return card;
    }));
  };
  choice.onchange();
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
  let names, parts, active, assignment, report;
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
    const shares = new Map(report?.parts?.map(p => [p.name,p.share]));
    const totals = names.map(() => 0);
    el("Parts").querySelectorAll("label").forEach((line,i) => {
      const share = shares.get(parts[i]);
      if (share) totals[assignment[i]] += share;
      if (share) line.style.order = -Math.round(share * 1e7);
      line.querySelector("small").textContent = [share && (share < .0005 ? "<0.05%" : percent(share)), ...(roles.get(parts[i]) || [])].filter(Boolean).join(" · ");
    });
    el("Names").querySelectorAll("span").forEach((span, i) => {
      const share = totals[i];
      span.textContent = assignment.filter(n => n === i).length + " 件" + (share ?
        " · " + density(report.density/Math.sqrt(share)) + (total>1 ? " " + gain(1/Math.sqrt(share)-1) : "") : "");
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
    const tasks = active.length ? active : [rows[parent.value]];
    const existing = tasks.filter(t=>t?.uv_glb?.exists || t?.texture_glb?.exists);
    el("Reuse").textContent = existing.length ?
      existing.length + " 个任务已有 UV 或贴图。优先复用，重新分配后需核对文件与授权。" :
      "同一分配可复用已有结果。新任务需单独准备参考图并核对授权。";
    const split = !whole && active.length > 1;
    names = split ? active.map(r => r.name) : ["整组"];
    assignment = parts.map(p => split ? active.findIndex(r => r.parts.includes(p)) : 0);
    el("Status").textContent = rows[parent.value]?.problem || (targets.length ?
      "每张图至少分配一件，名称不能重复。保存仅生成本地模型，保留原文件。" : "请先在阶段 3 导出含多个零件的纹理组。");
    render();
  }

  function loadDraft(batches) {
    if (!batches.length) reset(true);
    else {
      names = batches.map(b=>b.name.trim());
      assignment = parts.map(p=>batches.findIndex(b=>b.parts.includes(p)));
      render();
    }
    el("Status").textContent = "已载入草稿。核对分配和次数后再保存。";
  }

  let request;
  async function analyze() {
    request?.abort();
    request = new AbortController();
    const {signal} = request, group = parent.value;
    report = null;
    el("Bundle").hidden = el("Compare").hidden = true;
    el("Agent").setAttribute("aria-expanded","false");
    el("Agent").disabled = true;
    el("Prompt").value = el("Json").value = el("ImportStatus").textContent = el("Note").textContent = "";
    reset(false);
    el("Base").textContent = "";
    if (parts.length < 2 || rows[group]?.problem) return;
    el("Base").textContent = "正在本地核对零件面积…";
    try {
      const res = await fetch("/api/projects/" + encodeURIComponent(project) + "/textures/advice", {
        method:"POST", headers:{"Content-Type":"application/json"}, signal,
        body:JSON.stringify({expected_revision:revision, group}),
      });
      const data = await res.json();
      if (signal.aborted) return;
      if (!res.ok) throw new Error(data.error || "暂时无法分析，可继续手动分图。");
      report = data;
      el("Agent").disabled = false;
      el("Prompt").value = data.agent_instruction;
      showEstimate(data);
      summary();
    } catch (err) {
      if (!signal.aborted) el("Base").textContent = err.message;
    }
  }

  el("Use").onclick = () => {
    const option = report.options[el("Option").selectedIndex];
    loadDraft([{name:title(option.label), parts:option.parts},
      {name:"其余零件", parts:parts.filter(p=>!option.parts.includes(p))}]);
  };
  el("Agent").onclick = () => {
    el("Bundle").hidden = !el("Bundle").hidden;
    el("Agent").setAttribute("aria-expanded",String(!el("Bundle").hidden));
  };
  el("Copy").onclick = async () => {
    try {
      await navigator.clipboard.writeText(el("Prompt").value);
      el("ImportStatus").textContent = "已复制任务包。";
    } catch {
      el("Prompt").select();
      el("ImportStatus").textContent = "已选中文本，请手动复制。";
    }
  };
  el("Json").oninput = () => { el("ImportStatus").textContent = ""; };
  el("Import").onclick = () => {
    try {
      loadDraft(readPlan(el("Json").value, project, revision, parent.value, parts));
      el("ImportStatus").textContent = "已载入，尚未保存。";
    } catch (err) { el("ImportStatus").textContent = err.message; }
  };
  dialog.onclose = () => request?.abort();
  parent.onchange = analyze;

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
  analyze();
  dialog.showModal();
}
