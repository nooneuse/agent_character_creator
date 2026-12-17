// SPDX-License-Identifier: Apache-2.0
const percent = value => value == null ? "—" : (100 * value).toFixed(2) + "%";
const number = value => value.toLocaleString("zh-CN");
const titles = { guide: "引导图", projection: "模型投影", reference: "参考图",
  overlay: "半透明叠加", difference: "覆盖差异", parts: "可见分件" };
const label = { head: "头部", hair: "头发", upper_body: "上身", lower_body: "下身", accessories: "配饰" };
const clamp = (x, lo, hi) => Math.max(lo, Math.min(hi, x));

async function decode(images) {
  const result = {};
  await Promise.all(Object.entries(images).map(async ([name, data]) => {
    const image = new Image();
    image.src = "data:image/png;base64," + data;
    await image.decode();
    result[name] = image;
  }));
  return result;
}

function partMap(image, n) {
  const canvas = document.createElement("canvas");
  canvas.width = canvas.height = n;
  const ctx = canvas.getContext("2d");
  ctx.drawImage(image, 0, 0);
  const pixels = ctx.getImageData(0, 0, n, n);
  const ids = new Uint32Array(n*n);
  for (let i = 0; i < ids.length; i++) {
    const j = 4*i, bytes = pixels.data;
    const id = bytes[j] + bytes[j+1]*256 + bytes[j+2]*65536;
    ids[i] = id;
    for (let c = 0; c < 3; c++) {
      bytes[j+c] = id ? 164 + 78 * Math.cos(id*2.4 + c*2.094) : 255;
    }
  }
  ctx.putImageData(pixels, 0, 0);
  return { canvas, ids };
}

