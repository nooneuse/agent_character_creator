// SPDX-License-Identifier: Apache-2.0
import { setupNotebook } from "./notebook.js";

const stages = {
  refs: "参考图", candidates: "选模", groups: "分件分组", proportion: "贴图与比例",
  rig: "绑骨物理", expressions: "表情制作", vrm: "验收发布",
};
const scopes = {
  refs: "参考图、审校记录、特征档案与视图配置",
  candidates: "候选文件与已选方案",
  groups: "分件、分组配置与分类场景",
  proportion: "UV、贴图、组装场景与比例配置",
  vrm: "正式发布文件、缩略图、发布清单与元信息",
};
const ui = name => document.getElementById("hist" + name);
const size = bytes => bytes < 1024 ? bytes + " B" :
  bytes < 1048576 ? (bytes / 1024).toFixed(1) + " KB" : (bytes / 1048576).toFixed(1) + " MB";
const label = item => item.before ?
  (item.before === "operation:rework" ? "返工前保护 #" :
    item.before.startsWith("operation:") ? "覆盖前保护 #" : "恢复前自动保存 #") + item.sequence : "定稿 v" + item.version;

function element(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text;
  return node;
}

export function setupHistory(getProject) {
  const dialog = document.getElementById("historyDialog");
  const message = ui("Message"), controls = ui("Controls");
  let session, stage, selected, token;
  setupNotebook(getProject, stages, () => ({ ...session, stage }));
  function notify(text, error = false) {
    message.textContent = text;
    message.classList.toggle("error", error);
  }

  function display(data) {
    const history = data.records.filter(r => r.stage === stage);
    ui("Count").textContent = history.length + " 条";
    ui("Size").textContent = size(data.records.reduce((n, r) => n + r.added_bytes, 0));
    for (const tab of ui("Stages").children) {
      tab.setAttribute("aria-pressed", tab.value === stage);
      const count = data.records.filter(r => r.stage === tab.value && !r.before).length;
      tab.lastChild.textContent = count ? "v" + count : "—";
    }
    const list = ui("List");
    list.replaceChildren();
    if (!history.length) list.append(element("p", "本阶段还没有定稿。可在右侧保存第一个版本。"));
    for (const item of history) {
      const entry = element("button", "");
      entry.className = "hist-entry";
      entry.setAttribute("aria-pressed", item.id === selected?.id);
      const same = data.matching.includes(item.id);
      entry.append(element("strong", label(item)), element("small", (same ? "与当前一致 · " : "") + "rev " + item.revision),
        element("span", item.note || stages[item.stage]),
        element("small", new Date(item.created_at).toLocaleString("zh-CN") + " · " + item.count + " 个文件"));
      entry.onclick = () => request("compare", item);
      list.append(entry);
    }

    ui("Scope").textContent = scopes[stage] ||
      "第 5、6 阶段共用骨架、表情场景和预览文件，恢复会同时影响两阶段。第 7 阶段发布包保持不变。";
    ui("Heading").textContent = stages[stage] + " · " + (selected ? label(selected) : "当前工作");
    ui("SavePanel").hidden = !!selected;
    ui("Compare").hidden = ui("Back").hidden = !selected;
    ui("Files").open = false;
    ui("Summary").textContent = (selected ? "版本文件" : "将要保存") + " · " + data.files.length +
      " 个文件 · " + size(data.bytes);
    ui("Names").replaceChildren(...data.files.map(path => element("div", path)));
    ui("Confirm").hidden = true;
    ui("Restore").hidden = false;
    if (!selected) return;

    ui("Static").hidden = !data.static_comparison;
    if (data.static_comparison) ui("Static").href = data.static_comparison.url;
    else ui("Static").removeAttribute("href");
    ui("StaticWarning").textContent = data.static_comparison?.warning || "";
    ui("StaticWarning").hidden = !data.static_comparison?.warning;
    ui("NoteView").textContent = selected.note;
    const diff = ui("Diff");
    const changed = data.changes.length || data.config_changed || data.assets_changed;
    diff.replaceChildren(element("strong", changed ? "恢复后将发生以下变化" : "与当前工作一致，无需恢复"));
    ui("Protection").hidden = !changed;
    if (data.config_changed) diff.append(element("div", "更新阶段配置"));
    if (data.assets_changed) diff.append(element("div", "更新本阶段的资产登记"));
    for (const file of data.changes) {
      const row = element("div", file.path);
      const action = { add: "补回", remove: "移出", replace: "替换" }[file.action];
      row.prepend(element("b", action));
      row.dataset.action = file.action;
      diff.append(row);
    }
  }

  async function request(action, item = null, nextStage = stage) {
    if (controls.disabled) return;
    if (getProject().id !== session.id || getProject().revision !== session.revision) {
      notify("项目已变化，请重新打开定稿与历史。", true);
      return;
    }
    const project = session;
    controls.disabled = ui("Close").disabled = true;
    notify({ save: "正在校验文件并保存定稿…", compare: "正在核对历史内容和当前文件…",
      restore: "正在自动保存并恢复，请勿关闭页面…", list: "正在读取项目历史…" }[action]);
    try {
      const response = await fetch("/api/projects/" + encodeURIComponent(project.id) + "/history", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, stage: nextStage, expected_revision: project.revision,
          snapshot: item?.id, token, note: ui("Note").value }),
      });
      const data = await response.json();
      if (!response.ok) throw Error(data.error || "版本操作失败，请刷新后重试。");
      if (action === "restore") {
        const url = new URL(location.href);
        url.searchParams.set("project", project.id);
        url.searchParams.set("tab", stage);
        const receipt = { id: project.id, revision: data.revision, backup: data.backup.sequence };
        try { sessionStorage.setItem("stageRestore", JSON.stringify(receipt)); } catch { /* Optional toast. */ }
        location.replace(url.href);
        return;
      }
      if (stage !== nextStage || data.saved) ui("Note").value = "";
      stage = nextStage;
      selected = item ? data.records.find(r => r.id === item.id) : null;
      token = data.token;
      display(data);
      notify(data.saved ? "已保存 " + label(data.saved) + " · 本次新增 " + size(data.saved.added_bytes) : "");
    } catch (error) {
      if (action === "restore") {
        ui("Confirm").hidden = true;
        ui("Restore").hidden = true;
      }
      notify(error.message, true);
    } finally {
      controls.disabled = ui("Close").disabled = false;
    }
  }

  Object.entries(stages).forEach(([key, name], i) => {
    const tab = element("button", (i + 1) + " " + name);
    tab.value = key;
    tab.append(element("small", ""));
    tab.onclick = () => request("list", null, key);
    ui("Stages").append(tab);
  });
  function open(snapshot = null) {
    session = getProject();
    if (!session.id || !session.revision) return;
    ui("Project").textContent = session.id + " · rev " + session.revision;
    ui("Note").value = "";
    stage = snapshot?.stage || session.tab;
    selected = token = null;
    ui("List").replaceChildren();
    ui("Heading").textContent = stages[stage];
    ui("Scope").textContent = ui("Summary").textContent = ui("Count").textContent = ui("Size").textContent = "";
    ui("Names").replaceChildren();
    ui("Files").open = false;
    ui("Compare").hidden = ui("Back").hidden = true;
    ui("SavePanel").hidden = false;
    dialog.showModal();
    request(snapshot ? "compare" : "list", snapshot);
  }
  ui("Open").onclick = () => open();
  dialog.oncancel = event => { if (controls.disabled) event.preventDefault(); };
  ui("Close").onclick = () => dialog.close();
  ui("Save").onclick = () => request("save");
  ui("Back").onclick = () => request("list");
  ui("Restore").onclick = () => { ui("Confirm").hidden = false; ui("Restore").hidden = true; };
  ui("Cancel").onclick = () => { ui("Confirm").hidden = true; ui("Restore").hidden = false; };
  ui("Apply").onclick = () => request("restore", selected);
  return open;
}
