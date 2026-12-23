// SPDX-License-Identifier: Apache-2.0
const stageNames = { refs: "参考图", candidates: "选模", groups: "拆件", proportion: "贴图与比例", rig: "绑骨" };
const stages = Object.fromEntries(Object.keys(stageNames).map((key, i) => [key, (i + 1) + " · " + stageNames[key]]));
const endLabel = stage => "结束" + stageNames[stage] + "授权";
const names = { head: "头部", body: "身体", hair: "头发", upper_body: "上身", lower_body: "下身", accessories: "配饰", rig: "无发绑骨体", concept_three_view: "原画" };
const siteNames = { cn: "Tripo 国内站", global: "Tripo 国际站", gemini: "Gemini", openai: "OpenAI" };
const notes = {
  refs: "仅生成空缺视图。Agent 可拟定提示词，用文字或已有原画生成。原画 4:3，分视图 3:4。",
  candidates: "四边面 · 25,000 面 · 贴图与 PBR。网页同价一批最多 4 个候选，按实际付费任务数计次。API 每次 1 个。",
  groups: "上传定稿或经核对的等价副本。标准拆件，API 使用 balanced 并按连通性分离。",
  proportion: "按组授权当前模型，以及该组已有或本轮新制作的 UV 和正背参考图。头部仅用正面。",
  rig: "仅上传当前导出的无发模型。双足人形 · VRM · FBX。",
};
const empty = { refs: "已有全部参考图。", candidates: "请先准备正面参考图。", groups: "请先选定并登记模型。",
  proportion: "请先在第 3 页导出纹理组。" };
const ui = name => document.getElementById("ap" + name);
function node(tag, text = "", className = "") {
  const el = document.createElement(tag);
  el.textContent = text;
  el.className = className;
  return el;
}
const providerName = rule => siteNames[rule.provider.split("_").at(-1)] + (rule.web ? " · 网页" : " · API");
const amount = (rule, value) => (rule.web ? value : (value / 100).toFixed(2)) + " " + rule.unit;
for (const [side, label] of Object.entries({front: "正面", back: "背面", left: "左侧", right: "右侧"})) {
  for (const role of ["head", "body"]) names[role + "_" + side] = names[role] + label;
}
const targets = grant => Object.keys(grant.inputs).map(t => grant.labels?.[t] || names[t] || t).join("、");

export function syncApprovalButton(tab) {
  // The read-only rework viewer replaces the toolbar before selecting a tab.
  const button = ui("Open");
  if (button) button.hidden = !Object.hasOwn(stages, tab);
}