export function createTextureCheck(getRevision) {
  const el = key => document.getElementById("tc" + key);
  const dialog = document.getElementById("textureCheck");
  const canvases = [el("Left"), el("Right")];
  let project, report, side, selected, request = 0, left, right, preferred;
  let n, x, y, zoom;
  const view = () => report.views[side];
  const part = () => view().parts.find(p => p.id === selected);

  function close() {
    request++;
    report = null;
    dialog.close();
  }

  async function inspect() {
    const token = ++request;
    const revision = getRevision(), group = el("Group").value;
    report = null;
    el("Save").disabled = true;
    el("Content").hidden = true;
    el("Identity").textContent = project + " · rev " + revision;
    el("Usage").textContent = "";
    el("Status").textContent = "正在本地计算正背面可见区域…";
    el("Refresh").disabled = true;
    try {
      const response = await fetch("/api/projects/" + encodeURIComponent(project) + "/textures/inspect", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ group, expected_revision: revision }),
      });
      const data = await response.json();
      if (response.status === 409) throw new Error("项目已更新。请关闭检查台，在第四阶段刷新状态后重试。");
      if (!response.ok) throw new Error(data.error || "检查失败");
      if (request !== token) return;
      for (const v of Object.values(data.views)) {
        v.images = await decode(v.images);
        if (v.images.ids) {
          const map = partMap(v.images.ids, data.size);
          v.ids = map.ids;
          v.images.parts = map.canvas;
        }
      }
      if (request !== token) return;
      if (revision !== getRevision()) throw new Error("项目已更新，请重新检查。");
      report = data;
      n = data.size;
      for (const c of canvases) c.width = c.height = n;
      el("Usage").textContent = "贴图输入 · " + (data.texture_views.length === 2 ? "正面和背面"
        : data.texture_views.length ? "仅正面" : "缺正面");
      el("Content").hidden = false;
      el("Save").disabled = false;
      selected = null;
      el("Search").value = "";
      left = right = preferred = null;
      changeSide(side);
    } catch (error) {
      if (request === token) el("Status").textContent = error.message;
    } finally {
      if (request === token) el("Refresh").disabled = false;
    }
  }

  function changeSide(next) {
    side = next;
    for (const b of dialog.querySelectorAll("[data-side]")) b.setAttribute("aria-pressed", b.dataset.side === side);
    if (!report) return;
    const { images, metrics, warnings } = view();
    if (!images[left]) left = images.guide ? "guide" : "projection";
    right = images[preferred] ? preferred : images.reference ? "reference" : images.parts ? "parts" : "projection";
    el("ProjectionOnly").hidden = right !== "projection";
    el("Right").parentElement.hidden = right === "projection" && !images.guide;
    el("Left").parentElement.classList.toggle("tc-only", el("Right").parentElement.hidden);
    const notes = [...report.warnings, ...warnings];
    if (!images.guide) notes.push("暂无引导图，按当前模型投影检查。");
    if (report.group === "head" && side === "back") notes.push("头部贴图仅使用正面，背面供观察。");
    el("Status").textContent = notes.join(" ");
    const bar = el("Metrics");
    bar.textContent = metrics
      ? "与模型重合 " + percent(metrics.iou) + " · 中心偏移 " + percent(metrics.centroid_shift)
      : "此面暂无参考图，仅展示网格可见区域。";
    if (metrics) {
      for (const [text, count, point] of [
        ["疑似漏画", metrics.missing_px, metrics.missing_focus],
        ["越界超过 2 px", metrics.far_outside_px, metrics.outside_focus],
      ]) {
        const b = document.createElement("button");
        b.textContent = text + " · " + number(count) + " px";
        b.disabled = !point;
        b.title = point ? "放大查看差异集中的区域" : "没有此类差异";
        b.onclick = () => {
          focus(null);
          right = preferred = "difference";
          [x, y] = point;
          zoom = 8;
          draw();
        };
        bar.append(b);
      }
    }
    listParts();
    focus(selected);
    if (selected) el("Parts").querySelector('[aria-pressed="true"]')?.scrollIntoView({ block: "nearest" });
  }

  function listParts() {
    const list = el("Parts"), { parts } = view();
    const query = el("Search").value.toLowerCase().trim();
    el("Count").textContent = parts.length ? parts.filter(p => p.visible_px).length + " / " + parts.length + " 可见" : "";
    list.replaceChildren();
    const candidates = parts.filter(p => p.name.toLowerCase().includes(query)).sort((a, b) =>
      Number(!a.visible_px) - Number(!b.visible_px) || (a.coverage ?? 1) - (b.coverage ?? 1)
      || b.visible_px - a.visible_px);
    for (const p of candidates) {
      const row = document.createElement("button");
      row.dataset.id = p.id;
      const tiny = p.visible_px > 0 && p.visible_px < 16 && p.coverage != null;
      row.dataset.empty = p.coverage === 0 && !tiny;
      row.title = p.name + (tiny ? " · 可见像素很少，显示覆盖像素数 / 可见像素数" : "");
      row.setAttribute("aria-pressed", selected === p.id);
      for (const text of [p.name.replace(/^(body|head)__tripo_part_/, "零件 "), p.visible_px ? number(p.visible_px) : "不可见",
        tiny ? Math.round(p.visible_px * p.coverage) + "/" + p.visible_px : percent(p.coverage)]) {
        const cell = document.createElement("span");
        cell.textContent = text;
        row.append(cell);
      }
      row.addEventListener("click", () => focus(p.id));
      list.append(row);
    }
    if (!list.childElementCount) list.textContent = parts.length ? "没有匹配的零件" : "无可核对的分件记录";
    list.scrollTop = 0;
  }

  function focus(id) {
    selected = id;
    x = y = n/2;
    zoom = 1;
    const p = part();
    if (p?.box) {
      const [a, b, c, d] = p.box;
      x = (a+c)/2;
      y = (b+d)/2;
      zoom = clamp(n / (1.45*Math.max(c-a, d-b)), 1, 16);
    }
    el("Selection").textContent = p ? p.name + (p.visible_px ? "" : " · 此面不可见") : "";
    for (const b of el("Parts").children) b.setAttribute("aria-pressed", Number(b.dataset.id) === id);
    draw();
  }

  function draw() {
    if (!report) return;
    const { images } = view();
    for (const b of dialog.querySelectorAll("[data-left], [data-right]")) {
      const name = b.dataset.left || b.dataset.right;
      b.disabled = !images[name];
      b.setAttribute("aria-pressed", name === (b.dataset.left ? left : right));
    }
    el("Legend").textContent = ({
      reference: "对照位置、左右方向、镂空与相邻部位颜色。",
      parts: "按可见零件着色，颜色仅用于识别分件。",
      overlay: "参考图与" + (images.guide ? "引导图" : "当前模型投影") + "各占 50%。",
      difference: "青色 · 疑似漏画　橙色 · 越界　浅橙 · 2 px 边缘带　灰色 · 重合",
      projection: "当前模型的正交投影。",
    })[right];
    el("Scale").value = zoom;
    el("Factor").textContent = zoom.toFixed(1) + "×";
    const size = n / zoom;
    x = clamp(x, size/2, n-size/2);
    y = clamp(y, size/2, n-size/2);
    canvases.forEach((canvas, i) => {
      const ctx = canvas.getContext("2d");
      ctx.drawImage(images[i ? right : left], x-size/2, y-size/2, size, size, 0, 0, n, n);
      if (part()?.box) {
        const [a, b, c, d] = part().box;
        ctx.lineWidth = 4;
        ctx.strokeStyle = "#6c5ce7";
        ctx.strokeRect((a-x)*zoom+n/2-5, (b-y)*zoom+n/2-5, (c-a)*zoom+10, (d-b)*zoom+10);
      }
    });
  }

  function save() {
    const out = document.createElement("canvas");
    const visible = canvases.filter(canvas => !canvas.parentElement.hidden);
    out.width = visible.length * (n + 20) + 20;
    out.height = n + 210;
    const ctx = out.getContext("2d");
    ctx.fillStyle = "#f3f4f8";
    ctx.fillRect(0, 0, out.width, out.height);
    ctx.fillStyle = "#222639";
    ctx.font = "bold 32px sans-serif";
    const caption = [project, "rev " + report.revision, report.group, side === "front" ? "正面" : "背面",
      el("Factor").textContent, part()?.name, report.sources.model.sha256.slice(0, 12)].filter(Boolean);
    ctx.fillText(caption.join(" · "), 20, 43, out.width-40);
    ctx.font = "27px sans-serif";
    visible.forEach((canvas, i) => {
      const pos = 20+i*(n+20);
      ctx.fillText(titles[i ? right : left], pos, 89);
      ctx.drawImage(canvas, pos, 108);
    });
    const summary = Array.from(el("Metrics").childNodes, node => node.textContent).join(" · ");
    ctx.fillText(summary, 20, n+154, out.width-40);
    ctx.fillText(el("Legend").textContent, 20, n+193, out.width-40);
    const link = document.createElement("a");
    link.download = [project, report.group, side, right, "rev"+report.revision].join("-") + ".png";
    link.href = out.toDataURL();
    link.click();
  }

  for (const canvas of canvases) {
    let drag;
    canvas.onpointerdown = e => {
      canvas.setPointerCapture(e.pointerId);
      drag = { x, y, a: e.clientX, b: e.clientY };
    };
    canvas.onpointermove = e => {
      if (!drag) return;
      const scale = n / zoom / canvas.clientWidth;
      x = drag.x - (e.clientX - drag.a)*scale;
      y = drag.y - (e.clientY - drag.b)*scale;
      draw();
    };
    canvas.onlostpointercapture = () => { drag = null; };
    canvas.onpointerup = e => {
      if (drag && report && Math.hypot(e.clientX-drag.a, e.clientY-drag.b) < 4 && view().ids) {
        const rect = canvas.getBoundingClientRect();
        const px = Math.floor(x + ((e.clientX-rect.left)/rect.width-.5)*n/zoom);
        const py = Math.floor(y + ((e.clientY-rect.top)/rect.height-.5)*n/zoom);
        const id = view().ids[py*n+px];
        if (id) {
          el("Search").value = "";
          listParts();
          focus(id);
          el("Parts").querySelector('[aria-pressed="true"]')?.scrollIntoView({ block: "nearest" });
        }
      }
      drag = null;
    };
    canvas.onwheel = e => {
      e.preventDefault();
      const old = zoom;
      zoom = clamp(zoom*Math.exp(-e.deltaY*.003), 1, 16);
      x += (e.offsetX/canvas.clientWidth-.5)*n*(1/old-1/zoom);
      y += (e.offsetY/canvas.clientHeight-.5)*n*(1/old-1/zoom);
      draw();
    };
  }
  for (const b of dialog.querySelectorAll("[data-side]")) b.onclick = () => changeSide(b.dataset.side);
  for (const b of dialog.querySelectorAll("[data-left]")) b.onclick = () => { left = b.dataset.left; draw(); };
  for (const b of dialog.querySelectorAll("[data-right]")) b.onclick = () => { preferred = right = b.dataset.right; draw(); };
  el("Group").onchange = inspect;
  el("Refresh").onclick = inspect;
  el("Reset").onclick = () => focus(null);
  el("Save").onclick = save;
  el("Scale").oninput = e => { zoom = Number(e.target.value); draw(); };
  el("Search").oninput = listParts;
  el("Close").onclick = close;
  dialog.oncancel = close;

  return {
    close,
    open(id, groups, active) {
      project = id;
      side = "front";
      changeSide(side);
      const rows = Object.values(groups).filter(row => row.group_glb?.exists);
      el("Group").replaceChildren(...rows.map(({group}) => new Option(label[group] || group, group)));
      if (rows.some(r => r.group === active)) el("Group").value = active;
      dialog.showModal();
      inspect();
    },
  };
}
