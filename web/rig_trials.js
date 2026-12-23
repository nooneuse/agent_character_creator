// SPDX-License-Identifier: Apache-2.0
export async function requestPlan(project, revision, action, plan) {
  const response = await fetch("/api/projects/" + encodeURIComponent(project) + "/rig/plan", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ expected_revision: revision, action, plan }),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "读取绑定方案失败");
  return data;
}

export function setupRigTrials(project, revision, build) {
  const ui = name => document.getElementById("rt" + name);
  const choose = ui("Choose"), baseline = ui("Baseline"), view = ui("View"), adopt = ui("Adopt");
  if (!choose) return { reset() {} };
  let state, generation = 0;
  const selected = () => state.trials.find(item => item.id === choose.value);
  const title = t => (t.stale ? "已过期 · " : "") + t.id.slice(0, 8) + " · " + t.intent.slice(0, 55);
  const show = value => { ui("Plan").value = JSON.stringify(value, null, 2); };

  function reset() {
    generation++;
    state = null;
    ui("Status").textContent = "";
    ui("Selection").hidden = ui("Edit").hidden = true;
    ui("Refresh").disabled = ui("Try").disabled = false;
    ui("Plan").value = "";
    adopt.disabled = true;
    view.removeAttribute("href");
  }

  function link() {
    const t = selected();
    adopt.disabled = true;
    const qs = new URLSearchParams({ project: project(), revision: state.revision,
      rigTrial: t.id, sha: t.sha, baseline: baseline.value });
    const other = state.trials.find(row => row.id === baseline.value);
    if (other || state.original) qs.set("original", other?.sha || state.original);
    view.href = "?" + qs;
  }

  function select() {
    const t = selected();
    baseline.replaceChildren(new Option(state.original ? "当前预览" : "单独查看", ""));
    for (const row of state.trials) if (row.id !== t.id) baseline.add(new Option(title(row), row.id));
    const audit = t.audit;
    ui("Audit").textContent = [
      t.intent, "rev " + t.revision + " · " + t.sha.slice(0, 12),
      "未赋权 " + audit.unweighted + " · 兜底 " + audit.zero_fixed,
      "衣袖串手 " + audit.sleeve_hand_or_finger_verts + " · 衣袖误跟其他骨骼 " + audit.sleeve_non_arm_verts,
      t.adoption_error,
      ...Object.entries(audit.sleeve_violation_examples || {}).map(([mesh, rows]) =>
        `${mesh} · 异常顶点示例 ` + rows.map(r => `#${r.vertex}（${r.bones.join("、")}）`).join("、")),
      ...Object.entries(audit.sleeve_shoulder_transitions || {}).map(([mesh, info]) =>
        `袖山 ${mesh} · ${info.vertices} 点混合 ${info.bones.join("、")}` +
        `，其中 ${info.seam_vertices} 点与 ${info.sources.join("、")} 接缝权重一致`),
      Object.keys(audit.sleeve_shoulder_transitions || {}).length ? "请用「放下与抬臂」复核双肩。" : "",
      ...Object.entries(audit.waist_chain_deviations || {}).map(([mesh, info]) =>
        `请复核腰饰 ${mesh} · ${info.vertices} 个顶点未完全跟随髋骨` +
        (info.other_bones.length ? " · 涉及 " + info.other_bones.join("、") : "")),
      ...audit.operations.map(op => op.mesh + " · " + op.op + " × " + op.selected),
      t.stale ? "输入已变化，只能查看。请重新检查选区。" : "",
    ].filter(Boolean).join("\n");
    link();
  }

  async function refresh(action, preferred) {
    const id = project(), rev = revision(), turn = ++generation;
    ui("Refresh").disabled = ui("Try").disabled = adopt.disabled = true;
    ui("Status").textContent = action === "try" ? "正在本机生成独立候选…" : "正在核对输入…";
    ui("Selection").hidden = true;
    try {
      if (action === "try") {
        const out = await requestPlan(id, rev, action, JSON.parse(ui("Plan").value));
        preferred = out.trial.id;
      }
      const data = await requestPlan(id, rev, "list");
      if (turn !== generation || id !== project()) return;
      if (rev !== revision()) throw new Error("项目版本已变化，请刷新候选。");
      state = data;
      ui("Edit").hidden = false;
      if (!ui("Plan").value) show(data.template);
      ui("Status").textContent = data.trials.length ? "本机候选 " + data.trials.length + " 份" : "还没有候选。";
      if (data.unreadable?.length) ui("Status").textContent += " 已跳过损坏记录 " + data.unreadable.length + " 份。";
      choose.replaceChildren(...data.trials.map(t => new Option(title(t), t.id)));
      ui("Copy").disabled = !data.trials.length;
      if (data.trials.length) {
        if (data.trials.some(t => t.id === preferred)) choose.value = preferred;
        ui("Selection").hidden = false;
        select();
      }
    } catch (e) {
      if (turn === generation) ui("Status").textContent = e.message;
    } finally {
      if (turn === generation) ui("Refresh").disabled = ui("Try").disabled = false;
    }
  }

  choose.onchange = select;
  baseline.onchange = link;
  ui("Refresh").onclick = () => refresh("list", choose.value);
  ui("Try").onclick = () => refresh("try");
  ui("Template").onclick = () => show(state.template);
  ui("Copy").onclick = () => show(selected().plan);
  view.onclick = () => {
    const t = selected();
    adopt.disabled = t.stale || t.adoption_error !== "";
  };
  adopt.onclick = async () => {
    const t = selected();
    if (state.revision !== revision()) return reset();
    if (!confirm("确认已验收 " + title(t) + "？将替换当前绑定、物理与预览，已有表情与视线可能丢失。")) return;
    await build(adopt, { trial_id: t.id, trial_digest: t.digest });
    reset();
  };
  return { reset };
}
