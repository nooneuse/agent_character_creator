// SPDX-License-Identifier: Apache-2.0
import { library } from "./motion_library.js";
import { requestPlan } from "./rig_trials.js";

const stages = { refs: "参考图", candidates: "候选模型", groups: "分件分组",
  proportion: "贴图与比例", rig: "绑骨物理", expressions: "表情制作" };
const pair = ["work/character_vrm_ready.blend", "exports/avatar_preview.vrm"];
const ui = id => document.getElementById("rw" + id);

function el(tag, text, className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
}

async function request(session, action, args = {}) {
  const response = await fetch("/api/projects/" + encodeURIComponent(session.id) + "/rework", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, expected_revision: session.revision, ...args }),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "返工请求失败");
  return data;
}

const groups = { mesh: "网格", skin: "蒙皮", skeleton: "骨架", constraint: "约束", physics: "物理",
  expression: "表情", gaze: "视线", material: "材质" };
const checks = { head: "头发与头颈", hands: "手部与袖口", face: "表情口型",
  gaze: "八向视线", walk: "基准行走", drag: "静止横拖", stop: "停步回落" };

function scopeInputs() {
  const list = ui("Expected");
  list.replaceChildren();
  for (const [key, name] of Object.entries(groups)) {
    const label = el("label", name), input = el("input", "");
    input.name = key;
    input.placeholder = key === "constraint" ? "受约束节点名称或 *" : "对象名称或 *";
    label.append(input);
    list.append(label);
  }
}

const scopes = { expected: "预期内", unexpected: "范围外", undeclared: "待核对" };

function ruleLabel(value) {
  if (!value) return "";
  const types = { rotation: "旋转", aim: "朝向", roll: "单轴旋转", COPY_ROTATION: "复制旋转", DAMPED_TRACK: "阻尼跟踪" };
  return (Array.isArray(value) ? value : [value]).map(c => {
    const source = c.source || c.subtarget || c.target || "无目标";
    const axis = c.axis || c.track_axis || "";
    return [types[c.type], axis, "来源 " + source, "跟随量 " + (c.weight ?? c.influence), c.mute && "已停用"].filter(Boolean).join(" · ");
  }).join("、");
}

function bindingDetails(table) {
  const row = el("details", "", "rd-bindings");
  const label = scopes[table.scope] + " · 仅绑定表变化 · " + table.meshes.length + " 件";
  row.append(el("summary", label, table.scope),
    el("small", "顶点权重和这些顶点使用的逆绑定矩阵均未变。仍需复查骨架和动作。"),
    el("pre", table.meshes.join("、")));
  return row;
}

function describe(change, key) {
  const row = el("details", "");
  const scope = scopes[change.scope];
  const verb = { added: "新增", removed: "移除", changed: "修改" }[change.state];
  let info = change.note || "";
  if (key === "constraint") {
    const before = ruleLabel(change.before), after = ruleLabel(change.after);
    if (change.fields.length === 1 && change.fields[0] === "weight") {
      info = before + " → " + change.after.weight;
    } else {
      info = before === after ? change.fields.join("、") : [before, after].filter(Boolean).join(" → ");
    }
  } else if (change.changed_bind_matrices) {
    info = "权重未变 · 使用中的逆绑定矩阵变化 · " + change.changed_bind_matrices.join("、");
  } else if (change.changed_rows != null) {
    const bones = Object.keys(change.bones).sort((a, b) => change.bones[b] - change.bones[a]);
    info = change.changed_rows + " / " + change.total_rows + " 顶点行 · " + bones.slice(0, 3).join("、") +
      (bones.length > 3 ? " 等 " + bones.length + " 根骨骼" : "");
  } else if (!info && change.state === "changed") info = change.fields.slice(0, 3).join("、");
  else if ((change.after || change.before)?.primitives) {
    const parts = (change.after || change.before).primitives;
    info = parts.reduce((n, p) => n + p.vertices, 0) + " 顶点 · " +
      parts.reduce((n, p) => n + p.triangles, 0) + " 三角面";
  }
  row.append(el("summary", [scope, verb + " " + change.name, info].filter(Boolean).join(" · "), change.scope),
    el("pre", JSON.stringify(change, null, 2)));
  return row;
}

