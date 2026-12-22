// SPDX-License-Identifier: Apache-2.0
import { library } from "./motion_library.js";

export const categories = { mesh: "网格", skin: "蒙皮权重", skeleton: "骨架", constraint: "约束",
  physics: "物理", expression: "表情", gaze: "视线", material: "材质" };
export const scopes = { expected: "预期内", unexpected: "范围外", undeclared: "待核对" };
const states = { changed: "修改", added: "新增", removed: "移除", unchecked: "未检查",
  unsupported: "未覆盖", unknown: "待核实", unreported: "未检出此项", binding_only: "仅绑定表变化",
  format_specific: "两种格式记录方式不同，请分别核对" };
const extraModes = { raise: "放下与抬臂", grasp: "摊手与握拳", walk: "基准行走" };

function el(tag, text, cls = "") {
  const element = document.createElement(tag);
  element.textContent = text;
  element.className = cls;
  return element;
}

export function scopeText(scope) {
  return Object.entries(scope || {}).map(([key, names]) => categories[key] + " · " + names.join("、")).join("　") || "未声明";
}

export function historyPanel(task) {
  const panel = el("details", "");
  panel.append(el("summary", "当前预期 · " + scopeText(task.expected)));
  const history = task.scope_history || [];
  if (history.length) panel.append(el("div", "初始预期 · " + scopeText(history[0].before)));
  for (const event of history) {
    panel.append(el("strong", "第 " + event.round + " 轮追加 · " + scopeText(event.add)),
      el("div", event.reason + " · " + new Date(event.at).toLocaleString()));
  }
  if (!history.length) panel.append(el("div", "尚未追加范围"));
  return panel;
}

// A bone suggests a camera, never the identity of a component. Keep the exact node name.
export function weightShots(bones = {}) {
  const names = Object.keys(bones).sort((a, b) => bones[b] - bones[a]);
  const sideOf = name => /^(left|right)/i.exec(name)?.[1].toLowerCase();
  const limb = /^(left|right)(upperleg|lowerleg|foot|toes?|knee|patella|upperarm|lowerarm|shoulder|hand|thumb|index|middle|ring|little)/i;
  const limbs = names.filter(n => limb.test(n));
  const main = limbs[0] || names.find(n => /^(hips|pelvis|chest|upperchest|head|neck|jaw|leftEye|rightEye)$/i.test(n)) || "";
  const side = sideOf(main);
  const angle = side === "right" ? -90 : side ? 90 : 0;
  const both = side && limbs.some(n => sideOf(n) && sideOf(n) !== side);
  if (/leg|foot|toe|knee|patella|hips|pelvis/i.test(main)) {
    const region = both || !side || /upperleg/i.test(main) ? "hips" : side + "Leg";
    return [["squat", 112], ["run", 45], ["crouch", 112]].map(([mode, frame]) => ({ mode, frame, region, angle }));
  }
  if (/hand|thumb|index|middle|ring|little/i.test(main)) {
    return [{ mode: "grasp", frame: 65, region: side && !both ? side + "Hand" : "", angle: 0 }];
  }
  if (/arm|shoulder|chest/i.test(main)) {
    return [{ mode: "raise", frame: 96, region: side && !both && /lowerarm/i.test(main) ? side + "Arm" : "shoulders", angle: 0 }];
  }
  if (/head|neck|eye|jaw/i.test(main)) return [{ mode: "head" }];
  return [{ mode: "walk", frame: 119, region: "", angle: 0 }];
}

