// SPDX-License-Identifier: Apache-2.0
// A selection is a draft for one specific button. Only the server issues a review.
const modes = {quick:"快速", standard:"标准", fine:"精细"};
const tasks = {refs:"① 参考图组", candidates:"② 候选模型组", groups:"③ 拆件与分组",
  hair_rebuild:"③ 重建头发", face_topology:"③ 面部布线", reduction:"③ 减面交付稿",
  proportion:"④ 贴图与组装", rig:"⑤ 绑骨与物理", expressions:"⑥ 表情与视线", release:"⑦ 正式发布包"};
const $ = id => document.getElementById(id);
let context, project, prefs, recent = [];
const controls = new Map();

function element(tag, text, cls = "") {
  const node = document.createElement(tag);
  node.className = cls;
  node.textContent = text;
  return node;
}
function button(label, click) {
  const b = element("button", label, "ghost-btn small-btn");
  b.type = "button";
  b.onclick = click;
  return b;
}
async function request(body) {
  const {id,revision} = context();
  const res = await fetch("/api/projects/" + encodeURIComponent(id) + "/review", {
    method:"POST", headers:{"Content-Type":"application/json"},
    body:JSON.stringify({...body,expected_revision:revision})
  });
  const out = await res.json();
  if (!res.ok) throw new Error(out.error || "请刷新项目。");
  if (id !== context().id) throw new Error("已切换项目。");
  return out;
}

export function summary(plan, report) {
  const independent = plan.method === "independent";
  const label = modes[plan.mode] + (plan.source === "once" ? "（本次）" : "") +
    (independent ? " · 独立验收" : " · 自查");
  if (report.state === "new") return label + "待完成";
  const maker = report.self?.openP00?.length;
  const previous = report.history?.at(-1);
  const current = report.version && previous?.version === report.version;
  const blockers = (report.open ?? []).filter(f => {
    if (!f.p00) return false;
    if (report.state === "reviewed" || current) return true;
    // A changed sibling or scene invalidates the group but not an unchanged preview.
    const sha = previous?.previews?.find(p => p.role === f.role)?.sha;
    return sha && report.self?.assets?.some(a => a.role === f.role && a.sha === sha);
  });
  const presenter = blockers.filter(f => f.source === "host").length;
  const reviewer = blockers.length - presenter;
  const rollback = report.rollback?.length;
  if (maker || reviewer || presenter || rollback) return "不合格 · " + [
    maker && "自查仍有 " + maker + " 项 P00", reviewer && "独审仍有 " + reviewer + " 项 P00",
    presenter && "主持人仍有 " + presenter + " 项 P00",
    rollback && "回退版本有 " + rollback + " 项 P00 待复核"
  ].filter(Boolean).join(" · ");
  if (report.state === "stale") return report.updatedP00 ? "自查结论已更新 · 待复验" : "版本已变 · 待复验";
  const review = report.expressionReview;
  if (review) {
    const parts = [];
    if (review.issues.length) parts.push("结构或联动待处理");
    if (review.artIssues.length || Object.values(review.targets).some(t=>t.maker === "different"))
      parts.push("照图有差异");
    if (review.gaps.length) parts.push("关键项待验证");
    if (review.previousOpen.length) parts.push("上版 " + review.previousOpen.length + " 项待复核");
    if (review.pending) parts.push(report.state === "blind" ? "待独立首看" :
      report.state === "pending" ? "待提交报告" : "独立验收待完成");
    if (report.reconsider?.length) parts.push("需重评方案");
    if (parts.length) return parts.join(" · ");
    if (report.state === "reviewed") return "独立验收 · 结构联动与照图核对完成";
  }
  if (report.self?.criticalGaps.length) return "自查仍有关键项待验证";
  if (report.state === "blind") return "自查完成 · 待独立首看";
  if (report.state === "pending") return label + " · 待提交报告";
  if (report.reconsider?.length) return "复验两次仍未解决 · 需重评方案";
  if (report.state === "self") return "自查完成" + (independent ? " · 独立验收待完成" : "");
  if (report.state !== "reviewed" || !independent) return label + "待核实";
  if (!report.technicalClear) return "待修复或补证 · " + report.open.length + " 项";
  return "独立验收 · 技术通过" + (report.advice.length ? " · " + report.advice.length + " 项造型建议" : "");
}

