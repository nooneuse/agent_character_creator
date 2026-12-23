// SPDX-License-Identifier: Apache-2.0
import * as THREE from "three";
import { candidates, compare, measure } from "./neck_fit.js";

const field = key => document.getElementById("neck" + key);
const mm = value => Math.abs(value).toFixed(2) + " mm";
const colors = { gap: "#ef5537", overlap: "#00857b", missing: "#a78bc9" };

function meshes(group) {
  group.updateMatrixWorld(true);
  const items = [];
  group.traverse(obj => { if (obj.isMesh) items.push(obj); });
  return items;
}

function geometry(obj, index) {
  const attr = obj.geometry.attributes.position, p = new THREE.Vector3();
  const points = Array.from({ length: attr.count }, (_, i) =>
    p.fromBufferAttribute(attr, i).applyMatrix4(obj.matrixWorld).toArray());
  const triangles = obj.geometry.index?.array || points.map((_,i) => i);
  return { index, name: obj.name || "网格 " + index, group: obj.userData.acc_texture_group, points, triangles };
}

function fill(select, options, label) {
  const first = options[0];
  select.replaceChildren(new Option(first?.plausible ? "自动 · " + label(first) : "未识别，请手动选择", ""));
  options.forEach((option,i) => select.add(new Option((i+1) + " · " + label(option), String(i))));
}

function selected(select, options) {
  if (select.value !== "") return options[Number(select.value)];
  return options[0]?.plausible ? options[0] : null;
}

function reading(row) {
  if (!row.hits) return "未命中，无法判断";
  const peak = row.maxMm;
  const result = peak === 0 ? "边界接触" : (peak > 0 ? "最大间隔 " : "最浅重叠 ") + mm(peak);
  return result + (row.hits < row.total ? "（局部）" : "");
}

function summary(report) {
  const panel = field("Readings");
  panel.replaceChildren();
  const line = (text, cls = "") => {
    const item = document.createElement("div");
    item.className = cls;
    item.textContent = text;
    panel.append(item);
  };
  if (report.issue) {
    line(report.issue, "neck-warn");
    return;
  }
  for (const row of report.readings) {
    line(row.label + " · " + reading(row), "neck-value");
    line(`命中 ${row.hits} / ${row.total} · 间隔 ${row.gaps} 点`);
    if (row.minMm < 0) line("最深重叠 " + mm(row.minMm));
  }
  const change = report.change;
  if (change) {
    const { shared, beforeMm, afterMm, deltaMm } = change;
    if (!shared) line("没有共同命中点，无法比较");
    else {
      line("共同命中 " + shared + " 点");
      const label = v => (v > 0 ? "间隔 " : "重叠 ") + mm(v);
      if ((beforeMm > 0) !== (afterMm > 0)) line(label(beforeMm) + " → " + label(afterMm));
      else {
        const gap = beforeMm > 0;
        const direction = (deltaMm > 0) === gap ? "增加 " : "减少 ";
        line((gap ? "最大间隔" : "最浅重叠") + (Math.abs(deltaMm) < 0.005 ? "不变" : direction + mm(deltaMm)));
      }
    }
  }
  if (report.section) line("截面估测 · 取截面上方的最高表面，请核实是否选到了衣领。", "neck-warn");
  if (report.readings.some(r => r.hits < r.total)) line("未命中处未知，请核对边界、下颌面和仰视图。", "neck-warn");
  if (report.ambiguous) line("多个候选接近，请确认测线所在的网格。", "neck-warn");
  if (report.masked) line("测量仍包含已隐藏的目标网格。", "neck-warn");
}