export function reviewHint(data) {
  const d = data.diff;
  if (data.diff_stale) return "旧报告已失效，请重新比较";
  if (!d) return data.task.paths.some(p => /\.(blend|vrm)$/.test(p)) ? "尚未比较模型内部变化" : "";
  if (!d.review) return "请更新 Studio 服务后重新比较";
  const notes = [];
  if (!Object.keys(d.expected).length) notes.push("未声明预期范围，请逐项核对");
  else if (d.counts.unexpected) {
    notes.push("范围外 " + d.review.counts.unexpected + " 项 · 共 " + d.counts.unexpected + " 条文件记录");
  }
  if (d.review.discrepancies) notes.push("有 " + d.review.discrepancies + " 项在不同文件中的记录有差异，请分别核对");
  const bindings = Object.values(d.binding_counts).reduce((sum, n) => sum + n, 0);
  if (bindings) notes.push("另有 " + bindings + " 件仅绑定表变化" +
    (d.binding_counts.unexpected ? "（范围外 " + d.binding_counts.unexpected + " 件）" : ""));
  if (d.sources.some(s => s.issues.length || s.groups.some(g => g.issues.length))) notes.push("部分数据未检查或待核实");
  return notes.join("　");
}

function itemRow(item, diff, viewer) {
  const row = el("div", "", "rd-item");
  const title = el("div", "");
  title.append(el("span", scopes[item.scope], item.scope), el("strong", categories[item.key] + " · " + item.name));
  row.append(title);
  const sourceText = [];
  for (const [i, entry] of item.sources.entries()) {
    const source = diff.sources[i];
    const vrm = source.path.endsWith(".vrm");
    const detail = entry.state === "unsupported" && item.key === "material" && !vrm ?
      "未覆盖贴图内容，仅查材质槽和 UV" : states[entry.state];
    sourceText.push((vrm ? "VRM" : source.path.split("/").pop()) + " · " + detail);
    if (entry.index == null) continue;
    if (!vrm || item.key !== "skin") continue;
    const change = source.groups.find(g => g.key === item.key).changes[entry.index];
    if (change.changed_rows != null) {
      const bones = Object.keys(change.bones).sort((a, b) => change.bones[b] - change.bones[a]);
      row.append(el("div", "VRM " + change.changed_rows + " / " + change.total_rows + " 顶点行　" + bones.join("、")));
    }
    if (viewer && change.changed_rows > 0) {
      const links = el("div", "同帧定位　", "rd-links");
      for (const shot of weightShots(change.bones)) {
        const link = el("a", (library[shot.mode]?.label || extraModes[shot.mode] || "头发与头颈") +
          (shot.frame == null ? "" : " F" + shot.frame));
        const query = new URLSearchParams({ compare: shot.mode, part: item.name });
        link.href = viewer + "&" + query;
        link.target = "_blank";
        link.rel = "noopener";
        links.append(link);
      }
      row.append(links);
    }
  }
  row.append(el("small", (item.discrepancy ? "记录有差异　" : "") + sourceText.join("　"), item.discrepancy ? "rd-note" : ""));
  return row;
}

export function renderSummary(target, data, confirming = false) {
  target.replaceChildren();
  const d = data.diff;
  const hint = reviewHint(data);
  if (hint) target.append(el("strong", hint, "rd-alert"));
  if (!d?.review) return;
  const items = d.review.items.filter(i => !confirming || i.scope !== "expected" || i.discrepancy);
  items.sort((a, b) => Number(b.discrepancy) - Number(a.discrepancy) ||
    Number(b.scope === "unexpected") - Number(a.scope === "unexpected"));
  if (!confirming) target.append(el("div", "按类别与对象全名汇总 · " + items.length + " 项。同名记录不代表两个文件的数值一致。"));
  const list = el("div", "", "rd-list");
  const limit = 20;
  for (const item of items.slice(0, limit)) list.append(itemRow(item, d, data.viewer));
  if (items.length > limit) {
    const more = el("details", "");
    more.append(el("summary", "另有 " + (items.length - limit) + " 项，展开核对"));
    more.ontoggle = () => {
      if (more.open && more.childElementCount === 1) {
        for (const item of items.slice(limit)) more.append(itemRow(item, d, data.viewer));
      }
    };
    list.append(more);
  }
  for (const s of d.sources) {
    for (const g of s.groups) for (const t of g.binding_only || []) {
      if (t.scope === "expected") continue;
      const table = el("details", "");
      table.append(el("summary", scopes[t.scope] + " · 仅绑定表变化 · " + t.meshes.length + " 件"), el("div", t.meshes.join("、")));
      list.append(table);
    }
  }
  if (list.childElementCount) target.append(list);
}
