// SPDX-License-Identifier: Apache-2.0
import * as THREE from "three";
import { regionReview } from "./uv_review.js";
import { imagePoint, interpolate, pixelAt, reverseFace } from "./uv_lookup.js";

function visible(mesh) {
  for (let parent = mesh; parent; parent = parent.parent) if (!parent.visible) return false;
  return true;
}

function wrapping(mode) {
  if (mode === THREE.RepeatWrapping) return "repeat";
  return mode === THREE.MirroredRepeatWrapping ? "mirror" : "clamp";
}

// Each glTF primitive has one base material. VRM may append an outline pass.
function sources(tracker) {
  const byMesh = new Map(), images = new Map();
  for (const part of tracker.parts) {
    const { mesh, imageIndex } = part;
    const material = [mesh.material].flat().find(m => !m.isOutline);
    if (!material) continue;
    const map = material.map, image = map?.image;
    const entry = { part, material, map };
    byMesh.set(mesh, entry);
    if (!image?.width || !image.height) continue;
    const key = imageIndex ?? image;
    if (!images.has(key)) images.set(key, {
      image, imageIndex, name: map.name, size: [image.width, image.height], entries: [],
    });
    entry.atlas = images.get(key);
    entry.atlas.entries.push(entry);
    entry.attr = mesh.geometry.getAttribute(map.channel ? "uv" + map.channel : "uv");
    entry.modes = [wrapping(map.wrapS), wrapping(map.wrapT)];
  }
  return { byMesh, atlases: Array.from(images.values()) };
}

function surfaceFace(entry, triangle) {
  const { map, attr, part } = entry;
  const { index } = part.mesh.geometry;
  const vertices = [0,1,2].map(i => index ? index.getX(3*triangle+i) : 3*triangle+i);
  const uv = vertices.map(i => [attr.getX(i), attr.getY(i)]);
  const transformed = uv.map(p => {
    const v = new THREE.Vector2(...p).applyMatrix3(map.matrix);
    return [v.x, map.flipY ? 1-v.y : v.y];
  });
  return { entry, triangle, vertices, uv, transformed };
}

function describe(hit) {
  const { entry, vertices, triangle, weights, uv, transformed } = hit;
  const { node, primitive, name, meshIndex, materialIndex, textureIndex } = entry.part;
  return { node, primitive, name, meshIndex, triangle, vertices, barycentric: weights,
    material: entry.material.name, materialIndex, textureIndex, channel: entry.map.channel,
    uv: interpolate(uv, weights), triangleUV: uv, unwrapped: interpolate(transformed, weights) };
}

function visitFaces(atlas, visit) {
  let skipped = 0;
  for (const entry of atlas.entries) {
    if (!entry.attr) { skipped++; continue; }
    if (entry.map.matrixAutoUpdate) entry.map.updateMatrix();
    const g = entry.part.mesh.geometry;
    const count = g.index?.count ?? g.attributes.position.count;
    for (let i=0; i+2<count; i+=3) {
      const face = surfaceFace(entry, i/3);
      if (!visit(face)) skipped++;
    }
  }
  return skipped;
}

function lookup(atlas, point) {
  const hits = [];
  const skipped = visitFaces(atlas, face => {
    const matches = reverseFace(point, face.transformed, face.entry.modes);
    if (!matches) return false;
    for (const { weights } of matches) hits.push({ ...face, weights });
    return true;
  });
  return { hits, skipped };
}

function projection(hit, camera) {
  const { mesh } = hit.entry.part;
  const corners = hit.vertices.map(i => mesh.getVertexPosition(i, new THREE.Vector3())
    .applyMatrix4(mesh.matrixWorld).project(camera));
  // The comparison camera is orthographic.
  const point = new THREE.Vector3();
  corners.forEach((v,i) => point.addScaledVector(v, hit.weights[i]));
  return { corners, point };
}

function mark(ctx, x, y, corners, dashed) {
  ctx.save();
  ctx.beginPath();
  corners.forEach(([u,v],i) => i ? ctx.lineTo(u,v) : ctx.moveTo(u,v));
  ctx.closePath();
  ctx.strokeStyle = "#006968";
  ctx.fillStyle = "#22eee84d";
  ctx.lineWidth = 2;
  if (!dashed) { ctx.fill(); ctx.stroke(); }
  if (dashed) ctx.setLineDash([5,4]);
  ctx.beginPath();
  ctx.arc(x,y,12,0,2*Math.PI);
  ctx.lineWidth = 7;
  ctx.strokeStyle = "#fff";
  ctx.stroke();
  ctx.lineWidth = 4;
  ctx.strokeStyle = "#c52c59";
  ctx.stroke();
  ctx.restore();
}

