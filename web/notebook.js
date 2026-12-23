// SPDX-License-Identifier: Apache-2.0
const ui = name => document.getElementById("nb" + name);
const labels = { goal: "外观目标", check: "复查点", method: "曾用做法", evidence: "证据线索" };

function el(tag, text) {
  const item = document.createElement(tag);
  item.textContent = text;
  return item;
}

function details(note) {
  const rows = el("dl", "");
  rows.className = "notebook-fields";
  for (const [key, title] of Object.entries(labels)) {
    if (note[key]) rows.append(el("dt", title), el("dd", note[key]));
  }
  return rows;
}

function destinations(targets, stages) {
  return "交给 " + targets.map(key => stages[key] || "验收发布").join("、");
}

export function showHandoff(parent, data, stages) {
  if (data.stale_handoff) {
    parent.append(el("p", "交接草稿与本轮副本不符。接回时仅记录原目标，可请 Agent 更新草稿。"));
  } else if (data.handoff) {
    const note = data.handoff;
    const box = el("details", "");
    box.append(el("summary", "接回时写入制作记录 · " + note.subject), details(note),
      el("small", destinations(note.targets, stages)));
    parent.append(box);
  }
}

export function setupNotebook(getProject, stages, context) {
  const dialog = ui("Dialog"), filter = ui("Filter"), form = ui("Form"), source = ui("Stage");
  let session, defaults, entries, excerpts;
  for (const [key, name] of Object.entries(stages)) {
    source.add(new Option(name, key));
    filter.add(new Option("交给" + name, key));
    const label = el("label", name);
    const input = document.createElement("input");
    input.type = "checkbox";
    input.name = "targets";
    input.value = key;
    label.prepend(input);
    ui("Targets").append(label);
  }
  filter.add(new Option("已归档", "archived"));
  source.onchange = () => {
    for (const input of form.elements.targets) input.checked = defaults[source.value].includes(input.value);
  };

  function render() {
    const rows = entries.filter(row => filter.value === "archived" ? row.archived :
      !row.archived && (!filter.value || row.targets.includes(filter.value)));
    const selected = excerpts[filter.value];
    ui("Count").textContent = selected ? `摘要 ${selected.length} / ${rows.length} 条` : rows.length + " 条";
    const list = ui("List");
    list.replaceChildren();
    if (!rows.length) list.append(el("p", "这里还没有记录。可以记下想保留的细节，或留给后续阶段复查的问题。"));
    for (const row of rows) {
      const card = el("article", "");
      const head = el("header", "");
      head.append(el("span", row.workspace ? "已接回" : "笔记"),
        el("small", stages[row.stage] + " · rev " + row.revision), el("small", destinations(row.targets, stages)));
      if (selected && !selected.includes(row.id)) head.append(el("small", "仅完整记录"));
      card.append(head);
      if (row.note) {
        card.append(el("strong", row.note.subject), details(row.note));
      } else {
        card.append(el("div", "仅原任务目标 · " + (row.original_goal || "旧工作区不可用")));
      }
      const more = el("details", "");
      more.append(el("summary", "来源与归档"), el("small", new Date(row.at).toLocaleString()));
      if (row.workspace) {
        more.append(el("div", "返工工作区 · " + row.workspace), el("div", "接回文件 · " + row.files.join("、")));
        if (row.note) more.append(el("div", "原任务目标 · " + row.original_goal));
      }
      const button = el("button", row.archived ? "恢复到任务包" : "归档，移出任务包");
      button.className = "ghost-btn small-btn";
      button.onclick = () => request(row.archived ? "restore" : "archive", { entry: row.id });
      more.append(button);
      card.append(more);
      list.append(card);
    }
  }

  function edit(open) {
    form.hidden = !open;
    ui("New").textContent = open ? "取消" : "＋ 记一笔";
    ui("New").setAttribute("aria-expanded", String(open));
    if (open) {
      form.reset();
      source.value = session.stage;
      source.onchange();
      form.elements.subject.focus();
    }
  }

  async function request(action, fields = {}) {
    const project = session;
    const message = ui("Message");
    if (getProject().id !== project.id || getProject().revision !== project.revision) {
      message.textContent = "项目已变化，请重新打开定稿与历史。";
      return;
    }
    ui("Controls").disabled = true;
    ui("Close").disabled = action !== "list";
    message.textContent = "";
    try {
      const response = await fetch("/api/projects/" + encodeURIComponent(project.id) + "/notebook", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ action, expected_revision: project.revision, ...fields }),
      });
      const data = await response.json();
      if (session !== project) return;
      if (!response.ok) throw Error(data.error || "无法读取制作记录。");
      if (action !== "list") {
        if (action === "add") {
          edit(false);
          filter.value = "";
        }
        return await request("list");
      }
      entries = data.entries;
      excerpts = data.excerpts;
      defaults = data.defaults;
      render();
    } catch (error) {
      if (session === project) message.textContent = error.message;
    } finally {
      if (session === project) {
        ui("Controls").disabled = !defaults;
        ui("Close").disabled = false;
      }
    }
  }

  filter.onchange = render;
  ui("New").onclick = () => edit(form.hidden);
  form.onsubmit = event => {
    event.preventDefault();
    const fields = new FormData(form);
    const note = { subject: fields.get("subject"), targets: fields.getAll("targets") };
    for (const key of Object.keys(labels)) note[key] = fields.get(key);
    request("add", { stage: source.value, note });
  };
  ui("Open").onclick = () => {
    session = context();
    defaults = null;
    edit(false);
    filter.value = "";
    ui("Project").textContent = session.id + " · rev " + session.revision;
    ui("List").replaceChildren();
    ui("Count").textContent = "";
    dialog.showModal();
    request("list");
  };
  dialog.oncancel = event => {
    if (ui("Close").disabled) event.preventDefault();
  };
  ui("Close").onclick = () => dialog.close();
}
