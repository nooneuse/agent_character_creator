// SPDX-License-Identifier: Apache-2.0
import { coverage, coverFace, scanRegion, summarize } from "./uv_region.js";
import { pixelAt } from "./uv_lookup.js";

function makeOverlay({width,height,mask}) {
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d");
  const pixels = ctx.createImageData(width,height);
  for (let i=0; i<mask.length; i++) {
    const m = mask[i];
    if (m === 1) continue;
    const p = i*4;
    pixels.data[p] = m === 3 ? 255 : 30;
    pixels.data[p+1] = m === 3 ? 177 : 30;
    pixels.data[p+2] = m === 3 ? 28 : 52;
    pixels.data[p+3] = m === 3 ? 185 : m === 2 ? 205 : 248;
  }
  ctx.putImageData(pixels,0,0);
  return canvas;
}

// Group primitives by source ID, never by a displayed name shared by two nodes.
function groups(atlas, field, fallback) {
  const out = new Map();
  for (const e of atlas.entries) {
    const id = e.part[field] ?? fallback(e);
    if (!out.has(id)) out.set(id, new Set());
    out.get(id).add(e);
  }
  return out;
}

export function regionReview({ui, on, visitFaces, pause, redraw, select, zoom}) {
  const scope = ui("UVScope"), status = ui("UVStatus"), scan = ui("UVScan");
  const buttons = ui("UVResults"), current = ui("UVPart");
  const sources = new Map();
  const fitOption = zoom.querySelector('[value="fit"]');
  let atlas, grid, overlay, report, picked, chosen;
  function reset(image) {
    atlas = image;
    fitOption.hidden = true;
    grid = overlay = report = picked = null;
    sources.clear();
    buttons.replaceChildren();
    status.textContent = "";
    scan.disabled = !atlas;
    current.disabled = true;
    scope.replaceChildren(new Option("原图 · 全部区域",""));
    scope.disabled = !atlas;
    scope.title = "";
    if (!atlas) return;
    scope.add(new Option("全部已用区域","used"));
    sources.set("used",new Set(atlas.entries));
    function add(group, type, id, entries, name) {
      const value = type + "-" + sources.size;
      sources.set(value,entries);
      const label = group.label + (Number.isInteger(id) ? " " + id : "") + " · " + name;
      const option = new Option(label,value);
      if (label.length > 17) option.label = label.slice(0,label.indexOf(" · ")) + " …" + name.slice(-9);
      option.title = label;
      group.append(option);
    }
    const mats = document.createElement("optgroup"), parts = document.createElement("optgroup");
    mats.label = "材质";
    parts.label = "分件";
    for (const [id,set] of groups(atlas,"materialIndex",e=>e.material)) {
      add(mats,"material",id,set,[...set][0].material.name);
    }
    for (const [id,set] of groups(atlas,"node",e=>e.part.mesh)) {
      add(parts,"node",id,set,[...set][0].part.name);
    }
    scope.append(mats,parts);
  }

  function change() {
    pause();
    grid = overlay = report = null;
    chosen = -1;
    buttons.replaceChildren();
    status.textContent = "";
    const entries = sources.get(scope.value);
    fitOption.hidden = true;
    scope.title = scope.selectedOptions[0].text;
    try {
      if (entries) build(entries);
    } catch (err) {
      grid = overlay = report = null;
      fitOption.hidden = true;
      scope.value = "";
      status.textContent = err.message;
    }
    zoom.value = fitOption.hidden ? "1" : "fit";
    select(null);
    redraw();
  }

  function build(entries) {
    grid = coverage(atlas.size);
    const skipped = visitFaces(atlas, f => coverFace(grid,f.transformed,f.entry.modes,entries.has(f.entry)));
    overlay = makeOverlay(grid);
    const { width,height } = grid;
    const { used,shared,bounds } = summarize(grid);
    fitOption.hidden = !bounds;
    report = { scope:scope.selectedOptions[0].text, samples:[width,height], used, shared, bounds, skipped,
      parts:[...entries].map(({part})=>({ node:part.node,primitive:part.primitive,material:part.materialIndex })) };
    status.textContent = "覆盖约 " + (100*used/(width*height)).toFixed(2) + "% · " +
      (shared ? "橙色重叠约 " + (100*shared/used).toFixed(2) + "%" : "未采到重叠") +
      (skipped ? " · 跳过 " + skipped + " 项 UV" : "");
  }

  function update(entry, point) {
    picked = entry;
    current.disabled = !picked;
    chosen = report?.candidates?.findIndex(c=>c.point === point) ?? -1;
    Array.from(buttons.children).forEach((b,i)=>b.setAttribute("aria-pressed",String(i===chosen)));
  }

  function run() {
    pause();
    if (!grid) { scope.value = "used"; change(); }
    if (!grid) return;
    const {width,height} = grid;
    const canvas = document.createElement("canvas");
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext("2d", {willReadFrequently:true});
    ctx.drawImage(atlas.image,0,0,width,height);
    const data = ctx.getImageData(0,0,width,height).data;
    report.candidates = scanRegion(grid,data).map(hit=>({...hit,pixel:pixelAt(hit.point,atlas.size)}));
    buttons.replaceChildren();
    for (const [i,hit] of report.candidates.entries()) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "ghost-btn";
      b.textContent = i+1;
      b.title = "像素 " + hit.pixel.join(", ") + " · RGB " + hit.rgb.join(", ") + " / " + hit.nearby.join(", ");
      b.setAttribute("aria-label","复核色差 " + (i+1) + " · " + b.title);
      b.onclick = () => {
        pause();
        zoom.value = "16";
        select(hit.point);
        redraw();
      };
      buttons.append(b);
    }
    if (!report.candidates.length) buttons.textContent = report.used === report.shared
      ? "没有可单独扫描的区域。" : "未发现显著色差，仍需复看动作。";
    zoom.value = fitOption.hidden ? "1" : "fit";
    select(null);
    redraw();
  }

  on(scope,"change",change);
  on(current,"click",()=>{
    for (const [value,set] of sources) if (value.startsWith("node-") && set.has(picked)) {
      scope.value = value;
      change();
      break;
    }
  });
  on(scan,"click",()=>{
    const source = atlas, value = scope.value;
    scan.disabled = true;
    scan.textContent = "扫描中…";
    requestAnimationFrame(()=>{
      try {
        if (source && source === atlas && scope.value === value) run();
      } catch (err) {
        buttons.textContent = "无法扫描 · " + err.message;
      } finally {
        scan.textContent = "扫贴图";
        scan.disabled = !atlas;
      }
    });
  });

  function draw(ctx, screen, scale) {
    if (!overlay) return;
    ctx.save();
    ctx.imageSmoothingEnabled = false;
    ctx.drawImage(overlay,...screen([0,0]),atlas.size[0]*scale,atlas.size[1]*scale);
    ctx.font = "bold 22px system-ui";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    for (const [i,c] of (report.candidates ?? []).entries()) {
      if (chosen === i) continue;
      const [x,y] = screen(c.point);
      ctx.beginPath();
      ctx.arc(x,y,15,0,2*Math.PI);
      ctx.fillStyle = "#b62952";
      ctx.fill();
      ctx.strokeStyle = "white";
      ctx.lineWidth = 3;
      ctx.stroke();
      ctx.fillStyle = "white";
      ctx.fillText(i+1,x,y);
    }
    ctx.restore();
  }

  function fit() {
    if (!report?.bounds) return;
    const [l,t,r,b] = report.bounds, [w,h] = atlas.size;
    const span = Math.max((r-l)*w,(b-t)*h)*1.1;
    return { point:[(l+r)/2,(t+b)/2], span:Math.min(Math.max(w,h),span) };
  }

  function pick([x,y], units) {
    const index = report?.candidates?.findIndex(({point:[u,v]},i) => i !== chosen &&
      Math.hypot((u-x)*atlas.size[0],(v-y)*atlas.size[1]) <= 16*units);
    if (!(index >= 0)) return false;
    buttons.children[index].click();
    return true;
  }

  return { reset, update, draw, fit, pick, includes:entry=>!grid || sources.get(scope.value).has(entry),
    record:()=>report ? {...report,chosen} : undefined };
}