function reportPanel(host, plan) {
  host.replaceChildren();
  if (!plan || plan.project !== context().id) return;
  const line = element("div", "", "ar-line"), message = element("span", "");
  const detail = element("details", "");
  const refresh = button("刷新检查", update);
  line.append(message, refresh);
  host.append(line, detail);
  async function update() {
    refresh.disabled = true;
    message.textContent = "核对成果版本…";
    detail.replaceChildren();
    try {
      const {review, report} = await request({action:"status", key:plan.key, workspace:plan.workspace});
      message.textContent = summary(review, report);
      const version = report.version ? " · " + report.version.slice(0,8) : "";
      detail.append(element("summary", tasks[review.task] + " · " + modes[review.mode] +
        (review.method === "independent" ? " · 独立验收" : " · 自查") + version));
      if (report.state === "blind") detail.append(button("复制首看任务", async e => {
        const b = e.currentTarget;
        await copy(b, "请只看以下目录的 brief.txt 和编号图，独立回复第一印象。不要读取上级目录或项目。\n" + report.blind);
      }));
      const lines = report.previous ? ["上次验收版本 " + report.previous.slice(0,8)] : [];
      if (report.expressionReview) {
        const {structure,targets,gaps} = report.expressionReview;
        const state = {issues:"待处理",pending:"待独审",unverified:"待验证",noIssuesReported:"未报告问题"};
        const art = {match:"吻合",different:"有差异",unverified:"未验证"};
        const basis = {measured:"采样与看图",manual:"看图复核",insufficient:"证据不足"};
        lines.push("结构与联动 · " + state[structure]);
        for (const issue of report.self.structureIssues) lines.push("自查问题 · " + issue);
        for (const f of report.self.structureFollowUp)
          lines.push(["自查复核",f.role,f.issue,f.result,f.check].join(" · "));
        for (const id of report.expressionReview.previousOpen) lines.push("上版待复核 · " + id);
        for (const [key,t] of Object.entries(targets)) {
          lines.push([key,t.role,"自查" + art[t.maker],basis[t.evidence],
            {unaligned:"标定不稳",partial:"有未测列"}[t.sampling],
            t.differences.length ? "独审差异 " + t.differences.join("、") : "",
            report.self.artComparison[key].check, report.self.artComparison[key].manual].filter(Boolean).join(" · "));
        }
        for (const gap of gaps) if (!report.self.criticalGaps.includes(gap)) lines.push("待验证 · " + gap);
      }
      for (const f of report.rollback || []) lines.push("回退版本 P00 · " + f.role + " · " + f.id + " · " + f.evidence);
      if (report.self) {
        for (const row of report.self.rigComparison?.rows ?? []) {
          if (row.notApplicable) lines.push(row.role + " · 无需动作参照 · " + row.notApplicable);
          for (const [key,detail] of Object.entries(row.checks ?? {})) {
            const state = {match:"符合", different:"有差异", unverified:"未核实"}[detail.result];
            lines.push([row.role, key, "动作参照" + state, detail.check].join(" · "));
          }
        }
        if (report.self.p00Items) {
          for (const f of report.self.p00Items) lines.push("P00 未解决 " + (f.role ? f.role + " · " : "") + f.id + " · " + f.evidence);
          for (const f of report.self.p00FollowUp) lines.push("自查 P00 " + (f.role ? f.role + " · " : "") + f.id + " · " + f.evidence + " · " + f.result + " · " + f.check);
        } else for (const item of report.self.openP00 || []) lines.push("P00 未解决 · " + item);
        for (const gap of report.self.criticalGaps) lines.push("待验证 · " + gap);
        lines.push("自查 · " + report.self.coverage);
        for (const view of report.self.views) lines.push(view.path + " · " + view.conditions);
      }
      for (const [i, round] of (report.history || []).entries()) {
        lines.push("第 " + (i+1) + " 轮" + (round.version !== report.version ? "（旧版）" : ""), round.impression, round.interrupted ? "本轮中断" : round.coverage, round.artComparison ?? round.styleComparison);
        for (const [key,role] of Object.entries(round.expressionRoles ?? {}))
          lines.push(key + " · " + role);
        for (const row of round.comparisons || []) {
          for (const [key,label] of [["initial","初检任务"],["baseline","同帧基线"],["protected","保护动作"]]) {
            const state = {checked:"已核对", missing:"缺证", unavailable:"无可用参照"}[row[key].state];
            lines.push("主持人 · " + row.role + " · " + label + " · " + state + " · " + row[key].check);
          }
        }
        for (const f of round.followUp || []) lines.push((f.role ? f.role + " · " : "") + f.id + " · " + f.result + " · " + f.check);
        for (const [k,title] of [["open","待核实"],["advice","造型建议"],["notes","观察"]])
          for (const f of round[k]) lines.push((f.source === "host" ? (f.p00 ? "主持人 P00" : "主持人 · " + title) : f.p00 ? "独审 P00" : f.preset ? "照图差异 " + f.preset : title) + " " + (f.role ? f.role + " · " : "") + f.id + " · " + f.evidence + " · " + f.impact);
      }
      detail.append(element("p",lines.filter(Boolean).join("\n") || "等待 Agent 记录本次检查。"));
    } catch (e) { message.textContent = e.message; }
    finally { refresh.disabled = false; }
  }
  update();
}

