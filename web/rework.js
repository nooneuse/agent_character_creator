// SPDX-License-Identifier: Apache-2.0
import { checkedPreview } from "./vrm_guide.js";
import { resetReview, reviewOptions, workspaceReport } from "./agent_review.js";
import { setupExpressionReduction, renderTrial } from "./expression_reduction.js";
import { setupReduction, reductionReport } from "./reduction.js";
import { showHandoff } from "./notebook.js";
import { attachmentActions } from "./attachment_motion.js";
import { repairOptions } from "./attachment_repair.js";
import { categories as groups, scopes, reviewHint, scopeText, historyPanel, renderSummary, weightShots } from "./rework_review.js";
import { library } from "./motion_library.js";
import { requestPlan } from "./rig_trials.js";

const stages = { refs: "参考图", candidates: "候选模型", groups: "分件分组",
  proportion: "贴图与比例", rig: "绑骨物理", expressions: "表情制作" };
const stageName = task => task.avatar ? "整身试减" : task.expression_reduction ? "面部试减" : task.face_topology ? "面部布线" : task.hair_rebuild ? "重建头发" : task.repair || task.assembly ? "部件组装" : stages[task.stage];
const pair = ["work/character_vrm_ready.blend", "exports/avatar_preview.vrm"];
const assemblyFiles = ["work/character_assembly_base.blend", "work/character.blend",
  "work/assembly_params.json", "work/proportion_state.json", "work/preview_head.glb", "work/preview_body.glb"];
const hairGoal = "延续参考图的发型设计，改善轮廓、层次和衔接。";
const hairMethods = {
  hybrid: ["分区混合", "各区可单独指定做法。仅处理目标内的区域，未出现的编发等不会自动添加。"],
  pieces: ["拆件重建", "检查原发件的形状和遮挡，逐件选择复用、修补或重建。"],
  reference: ["看图独立建发", "在副本上隔离目标旧发，按原画和多视图重新设计。保留头模和饰品锚点，无需已有发型。"],
};
const zones = {front:"刘海与鬓发", crown:"头顶", back:"后发", braid:"编发"};
const forms = {auto:"按造型判断", lock:"立体发束", sheet:"连续发片", keep:"保留原件"};
const zoneField = key => ui("Hair"+key[0].toUpperCase()+key.slice(1));
function hairPlan() {
  const method = ui("HairMethod").value;
  const regions = method === "hybrid" ? Object.fromEntries(Object.keys(zones).map(k=>[k,zoneField(k).value])) : {};
  return {method,regions,match:ui("HairMatch").value,free:ui("HairFree").value,
    locked:ui("HairLocked").value.split("\n").map(s=>s.trim()).filter(Boolean)};
}
const hairHead = "parts/parts_head_segmented.glb";
const detailGoals = {
  hair: "精修发丝，顺着发束增强层次与光泽，保留整体发色和发饰。",
  clothing: "精修服饰，参考现有底色还原纹样、布料明暗与饰件细节，保护标识、皮肤和头发。",
};
const detailPreserve = "保留已有精修、非目标像素、几何、UV、法线、分组、其他材质通道和已保存的比例。";
const ui = id => document.getElementById("rw" + id);

function el(tag, text, className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
}

export async function request(session, action, args = {}) {
  const response = await fetch("/api/projects/" + encodeURIComponent(session.id) + "/rework", {
    method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ action, expected_revision: session.revision, ...args }),
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "返工请求失败");
  return data;
}

const checks = { ...Object.fromEntries(Object.entries(attachmentActions).map(([k,[v]]) => [k,v])),
  brake: "快速横移与急停", recover: "抬腿与收脚",
  raise: "放下与抬臂", grasp: "摊手与握拳", head: "头发与头颈", hands: "手部与袖口", face: "表情口型",
  gaze: "八向视线", walk: "基准行走", drag: "静止横拖", stop: "停步回落" };

function scopeInputs(list = ui("Expected")) {
  list.replaceChildren();
  for (const [key, name] of Object.entries(groups)) {
    const label = el("label", name), input = el("input", "");
    input.name = key;
    input.placeholder = key === "constraint" ? "受约束节点名称或 *" : "对象名称或 *";
    if (list === ui("Add")) input.placeholder = "对象全名，英文逗号分隔";
    label.append(input);
    list.append(label);
  }
}

