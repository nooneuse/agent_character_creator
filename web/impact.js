// SPDX-License-Identifier: Apache-2.0
const names = { empty: "暂无成果", unknown: "依赖未知", built: "输入一致", review: "待复核", reviewed: "已复核" };
const stages = { refs: "参考图", candidates: "候选模型", groups: "分件分组", proportion: "贴图与比例", rig: "绑骨物理", expressions: "表情制作", vrm: "验收发布" };
const defaults = { groups: "parts/export-groups", proportion: "assemble", rig: "rig/build-vrm",
  expressions: "expressions/build", vrm: "export-release" };
const el = (tag, text, className) => {
  const node = document.createElement(tag);
  node.textContent = text;
  if (className) node.className = className;
  return node;
};

function files(title, paths, open = false) {
  const box = el("details", "");
  box.append(el("summary", title + " · " + paths.length));
  box.open = open;
  for (const path of paths) box.append(el("div", path, "impact-path"));
  return box;
}

const basisNames = {
  "work/character_vrm_pre_expressions.blend": "表情前备份",
  "work/character_vrm_ready.blend": "当前表情场景",
  "work/character_assembly_base.blend": "组装基准",
  "work/character.blend": "当前组装场景",
  "work/parts_classified.blend": "分类场景",
};

function showChecks(panel, checks, completed = false) {
  if (!checks?.length) return;
  const block = el("div", "", "rebuild-checks");
  block.append(el("strong", completed ? "对照重建前的外观" : "哪些局部成果值得复查？"));
  block.append(el("small", "按接回路径和交接阶段查找。原目标只供参考，需查看实际模型。"));
  const groups = [
    ["overwrite", completed ? "同名文件已变化" : "可能覆盖同名文件"],
    ["downstream", "保留下游文件 · 核对衔接"],
    ["reference", "阶段交接 · 供参考"],
  ];
  for (const [kind, title] of groups) {
    const items = checks.filter(c => c.kind === kind);
    if (!items.length) continue;
    const group = el("details", "");
    group.open = kind === "overwrite" || checks.length === items.length;
    group.append(el("summary", title + " · " + items.length));
    for (const item of items) {
      const card = el("article", "");
      const row = el("div", "", "rebuild-row");
      row.append(el("b", "rev " + item.revision), el("small", stages[item.stage]));
      const shared = item.inputs.filter(path => basisNames[path]).map(path => basisNames[path]);
      if (shared.length) row.append(el("small", "同次也改过" + shared.join("、"), "rebuild-source"));
      const detail = el("details", "");
      detail.append(el("summary", item.subject || "原目标 · " + (item.original_goal || "旧返工")));
      if (item.subject && item.original_goal) detail.append(el("div", "原目标 · " + item.original_goal));
      if (item.goal) detail.append(el("div", "外观目标 · " + item.goal));
      if (item.evidence) detail.append(el("div", "证据 · " + item.evidence));
      for (const path of item.inputs) detail.append(el("div", "同次改过的输入 · " + path, "impact-path"));
      for (const path of item.files) detail.append(el("div", path, "impact-path"));
      card.append(row);
      if (detail.childElementCount > 1) card.append(detail);
      else card.append(el("div", item.subject || item.original_goal));
      if (item.check || item.goal) card.append(el("div", item.check ? "复查 · " + item.check : item.goal, "rebuild-focus"));
      group.append(card);
    }
    block.append(group);
  }
  panel.append(block);
}

function showRecheck(box, receipt, openHistory) {
  if (!receipt) return;
  for (const snapshot of receipt.recovery) {
    const label = snapshot.version ? "定稿 v" + snapshot.version : "保护 #" + snapshot.sequence;
    const button = el("button", "对照重建前 · " + stages[snapshot.stage] + " " + label + " ↗", "ghost-btn small-btn");
    button.onclick = () => openHistory(snapshot);
    box.append(button);
  }
  showChecks(box, receipt.checks, true);
}

function showPlan(panel, plan) {
  const inputs = Object.keys(plan.inputs);
  panel.replaceChildren();
  const scopes = plan.protect.map(key => stages[key]).join("、");
  panel.append(el("strong", scopes ? "先保护 · " + scopes : "当前无需覆盖保护", "impact-safe"));
  if (scopes) panel.append(el("p", "复用内容一致的定稿，或自动保存当前版本。可在「定稿与历史」中恢复。"));
  if (plan.checks?.length) {
    const basis = inputs.filter(p => basisNames[p]).map(p => basisNames[p]);
    if (basis.length) panel.append(el("div", "本次读取 · " + basis.join("、"), "rebuild-basis"));
  }
  if (plan.downstream.length) {
    panel.append(el("strong", "保留原件 · 变更后请复核"), el("p", plan.downstream.join("、")));
  }
  const risk = el("div", "", "impact-risk");
  risk.append(el("strong", "需要留意"));
  for (const line of plan.warnings) risk.append(el("div", line));
  panel.append(risk);
  showChecks(panel, plan.checks);
  if (inputs.length) panel.append(files("本次读取", inputs, inputs.length <= 2));
  panel.append(files("可能覆盖的现有文件", plan.overwrite, plan.overwrite.length <= 6));
}

async function request(url, body) {
  const response = await fetch(url, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "无法检查制作状态");
  return data;
}