function showDiff(data) {
  const diff = data.diff;
  if (!diff) throw Error("差异已失效，请重新检查。");
  ui("DiffGoal").textContent = data.task.goal;
  ui("DiffKeep").textContent = "必须保留 · " + data.task.preserve;
  if (Object.keys(diff.expected).length) ui("DiffKeep").append(el("div", "预期变化 · " +
    Object.entries(diff.expected).map(([key, names]) => groups[key] + " " +
      (names.includes("*") ? "全部" : names.join("、"))).join("　")));
  const list = ui("Sources"), body = ui("Report"), routes = ui("Checks");
  list.replaceChildren();
  routes.replaceChildren();
  function select(source) {
    body.replaceChildren();
    [...list.children].forEach((b, i) => b.setAttribute("aria-pressed", diff.sources[i] === source));
    const changes = source.groups.flatMap(g => g.changes);
    const tables = source.groups.flatMap(g => g.binding_only || []);
    const total = tables.reduce((sum, t) => sum + t.meshes.length, 0);
    const outside = tables.reduce((sum, t) => sum + (t.scope === "unexpected" ? t.meshes.length : 0), 0);
    const extra = changes.filter(c => c.scope === "unexpected").length;
    const count = state => changes.filter(c => c.state === state).length;
    const declared = Object.keys(diff.expected).length > 0;
    const scope = declared ? "范围外 " + extra + " 项" : "未声明预期范围 · 请逐项核对";
    const separate = total ? "　另有 " + total + " 件仅绑定表变化" + (outside ? "（范围外 " + outside + " 件）" : "") : "";
    const stats = el("div", "新增 " + count("added") + " 项　修改 " + count("changed") +
      " 项　移除 " + count("removed") + " 项　•　", "rd-stats");
    stats.append(el("span", scope, extra ? "rd-alert" : ""), el("span", separate));
    body.append(stats, el("p", source.path + "　SHA-256　" + source.original.slice(0, 12) + " → " + source.preview.slice(0, 12)));
    for (const issue of source.issues) body.append(el("p", issue));
    for (const g of source.groups) {
      const row = el("div", "", "rd-group");
      const status = { same: "未见变化", changed: g.changes.length + " 项变化", unknown: "待核实", missing: "两版均缺失" };
      if (g.binding_only?.length && !g.changes.length) status.changed = "仅绑定表变化";
      if (g.key === "constraint") status.missing = "均无此类约束";
      const title = el("div", "", "rd-title");
      title.append(el("strong", g.label), el("small", g.before + " → " + g.after + " 条记录"),
        el("span", status[g.status], g.key === "constraint" && g.status === "missing" ? "same" : g.status));
      row.append(title);
      const sorted = [...g.changes].sort((a, b) => Number(b.scope === "unexpected") - Number(a.scope === "unexpected"));
      row.append(...sorted.slice(0, 3).map(c => describe(c, g.key)));
      if (sorted.length > 3) {
        const more = el("details", "");
        more.append(el("summary", "另有 " + (sorted.length - 3) + " 项变化"));
        more.ontoggle = () => {
          if (more.open && more.childElementCount === 1) more.append(...sorted.slice(3).map(c => describe(c, g.key)));
        };
        row.append(more);
      }
      for (const table of g.binding_only || []) row.append(bindingDetails(table));
      const unique = new Set(g.issues.map(s => s.replace(/^(原件|副本) · /, "")));
      for (const text of unique) {
        const sides = g.issues.filter(s => s.endsWith(" · " + text)).map(s => s.split(" · ")[0]);
        row.append(el("div", (sides.length === 2 ? "两版" : sides.join("、")) + " · " + text, "rd-note"));
      }
      body.append(row);
    }
    if (diff.other_files.length) body.append(el("small", "仅核对文件摘要 · " + diff.other_files.join("、")));
  }
  for (const source of diff.sources) {
    const label = source.path.endsWith(".vrm") ? "预览 VRM" : source.path.split("/").pop();
    const button = el("button", label + (source.issues.length ? " · 未检查" : ""), "ghost-btn");
    button.onclick = () => select(source);
    list.append(button);
  }
  select(diff.sources[0]);
  if (diff.checks.length) routes.append(el("strong", "同帧对照"));
  for (const key of diff.checks) {
    const link = el("a", library[key]?.label ?? checks[key]);
    link.href = ui("View").href + "&compare=" + key;
    link.target = "_blank";
    link.rel = "noopener";
    routes.append(link);
  }
  ui("Export").onclick = () => {
    const a = el("a", "");
    a.href = URL.createObjectURL(new Blob([JSON.stringify(diff, null, 2)], { type: "application/json" }));
    a.download = "diff-" + diff.workspace.slice(0, 8) + ".json";
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  };
  ui("DiffDialog").showModal();
  ui("DiffDialog").querySelector("section").scrollTop = 0;
}