function readScope(id) {
  const scope = {};
  for (const input of ui(id).querySelectorAll("input")) {
    const names = input.value.split(",").map(x => x.trim()).filter(Boolean);
    if (names.length) scope[input.name] = names;
  }
  if (id === "Add") for (const box of ui("Suggestions").querySelectorAll(":checked")) {
    (scope[box.name] ??= []).push(box.value);
  }
  return scope;
}

function prepareScope(data) {
  ui("Amend").open = false;
  ui("Reason").value = "";
  scopeInputs(ui("Add"));
  prepareSuggestions(data);
}

function prepareSuggestions(data) {
  const suggestions = ui("Suggestions");
  suggestions.replaceChildren();
  for (const item of data.diff?.review?.items || []) {
    if (item.scope === "expected") continue;
    const label = el("label", ""), box = el("input", "");
    box.type = "checkbox";
    box.name = item.key;
    box.value = item.name;
    label.append(box, groups[item.key] + " · " + item.name);
    suggestions.append(label);
  }
}

function headReport(panel, geometry, design) {
  panel.hidden = !geometry;
  panel.replaceChildren();
  if (!geometry) return;
  if (geometry.labels) {
    panel.append(el("strong", geometry.labels.join(" · ")), el("p", "可编辑 · " + geometry.editable.join("、")),
      el("p", "请复核眼线、闭唇缝和侧脸轮廓。第 6 阶段再验收动态表情。"));
  }
  if (design) {
    const regions = Object.entries(design.regions).map(([k,v])=>zones[k]+" · "+forms[v]);
    panel.append(el("strong", hairMethods[design.method][0]), el("div", regions.join("　")));
    if (design.match) panel.append(el("div", "尽量接近 · "+design.match));
    if (design.free) panel.append(el("div", "可自由设计 · "+design.free));
    if (design.locked.length) panel.append(el("div", "几何锁 · "+design.locked.join("、")));
  }
  const review = geometry.observation;
  if (review) {
    const status = {missing:"本轮还没有复拍报告", invalid:"无法读取本轮复拍报告",
      stale:"复拍输入与当前文件不符，请重新观察", current:"已载入 "+(review.cameras?.length || 0)+" 个复拍机位，造型待复核"};
    panel.append(el("p", status[review.status]));
  }
  const number = n => n.toLocaleString("zh-CN");
  const pair = key => number(geometry.before[key]) + " → " + number(geometry.after[key]);
  const delta = geometry.after.triangles - geometry.before.triangles;
  panel.append(el("strong", "整头三角面　" + pair("triangles") + "（" + (delta > 0 ? "+" : "") + number(delta) + "）"),
    el("p", "变化件三角面　" + pair("changed_triangles") + " · 可含连片的脸或饰品"),
    el("p", "零件　" + pair("parts") + " · 按名称、顶点、索引及变换核对，材质和造型请看静态对照。"));
  for (const [key, label] of Object.entries({removed:"移除", modified:"同名变化", added:"新增", kept:"几何保留"})) {
    const names = geometry[key];
    if (!names.length) continue;
    const detail = el("details", "");
    const totals = [geometry.before, geometry.after].map(side =>
      number(names.reduce((sum, name) => sum + (side.by_part[name] || 0), 0)));
    const count = key === "modified" ? totals.join(" → ") : totals[key === "removed" ? 0 : 1];
    detail.append(el("summary", label + " · " + names.length + " 件 · " + count + " 面"));
    for (const name of names) {
      const values = [geometry.before, geometry.after].map(side => side.by_part[name]).filter(Boolean).map(number);
      detail.append(el("div", name + "　" + (key === "modified" ? values.join(" → ") : values[0])));
    }
    panel.append(detail);
  }
}

