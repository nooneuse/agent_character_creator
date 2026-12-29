// SPDX-License-Identifier: Apache-2.0
import { checkedPreview } from "./vrm_guide.js";
import { scenarios } from "./skirt_motion.js";

const kinds = { pending: "待定位", pin: "指定参照", better: "相对改善", worse: "相对退步",
  defect: "已知缺陷", tolerated: "明确容许", verified: "自主复验", observation: "观察" };

async function request({id, revision}, action, data) {
  const res = await fetch("/api/projects/" + encodeURIComponent(id) + "/poses", {
    method:"POST", headers:{"Content-Type":"application/json"},
    body:JSON.stringify({action, expected_revision:revision, data}),
  });
  const result = await res.json();
  if (!res.ok) throw Error(result.error || "请刷新姿态参照库。");
  return result;
}

export const listPoses = session => request(session, "list", {});

function el(tag, text, cls = "") {
  const element = document.createElement(tag);
  element.textContent = text;
  element.className = cls;
  return element;
}

export function describePose(row) {
  const shot = row.shot;
  const when = shot ? scenarios[shot.mode]?.[0] + " F" + shot.frame + " · " + shot.angle + "°" : "待定位";
  const label = (row.source === "user" ? "用户" : "Agent") + " · " + kinds[row.kind];
  const v = row.verification;
  const checked = v ? "复验 " + v.angle + "° 俯仰 " + v.tilt + "° F" + v.start + "–" + v.end : "";
  return [row.priority, row.area, when, label, checked, row.needs_verification ? "待补复验" : "",
    row.blocked ? "结构问题待复查" : "",
    row.motion_stale ? "动作库变化，需重新定位" : ""].filter(Boolean).join(" · ");
}

export function setupPoses(session) {
  const drawer = document.getElementById("poseLibrary");
  if (!drawer) return () => {};
  const list = document.getElementById("poseList"), status = document.getElementById("poseStatus");
  const archive = document.getElementById("poseArchive");
  let generation = 0;
  async function refresh(action = "list", entry) {
    const turn = ++generation, project = session();
    const current = () => turn === generation && project.id === session().id && project.revision === session().revision;
    list.replaceChildren();
    status.textContent = "正在核对记录…";
    try {
      if (entry) await request(project, action, {entry});
      if (!current()) return;
      const data = await request(project, "list", {archived:archive.checked});
      if (!current()) return;
      status.textContent = data.entries.length ? data.entries.length + " 条记录 · " + data.captures.length + " 份留样" :
        "还没有姿态记录。制作中直接告诉 Agent 哪儿需要调整即可。";
      for (const row of data.entries) {
        const box = el("article", "", "rd-item");
        box.append(el("strong", (row.archived ? "已归档 · " : "") + describePose(row)), el("div", row.note));
        for (const [key, name] of [["method","做法"],["evidence","证据"],["check","复查"]])
          if (row[key]) box.append(el("div", name + " · " + row[key]));
        if (row.sha) box.append(el("div", "记录于 rev " + row.revision + " · " + row.sha.slice(0,12) +
          (row.against ? " 对比 " + row.against.slice(0,12) : "")));
        const buttons = el("div", "", "actions-row-tight");
        if (!row.archived && !row.motion_stale && row.shot) {
          const open = el("button", "准备同帧对照", "secondary-btn small-btn");
          open.onclick = async () => {
            open.disabled = true;
            try {
              const result = await request(project, "compare", {entry:row.id});
              if (!current()) return;
              const link = el("a", "查看同帧对照 ↗", "secondary-btn small-btn");
              Object.assign(link, {href:result.viewer, target:"_blank", rel:"noopener"});
              open.replaceWith(link);
            } catch (err) {
              if (current()) status.textContent = err.message;
              open.disabled = false;
            }
          };
          buttons.append(open);
        }
        const change = el("button", row.archived ? "恢复记录" : "归档", "ghost-btn small-btn");
        change.onclick = () => refresh(row.archived ? "restore" : "archive", row.id);
        buttons.append(change);
        box.append(buttons);
        list.append(box);
      }
    } catch (err) {
      if (current()) status.textContent = err.message;
    }
  }
  drawer.ontoggle = () => { if (drawer.open) refresh(); };
  archive.onchange = document.getElementById("poseRefresh").onclick = () => refresh();
  return () => {
    generation++;
    drawer.open = archive.checked = false;
    list.replaceChildren();
    status.textContent = "";
  };
}

// Optional explicit pin in the writable single-preview tool. A chat observation never clicks this.
export function setupPin(session, snapshot, signal) {
  const form = document.getElementById("rgPin");
  const drawer = document.getElementById("rgMark");
  drawer.open = false;
  drawer.hidden = !session;
  if (!session) return;
  const info = form.querySelector("small"), button = form.querySelector("button");
  form.reset();
  info.textContent = "";
  form.onsubmit = async event => {
    event.preventDefault();
    button.disabled = true;
    try {
      const {sha, shot} = snapshot();
      const fields = Object.fromEntries(new FormData(form));
      await request(session, "add", {kind:"pin", source:"user", sha, shot, ...fields});
      if (!signal.aborted) info.textContent = "已指定 F" + shot.frame + " · " + fields.area;
    } catch (err) {
      if (!signal.aborted) info.textContent = err.message;
    } finally {
      if (!signal.aborted) button.disabled = false;
    }
  };
  button.disabled = false;
  signal.addEventListener("abort", () => { form.onsubmit = null; }, {once:true});
}

// No writable project is loaded. Resolve only a server-issued shot and pin every byte before replay.
export async function viewPose(params, controller) {
  const bar = document.querySelector(".topbar");
  document.body.classList.add("rw-viewer");
  document.querySelectorAll("main").forEach(main => main.classList.add("hidden"));
  bar.replaceChildren(el("strong", "只读同帧对照 · 正在核对版本…"));
  try {
    const project = {id:params.get("project"), revision:Number(params.get("revision"))};
    const data = {entry:params.get("pose"), version:params.get("version"), token:params.get("token")};
    for (const key of ["workspace","trial"]) if (params.has(key)) data[key] = params.get(key);
    const {sources, shot, warning} = await request(project, "compare", data);
    const prefix = "/api/projects/" + encodeURIComponent(project.id) + "/files/";
    const blobs = await Promise.all(sources.map(s => checkedPreview(prefix + s.path, s.sha)));
    const links = sources.map((s,i) => ({...s, url:URL.createObjectURL(blobs[i]), pose:shot, poseSession:project}));
    const open = el("button", "重新打开对照", "secondary-btn");
    open.onclick = () => controller.compare(links, shot.mode, project.id);
    bar.replaceChildren(el("strong", "只读同帧对照 · " + project.id), el("small", warning || "版本已核对"), open);
    links[0].warning = warning;
    open.click();
  } catch (err) {
    bar.textContent = "无法重放 · " + err.message;
  }
}