export function setupRework(getProject) {
  let session, current, tasks;
  const dialog = ui("Dialog");
  function message(text, error = false) {
    ui("Message").classList.toggle("error", error);
    ui("Message").textContent = text;
  }

  function renderList() {
    const list = ui("Tasks");
    list.replaceChildren();
    const open = tasks.filter(t => t.status === "open");
    list.append(el("p", "进行中 · " + open.length));
    for (const task of open) {
      const button = el("button", "");
      button.append(el("strong", task.goal), el("small", stages[task.stage] + " · 基线 rev " + task.base_revision +
        " · 第 " + (task.feedback.length + 1) + " 轮"));
      button.setAttribute("aria-current", task.workspace === current?.task.workspace);
      button.title = task.goal + " · " + task.workspace;
      button.onclick = () => run("inspect", { workspace: task.workspace });
      list.append(button);
    }
    const closed = tasks.filter(t => t.status !== "open");
    if (closed.length) {
      const details = el("details", "");
      details.append(el("summary", "已结束 · " + closed.length));
      for (const task of closed) {
        details.append(el("p", (task.status === "accepted" ? "已接受 · rev " + task.revision : "已放弃") +
          " · " + task.goal + " · " + task.workspace.slice(0, 8)));
      }
      list.append(details);
    }
  }

  function form(choices) {
    current = null;
    ui("Review").hidden = true;
    ui("Form").hidden = false;
    scopeInputs();
    const files = ui("Files");
    files.replaceChildren();
    const paired = pair.every(path => choices.includes(path));
    const first = [...pair, "work/character.blend", "work/parts_classified.blend"];
    const inputs = [];
    for (const path of [...first.filter(p => choices.includes(p)), ...choices.filter(p => !first.includes(p))]) {
      const label = el("label", ""), check = el("input", "");
      check.type = "checkbox";
      check.value = path;
      check.checked = paired && pair.includes(path);
      check.onchange = () => {
        if (pair.includes(path)) {
          for (const other of inputs) if (pair.includes(other.value)) other.checked = check.checked;
        }
      };
      inputs.push(check);
      label.append(check, path);
      files.append(label);
    }
    if (!choices.length) files.textContent = "此阶段还没有可返工的工作文件。";
    ui("Create").disabled = !choices.length;
    message("工作区保留在本项目中，可随时关闭窗口，稍后继续。");
  }

  function review(data) {
    if (data.task.workspace !== current?.task.workspace) {
      ui("Details").open = false;
      ui("Blend").checked = false;
      ui("Feedback").value = "";
    }
    current = data;
    const task = data.task;
    tasks = [task, ...tasks.filter(t => t.workspace !== task.workspace)];
    ui("Form").hidden = true;
    ui("Review").hidden = false;
    ui("Name").textContent = task.goal;
    ui("Base").textContent = stages[task.stage] + " · 基线 rev " + task.base_revision +
      " · 第 " + (task.feedback.length + 1) + " 轮 · " + task.workspace.slice(0, 8);
    ui("Keep").textContent = "必须保留 · " + task.preserve +
      (task.feedback.length ? "\n本轮补充 · " + task.feedback.at(-1) : "");
    ui("Issues").replaceChildren(...data.problems.map(p => el("div", p)));
    ui("Changes").replaceChildren();
    for (const path of task.paths) {
      const line = el("div", path);
      const changed = data.changed.includes(path);
      line.append(el("span", changed ? "内容变化" : "未变化", changed ? "rw-edited" : ""));
      ui("Changes").append(line);
    }
    const copies = Object.keys(data.mirrors);
    ui("Sync").textContent = copies.length ? "接受时同步登记副本 · " + copies.join("、") : "只接回已变化的选定文件。";
    ui("Static").hidden = !data.static_comparison;
    if (data.static_comparison) ui("Static").href = data.static_comparison.url;
    else ui("Static").removeAttribute("href");
    ui("View").hidden = !data.preview;
    if (data.preview) ui("View").href = data.viewer;
    ui("Blend").parentElement.hidden = !task.paths.some(p => p.endsWith(".blend"));
    ui("DiffActions").hidden = !task.paths.some(p => p.endsWith(".blend") || p === pair[1]);
    ui("Diff").disabled = !!data.problems.length;
    ui("DiffHint").textContent = data.diff_stale ? "旧报告已失效，请重新比较" : data.diff ?
      (Object.keys(data.diff.expected).length ? "各文件合计 · " + (data.diff.counts.unexpected || 0) +
        " 条范围外记录" : "已有本轮报告 · 待核对") : "只读检查，结果保存在工作区";
    const separate = data.diff?.binding_counts;
    if (separate && Object.keys(separate).length) {
      const count = Object.values(separate).reduce((a, b) => a + b, 0);
      ui("DiffHint").textContent += " · 另有 " + count + " 件仅绑定表变化" +
        (separate.unexpected ? "（范围外 " + separate.unexpected + " 件）" : "");
    }
    ui("Text").textContent = data.agent_instruction;
    ui("Accept").disabled = !data.can_accept;
    message("接受前请核对变化范围，并通过只读验收逐项复查实际效果。");
  }

  async function run(action, args = {}, autoOpen = false, openReport = false) {
    if (ui("Controls").disabled) return;
    ui("Controls").disabled = ui("Close").disabled = true;
    message(action === "diff" ? "正在比较模型，请稍候…" : "正在检查工作文件…");
    try {
      const data = await request(session, action, args);
      if (action === "list") {
        tasks = data.tasks;
        const open = autoOpen && tasks.find(t => t.status === "open");
        if (open) review(await request(session, "inspect", { workspace: open.workspace }));
        else form(data.choices);
      } else if (action === "accept") {
        const label = data.backup.version ? "定稿 v" + data.backup.version : "保护点 #" + data.backup.sequence;
        try { sessionStorage.setItem("reworkNotice", JSON.stringify({ id: session.id, rev: data.revision, label })); }
        catch { /* Session storage may be disabled. */ }
        location.reload();
        return;
      } else if (action === "discard") {
        tasks = tasks.map(t => t.workspace === data.task.workspace ? data.task : t);
        const next = await request(session, "list", { stage: ui("Stage").value });
        form(next.choices);
        message("已放弃，原项目未改动。副本保留在 .rework 目录。");
      } else {
        review(data);
        if (openReport) showDiff(data);
        if (action === "continue") {
          ui("Feedback").value = "";
          message("已补充要求，复制最新任务包即可在同一副本上继续。");
        }
      }
      renderList();
      ui("Main").scrollTop = 0;
    } catch (err) {
      if (!openReport || action === "inspect") ui("Accept").disabled = true;
      message(err.message, true);
    } finally {
      ui("Controls").disabled = ui("Close").disabled = false;
    }
  }

  for (const [stage, title] of Object.entries(stages)) ui("Stage").add(new Option(title, stage));
  ui("Open").onclick = () => openForm();
  document.addEventListener("texture-polish", event => openForm(event.detail));
  async function openForm(hint) {
    session = getProject();
    if (!session.id) return;
    ui("Project").textContent = session.id + " · rev " + session.revision;
    ui("Stage").value = hint ? "proportion" : stages[session.tab] ? session.tab : "rig";
    ui("Goal").value = ui("Preserve").value = ui("Feedback").value = "";
    ui("Form").hidden = ui("Review").hidden = true;
    ui("Tasks").replaceChildren();
    current = null;
    dialog.showModal();
    await run("list", { stage: ui("Stage").value }, !hint);
    if (!hint || ui("Form").hidden) return;
    const boxes = [...ui("Files").querySelectorAll("input[type=checkbox]")];
    for (const box of boxes) box.checked = box.value === hint.path;
    if (session.revision !== hint.revision || !boxes.some(box => box.checked)) {
      message("贴图已更新或不在可返工范围，请重新检查。", true);
      return;
    }
    ui("Goal").value = "精修 " + hint.group + " 中 " + hint.part + " 的底色细节，复查接缝、背面和邻件色差。";
    ui("Preserve").value = "保留其他零件、非目标像素、几何、UV 与其他材质通道。";
    message("只接回选中的贴图。已组装角色需另行同步，请先保护手调成果。");
  }
  dialog.oncancel = event => { if (ui("Controls").disabled) event.preventDefault(); };
  ui("Close").onclick = () => dialog.close();
  ui("New").onclick = () => {
    ui("Goal").value = ui("Preserve").value = "";
    run("list", { stage: ui("Stage").value });
  };
  ui("Stage").onchange = () => run("list", { stage: ui("Stage").value });
  ui("Create").onclick = () => run("create", {
    stage: ui("Stage").value, goal: ui("Goal").value, preserve: ui("Preserve").value,
    expected: Object.fromEntries([...ui("Expected").querySelectorAll("input")].map(input =>
      [input.name, input.value.split(",").map(x => x.trim()).filter(Boolean)]).filter(([, names]) => names.length)),
    paths: [...ui("Files").querySelectorAll(":checked")].map(node => node.value),
  });
  const selected = () => ({ workspace: current.task.workspace, token: current.token });
  ui("Back").onclick = () => ui("DiffDialog").close();
  ui("Diff").onclick = () => {
    const blend = ui("Blend").checked;
    const cached = current.diff && (!blend || current.diff.sources.every(s => s.groups.length));
    run(cached ? "inspect" : "diff", { ...selected(), blend }, false, true);
  };
  ui("Refresh").onclick = () => run("inspect", selected());
  ui("Continue").onclick = () => run("continue", { ...selected(), feedback: ui("Feedback").value });
  ui("Accept").onclick = () => {
    if (window.confirm("已验收「" + current.task.goal + "」并核对保护要求？将先保存当前阶段，再接回 " +
      current.changed.length + " 个工作文件及对应登记副本。正式发布包保持原样。")) run("accept", selected());
  };
  ui("Discard").onclick = () => {
    if (window.confirm("放弃这个工作区？将结束返工并保留副本，不会写回项目。")) run("discard", selected());
  };
  async function copy(text) {
    try { await navigator.clipboard.writeText(text); message("已复制到剪贴板。"); }
    catch { ui("Details").open = true; message("请在下方任务包中手动复制。", true); }
  }
  ui("Copy").onclick = () => copy(current.agent_instruction);
  ui("Path").onclick = () => copy(current.directory);
}

