// SPDX-License-Identifier: Apache-2.0
const names = { empty: "暂无成果", unknown: "依赖未知", built: "输入一致", review: "待复核", reviewed: "已复核" };
const stages = { groups: "分件分组", proportion: "贴图与比例", rig: "绑骨物理", expressions: "表情制作", vrm: "验收发布" };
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

function showPlan(panel, plan) {
  const inputs = Object.keys(plan.inputs);
  panel.replaceChildren();
  const scopes = plan.protect.map(key => stages[key]).join("、");
  panel.append(el("strong", scopes ? "先保护 · " + scopes : "当前无需覆盖保护", "impact-safe"));
  if (scopes) panel.append(el("p", "复用内容一致的定稿，或自动保存当前版本。可在「定稿与历史」中恢复。"));
  if (plan.downstream.length) {
    panel.append(el("strong", "保留原件 · 变更后请复核"), el("p", plan.downstream.join("、")));
  }
  const risk = el("div", "", "impact-risk");
  risk.append(el("strong", "需要留意"));
  for (const line of plan.warnings) risk.append(el("div", line));
  panel.append(risk);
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
  const project = decodeURIComponent(base.split("/").pop()) + " · rev " + expected_revision;
  if (impact.needs_confirmation && !await ask(impact, project)) return null;
  return fetch(url, { ...init, body: JSON.stringify({ ...options, expected_revision, impact_token: impact.token }) });
}

export function setupImpact(getProject) {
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
        const recent = files("最近执行 · " + data.operations[last.operation] + " · rev " + last.revision + " · 变化文件", changed);
        recent.className = "impact-recent";
        status.append(recent);
      }
      for (const row of data.steps) {
        const box = el("div", "", "impact-step");
        const line = el("div", "", "hist-row");
        line.append(el("strong", row.label), el("span", names[row.state], "impact-" + row.state));
        box.append(line);
        for (const reason of row.reasons) box.append(el("div", reason, "impact-reason"));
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
    session = getProject();
    if (!session.id) return;
    document.getElementById("impactProject").textContent = session.id + " · rev " + session.revision;
    status.replaceChildren();
    select.replaceChildren();
    panel.replaceChildren();
    dialog.showModal();
    refresh({ action: "status" });
  };
}
