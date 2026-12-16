// SPDX-License-Identifier: Apache-2.0
const el = id => document.getElementById("at" + id);
const format = n => n === null ? "—" : n.toFixed(2);

function plot(tracks, frame) {
  const canvas = el("Plot");
  const ctx = canvas.getContext("2d");
  const { width, height } = canvas;
  const max = Math.max(0.01, ...tracks.map(t => t.peakMm));
  const x = i => i * width / (tracks[0].frames.length - 1);
  ctx.fillStyle = "#f5f6fb";
  ctx.fillRect(0, 0, width, height);
  tracks.forEach((track, i) => {
    ctx.lineWidth = 4;
    ctx.strokeStyle = i ? "#006c84" : "#bd305b";
    ctx.beginPath();
    let connected = false;
    track.frames.forEach(({ driftMm }, j) => {
      if (driftMm === null) { connected = false; return; }
      const y = height - 6 - (height - 12) * driftMm / max;
      if (connected) ctx.lineTo(x(j), y);
      else ctx.moveTo(x(j), y);
      connected = true;
    });
    ctx.stroke();
  });
  ctx.fillStyle = "#353a60";
  ctx.fillRect(x(frame) - 2, 0, 4, height);
}

export function createAttachmentPanel({ canvas, refresh, seek, pick }) {
  const fields = ["A", "B"].map(id => ({
    part: el("Part" + id), vertex: el("Vertex" + id), pick: el("Pick" + id), weight: el("Weight" + id),
  }));
  const only = el("Only"), zoom = el("Zoom"), hint = el("Hint"), intent = el("Intent");
  const rows = el("Rows");
  let tracker, take, measured, picking = null;
  const points = [null, null];

  function arm(index) {
    picking = index;
    fields.forEach((field, i) => field.pick.setAttribute("aria-pressed", i === index));
    canvas.style.cursor = index === null ? "" : "crosshair";
  }

  function compute() {
    measured = null;
    el("Stats").hidden = true;
    const [a, b] = points;
    only.disabled = zoom.disabled = !a && !b;
    if (only.disabled) only.checked = false;
    el("Nearest").disabled = !a || !fields[1].part.value || a.part.id === fields[1].part.value;
    if (!a || !b) {
      hint.textContent = "请选择" + (!a ? "饰品 A" : "参考 B") + "。选分件时默认取首个面角，请核对实际挂点。";
      return;
    }
    if (a.part === b.part && a.vertex === b.vertex) {
      hint.textContent = "A 和 B 是同一顶点，请重新选点。";
      return;
    }
    measured = tracker.measure(take, a, b);
    hint.textContent = "单位 mm · 以物理关 F0 为基准，沿 B 的局部坐标测量。";
    rows.replaceChildren();
    const tracks = [measured.off, measured.on];
    tracks.forEach((track, i) => {
      const row = rows.insertRow();
      row.insertCell().textContent = i ? "开" : "关";
      row.insertCell();
      row.insertCell();
      const peak = row.insertCell();
      if (track.peakFrame === null) { peak.textContent = "—"; return; }
      const jump = document.createElement("button");
      jump.className = "ghost-btn small-btn";
      jump.textContent = format(track.peakMm) + " · F" + track.peakFrame;
      jump.onclick = () => seek(track.peakFrame);
      peak.append(jump);
    });
    el("Note").textContent = tracks.some(t => t.frames.some(f => f.driftMm === null))
      ? "参考面退化，无法测量的帧显示 —。请换参考顶点。"
      : "点击曲线或峰值定位。局部变形也会影响位移，请对照预期和画面判断。";
    el("Stats").hidden = false;
  }

  function assign(i, point) {
    const field = fields[i];
    points[i] = point;
    if (point) {
      field.part.value = point.part.id;
      field.vertex.value = point.vertex ?? "";
      field.vertex.placeholder = point.face ? "面上点" : "";
      field.vertex.max = point.part.mesh.geometry.attributes.position.count - 1;
    } else {
      field.vertex.placeholder = "";
      if (!field.part.value) field.vertex.value = "";
    }
    field.vertex.disabled = !field.part.value;
    const weights = point?.info.weights.map(w => w.bone + " " + (w.weight * 100).toFixed(1) + "%");
    field.weight.title = field.weight.textContent = point ? weights.join(" · ") || "无蒙皮权重" :
      field.part.value ? "顶点未被当前图元使用，请核对编号" : "尚未选点";
  }

  function select(i, point) {
    assign(i, point);
    arm(!points[0] ? 0 : !points[1] ? 1 : null);
    compute();
    refresh();
  }

  function reset() {
    fields.forEach((field, i) => { field.part.value = ""; assign(i, null); });
    intent.selectedIndex = zoom.selectedIndex = 0;
    arm(0);
    compute();
  }

  fields.forEach(({ part, vertex, pick }, i) => {
    const current = () => tracker.parts.find(p => p.id === part.value);
    pick.onclick = () => arm(picking === i ? null : i);
    part.onchange = () => select(i, tracker.anchor(current()));
    vertex.oninput = () => select(i, tracker.anchor(current(), vertex.valueAsNumber));
  });

  el("Reset").onclick = () => { reset(); refresh(); };
  only.onchange = zoom.onchange = intent.onchange = refresh;
  el("Nearest").onclick = () => {
    const part = tracker.parts.find(p => p.id === fields[1].part.value);
    select(1, tracker.nearest(take, points[0], part));
    if (measured) hint.textContent = "已固定物理关 F0 的最近表面点，请核对位置。单位 mm。";
  };
  canvas.onclick = event => {
    if (picking === null || !take) return;
    const bounds = canvas.getBoundingClientRect();
    const x = (event.clientX - bounds.left) / bounds.width * canvas.width;
    const y = (event.clientY - bounds.top) / bounds.height * canvas.height;
    const size = canvas.width / 2;
    if (y < canvas.height - size) return;
    const point = pick(x < size ? 0 : 1, { x: 2 * (x % size) / size - 1, y: 2 * (canvas.height - y) / size - 1 });
    if (point) select(picking, point);
    else hint.textContent = "没有点中网格，请换机位或按编号选择。";
  };
  el("Plot").onclick = event => {
    const box = el("Plot").getBoundingClientRect();
    seek(Math.round((event.clientX - box.left) / box.width * take.report.end));
  };

  return {
    load(next) {
      tracker = next;
      take = measured = null;
      arm(null);
      for (const field of fields) {
        field.part.replaceChildren(new Option("节点:图元 · 选择分件", ""));
        for (const part of tracker?.parts || []) field.part.add(new Option(part.id + " · " + part.name, part.id));
      }
      points.fill(null);
      rows.replaceChildren();
      if (tracker) { reset(); arm(null); }
    },
    activate(recording) {
      take = recording;
      arm(!take ? null : !points[0] ? 0 : !points[1] ? 1 : null);
      if (take) compute();
    },
    setup: () => ({ points, isolated: only.checked, zoom: Number(zoom.value) }),
    valid: () => !!measured,
    value(physics, frame) {
      const track = physics ? measured?.on : measured?.off;
      return track ? "相对位移 " + format(track.frames[frame].driftMm) + " mm" : "";
    },
    report: () => measured && ({ ...measured, intent: intent.value, isolated: only.checked, zoom: Number(zoom.value) }),
    update(frame) {
      if (!measured) return;
      const tracks = [measured.off, measured.on];
      tracks.forEach(({ frames }, i) => {
        rows.rows[i].cells[1].textContent = format(frames[frame].gapMm);
        rows.rows[i].cells[2].textContent = format(frames[frame].driftMm);
      });
      plot(tracks, frame);
    },
  };
}