function confirmDecision(data, addition, proceed) {
  const modal = ui("Confirm"), list = ui("ConfirmList");
  ui("ConfirmTitle").textContent = addition ? "确认下一轮补充范围" : "接回前核对";
  ui("ConfirmGoal").textContent = data.task.goal;
  ui("ConfirmKeep").textContent = "必须保留 · " + data.task.preserve;
  list.replaceChildren();
  if (addition) {
    list.append(el("p", "当前预期 · " + scopeText(data.task.expected)),
      el("strong", "追加 · " + scopeText(addition.add)), el("div", "原因 · " + addition.reason));
    ui("ConfirmNote").textContent = "保留原有范围和可编辑文件，记录本轮追加内容。旧报告将失效。";
  } else {
    renderSummary(list, data, true);
    showHandoff(list, data, stages);
    if (data.task.scope_history?.length) {
      const history = historyPanel(data.task);
      history.open = true;
      list.append(history);
    }
    if (data.hair || data.face) {
      const report = el("div", "");
      headReport(report, data.face || data.hair, data.task.hair_rebuild?.design);
      list.append(report);
    }
    const reminder = data.task.reduction ? "实际 " + data.task.reduction.after.toLocaleString() + " 面。采用后请重新导出，复做受影响的 UV、贴图并检查后续绑定。"
      : data.face ? "仅接回静态整头。变化件会清除旧分组和偏移，需再分组导出，并复查后续 UV、贴图和绑定。"
      : data.hair ? "确认脸、五官和饰品完整。移除和同名变化件将清除旧分组及偏移，需复核分组并重新导出。"
      : data.task.repair ? "将一并接回手调组装和本次物理修复。"
      : data.attachment_options ? "将接回手调组装版，不包含另建的物理修复。" : "请确认已验收并核对保护要求。";
    ui("ConfirmNote").textContent = reminder + "系统将先保存当前阶段，再接回 " +
      data.changed.length + " 个工作文件及对应登记副本。正式发布包保持原样。";
  }
  ui("Proceed").textContent = addition ? "确认追加并继续" : "确认接回";
  ui("Proceed").onclick = () => { modal.close(); proceed(); };
  ui("Cancel").onclick = () => modal.close();
  modal.showModal();
  modal.querySelector("section").scrollTop = 0;
}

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
  renderSummary(ui("Summary"), data);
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
    link.href = data.viewer + "&compare=" + key;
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
  let session, current, tasks, textureDetail;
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
      button.append(el("strong", task.goal), el("small", stageName(task) + " · 基线 rev " + task.base_revision +
        " · 第 " + (task.feedback.length + 1) + " 轮 · " + task.workspace.slice(0, 8)));
      button.setAttribute("aria-current", task.workspace === current?.task.workspace);
      button.title = task.goal + " · " + task.workspace;
      button.onclick = () => run("inspect", { workspace: task.workspace });
      list.append(button);
    }
    for (const task of tasks.filter(t => t.saved_reduction)) {
      const {role, after} = task.reduction;
      const link = el("a", task.reduction.group + " · " + after.toLocaleString() + " 面 · " + (role === "head" ? "整头" : "身体") + " GLB ↓");
      link.href = "/api/projects/" + encodeURIComponent(task.project) + "/files/.rework/" + task.workspace + "/" + task.saved_reduction.key + "/" + role + ".glb";
      link.download = "reduced-" + task.workspace.slice(0, 8) + ".glb";
      list.append(el("p", "留存减面候选"), link);
    }
    const saved = tasks.flatMap(task => (task.saved_face || task.saved_hair || []).map(entry => ({task, entry})))
      .sort((a, b) => b.entry.saved_at.localeCompare(a.entry.saved_at));
    if (saved.length) {
      list.append(el("p", "留存头部候选 · " + saved.length));
      for (const {task, entry} of saved) {
        const item = el("div", "");
        item.append(el("strong", task.goal), el("small", entry.saved_at.slice(0, 19).replace("T", " ") + " · " + entry.key.slice(0, 6)), el("br", ""));
        for (const file of entry.blend ? ["head.glb", task.face_topology ? "face.blend" : "hair.blend"] : ["head.glb"]) {
          const link = el("a", file === "head.glb" ? "整头 GLB ↓" : "编辑稿 ↓");
          link.href = "/api/projects/" + encodeURIComponent(task.project) + "/files/.rework/" + task.workspace + "/" + entry.key + "/" + file;
          link.download = (task.face_topology ? "face-" : "hair-") + entry.key.slice(0, 8) + "." + file.split(".")[1];
          item.append(link);
        }
        list.append(item);
      }
    }
    const closed = tasks.filter(t => t.status !== "open");
    if (closed.length) {
      const details = el("details", "");
      details.append(el("summary", "已结束 · " + closed.length));
      for (const task of closed) {
        details.append(el("p", (task.status === "accepted" ? "已接受 · rev " + task.revision : "已放弃") +
          " · " + task.goal + " · " + task.workspace.slice(0, 8)));
        if (task.scope_history?.length) details.append(historyPanel(task));
      }
      list.append(details);
    }
  }

  const placeholder = ui("Goal").placeholder;
  function form(choices) {
    resetReview("workspace", ui("Stage").value);
    ui("FaceForm").hidden = ui("HairForm").hidden = ui("HairIntent").hidden = true;
    ui("Generic").hidden = ui("StageRow").hidden = false;
    ui("Goal").placeholder = placeholder;
    ui("RigLimitRow").hidden = ui("Stage").value !== "rig";
    ui("RigLimit").value = document.getElementById("rigArtExtraLimit").value ?? "2";
    textureDetail = undefined;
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
    workspaceReport(data);
    resetReview("workspace");
    if (data.task.workspace !== current?.task.workspace) {
      ui("Details").open = false;
      ui("Blend").checked = false;
      ui("Feedback").value = "";
    }
    if (data.token !== current?.token) prepareScope(data);
    else if (data.review_digest !== current?.review_digest) prepareSuggestions(data);
    ui("History").replaceChildren(historyPanel(data.task));
    showHandoff(ui("History"), data, stages);
    current = data;
    const task = data.task;
    tasks = [task, ...tasks.filter(t => t.workspace !== task.workspace)];
    ui("Form").hidden = true;
    ui("Review").hidden = false;
    ui("Name").textContent = task.goal;
    ui("NextLimitRow").hidden = task.stage !== "rig" || !!task.avatar;
    ui("NextLimit").value = task.review?.rigArt?.extraLimit ?? document.getElementById("rigArtExtraLimit").value ?? 2;
    ui("Base").textContent = stageName(task) + " · 基线 rev " + task.base_revision +
      " · 第 " + (task.feedback.length + 1) + " 轮 · " + task.workspace.slice(0, 8);
    ui("Keep").textContent = "必须保留 · " + task.preserve +
      (task.feedback.length ? "\n本轮补充 · " + task.feedback.at(-1) : "");
    ui("Issues").replaceChildren(...data.problems.map(p => el("div", p)));
    repairOptions(ui("Repair"), data.attachment_options, selection => run("repair", {...selected(), ...selection}));
    if (task.repair) ui("Base").textContent += " · 对照手调快照 " + task.repair.source.slice(0, 8);
    ui("Changes").replaceChildren();
    for (const path of task.paths) {
      const line = el("div", path);
      const changed = data.changed.includes(path);
      line.append(el("span", changed ? "内容变化" : "未变化", changed ? "rw-edited" : ""));
      ui("Changes").append(line);
    }
    const copies = Object.keys(data.mirrors);
    ui("Sync").textContent = copies.length ? "接受时同步登记副本 · " + copies.join("、") : "只接回已变化的选定文件。";
    renderTrial(ui("FaceTrial"), task.expression_reduction);
    headReport(ui("HairReport"), data.face || data.hair, task.hair_rebuild?.design);
    reductionReport(ui("HairReport"), task.reduction);
    for (const field of [ui("Copy"), ui("Details"), ui("Continue"), ui("Feedback").parentElement]) {
      field.hidden = !!(task.reduction || task.avatar);
    }
    ui("Amend").hidden = !!(task.hair_rebuild || task.face_topology || task.reduction || task.avatar);
    ui("Accept").hidden = !!task.avatar;
    ui("SaveHair").hidden = !(task.hair_rebuild || task.face_topology || task.reduction);
    ui("SaveHair").disabled = !data.can_accept || !!task.saved_reduction;
    ui("Accept").textContent = task.hair_rebuild || task.face_topology || task.reduction ? "采用并检查分组" : "接受修改";
    ui("Discard").textContent = task.hair_rebuild || task.face_topology || task.reduction ? "沿用原件" : "放弃返工";
    if (task.hair_rebuild || task.face_topology) ui("Sync").textContent = "仅保存候选会留存当前副本，可继续调整。采用后需复核分组并重新导出。";
    if (task.reduction) ui("Sync").textContent = "请对照轮廓、线框和接缝。采用后保留分组与偏移，需重新导出并更新受影响的 UV 和贴图。";
    if (task.expression_reduction) {
      ui("Amend").hidden = ui("Continue").hidden = ui("Feedback").parentElement.hidden = true;
      if (data.review_refreshed) ui("Sync").textContent = "设定有变，已保留试减稿并更新验收编号。请按新目标复验。";
      ui("Accept").textContent = "采用面部减面版";
      ui("Discard").textContent = "沿用未减版";
    }
    if (task.avatar) {
      ui("Sync").textContent = "整身试减候选仅供对照。重新优化请回第七页，放弃后请刷新候选清单。";
      ui("Discard").textContent = "放弃试减候选";
    }
    ui("Static").hidden = !data.static_comparison;
    if (data.static_comparison) ui("Static").href = data.static_comparison.url;
    else ui("Static").removeAttribute("href");
    ui("View").hidden = !data.preview;
    ui("View").textContent = task.repair ? "修复前后同帧对照 ↗" : "打开只读验收 ↗";
    if (data.preview) ui("View").href = data.viewer + (task.repair ? "&compare=reversal" : "");
    ui("Blend").parentElement.hidden = !task.paths.some(p => p.endsWith(".blend"));
    ui("DiffActions").hidden = !task.paths.some(p => p.endsWith(".blend") || p === pair[1]);
    ui("Diff").disabled = !!data.problems.length;
    ui("DiffHint").textContent = reviewHint(data) || (data.diff ? "已比较 · 未见范围外变化" : "");
    ui("DiffHint").classList.toggle("rd-alert", !!data.diff?.review?.discrepancies ||
      !!data.diff?.counts.unexpected || !!data.diff?.binding_counts.unexpected);
    ui("Text").textContent = data.agent_instruction;
    ui("Accept").disabled = !data.can_accept;
    if (task.avatar) message("核对母版和候选的变化，已完成的同版比较可以直接查看。");
    else if ((task.hair_rebuild || task.face_topology) && !data.changed.length) message("复制任务包交给 Agent，完成后点「刷新检查」。");
    else message("接受前请核对变化范围，并通过只读验收逐项复查实际效果。");
  }

  async function run(action, args = {}, autoOpen = false, openReport = false) {
    if (ui("Controls").disabled) return;
    ui("Controls").disabled = ui("Close").disabled = true;
    message(action === "diff" ? "正在比较模型，请稍候…" : "正在检查工作文件…");
    try {
      const data = await request(session, action, args);
      if (action === "list") {
        tasks = data.tasks;
        const open = autoOpen && tasks.find(t => t.status === "open" &&
          (autoOpen === true ? !t.avatar : t.workspace === autoOpen));
        if (open) review(await request(session, "inspect", { workspace: open.workspace }));
        else {
          form(data.choices);
          if (typeof autoOpen === "string") message("这份工作区已结束或不存在，请查看左侧记录。", true);
        }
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
        if (action === "save-face" || action === "save-hair" || action === "save-reduction") message("已独立留存，可在左侧下载。项目和工作副本不变。");
        if (action === "repair") message("修复副本已创建。复制任务包交给 Agent，修好后刷新检查。");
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
  const openWorkspace = workspace => openForm(null, workspace);
  const reduceExpressions = setupExpressionReduction(getProject, request, openWorkspace);
  setupReduction(getProject, request, workspace => openForm(null, workspace));
  ui("Open").onclick = () => openForm();
  document.addEventListener("face-topology", event => openForm({...event.detail, face:true, path:hairHead}));
  document.addEventListener("hair-rebuild", event => openForm({...event.detail, hair:true, path:hairHead}));
  for (const key of Object.keys(zones)) {
    for (const [value,name] of Object.entries(forms)) zoneField(key).add(new Option(name,value));
  }
  ui("HairMethod").onchange = () => {
    const method = ui("HairMethod").value;
    ui("HairZones").hidden = method !== "hybrid";
    ui("HairHint").textContent = hairMethods[method][1];
  };
  ui("HairMode").onchange = () => {
    const goal = ui("Goal");
    if (!goal.value || goal.value === hairGoal) goal.value = ui("HairMode").value === "whole" ? hairGoal : "";
  };
  document.addEventListener("texture-polish", event => openForm(event.detail));
  const checked = id => [...ui(id).querySelectorAll(":checked")].map(box => box.value);
  function faceForm(plan, selected) {
    ui("Generic").hidden = ui("StageRow").hidden = true;
    const form = ui("FaceForm"), parts = ui("FaceParts"), filter = ui("FaceFilter");
    form.hidden = false;
    form.dataset.sha256 = plan.sha256;
    parts.replaceChildren();
    filter.value = "";
    for (const box of ui("FaceRegions").querySelectorAll("input")) box.checked = true;
    const boxes = [];
    for (const [name, n] of Object.entries(plan.parts).sort(([a],[b]) => a.localeCompare(b))) {
      const row = el("label", ""), box = el("input", "");
      box.type = "checkbox";
      box.value = name;
      row.append(box, el("span", name), el("small", n.toLocaleString() + " 面"));
      parts.append(row);
      boxes.push(box);
    }
    const update = () => {
      const n = checked("FaceParts").length;
      ui("FaceCount").textContent = "可编辑零件 · " + n + " / " + boxes.length;
      ui("Create").disabled = !n || !checked("FaceRegions").length;
    };
    filter.oninput = () => {
      for (const box of boxes) box.parentElement.hidden = !box.value.toLowerCase().includes(filter.value.trim().toLowerCase());
    };
    form.onchange = update;
    ui("FacePick").disabled = !boxes.some(box => selected.includes(box.value));
    ui("FacePick").onclick = () => {
      filter.value = "";
      filter.oninput();
      for (const box of boxes) box.checked = selected.includes(box.value);
      update();
    };
    ui("FaceClear").onclick = () => {
      for (const box of boxes) box.checked = false;
      update();
    };
    ui("Goal").value = "按所选区域重排环线，为表情变形留出空间，逐区对照原貌。";
    ui("Preserve").value = "保持神态、眼线走势、闭唇弧线、鼻尖与下巴轮廓，保护头发和饰品。";
    update();
    message("可先在 3D 视窗选件，再用「沿用视窗选件」带入。");
  }

  async function openForm(hint, workspace) {
    session = getProject();
    if (!session.id) return;
    ui("Project").textContent = session.id + " · rev " + session.revision;
    ui("Stage").value = hint?.hair || hint?.face ? "groups" : hint ? "proportion" : stages[session.tab] ? session.tab : "rig";
    ui("Goal").value = ui("Preserve").value = ui("Feedback").value = "";
    ui("Form").hidden = ui("Review").hidden = true;
    ui("Tasks").replaceChildren();
    current = null;
    dialog.showModal();
    await run("list", { stage: ui("Stage").value }, workspace || !hint);
    if (!hint || ui("Form").hidden) return;
    const boxes = [...ui("Files").querySelectorAll("input[type=checkbox]")];
    const paths = hint.mode ? assemblyFiles : [hint.path];
    const valid = hint.project === session.id && hint.revision === session.revision &&
      (!hint.mode || Object.hasOwn(detailGoals, hint.mode)) && paths.every(path => boxes.some(box => box.value === path));
    for (const box of boxes) box.checked = valid && paths.includes(box.value);
    if (!valid) {
      ui("Create").disabled = true;
      message("项目版本已变或缺少可返工的文件，请更新进度后重新检查。", true);
      return;
    }
    if (hint.face || hint.hair) resetReview("workspace", hint.face ? "face_topology" : "hair_rebuild");
    if (hint.face) {
      ui("Controls").disabled = ui("Close").disabled = ui("Create").disabled = true;
      try {
        faceForm(await request(session, "face-plan", {}), hint.parts);
      } catch (err) {
        message(err.message, true);
      } finally {
        ui("Controls").disabled = ui("Close").disabled = false;
      }
      return;
    }
    if (hint.hair) {
      ui("Generic").hidden = ui("StageRow").hidden = true;
      ui("HairForm").hidden = ui("HairIntent").hidden = false;
      ui("HairMethod").value = "hybrid";
      ui("HairMethod").onchange();
      for (const [key,value] of Object.entries({front:"lock",crown:"sheet",back:"sheet",braid:"auto"})) {
        zoneField(key).value = value;
      }
      ui("HairMatch").value = "发际线、眉眼留白、分缝和主要轮廓";
      ui("HairFree").value = ui("HairLocked").value = "";
      ui("HairMode").value = "whole";
      ui("Goal").placeholder = "例如，仅重建耳前鬓发，保留原有分叉和眉眼留白";
      ui("Goal").value = hairGoal;
      ui("Preserve").value = "保留脸、五官、饰品、未选区域和既有修复，维持原有坐标和比例。";
      message("无需再次拆件或付费。完成后可先对照，再决定是否采用。");
      return;
    }
    if (hint.mode) {
      textureDetail = hint.mode;
      ui("Goal").value = detailGoals[textureDetail];
      ui("Preserve").value = detailPreserve;
      message("任务包会附上" + (textureDetail === "hair" ? "发丝" : "服饰") +
        "精修方法，仅使用宿主内置生图。重新组装源贴图可能覆盖精修。");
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
  ui("Stage").onchange = () => {
    if (textureDetail) {
      if (ui("Goal").value === detailGoals[textureDetail]) ui("Goal").value = "";
      if (ui("Preserve").value === detailPreserve) ui("Preserve").value = "";
    }
    textureDetail = undefined;
    ui("Create").disabled = true;
    return run("list", { stage: ui("Stage").value });
  };
  ui("Create").onclick = () => run("create", {
    ...reviewOptions("workspace"),
    rig_art_extra_limit: ui("Stage").value === "rig" ? ui("RigLimit").valueAsNumber : undefined,
    stage: ui("Stage").value, goal: ui("Goal").value, preserve: ui("Preserve").value,
    face_topology: ui("FaceForm").hidden ? undefined : {
      sha256: ui("FaceForm").dataset.sha256, regions: checked("FaceRegions"), parts: checked("FaceParts"),
    },
    hair_design: ui("HairForm").hidden ? undefined : hairPlan(),
    hair_rebuild: ui("HairForm").hidden ? undefined : ui("HairMode").value,
    texture_detail: textureDetail, expected: readScope("Expected"),
    paths: [...ui("Files").querySelectorAll(":checked")].map(node => node.value),
  });
  const selected = () => ({ workspace: current.task.workspace, token: current.token });
  ui("Back").onclick = () => ui("DiffDialog").close();
  ui("Diff").onclick = () => {
    const blend = ui("Blend").checked;
    const cached = current.diff && (!blend || current.diff.sources.every(s => s.groups.length));
    run(cached ? "inspect" : "diff", { ...selected(), blend }, false, true);
  };
  ui("SaveHair").onclick = () => run(current.task.reduction ? "save-reduction" : current.task.face_topology ? "save-face" : "save-hair", selected());
  ui("Refresh").onclick = () => run("inspect", selected());
  ui("Continue").onclick = () => {
    const args = { ...selected(), feedback: ui("Feedback").value.trim() };
    if (current.task.stage === "rig") args.rig_art_extra_limit = ui("NextLimit").valueAsNumber;
    const add = readScope("Add"), reason = ui("Reason").value.trim();
    if (!reason && !Object.keys(add).length) return run("continue", args);
    if (!reason || !Object.keys(add).length || Object.values(add).flat().includes("*")) {
      ui("Amend").open = true;
      return message("请填写补充原因和对象全名，不可追加整类。", true);
    }
    args.feedback ||= reason;
    confirmDecision(current, { add, reason }, () =>
      run("continue", { ...args, scope_change: { add, reason, confirmed: true } }));
  };
  ui("Accept").onclick = () => {
    const args = { ...selected(), review_digest: current.review_digest ?? null };
    confirmDecision(current, null, () => run("accept", args));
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
  return {openWorkspace, reduceExpressions};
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
    let target, attachmentNames, faceTrial, prior;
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
      faceTrial = data.task.expression_reduction;
      prior = data.previous;
      if (!data.preview || data.preview !== params.get("sha")) throw new Error("副本已变化，请刷新检查后重新打开。");
      const parts = data.task.repair?.parts || data.attachment_options?.parts;
      attachmentNames = parts?.flatMap(p => p.chains.map(c => c.name));
      const name = params.get("part");
      if (name) {
        const source = data.diff?.sources.find(s => s.path === pair[1]);
        const change = source?.groups.find(g => g.key === "skin")?.changes.find(c => c.name === name);
        const shot = change?.changed_rows > 0 && weightShots(change.bones).find(s => s.mode === params.get("compare"));
        if (!shot) throw new Error("定位依据已失效，请重新比较模型后打开。");
        target = { name, ...shot };
      }
      const folder = prefix + ".rework/" + workspace + "/";
      files.push((data.task.repair ? folder + "baseline/" : prefix) + pair[1], folder + "files/" + pair[1]);
      if (data.task.avatar) {
        labels.push("母版");
        if (prior) {
          files.splice(1, 0, prefix + ".rework/" + prior.workspace + "/files/" + pair[1]);
          labels.push("前稿 · " + prior.actual.toLocaleString());
        }
        labels.push("本稿 · " + data.task.avatar.actual.toLocaleString());
      }
      else if (faceTrial) labels.push("未减版", "面部试减版");
      else if (data.task.repair) labels.push("手调组装", "物理修复");
      else labels.push("项目原件", "返工副本");
    }
    const links = await Promise.all(files.map(async (url, index) => {
      const expected = prior && index === 1 ? prior.sha : params.get(index === files.length - 1 ? "sha" : "original");
      const blob = await checkedPreview(url, expected);
      return { url: URL.createObjectURL(blob), sha: expected, label: labels[index], attachmentNames, poseSession:session };
    }));
    const title = el("strong", "只读验收 · " + session.id + " · " + workspace.slice(0, 8));
    const hash = el("small", "");
    const buttons = labels.map(text => el("button", text, "ghost-btn"));
    const tabs = ["动作与物理", "表情与眼神"].map(text => el("button", text, "ghost-btn"));
    const compare = el("button", "同帧对照", "secondary-btn");
    bar.replaceChildren(title, hash, ...buttons, ...tabs, compare);
    compare.disabled = files.length < 2;
    let views = links;
    if (prior) {
      const baseline = el("select", "");
      baseline.setAttribute("aria-label", "同帧对照版本");
      baseline.add(new Option("母版与本稿", "0,2"));
      baseline.add(new Option("前稿与本稿", "1,2"));
      baseline.add(new Option("母版与前稿", "0,1"));
      bar.insertBefore(baseline, compare);
      baseline.onchange = () => {
        views = baseline.value.split(",").map(i => links[i]);
        if (active) active.reference = views[1] === links[selected] ? views[0] : selected ? links[0] : null;
      };
      views = [links[0],links[2]];
    }
    compare.onclick = () => controller.compare(views, params.get("compare") || (attachmentNames?.length ? "reversal" : null), session.id, target);
    const mark = (group, index) => group.forEach((btn, i) => btn.setAttribute("aria-pressed", i === index));
    let active, selected;
    async function load(index) {
      mark(buttons, index);
      selected = index;
      active = { ...session, id: session.id + " · " + buttons[index].textContent,
        reference: !trial && index ? (views[1] === links[index] ? views[0] : links[0]) : null,
        faceTrial: index === 1 ? faceTrial : null };
      setSource(active);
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
