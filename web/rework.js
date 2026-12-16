// SPDX-License-Identifier: Apache-2.0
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
    ui("View").hidden = !data.preview;
    if (data.preview) {
      const params = new URLSearchParams({ project: session.id, rework: task.workspace, revision: session.revision,
        sha: data.preview, original: data.original, tab: task.stage });
      ui("View").href = "/?" + params;
    }
    ui("Text").textContent = data.agent_instruction;
    ui("Accept").disabled = !data.can_accept;
    message("接受前请逐项验收保护要求。系统核对文件范围与内容摘要，无法判断模型内部细节。");
  }

  async function run(action, args = {}, autoOpen = false) {
    if (ui("Controls").disabled) return;
    ui("Controls").disabled = ui("Close").disabled = true;
    message("正在检查工作文件…");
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
        if (action === "continue") {
          ui("Feedback").value = "";
          message("已补充要求，复制最新任务包即可在同一副本上继续。");
        }
      }
      renderList();
      ui("Main").scrollTop = 0;
    } catch (err) {
      ui("Accept").disabled = true;
      message(err.message, true);
    } finally {
      ui("Controls").disabled = ui("Close").disabled = false;
    }
  }

  for (const [stage, title] of Object.entries(stages)) ui("Stage").add(new Option(title, stage));
  ui("Open").onclick = () => {
    session = getProject();
    if (!session.id) return;
    ui("Project").textContent = session.id + " · rev " + session.revision;
    ui("Stage").value = stages[session.tab] ? session.tab : "rig";
    ui("Goal").value = ui("Preserve").value = ui("Feedback").value = "";
    ui("Form").hidden = ui("Review").hidden = true;
    ui("Tasks").replaceChildren();
    current = null;
    dialog.showModal();
    run("list", { stage: ui("Stage").value }, true);
  };
  dialog.oncancel = event => { if (ui("Controls").disabled) event.preventDefault(); };
  ui("Close").onclick = () => dialog.close();
  ui("New").onclick = () => {
    ui("Goal").value = ui("Preserve").value = "";
    run("list", { stage: ui("Stage").value });
  };
  ui("Stage").onchange = () => run("list", { stage: ui("Stage").value });
  ui("Create").onclick = () => run("create", {
    stage: ui("Stage").value, goal: ui("Goal").value, preserve: ui("Preserve").value,
    paths: [...ui("Files").querySelectorAll(":checked")].map(node => node.value),
  });
  const selected = () => ({ workspace: current.task.workspace, token: current.token });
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
  const workspace = params.get("rework");
  const mode = params.get("tab") === "expressions" ? "expressions" : "rig";
  setTab(mode, false);
  try {
    const data = await request(session, "inspect", { workspace });
    if (!data.preview || data.preview !== params.get("sha")) throw new Error("副本已变化，请刷新检查后重新打开。");
    const prefix = "/api/projects/" + encodeURIComponent(session.id) + "/files/";
    const files = [prefix + pair[1], prefix + ".rework/" + workspace + "/files/" + pair[1]];
    const links = await Promise.all(files.map(async (url, index) => {
      const response = await fetch(url, { cache: "no-store" });
      if (!response.ok) throw new Error("无法读取验收文件");
      const blob = await response.blob();
      const digest = await crypto.subtle.digest("SHA-256", await blob.arrayBuffer());
      const sha = [...new Uint8Array(digest)].map(n => n.toString(16).padStart(2, "0")).join("");
      if (sha !== params.get(index ? "sha" : "original")) throw new Error("验收文件已变化，请刷新检查后重新打开。");
      return { url: URL.createObjectURL(blob), sha };
    }));
    const title = el("strong", "只读验收 · " + session.id + " · " + workspace.slice(0, 8));
    const hash = el("small", "");
    const buttons = ["项目原件", "返工副本"].map(text => el("button", text, "ghost-btn"));
    const tabs = ["动作与物理", "表情与眼神"].map(text => el("button", text, "ghost-btn"));
    bar.replaceChildren(title, hash, ...buttons, ...tabs);
    const mark = (group, index) => group.forEach((btn, i) => btn.setAttribute("aria-pressed", i === index));
    async function load(index) {
      mark(buttons, index);
      setSource({ ...session, id: session.id + " · " + buttons[index].textContent });
      buttons.forEach(btn => { btn.disabled = true; });
      hash.textContent = "SHA-256 " + links[index].sha.slice(0, 12);
      await controller.loadProjectData({ files: { vrm_preview: links[index].url } }, true);
      buttons.forEach(btn => { btn.disabled = false; });
    }
    buttons.forEach((btn, i) => { btn.onclick = () => load(i); });
    tabs.forEach((btn, i) => { btn.onclick = () => { mark(tabs, i); setTab(i ? "expressions" : "rig", false); }; });
    mark(tabs, mode === "rig" ? 0 : 1);
    await load(1);
  } catch (err) {
    bar.textContent = "只读验收 · " + err.message;
    document.getElementById("vrmLoadingBanner").textContent = err.message;
  }
}