function confirmPlan(plan, project) {
  const dialog = document.getElementById("impactConfirm");
  if (dialog.open) throw new Error("请先处理当前确认窗口");
  dialog.querySelector("strong").textContent = plan.label + " · 影响预览";
  dialog.querySelector("small").textContent = project;
  showPlan(dialog.querySelector("section"), plan);
  dialog.querySelector("section").scrollTop = 0;
  dialog.querySelector(".primary-btn").textContent = plan.protect.length ? "保护并继续" : "确认继续";
  dialog.returnValue = "";
  dialog.showModal();
  return new Promise(resolve => dialog.addEventListener("close", () => resolve(dialog.returnValue === "yes"), { once: true }));
}

// Bind the exact submitted controls to the server preview, including unsaved parameters.
export async function guardedFetch(url, init, ask = confirmPlan) {
  const { expected_revision, ...options } = JSON.parse(init.body);
  const [, base, operation] = url.match(/^(\/api\/projects\/[^/]+)\/(.+)$/);
  const { impact } = await request(base + "/impact", { action: "preview", expected_revision, operation, options });
  const id = decodeURIComponent(base.split("/").pop());
  const project = id + " · rev " + expected_revision;
  if (impact.needs_confirmation && !await ask(impact, project)) return null;
  const response = await fetch(url, { ...init, body: JSON.stringify({ ...options, expected_revision, impact_token: impact.token }) });
  if (response.ok && impact.checks?.length) {
    const data = await response.clone().json();
    const count = Object.values(data.rechecks || {}).reduce((n, item) => n + item.checks.length, 0);
    if (count) document.dispatchEvent(new CustomEvent("studio-recheck", { detail: { id, count } }));
  }
  return response;
}

export function setupImpact(getProject, openHistory) {
  const notice = document.getElementById("recheckNotice");
  let timeout;
  document.addEventListener("studio-recheck", ({ detail }) => {
    if (getProject().id !== detail.id) return;
    notice.textContent = detail.id + " · 重建完成，查看 " + detail.count + " 条复验线索 →";
    notice.hidden = false;
    notice.onclick = () => {
      notice.hidden = true;
      if (getProject().id === detail.id) document.getElementById("impactOpen").click();
    };
    clearTimeout(timeout);
    timeout = setTimeout(() => { notice.hidden = true; }, 10000);
  });
  const dialog = document.getElementById("impactDialog");
  const select = document.getElementById("impactChoice");
  const status = document.getElementById("impactSteps");
  const panel = document.getElementById("impactPreview");
  const message = document.getElementById("impactMessage");
  let session;
  const call = body => request("/api/projects/" + encodeURIComponent(session.id) + "/impact",
    { ...body, expected_revision: session.revision });

  async function preview() {
    const active = session, operation = select.value;
    panel.textContent = "正在核对文件…";
    try {
      const data = await call({ action: "preview", operation });
      if (session === active && select.value === operation) showPlan(panel, data.impact);
    } catch (err) {
      if (session === active && select.value === operation) panel.textContent = err.message;
    }
  }

  async function refresh(body) {
    const active = session;
    message.textContent = "正在核对文件…";
    select.disabled = true;
    try {
      const data = await call(body);
      if (session !== active) return;
      status.replaceChildren();
      const count = data.steps.filter(row => row.state === "review").length;
      message.textContent = count ? count + " 项待复核 · 请从上游开始" : "暂无待复核项";
      const last = data.last_build;
      if (last) {
        const changed = [...new Set(Object.values(last.changes).flat())];
        const recent = files("最近执行 · " + last.label + " · rev " + last.revision + " · 变化文件", changed);
        recent.className = "impact-recent";
        status.append(recent);
      }
      for (const row of data.steps) {
        const box = el("div", "", "impact-step");
        const line = el("div", "", "hist-row");
        line.append(el("strong", row.label), el("span", names[row.state], "impact-" + row.state));
        box.append(line);
        for (const reason of row.reasons) box.append(el("div", reason, "impact-reason"));
        showRecheck(box, row.recheck, snapshot => {
          if (getProject().id !== active.id || getProject().revision !== active.revision) {
            message.textContent = "项目已变化，请重新打开制作状态。";
            return;
          }
          openHistory(snapshot);
        });
        if (row.state !== "empty") {
          const details = files(row.token ? "查看文件并复核" : "查看文件", [
            ...Object.keys(row.inputs).map(p => "输入 · " + p),
            ...Object.keys(row.outputs).map(p => "成果 · " + p),
          ]);
          if (row.token) {
            const review = el("button", "标记已复核", "ghost-btn small-btn");
            review.onclick = () => {
              if (!window.confirm("已检查「" + row.label + "」与当前输入相符？此操作仅记录复核结果。")) return;
              review.disabled = true;
              refresh({ action: "review", step: row.step, token: row.token });
            };
            details.append(review);
          }
          box.append(details);
        }
        status.append(box);
      }
      if (body.action === "status") {
        select.replaceChildren(...Object.entries(data.operations).map(([value, text]) => new Option(text, value)));
        select.value = defaults[session.tab] || "assemble";
      }
      select.disabled = false;
      await preview();
    } catch (err) {
      if (session === active) message.textContent = err.message;
    }
  }

  select.onchange = preview;
  document.getElementById("impactOpen").onclick = () => {
    notice.hidden = true;
    session = getProject();
    if (!session.id) return;
    document.getElementById("impactProject").textContent = session.id + " · rev " + session.revision;
    status.parentElement.scrollTop = panel.parentElement.scrollTop = 0;
    status.replaceChildren();
    select.replaceChildren();
    panel.replaceChildren();
    dialog.showModal();
    refresh({ action: "status" });
  };
}