export function createNeckInspection(preview, refresh) {
  const rim = field("Rim"), face = field("Face"), marks = field("Marks");
  for (const control of [rim, face, marks]) control.onchange = refresh;
  let choices;
  function reset() {
    choices = null;
    marks.checked = true;
    field("Controls").hidden = true;
  }
  function inspect(models, state, settings) {
    if (!choices) {
      const head = preview.headGroup.clone(), body = preview.bodyGroup.clone();
      preview.transformPreview(body, head, state.pivot_three, {});
      choices = candidates(meshes(body).map(geometry), meshes(head).map(geometry),
        state.pivot_three, state.metrics?.head_height_m);
      fill(rim, choices.rims, r => r.name + " · " + (r.section ? "截面估测" : r.points.length + " 边"));
      fill(face, choices.surfaces, s => s.name);
    }
    const edge = selected(rim, choices.rims), target = selected(face, choices.surfaces);
    const report = { overlay: marks.checked, automaticRim: !rim.value, automaticSurface: !face.value };
    if (!edge || !target) {
      report.issue = !edge ? "缺少可靠的颈顶边界，暂不测量。可检查候选或直接看图。" : "请选择下颌所在的头部表面。";
    } else {
      const headCount = meshes(models[0].head).length;
      report.masked = settings.hidden.some(h => h.index === target.index || h.index === headCount + edge.index);
      report.rim = { index: edge.index, name: edge.name, candidate: choices.rims.indexOf(edge), points: edge.points };
      report.section = edge.section;
      report.ambiguous = (!rim.value && choices.rims.some(r => r !== edge && r.plausible && r.section === edge.section &&
        r.score - edge.score < 0.04)) || (!face.value && choices.surfaces.some(s => s !== target && s.plausible &&
        s.score - target.score < 0.04));
      report.surface = { index: target.index, name: target.name };
      report.readings = models.map(({ head, body }, i) => {
        const faces = meshes(head), parts = meshes(body);
        const ring = edge.points.map(p => new THREE.Vector3(...p).applyMatrix4(body.matrixWorld).toArray());
        const row = measure(ring, geometry(faces[target.index], target.index),
          edge.section ? geometry(parts[edge.index], edge.index) : null);
        return { label: settings.variants[i].label, ...row };
      });
      if (models.length === 2) report.change = compare(...report.readings);
    }
    summary(report);
    return report;
  }
  return { inspect, reset };
}

// Deliberately draw through hair and collars. The unmarked, fully dressed view
// remains available without changing the sampled geometry or the framing.
export function drawNeck(ctx, camera, report, index, x, y, size) {
  if (!report.overlay) return;
  const row = report.readings?.[index];
  ctx.save();
  ctx.translate(x,y);
  ctx.beginPath();
  ctx.rect(0,0,size,size);
  ctx.clip();
  function project(point, dy = 0) {
    const p = new THREE.Vector3(...point);
    p.y += dy;
    p.project(camera);
    return [(1+p.x)*size/2, (1-p.y)*size/2];
  }
  if (row) {
    for (const { point, mm } of row.samples) {
      const [u,v] = project(point);
      ctx.fillStyle = mm == null ? colors.missing : mm > 0 ? colors.gap : colors.overlap;
      ctx.fillRect(u-2.5, v-2.5, 5, 5);
    }
    if (row.worst != null) {
      const { point, mm } = row.samples[row.worst];
      const a = project(point), b = project(point, mm/1000);
      for (const [color, width] of [["white", 7], [mm > 0 ? colors.gap : colors.overlap, 3]]) {
        ctx.strokeStyle = color;
        ctx.lineWidth = width;
        ctx.beginPath();
        ctx.moveTo(...a);
        ctx.lineTo(...b);
        ctx.stroke();
        for (const p of [a,b]) {
          ctx.beginPath();
          ctx.arc(...p, 5, 0, Math.PI*2);
          ctx.stroke();
        }
      }
    }
  }
  const caption = row ? (report.section ? "截面估测 · " : "") + reading(row) + " · " + row.hits + "/" + row.total : "未识别 · 请手动核对";
  ctx.font = "600 17px system-ui";
  ctx.fillStyle = "#15182ce6";
  ctx.fillRect(10,size-42,ctx.measureText(caption).width+20,32);
  ctx.fillStyle = "white";
  ctx.fillText(caption,20,size-20);
  ctx.restore();
}
