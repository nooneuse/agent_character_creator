// SPDX-License-Identifier: Apache-2.0
const stages = { project: "整个角色", refs: "参考图", candidates: "候选", groups: "拆件", proportion: "贴图与比例", rig: "绑骨" };
const channels = { tripo_cn: "Tripo 国内站 API", tripo_global: "Tripo 国际站 API", tripo_web_cn: "Tripo 国内站网页",
  tripo_web_global: "Tripo 国际站网页", tokenhub: "腾讯云 TokenHub", gemini: "Gemini", openai: "OpenAI" };
const ops = { image: "参考图", candidate: "候选", segment: "拆件", uv: "UV", texture: "贴图", rig: "绑骨" };
const targets = { head: "头部", body: "身体", hair: "头发", upper_body: "上身", lower_body: "下身", accessories: "配饰", rig: "无发绑骨体" };
const ui = name => document.getElementById("ap" + name);
function node(tag, text, className = "") {
  const el = document.createElement(tag);
  el.textContent = text;
  el.className = className;
  return el;
}
function button(label, action) {
  const el = node("button", label, "ghost-btn small-btn");
  el.type = "button";
  el.onclick = action;
  return el;
}

function itemName(key) {
  const [op, ...parts] = key.split(".");
  const target = parts.join(".");
  return (targets[target] || target) + " · " + ops[op];
}
function money(provider, value) {
  if (provider.startsWith("tripo_web")) return value + " 积分";
  return (value / 100).toFixed(2) + (["tripo_cn", "tokenhub"].includes(provider) ? " 元" : " 美元");
}