async function copy(b, text) {
  try {
    await navigator.clipboard.writeText(text);
    const label = b.textContent;
    b.textContent = "已复制";
    setTimeout(()=> b.textContent = label, 1700);
  } catch {
    b.after(element("pre", text, "code-preview"));
  }
}

export function reviewOptions(key) {
  const value = controls.get(key)?.select.value;
  return value && context().id === project ? {review_mode:value} : {};
}
export function issued(key, data) {
  if (!data.review || data.review.project !== context().id) return;
  resetReview(key);
  const control = controls.get(key);
  control.plan = data.review;
  reportPanel(control.report, data.review);
}
export function resetReview(key, task) {
  const control = controls.get(key);
  if (!control) return;
  if (task) control.task = task;
  control.select.value = "";
  control.render();
}
export function workspaceReport(data) {
  reportPanel($("rwAgentReport"), data.review);
}

function picker(node) {
  const key = node.dataset.review;
  const select = element("select", "");
  select.setAttribute("aria-label","仅本次验收");
  select.add(new Option("跟随项目", ""));
  for (const [value,label] of Object.entries(modes)) select.add(new Option("本次" + label, value));
  const reason = element("small", "");
  const label = element("label","验收 ");
  label.append(select);
  const row = element("div", "", "ar-line");
  row.append(label, reason);
  const report = element("div", "", "ar-report");
  node.append(row, report);
  const control = {select, report, task:node.dataset.task || key, render() {
    const projectMode = control.task === "rig" ? prefs.rig_mode ?? prefs.mode : prefs.mode;
    select.options[0].textContent = "跟随项目（" + modes[projectMode] + "）";
    const mode = select.value || projectMode;
    const independent = mode === "fine" || (mode === "standard" && prefs.standard.includes(control.task));
    reason.textContent = independent && control.task === "rig" ? "自查后独审，主持人同帧对照" :
      independent ? "自查后另请 Agent 复核" : "由制作 Agent 自查";
  }};
  select.onchange = control.render;
  controls.set(key,control);
}