export function setupApprovals(getProject, prepareRigInput) {
  const dialog = document.getElementById("approvalDialog");
  let session, plan, active, rows, sequence = 0;
  function message(text = "") { ui("Message").textContent = text; }

  async function call(action, options = {}, context = session, retry = true) {
    const res = await fetch("/api/projects/" + encodeURIComponent(context.id) + "/approvals", {
      method: "POST",
      headers: { "Content-Type": "application/json", ...(action === "grant" ? { "X-Studio-Approval": "confirm" } : {}) },
      body: JSON.stringify({ action, expected_revision: context.revision, stage: context.tab, ...options }),
    });
    const data = await res.json();
    if (!res.ok) {
      if (res.status === 409 && Number.isInteger(data.current_revision)) {
        if (action === "status" && retry && context === session) {
          context.revision = data.current_revision;
          return call(action, options, context, false);
        }
        throw new Error("项目版本已变化，请刷新记录后核对。");
      }
      throw new Error(data.error || "授权操作失败");
    }
    return data;
  }

  function selection() {
    const selected = [...ui("Targets").querySelectorAll("input:checked")].map(c => c.value);
    const rules = {};
    for (const { key, input, cap, rule } of rows) {
      if (!input.checkValidity() || !input.value) throw new Error("次数请填 0 到 100 之间的整数。");
      if (!input.valueAsNumber) continue;
      const item = { limit: input.valueAsNumber };
      if (ui("Cap").checked) {
        if (!cap.checkValidity() || !cap.value) throw new Error("请填写每项已选任务的费用上限。");
        item.cap = Math.round(cap.valueAsNumber * (rule.web ? 1 : 100));
      }
      rules[key] = item;
    }
    if (!selected.length) throw new Error("请选择允许处理的输入");
    if (!Object.keys(rules).length) throw new Error("请选择要授权的次数");
    return { rules, targets: selected, allow_switch: !ui("SwitchRow").hidden && ui("Switch").checked };
  }

  function update() {
    const ops = new Set();
    let canSwitch = false;
    for (const { input, minus, plus, capBox, row, rule } of rows) {
      const chosen = input.valueAsNumber > 0;
      row.classList.toggle("ap-selected", chosen);
      minus.disabled = input.disabled || !chosen;
      plus.disabled = input.disabled || input.valueAsNumber >= 100;
      capBox.hidden = !chosen || !ui("Cap").checked;
      if (chosen) {
        if (ops.has(rule.operation)) canSwitch = true;
        ops.add(rule.operation);
      }
    }
    ui("SwitchRow").hidden = !canSwitch;
    if (!canSwitch) ui("Switch").checked = false;
    ui("CapNote").hidden = !ui("Cap").checked;
    ui("Grant").disabled = true;
    try {
      const s = selection();
      const limits = {};
      for (const [key, { limit }] of Object.entries(s.rules)) {
        const op = plan.routes[key].operation;
        const previous = limits[op] || 0;
        limits[op] = s.allow_switch ? previous + limit : Math.max(previous, limit);
      }
      const total = Object.values(limits).reduce((a, b) => a + b, 0);
      ui("Total").textContent = s.targets.length + " 个输入 · 本阶段最多 " + total + " 次";
      ui("Grant").disabled = false;
    } catch (e) { ui("Total").textContent = e.message; }
    ui("Notice").textContent = (canSwitch && !ui("Switch").checked ? "同一操作只使用首次选定的通道。" : "") + (ui("Cap").checked ? "按各项上限控制。" : "只限次数，实际费用以供应商账单为准。") + "定稿或撤销后失效。";
  }

  function renderRoutes() {
    ui("Routes").replaceChildren();
    ui("Details").replaceChildren();
    for (const [key, files] of Object.entries(plan.inputs)) {
      const paths = Object.values(files).filter(Boolean).map(f => f.path + " (" + f.sha256.slice(0, 10) + ")");
      ui("Details").append(node("p", (plan.labels?.[key] || names[key] || key) + " · " + (paths.join("、") || "文字生成")));
    }
    rows = [];
    for (const [key, rule] of Object.entries(plan.routes)) {
      if (rule.provider.split("_").at(-1) !== ui("Site").value) continue;
      const row = node("div", "", "ap-row");
      const caption = node("div");
      const title = (rule.web ? "网页" : "API") + " · " + rule.label;
      caption.append(node("strong", title), node("small", rule.available ? rule.params : "未配置官方 API，请在设置中核对密钥与地址"));
      ui("Details").append(node("p", title + " · " + rule.endpoint + " · " + rule.params));
      const step = node("div", "", "ap-step");
      const input = node("input");
      Object.assign(input, { type: "number", min: "0", max: "100", step: "1", value: "0", disabled: !rule.available });
      input.setAttribute("aria-label", title + "次数");
      const minus = node("button", "−"), plus = node("button", "+");
      for (const [b, delta] of [[minus, -1], [plus, 1]]) {
        b.setAttribute("aria-label", title + (delta > 0 ? "增加一次" : "减少一次"));
        b.onclick = () => { input.value = Math.max(0, Math.min(100, Number(input.value) + delta)); update(); };
      }
      const capBox = node("label", "上限 ");
      const cap = node("input");
      Object.assign(cap, { type: "number", min: rule.web ? "1" : "0.01", step: rule.web ? "1" : "0.01",
        max: rule.web ? "100000000" : "1000000" });
      capBox.append(cap, " " + rule.unit);
      step.append(minus, input, plus);
      row.append(caption, capBox, step, "次");
      rows.push({ key, rule, row, cap, capBox, input, minus, plus });
      ui("Routes").append(row);
    }
    ui("Switch").checked = false;
    update();
  }

  function renderRigSetup() {
    const ready = plan.can_prepare_rig;
    ui("RigTitle").textContent = ready ? "先准备一份绑骨模型" : "还缺少组装好的角色";
    ui("RigHint").textContent = ready
      ? "Studio 会在本地生成一份不含头发组和配饰组的副本，不上传、不扣费。准备好后再选绑骨次数。"
      : "请先在第 4 页「贴图与比例」完成组装并保存比例，再回来准备绑骨模型。";
    ui("PrepareRig").hidden = !ready;
  }

  function renderPlan() {
    ui("Targets").replaceChildren();
    for (const key of Object.keys(plan.inputs)) {
      const label = node("label"), box = node("input");
      Object.assign(box, { type: "checkbox", checked: true, value: key });
      label.append(box, " " + (plan.labels?.[key] || names[key] || key));
      ui("Targets").append(label);
    }
    ui("Inputs").textContent = Object.keys(plan.inputs).length ? notes[session.tab] : empty[session.tab];
    ui("Params").textContent = (Object.values(plan.routes).some(r => r.web) ? "网页由 Agent 核对账号与页面参数，在操作前登记。" : "") + "API 由本地服务计次。";
    const sites = new Set(Object.values(plan.routes).map(r => r.provider.split("_").at(-1)));
    ui("Site").replaceChildren(...[...sites].map(k => new Option(siteNames[k], k)));
    const preferred = plan.preferred.split("_").at(-1);
    if (sites.has(preferred)) ui("Site").value = preferred;
    ui("Cap").checked = false;
    renderRoutes();
  }

  function renderActive(g) {
    const section = ui("Active");
    ui("Revoke").textContent = endLabel(g.stage);
    section.replaceChildren(node("h3", "授权中 · " + stages[g.stage]), node("p",
      "rev " + g.revision + " · " + targets(g) + (g.allow_switch ? " · 可在已选通道之间切换" : " · 每项操作固定首个通道")));
    const limits = {};
    for (const [key, rule] of Object.entries(g.rules)) {
      const balance = g.balances[key];
      const { locked } = balance;
      const previous = limits[rule.operation] || 0;
      if (!locked) limits[rule.operation] = g.allow_switch ? previous + balance.remaining : Math.max(previous, balance.remaining);
      const row = node("div", "", "ap-row"), name = node("div", providerName(rule) + " · " + rule.label);
      name.append(node("small", rule.params + (rule.cap ? " · 已占 " + amount(rule, balance.spent) + " / " + amount(rule, rule.cap) : "")));
      row.append(name, node("strong", locked ? "未允许切换" : "剩余 " + balance.remaining + " / " + rule.limit + " 次", "ap-balance"));
      section.append(row);
    }
    section.append(node("p", notes[g.stage]));
    const copy = node("button", "复制给 Agent", "secondary-btn small-btn");
    copy.onclick = async () => {
      try {
        await navigator.clipboard.writeText("项目 " + session.id + " 的 " + stages[g.stage] + " 已预授权。请按 docs/stage-approval.md 用 POST /api/projects/" +
          encodeURIComponent(session.id) + "/approvals 查询 status，stage=" + g.stage + "，grant_id=" + g.id + "。只在实时授权范围内自主执行，先查已有任务。");
        copy.textContent = "已复制";
      } catch { message("剪贴板不可用，可重新生成本阶段的任务包。"); }
    };
    section.append(copy);
    const remaining = Object.values(limits).reduce((a, b) => a + b, 0);
    ui("Total").textContent = remaining ? "本阶段剩余 " + remaining + " 次" : "本次可用额度已用完";
    ui("Notice").textContent = "按通道分别计次。结束授权只取消未用额度，已提交的任务继续运行。";
  }

  function renderOthers(others) {
    ui("Others").hidden = !others.length;
    ui("OthersTitle").textContent = "其他阶段的预授权（" + others.length + "）";
    const list = ui("OthersList");
    list.replaceChildren();
    for (const g of others) {
      const row = node("div", "", "ap-row");
      const info = node("div");
      info.append(node("strong", stages[g.stage]));
      for (const route of g.routes) {
        const balance = route.locked ? "未允许切换" : "剩余 " + route.remaining + " 次";
        info.append(node("small", providerName(route) + " · " + route.label + " · " + balance));
      }
      if (g.pending) info.append(node("small", (g.routes.length ? "" : "授权已结束 · ") + "请回到该阶段核对待确认任务"));
      row.append(info);
      if (g.routes.length) {
        const end = node("button", endLabel(g.stage), "ghost-btn small-btn");
        end.onclick = () => {
          if (confirm("结束「" + stages[g.stage] + "」的预授权吗？该阶段未用次数将失效，已提交的任务会继续运行。")) {
            return change("revoke", { stage: g.stage, grant_id: g.id });
          }
        };
        row.append(end);
      }
      list.append(row);
    }
  }

  function history(grants) {
    const section = ui("History");
    section.replaceChildren();
    for (const g of [...grants].reverse()) {
      if (!g.closed && !g.events.length) continue;
      const d = node("details");
      d.open = !g.closed || g.events.some(e => e.status === "pending");
      d.append(node("summary", stages[g.stage] + " · " + (g.reason || "使用记录") + " · " + g.events.length + " 条 · " + g.created));
      for (const e of [...g.events].reverse()) {
        const r = g.rules[e.route], pending = e.status === "pending";
        const line = node("div", "", "ap-row" + (pending ? " ap-pending" : ""));
        const info = node("div", [providerName(r), r.label, g.labels?.[e.target] || names[e.target] || e.target, e.tasks + " 次", e.outputs + " 个产物"].join(" · "));
        info.append(node("small", [e.created, "rev " + e.revision, e.request_id, e.job_id, ...(e.task_ids || []), e.repeat_reason, e.evidence].filter(Boolean).join(" · ")));
        line.append(info, node("strong", pending ? "待核实" : e.status === "submitted" ? "已提交" : "未下单 · 已退回"));
        if (pending) {
          const btn = node("button", "核对结果", "ghost-btn small-btn");
          btn.onclick = () => {
            const evidence = window.prompt("请先核实任务历史和账单，再填写核对依据。状态不明请取消。");
            if (!evidence?.trim()) return;
            const ids = window.prompt("填写任务编号，多个用逗号分隔。确认未下单且未扣费时留空。");
            if (ids == null) return;
            const result = ids.trim() ? { task_ids: ids.split(/[,，]/).map(s => s.trim()) } : { no_order: true, no_charge: true };
            if (result.no_order && !confirm("已核实没有下单、没有扣费，退回本次额度？")) return;
            change("record", { grant_id: g.id, stage: g.stage, request_id: e.request_id, evidence, ...result });
          };
          line.append(btn);
        }
        d.append(line);
      }
      section.append(d);
    }
  }

  async function change(action = "status", options = {}) {
    const token = ++sequence;
    message("正在核对授权记录…");
    ui("PrepareRig").disabled = ui("Grant").disabled = ui("Revoke").disabled = ui("Refresh").disabled = true;
    ui("Scroll").inert = true;
    try {
      if (action === "prepareRig") {
        message("正在用本地 Blender 准备绑骨模型…");
        const result = await prepareRigInput(session);
        if (token !== sequence) return;
        if (!result) return message("已取消准备。");
        ui("RigSetup").hidden = true;
        message("正在核对绑骨模型…");
      } else if (action !== "status") await call(action, options);
      if (token !== sequence) return;
      const data = await call("status");
      if (token !== sequence) return;
      session.revision = data.revision;
      ui("Identity").textContent = session.id + " · " + stages[session.tab] + " · rev " + data.revision;
      renderOthers(data.other_stages || []);
      // Ending another stage must not erase a partially filled approval form.
      const keepForm = action === "revoke" && options.stage !== session.tab &&
        !ui("New").hidden && plan?.token && data.plan?.token === plan.token;
      plan = data.plan;
      active = data.grants.find(g => !g.closed);
      const unresolved = data.grants.some(g => g.events.some(e => e.status === "pending"));
      const missingRig = !active && !unresolved && session.tab === "rig" && !plan.inputs.rig;
      ui("RigSetup").hidden = !missingRig;
      ui("New").hidden = ui("Grant").hidden = Boolean(active || unresolved || missingRig);
      ui("Active").hidden = ui("Revoke").hidden = !active;
      if (active) renderActive(active);
      else if (missingRig) renderRigSetup();
      else if (keepForm) update();
      else if (!unresolved) renderPlan();
      else { ui("Total").textContent = "有待核实的操作"; ui("Notice").textContent = "核对后可重新授权。"; }
      history(data.grants);
      message(unresolved ? "上次任务待核实。请先查订单和账单，暂不重复提交。" : "");
    } catch (e) {
      if (token === sequence) message(e.message);
    } finally {
      if (token === sequence) {
        ui("PrepareRig").disabled = ui("Refresh").disabled = ui("Revoke").disabled = false;
        ui("Scroll").inert = false;
      }
    }
  }
  ui("Open").onclick = () => {
    const { id, tab, revision } = getProject();
    if (!id || !revision) return;
    session = { id, tab, revision };
    ui("Identity").textContent = id + " · " + stages[tab] + " · rev " + revision;
    for (const key of ["RigSetup", "New", "Active", "Grant", "Revoke"]) ui(key).hidden = true;
    ui("Total").textContent = ui("Notice").textContent = "";
    ui("History").replaceChildren();
    ui("Others").open = false;
    ui("Others").hidden = true;
    ui("Scroll").scrollTop = 0;
    dialog.showModal();
    return change();
  };
  ui("PrepareRig").onclick = () => change("prepareRig");
  ui("Site").onchange = renderRoutes;
  ui("New").oninput = update;
  ui("Grant").onclick = () => change("grant", { ...selection(), confirmed: true, allow_upload: true, plan_token: plan.token });
  ui("Refresh").onclick = () => change();
  ui("Revoke").onclick = () => change("revoke", { stage: active.stage, grant_id: active.id });
  ui("Close").onclick = () => dialog.close();
  dialog.onclose = () => { sequence++; };
}