export function motionUV({ ui, sims, signal, size, header, labels, pause, redraw, focus }) {
  const panel = ui("UVPanel"), button = ui("UV"), atlasSelect = ui("Atlas"), tile = ui("Texture");
  const fields = [ui("PixelX"), ui("PixelY")];
  const choice = ui("UVHits"), zoom = ui("UVZoom"), info = ui("UVInfo");
  const on = (el, event, fn) => el.addEventListener(event, fn, { signal });
  const alpha = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
  alpha.canvas.width = alpha.canvas.height = 1;
  const models = [];
  signal.addEventListener("abort", () => {
    region.reset(null);
    models.length = 0;
    tile.width = tile.width;
  }, { once: true });
  let atlas, side, point, hits = [], selected, notice, origin, span;
  const active = () => !panel.hidden;
  const model = index => models[index] ??= sources(sims[index].tracker);

  const region = regionReview({ui, on, visitFaces, pause, redraw, select, zoom});
  function cast(camera, pointer, surface) {
    const { byMesh } = model(side);
    const meshes = [...byMesh.keys()].filter(visible);
    for (const mesh of meshes) if (mesh.isSkinnedMesh) mesh.boundingSphere = null;
    const ray = new THREE.Raycaster();
    ray.setFromCamera(pointer, camera);
    for (const hit of ray.intersectObjects(meshes, false)) {
      const entry = byMesh.get(hit.object);
      const { material, map, atlas: source } = entry;
      const pass = [hit.object.material].flat()[hit.face.materialIndex];
      if (pass !== material || !material.visible) continue;
      const textured = surface === "studio" || surface === "base";
      if (textured && material.transparent && material.opacity === 0) continue;
      if (!entry.attr) return { entry, triangle: hit.faceIndex };
      if (map.matrixAutoUpdate) map.updateMatrix();
      const face = surfaceFace(entry, hit.faceIndex);
      const weights = hit.barycoord.toArray();
      const pixel = imagePoint(interpolate(face.transformed, weights), entry.modes);
      if (textured && (material.alphaTest || material.transparent)) {
        const [x,y] = pixelAt(pixel, source.size);
        alpha.clearRect(0,0,1,1);
        alpha.drawImage(source.image,x,y,1,1,0,0,1,1);
        const opacity = material.opacity * alpha.getImageData(0,0,1,1).data[3]/255;
        if (!opacity || opacity < material.alphaTest) continue;
      }
      return { ...face, weights, pixel };
    }
  }

  function paint() {
    if (!atlas) return;
    const ctx = tile.getContext("2d"), [w,h] = atlas.size;
    const fit = zoom.value === "fit" && region.fit();
    span = fit ? fit.span : Math.max(w,h) / (Number(zoom.value) || 1);
    const scale = tile.width / span;
    const centerPoint = fit ? fit.point : point;
    origin = [w,h].map((n,i) => n < span ? (n-span)/2 :
      Math.max(0,Math.min(n-span,(centerPoint?.[i] ?? .5)*n-span/2)));
    const screen = p => p.map((v,i) => (v*atlas.size[i]-origin[i])*scale);
    ctx.clearRect(0,0,tile.width,tile.height);
    ctx.drawImage(atlas.image,-origin[0]*scale,-origin[1]*scale,w*scale,h*scale);
    region.draw(ctx,screen,scale);
    if (!point) return;
    const corners = [];
    if (selected) {
      const { transformed, entry, weights } = selected;
      const center = interpolate(transformed, weights);
      for (const v of transformed) {
        // Project onto the clicked tile instead of drawing across a repeat seam.
        const local = v.map((x,i) => point[i] + (x-center[i]) *
          (entry.modes[i] === "mirror" && Math.floor(center[i])%2 ? -1 : 1));
        corners.push(screen(local));
      }
    }
    mark(ctx, ...screen(point), corners, false);
  }

  function select(p, direct, message = "") {
    point = p;
    notice = message;
    const pixel = p && pixelAt(p,atlas.size);
    fields.forEach((field,i) => {
      field.value = pixel?.[i] ?? "";
      field.max = atlas ? atlas.size[i]-1 : 0;
    });
    const result = p ? lookup(atlas,p) : { hits: [] };
    hits = result.hits;
    hits.sort((a,b)=>Number(region.includes(b.entry))-Number(region.includes(a.entry)));
    if (result.skipped) notice += " 部分 UV 缺失或平铺过多，反查不完整。";
    if (direct) {
      const index = hits.findIndex(h => h.entry === direct.entry && h.triangle === direct.triangle &&
        h.weights.every((w,i) => Math.abs(w-direct.weights[i]) < 1e-5));
      if (index < 0) {
        hits.unshift(direct);
        notice += " 此处 UV 退化或超出边界，反查可能不完整。";
      } else hits.unshift(...hits.splice(index,1));
    }
    choice.replaceChildren();
    hits.forEach((h,i) => choice.add(new Option((i+1) + "/" + hits.length + " · " + h.entry.part.name + " · △" + h.triangle, i)));
    choice.hidden = hits.length < 2;
    selected = hits[0];
    ui("UVFocus").disabled = !selected;
    region.update(selected?.entry,point);
    paint();
  }

  function choose(index, image) {
    side = index;
    const { atlases } = model(side);
    atlas = image ?? atlases[0];
    region.reset(atlas);
    atlasSelect.replaceChildren();
    atlases.forEach((a,i) => {
      const names = [...new Set(a.entries.map(e => e.material.name))];
      const label = names.length > 1 ? names.length + " 种材质共用 · " + names.join(" / ") : names[0];
      const option = new Option("图 " + (a.imageIndex ?? i) + " · " + label, i);
      option.title = names.join("\n");
      atlasSelect.add(option);
    });
    atlasSelect.value = String(atlases.indexOf(atlas));
    tile.hidden = ui("Pixel").hidden = !atlas;
    ui("UVSide").value = String(side);
    zoom.value = "1";
    select(null);
  }

  function toggle(enable, panels) {
    button.setAttribute("aria-pressed", String(enable));
    panel.hidden = !enable;
    ui("Review").classList.toggle("locating", enable);
    if (enable) {
      ui("UVSide").replaceChildren(...panels.map(i => new Option(labels[i],i)));
      ui("UVSide").hidden = panels.length < 2;
      choose(panels[0]);
    } else {
      hits = [];
      atlas = selected = point = null;
      region.reset(null);
      choice.replaceChildren();
      info.textContent = "";
    }
  }

  function locate(hit, camera, surface) {
    if (side !== hit.side) choose(hit.side);
    const data = cast(camera, hit.pointer, surface);
    if (!data) select(null, null, "没有点到可见表面。");
    else if (!data.pixel) select(null, null, data.entry.part.name + " · △" + data.triangle + " 缺少底色图或对应 UV。");
    else {
      if (atlas !== data.entry.atlas) choose(side, data.entry.atlas);
      if (zoom.value === "1" || zoom.value === "fit") zoom.value = "4";
      select(data.pixel,data);
    }
  }

  on(ui("UVSide"), "change", () => { choose(Number(ui("UVSide").value)); redraw(); });
  on(atlasSelect, "change", () => { choose(side,model(side).atlases[Number(atlasSelect.value)]); redraw(); });
  on(zoom, "change", paint);
  on(choice, "change", () => { selected = hits[Number(choice.value)]; region.update(selected?.entry,point); paint(); redraw(); });
  on(ui("UVFocus"), "click", () => { pause(); focus(camera => projection(selected,camera).point); });
  on(ui("Pixel"), "submit", event => {
    event.preventDefault();
    if (!atlas) return;
    pause();
    if (zoom.value === "1" || zoom.value === "fit") zoom.value = "4";
    select(fields.map((field,i) => (field.valueAsNumber + .5) / atlas.size[i]));
    redraw();
  });
  on(tile, "click", event => {
    if (!atlas) return;
    pause();
    const rect = tile.getBoundingClientRect();
    const p = [event.clientX-rect.left,event.clientY-rect.top].map((v,i) =>
      (origin[i] + v*span/rect.width)/atlas.size[i]);
    if (p.some(v => v<0 || v>=1)) return;
    if (region.pick(p,span/tile.width)) return;
    select(p);
    redraw();
  });

  function decorate(ctx, camera, panels, surface) {
    const lines = [], slot = panels.indexOf(side);
    let status;
    if (atlas) lines.push(atlas.size.join(" × ") + " · " + atlas.entries.length + " 个图元使用此图");
    if (selected) {
      const { corners, point: p } = projection(selected,camera);
      const h = describe(selected);
      if (!visible(selected.entry.part.mesh)) status = "组件已隐藏";
      else if (Math.max(Math.abs(p.x),Math.abs(p.y),Math.abs(p.z)) > 1) status = "在画面外";
      else {
        const front = cast(camera,p,surface);
        const clear = front?.entry === selected.entry && front.triangle === selected.triangle;
        status = clear ? "当前可见" : "可能被遮挡或背向镜头";
        const screen = v => [(slot+(1+v.x)/2)*size, header+(1-v.y)*size/2];
        ctx.save();
        ctx.beginPath();
        ctx.rect(slot*size,header,size,size);
        ctx.clip();
        mark(ctx,...screen(p),corners.map(screen),!clear);
        ctx.restore();
      }
      lines.push("命中 " + hits.length + " 处 · " + status + (selected.entry.material.transparent ? " · 透明层需复核" : ""));
      if (!region.includes(selected.entry)) lines.push("选中位置在检查范围外。");
      lines.push(h.name + " · △" + h.triangle, "材质 " + (h.materialIndex ?? "—") + " · " + h.material, "UV" + h.channel + "  " + h.uv.map(v => v.toFixed(5)).join(", "));
    } else if (!notice) lines.push(!atlas ? "当前版本无可用底色图。" : point ? "未找到覆盖此点的三角面。" : "点模型或底色图开始定位。");
    if (notice) lines.push(notice);
    info.textContent = lines.join("\n");
    return { side, region:region.record(), image: atlas?.imageIndex, imageName: atlas?.name, size: atlas?.size, point,
      pixel: point && pixelAt(point,atlas.size), selected: hits.indexOf(selected), status, notice, hits: hits.map(describe) };
  }
  toggle(false);
  return { active, toggle, locate, decorate };
}