export function setupApprovals(getProject) {
  const dialog = document.getElementById("approvalDialog");
  if (!ui("Open") || !dialog) return;
  let session, sequence = 0;
  async function call(action, options, current, retry = true) {
    const res = await fetch("/api/projects/" + encodeURIComponent(current.id) + "/approvals", {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Studio-Approval": "confirm" },
      body: JSON.stringify({ action, expected_revision: current.revision, ...options }),
    });
    const data = await res.json();
    if (!res.ok) {
      if (res.status === 409 && Number.isInteger(data.current_revision)) {
        current.revision = data.current_revision;
        if (action === "list" && retry && current === session) return call(action, options, current, false);
        throw new Error("项目已更新，本次修改未保存。请刷新记录后重试。");
      }
      throw new Error(data.error || "授权记录读取失败");
    }
    return data;
  }

  function settle(g, event) {
    const evidence = window.prompt("请核实任务历史和账单，填写本次核对依据。");
    if (!evidence?.trim()) return;
    const batch = event.tasks > 1;
    const input = window.prompt(batch
      ? "填写累计已提交的订单号，每笔一个，逗号分隔。请保留已登记的编号。"
      : "填写任务编号，多个用逗号分隔。确认未下单且未扣费时留空。", (event.task_ids || []).join(","));
    if (input == null) return;
    const ids = input.trim() ? input.split(/[,，]/).map(s => s.trim()) : [];
    const result = { task_ids: ids };
    if (batch) {
      const previous = event.no_order_tasks || 0;
      const value = window.prompt("共 " + event.tasks + " 笔。累计确认未下单且未扣费的有几笔？尚未查清的不要计入。", String(previous));
      if (!value?.trim()) return;
      const released = Number(value);
      const pending = event.tasks - released - ids.length;
      if (!Number.isInteger(released) || released < previous || pending < 0 || pending === event.tasks ||
          ids.some(id => !id) || new Set(ids).size !== ids.length || event.task_ids?.some(id => !ids.includes(id))) {
        ui("Message").textContent = "请核对订单号和累计退回次数，保留已核实的记录。";
        return;
      }
      if (!confirm("已提交 " + ids.length + " 笔，累计退回 " + released + " 次，仍待核实 " + pending + " 笔。确认保存？")) return;
      result.no_order_tasks = released;
      if (released > previous) result.no_charge = true;
    } else if (!ids.length) {
      if (!confirm("已核实没有下单、没有扣费，退回本次额度？")) return;
      Object.assign(result, { no_order: true, no_charge: true });
    }
    return refresh(g.provider ? "settle" : "record", { stage: g.stage, grant_id: g.id, request_id: event.request_id, evidence, ...result });
  }

  function modify(g, action, item) {
    const title = stages[g.stage] + " · " + channels[g.provider] + (item ? " · " + itemName(item) : "");
    const options = { stage: g.stage, grant_id: g.id, request_id: crypto.randomUUID(), confirmed: true };
    if (action === "stop") {
      if (!confirm("停止「" + title + "」的这份授权？已提交的任务会继续运行。")) return;
      options.evidence = "用户在 Studio 停止授权";
    } else {
      const value = window.prompt(title + "，输入增减次数，例如 2 或 -1。已占用次数不能撤回。");
      if (!value?.trim()) return;
      const delta = Number(value);
      if (!Number.isSafeInteger(delta) || !delta || Math.abs(delta) > 10000) {
        ui("Message").textContent = "请填写非零整数，单次调整不超过 10000 次。";
        return;
      }
      if (item) options.item = item;
      if (!confirm("「" + title + "」" + (delta > 0 ? "增加 " : "减少 ") + Math.abs(delta) + " 次上传和付费额度？原有费用限制不变。")) return;
      options.delta = delta;
      options.evidence = "用户在 Studio 确认调整 " + delta + " 次";
    }
    return refresh(action, options);
  }

  function render(g) {
    const pending = g.events.filter(e => e.status === "pending");
    const box = node("section", "");
    const row = node("div", "", "ap-row" + (pending.length ? " ap-pending" : ""));
    const info = node("div", "");
    info.append(node("strong", stages[g.stage] + " · " + (g.provider ? channels[g.provider] : "旧版固定范围")));
    if (g.provider) {
      const scope = g.operations.map(op => ops[op]).join("、");
      const target = g.targets.map(t => targets[t] || t).join("、");
      info.append(node("small", [scope, target, g.preference].filter(Boolean).join(" · ")));
      if (g.excluded?.length) info.append(node("small", "已停止 " + g.excluded.map(key => stages[key]).join("、")));
      if (g.cap != null) info.append(node("small", "已占费用上界 " + money(g.provider, g.spent) + " / " + money(g.provider, g.cap)));
      const used = g.total - g.remaining;
      info.append(node("div", g.total ? "已占 " + used + " / " + g.total + " 次" : "已记住通道，暂无付费次数", "ap-balance"));
      if (g.total) {
        const meter = node("progress", "");
        meter.max = g.total;
        meter.value = used;
        meter.setAttribute("aria-label", "已使用次数");
        info.append(meter);
      }
      for (const [item, left] of Object.entries(g.available_work || {})) {
        const line = node("div", itemName(item) + " · 剩余 " + left + " 次 ");
        if (!g.closed) line.append(button("调整", () => modify(g, "adjust", item)));
        info.append(line);
      }
    } else {
      for (const [key, rule] of Object.entries(g.rules)) {
        const b = g.balances[key];
        info.append(node("small", channels[rule.provider] + " · " + rule.label +
          (b.locked ? " · 受原授权限制" : " · 剩余 " + b.remaining + " / " + rule.limit + " 次")));
      }
    }
    row.append(info);
    if (g.closed) row.append(node("strong", g.reason));
    else if (g.provider) {
      if (g.limit != null) row.append(button("调整次数", () => modify(g, "adjust")));
      row.append(button("停止授权", () => modify(g, "stop")));
    } else row.append(button("结束旧授权", () => {
      if (confirm("结束这份旧版授权？已提交的任务会继续运行。")) return refresh("revoke", { stage: g.stage, grant_id: g.id });
    }));
    box.append(row);
    const details = node("details", "");
    details.open = Boolean(pending.length);
    const unresolved = pending.reduce((sum, event) => sum + (event.pending_tasks ?? event.tasks), 0);
    details.append(node("summary", "使用记录 · " + g.events.length + " 条" + (unresolved ? " · " + unresolved + " 笔待核实" : "")));
    for (const e of [...g.events].reverse()) {
      const label = itemName(e.route.split(".")[0] + "." + e.target);
      const state = e.pending_tasks != null
        ? "已提交 " + (e.tasks - e.pending_tasks - e.no_order_tasks) + " 笔，已退回 " + e.no_order_tasks + " 次，待核实 " + e.pending_tasks + " 笔"
        : { pending: "待核实", submitted: "已提交", no_order: "未下单，已退回" }[e.status];
      const detail = node("div", "", "ap-row");
      const note = node("div", [stages[e.stage || g.stage], label, e.tasks + " 次", state].join(" · "));
      note.append(node("small", [e.created, "rev " + e.revision, e.request_id, ...(e.task_ids || []), e.repeat_reason, e.evidence].filter(Boolean).join(" · ")));
      detail.append(note);
      if (e.status === "pending") detail.append(button("核对结果", () => settle(g, e)));
      details.append(detail);
    }
    for (const c of [...(g.changes || [])].reverse()) details.append(node("small", [c.created, c.evidence].join(" · ")));
    box.append(details);
    ui("History").append(box);
  }

  async function refresh(action = "list", options = {}) {
    const id = ++sequence, current = session;
    ui("Scroll").inert = ui("Refresh").disabled = true;
    ui("Message").textContent = "正在核对授权记录…";
    try {
      if (action !== "list") await call(action, options, current);
      if (id !== sequence) return;
      const data = await call("list", {}, current);
      if (id !== sequence) return;
      current.revision = data.revision;
      ui("Identity").textContent = current.id + " · rev " + data.revision;
      ui("History").replaceChildren();
      const all = [...data.permissions, ...data.legacy].reverse();
      all.sort((a, b) => Number(Boolean(a.closed)) - Number(Boolean(b.closed))).forEach(render);
      ui("Message").textContent = all.length ? "" : "还没有授权记录。可以直接在对话中告诉 Agent 允许的通道和次数。";
    } catch (e) {
      if (id === sequence) ui("Message").textContent = e.message;
    } finally {
      if (id === sequence) ui("Scroll").inert = ui("Refresh").disabled = false;
    }
  }
  ui("Open").onclick = () => {
    const { id, revision } = getProject();
    if (!id || !revision) return;
    session = { id, revision };
    ui("History").replaceChildren();
    ui("Identity").textContent = id;
    dialog.showModal();
    return refresh();
  };
  ui("Refresh").onclick = () => refresh();
  ui("Close").onclick = () => dialog.close();
  dialog.onclose = () => { sequence++; };
}