function applyPrefs(next) {
  prefs = next;
  $("arMode").value = prefs.mode;
  $("arRigMode").value = prefs.rig_mode ?? prefs.mode;
  for (const control of controls.values()) control.render();
}
export function loadReview(data) {
  const changed = project !== data.project.id;
  project = data.project.id;
  $("arProject").textContent = project;
  $("arSettings").hidden = false;
  applyPrefs(data.review_preferences);
  if (changed) {
    resetChoices();
    for (const c of controls.values()) {
      c.plan = null;
      c.report.replaceChildren();
    }
    $("arLast").replaceChildren();
  } else {
    for (const c of controls.values()) if (c.plan) reportPanel(c.report, c.plan);
  }
}
export function resetChoices() {
  if (prefs) for (const key of controls.keys()) resetReview(key);
}
function reviewGroups(selected = "") {
  const group = $("arGroup"), {id, revision} = context();
  group.replaceChildren(new Option("默认组", ""), new Option("新开一组", "new"));
  for (const p of recent) {
    if (p.readonly && p.project === id && p.revision === revision && p.task === $("arTask").value)
      group.add(new Option("继续 " + p.key.slice(0,8) + " · " + modes[p.mode], p.key));
  }
  group.value = selected;
  group.onchange();
}

export async function reviewSettings() {
  if (!project || project !== context().id) return;
  const status = $("arMessage"), list = $("arHistory");
  const id = project;
  $("arSave").disabled = true;
  status.textContent = "";
  recent = [];
  list.replaceChildren(new Option("选择已生成的任务", ""));
  $("arLast").replaceChildren();
  try {
    const data = await request({action:"get"});
    if (project !== id) return;
    applyPrefs(data);
    $("arSave").disabled = false;
    recent = data.recent;
    for (const plan of recent)
      list.add(new Option(tasks[plan.task] + " · rev " + plan.revision + " · " + plan.key.slice(0,8), plan.key));
    list.onchange = () => reportPanel($("arLast"),data.recent.find(p => p.key === list.value));
    list.hidden = !data.recent.length;
    $("arTask").value = context().tab === "vrm" ? "release" : context().tab;
    $("arTask").onchange();
  } catch (e) { if (project === id) status.textContent = e.message; }
}
export function setupAgentReview(getContext) {
  context = getContext;
  document.querySelectorAll("[data-review]").forEach(picker);
  const task = $("arTask");
  for (const [value,label] of Object.entries(tasks)) task.add(new Option(label, value));
  const group = $("arGroup");
  group.onchange = () => {
    resetReview("only",task.value);
    controls.get("only").select.closest(".ar-line").hidden = !!group.value && group.value !== "new";
    controls.get("only").plan = null;
    controls.get("only").report.replaceChildren();
  };
  task.onchange = () => reviewGroups();
  $("arSave").onclick = async () => {
    const status = $("arMessage");
    $("arSave").disabled = true;
    try {
      applyPrefs(await request({action:"save", mode:$("arMode").value,
        rig_mode:$("arRigMode").value, preference_version:prefs.preference_version}));
      status.textContent = "已保存，仅对之后创建的任务生效。";
    } catch (e) { status.textContent = e.message; }
    finally { $("arSave").disabled = false; }
  };
  for (const [key,id] of [["only","arCopy"],["release","arRelease"]]) {
    const b = $(id);
    b.onclick = async () => {
      b.disabled = true;
      try {
        const choice = key === "only" ? group.value : "";
        const options = choice && choice !== "new" ? {key:choice} : reviewOptions(key);
        if (choice === "new") options.new_group = true;
        const out = await request({action:"plan", task:key === "only" ? task.value : key, ...options});
        if (key === "only") {
          if (task.value !== out.review.task || group.value !== choice) return;
          recent = [out.review, ...recent.filter(p => p.key !== out.review.key)];
          reviewGroups(out.review.key);
        }
        issued(key,out);
        await copy(b,out.agent_instruction);
      } catch (e) { controls.get(key).report.textContent = e.message; }
      finally { b.disabled = false; }
    };
  }
  for (const [id,key] of [["grpAutoModeSelect","groups"],["refGenProviderSelect","refs"],["rigTrialMode","rig"]])
    $(id).addEventListener("change", () => resetReview(key));
  for (const [id,key] of [["candAgentPanel","candidates"],["grpAgentPanel","segment"],["refGenModal","refs"],
                          ["rigAgentBundleBtn","rig"],["matAgentBundleBtn","materials"]])
    new MutationObserver(() => {
      if ($(id).hidden || $(id).classList.contains("hidden")) resetReview(key);
    }).observe($(id),{attributes:true, attributeFilter:["hidden","class"]});
}