// A separate tab never bootstraps production controllers or a writable project.
// Pin the bytes used by both the main renderer and the skirt motion viewer.
export async function viewRework(params, controller, setTab, setSource) {
  document.body.classList.add("rw-viewer");
  const bar = document.querySelector(".topbar");
  bar.replaceChildren(el("strong", "只读验收 · 正在核对副本…"));
  const session = { id: params.get("project"), revision: Number(params.get("revision")) };
  const trial = params.has("rigTrial");
  const workspace = params.get(trial ? "rigTrial" : "rework");
  const mode = params.get("tab") === "expressions" ? "expressions" : "rig";
  setTab(mode, false);
  try {
    const prefix = "/api/projects/" + encodeURIComponent(session.id) + "/files/";
    const files = [], labels = [];
    if (trial) {
      const data = await requestPlan(session.id, session.revision, "list");
      const candidate = key => {
        const row = data.trials.find(t => t.id === key);
        if (!row) throw new Error("候选不存在，请刷新后重试。");
        return prefix + "work/rig_trials/" + row.id + "/" + pair[1];
      };
      if (params.get("baseline")) {
        files.push(candidate(params.get("baseline")));
        labels.push("对照候选");
      } else if (params.get("original")) {
        files.push(prefix + pair[1]);
        labels.push("当前预览");
      }
      files.push(candidate(workspace));
      labels.push("绑定候选");
    } else {
      const data = await request(session, "inspect", { workspace });
      if (!data.preview || data.preview !== params.get("sha")) throw new Error("副本已变化，请刷新检查后重新打开。");
      files.push(prefix + pair[1], prefix + ".rework/" + workspace + "/files/" + pair[1]);
      labels.push("项目原件", "返工副本");
    }
    const links = await Promise.all(files.map(async (url, index) => {
      const response = await fetch(url, { cache: "no-store" });
      if (!response.ok) throw new Error("无法读取验收文件");
      const blob = await response.blob();
      const digest = await crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
      const sha = [...new Uint8Array(digest)].map(n => n.toString(16).padStart(2, "0")).join("");
      if (sha !== params.get(index === files.length - 1 ? "sha" : "original")) throw new Error("验收文件已变化，请刷新检查后重新打开。");
      return { url: URL.createObjectURL(blob), sha, label: labels[index] };
    }));
    const title = el("strong", "只读验收 · " + session.id + " · " + workspace.slice(0, 8));
    const hash = el("small", "");
    const buttons = labels.map(text => el("button", text, "ghost-btn"));
    const tabs = ["动作与物理", "表情与眼神"].map(text => el("button", text, "ghost-btn"));
    const compare = el("button", "同帧对照", "secondary-btn");
    bar.replaceChildren(title, hash, ...buttons, ...tabs, compare);
    compare.disabled = files.length < 2;
    compare.onclick = () => controller.compare(links, params.get("compare"), session.id);
    const mark = (group, index) => group.forEach((btn, i) => btn.setAttribute("aria-pressed", i === index));
    async function load(index) {
      mark(buttons, index);
      setSource({ ...session, id: session.id + " · " + buttons[index].textContent,
        reference: !trial && index === 1 ? links[0] : null });
      buttons.forEach(btn => { btn.disabled = true; });
      hash.textContent = "SHA-256 " + links[index].sha.slice(0, 12);
      await controller.loadProjectData({ files: { vrm_preview: links[index].url } }, true);
      buttons.forEach(btn => { btn.disabled = false; });
    }
    buttons.forEach((btn, i) => { btn.onclick = () => load(i); });
    tabs.forEach((btn, i) => { btn.onclick = () => { mark(tabs, i); setTab(i ? "expressions" : "rig", false); }; });
    mark(tabs, mode === "rig" ? 0 : 1);
    await load(links.length - 1);
    if (Object.hasOwn(checks, params.get("compare")) || Object.hasOwn(library, params.get("compare"))) compare.click();
  } catch (err) {
    bar.textContent = "只读验收 · " + err.message;
    document.getElementById("vrmLoadingBanner").textContent = err.message;
  }
}