// Only replay an explicit, pre-submission refusal. Never retry a timeout,
// unknown result, exhausted monetary cap or stale revision.
export async function studioOrder(url, init) {
  const payload = JSON.parse(init.body);
  if (payload.confirmed === true) payload.request_id = crypto.randomUUID();
  const send = mode => fetch(url, { ...init, headers: { ...init.headers, "X-Studio-Approval": mode },
    body: JSON.stringify(payload) });
  let response = await send("direct");
  if (!payload.confirmed) return response;
  if (response.status === 400) {
    const refusal = await response.clone().json();
    if (refusal.need === "repeat" && confirm(itemName(refusal.item) + " 已有历史任务。已核对结果，确实需要再次付费制作吗？")) {
      payload.repeat_reason = "用户在 Studio 确认已核对并重做";
      response = await send("direct");
    }
  }
  if (response.status === 400) {
    const refusal = await response.clone().json();
    if (["tasks", "channel"].includes(refusal.need) && confirm(
      "现有额度未覆盖本次任务。单独允许 " + channels[refusal.provider] + " 上传并付费制作 1 次" +
      itemName(refusal.item) + " 吗？\n项目版本 " + payload.expected_revision + "，费用和失败计费未知，本次不设金额上限。原授权不变。")) {
      return send("once");
    }
  }
  return response;
}
