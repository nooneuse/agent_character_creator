// SPDX-License-Identifier: Apache-2.0
import { inspectNormals } from "./normal_inspection.js";
import { resolveLighting } from "/lighting_settings.js";
import { lightingLabel, lightingSnapshot } from "/preview_lighting.js";
import * as THREE from "three";

const modes = {
  studio: ["正常材质", "当前场景的灯光与材质"],
  base: ["无光照底色", "底色贴图与颜色因子，检查串色与残影"],
  normals: ["法线偏离", "红 · 反向　橙 · 近切向　紫 · 未测　蓝灰 · 无明显偏离"],
  clay: ["灰模", "忽略透明与贴图，检查轮廓与遮挡"],
  material: ["材质", "按源材质着色，点击确认名称"],
  part: ["分件", "按模型节点着色，合并件无法再细分"],
  wire: ["线框", "检查三角面走向、接缝和狭长面"],
};

function partOf(mesh) {
  // GLTFLoader wraps multi-primitive nodes in a Group.
  return mesh.parent?.isGroup && (mesh.parent.userData?.acc_orig_name || mesh.parent.userData?.acc_texture_group)
    ? mesh.parent : mesh;
}

function alternate(mode, source, mesh, colors) {
  const options = { side: source.side, toneMapped: false, visible: source.visible && !source.isOutline };
  if (mode === "clay") return new THREE.MeshLambertMaterial({ ...options, color: 0xbbbdd0 });
  if (mode === "base") return new THREE.MeshBasicMaterial({
    ...options, map: source.map || null, color: source.color || 0xffffff, opacity: source.opacity,
    transparent: source.transparent, alphaTest: source.alphaTest, vertexColors: source.vertexColors,
  });
  if (mode === "surface") return new THREE.MeshBasicMaterial({ ...options, color: 0xf5f6ff,
    polygonOffset: true, polygonOffsetFactor: 1, polygonOffsetUnits: 1 });
  if (mode === "wire") return new THREE.MeshBasicMaterial({ ...options, wireframe: true, color: 0x394568 });
  const key = mode === "material" ? (source.userData.previewSource ?? source) : mode === "primitive" ? mesh : partOf(mesh);
  if (!colors.has(key)) colors.set(key, new THREE.Color().setHSL((.67 + colors.size * .618034) % 1, .67, .55, THREE.SRGBColorSpace));
  return new THREE.MeshBasicMaterial({ ...options, color: colors.get(key) });
}

// Only swap materials for a synchronous draw. The VRM owns its textures, rig and morph targets.
export function renderMode(meshes, mode, draw) {
  const originals = new Map(), colors = new Map(), temporary = new Map();
  try {
    if (mode !== "studio") for (const mesh of meshes) {
      const material = mesh.material;
      originals.set(mesh, material);
      const replace = source => {
        const key = mode === "part" || mode === "primitive" ? mesh.id + "/" + source.id : source;
        if (!temporary.has(key)) temporary.set(key, alternate(mode, source, mesh, colors));
        return temporary.get(key);
      };
      mesh.material = Array.isArray(material) ? material.map(replace) : replace(material);
    }
    draw();
  } finally {
    for (const [mesh, original] of originals) mesh.material = original;
    for (const material of temporary.values()) material.dispose();
  }
}

export function setupVisualInspection(button, renderer, scene, snapshot) {
  const dialog = document.getElementById("visualCheck");
  const el = key => document.getElementById("vc" + key);
  button.onclick = () => {
    const { camera, roots, id, revision, label, profile = "vrm", inspectUV } = snapshot();
    el("UV").hidden = true;
    const meshes = [];
    for (const root of roots) root.traverseVisible(o => { if (o.isMesh && o.material) meshes.push(o); });
    if (!meshes.length) return;
    const view = camera.clone();
    const panes = ["Left", "Right"].map(side => [el(side), el(side + "Mode")]);
    const group = el("Group"), panel = el("Normals");
    let normals;
    const hasNormals = () => panes.some(([, select]) => select.value === "normals");
    function updateNormals() {
      panel.hidden = !hasNormals();
      if (panel.hidden) return;
      if (!normals) {
        normals = inspectNormals(meshes, partOf);
        group.replaceChildren(new Option("全部网格", ""));
        for (const key of normals.groups) group.add(new Option(key, key));
      }
      el("Counts").textContent = normals.summary(group.value);
    }
    function changeMode() {
      el("Pick").textContent = "点击画面查看网格与材质，滚轮放大，拖动平移。";
      el("UV").hidden = true;
      resetSamples();
      updateNormals();
      paint();
    }
    group.onchange = changeMode;
    el("Report").onclick = () => {
      const data = { id, revision, label, space: "mesh", unit: "triangle corner",
        group: group.value || null, thresholds: { opposedBelow: 0, grazingBelow: .30 }, meshes: normals.report(group.value) };
      const a = document.createElement("a");
      a.download = [id, revision, label, "normals"].join("-") + ".json";
      a.href = URL.createObjectURL(new Blob([JSON.stringify(data)], { type: "application/json" }));
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    };
    const { width, height } = renderer.domElement;
    let x = .5, y = .5, zoom = 1, drag, pending;
    const toggle = el("Light");
    toggle.dataset.lighting = profile;
    let identity;
    function updateIdentity() {
      identity = [id, "rev " + revision, label, lightingLabel(profile)].join(" · ");
      el("Identity").textContent = identity;
    }
    el("Pick").textContent = "点击画面查看网格与材质，滚轮放大，拖动平移。";
    el("Zoom").value = 1;

    function schedule() {
      if (!pending) pending = requestAnimationFrame(paint);
    }

    function paint(showMarkers = true) {
      cancelAnimationFrame(pending);
      pending = null;
      const limit = .5 / zoom;
      x = THREE.MathUtils.clamp(x, limit, 1-limit);
      y = THREE.MathUtils.clamp(y, limit, 1-limit);
      view.setViewOffset(width, height, (x-limit)*width, (y-limit)*height, width/zoom, height/zoom);
      el("Factor").textContent = zoom.toFixed(1) + "×";
      for (const [canvas, select] of panes) {
        // This inspection borrows the live scene. Keep both panes and saved PNGs
        // on the inspection backdrop, preserving the null background of the wire pass.
        const draw = () => {
          const live = scene.background;
          try {
            if (live) scene.background = new THREE.Color(resolveLighting(profile, lightingSnapshot(profile)).background);
            renderer.render(scene, view);
          } finally {
            scene.background = live;
          }
        };
        if (select.value === "normals") {
          normals.render(group.value, draw);
        } else if (select.value === "wire") {
          // Keep the surface depth so the back of the skull cannot obscure lip edges.
          renderMode(meshes, "surface", draw);
          const { background } = scene, { autoClear } = renderer;
          try {
            scene.background = null;
            renderer.autoClear = false;
            renderMode(meshes, "wire", draw);
          } finally {
            scene.background = background;
            renderer.autoClear = autoClear;
          }
        } else renderMode(meshes, select.value, draw);
        const ctx = canvas.getContext("2d");
        ctx.drawImage(renderer.domElement, 0, 0, width, height);
        if (showMarkers) markers.forEach(([u, v], index) => {
          const px = ((u-x)*zoom+.5)*width, py = ((v-y)*zoom+.5)*height;
          if (px < 0 || px >= width || py < 0 || py >= height) return;
          ctx.save();
          ctx.translate(px, py);
          ctx.scale(width/600, width/600);
          ctx.beginPath();
          ctx.arc(0, 0, 5, 0, 2*Math.PI);
          ctx.lineWidth = 4;
          ctx.strokeStyle = "white";
          ctx.stroke();
          ctx.lineWidth = 2;
          ctx.strokeStyle = ctx.fillStyle = index ? "#a32e55" : "#4031b9";
          ctx.stroke();
          ctx.font = "bold 14px sans-serif";
          ctx.strokeStyle = "white";
          ctx.strokeText("AB"[index], 7, -6);
          ctx.fillText("AB"[index], 7, -6);
          ctx.restore();
        });
        canvas.nextElementSibling.textContent = modes[select.value][1];
      }
    }

    let sampling = false, first;
    const markers = [];
    const samples = el("Samples");
    function resetSamples() {
      first = null;
      markers.length = 0;
      samples.textContent = sampling ? "依次点击 A、B 两处表面，建议选正常材质和无光照底色。取屏幕 5 × 5 均值，避开轮廓。" : "";
      el("Sample").textContent = sampling ? "结束取色" : "两点校色";
    }
    resetSamples();
    el("Sample").onclick = () => { sampling = !sampling; resetSamples(); paint(); };

    function sample(u, v, name) {
      // Read the clean image even if B overlaps the A marker.
      if (markers.length) paint(false);
      if (!first) markers.length = 0;
      markers.push([x+(u-.5)/zoom, y+(v-.5)/zoom]);
      const colors = panes.map(([canvas]) => {
        const x = Math.max(0, Math.min(width-5, Math.floor(u*width)-2));
        const y = Math.max(0, Math.min(height-5, Math.floor(v*height)-2));
        const pixels = canvas.getContext("2d").getImageData(x, y, 5, 5).data;
        return [0,1,2].map(c => {
          let sum = 0;
          for (let i = c; i < pixels.length; i += 4) sum += pixels[i];
          return Math.round(sum/25);
        });
      });
      if (!first) samples.replaceChildren();
      const row = document.createElement("div");
      row.append((first ? "B  " : "A  ") + name);
      colors.forEach((rgb,i) => {
        const chip = document.createElement("i");
        chip.style.background = "rgb(" + rgb + ")";
        row.append("　" + modes[panes[i][1].value][0], chip, rgb.join(" / "));
        if (first) row.append("　Δ " + rgb.map((c,j) => c-first[i][j]).join(" / "));
      });
      samples.append(row);
      if (first) samples.append("Δ 为 B − A 的屏幕 RGB 差值，受光照和材质影响。再次点击重新取样。");
      first = first ? null : colors;
      paint();
    }

    function pick(u, v, mode) {
      if (pending) paint();
      const ray = new THREE.Raycaster();
      ray.setFromCamera(new THREE.Vector2(2*u-1, 1-2*v), view);
      el("UV").hidden = true;
      const intersect = () => ray.intersectObjects(meshes, false)[0];
      const hit = mode === "normals" ? normals.render(group.value, intersect) : intersect();
      if (!hit) { el("Pick").textContent = "此处未命中模型"; return; }
      const obj = hit.object, node = partOf(obj);
      const slot = mode === "normals"
        ? obj.geometry.groups.find(g => hit.faceIndex*3 >= g.start && hit.faceIndex*3 < g.start+g.count)?.materialIndex
        : hit.face.materialIndex;
      const mat = Array.isArray(obj.material) ? obj.material[slot ?? 0] : obj.material;
      const data = node.userData, image = mat.map?.image;
      const textureGroup = data.acc_texture_group;
      const name = data.name || node.name;
      if (sampling) sample(u, v, [textureGroup, name || mat.name].filter(Boolean).join(" · "));
      const openUV = textureGroup && inspectUV?.(textureGroup, name);
      if (openUV) {
        el("UV").hidden = false;
        el("UV").onclick = () => {
          dialog.close();
          openUV();
        };
      }
      el("Pick").textContent = [name || "网格 " + node.id, data.acc_texture_group, mat.name || "材质 " + mat.id,
        image && image.width + " × " + image.height, hasNormals() && normals.describe(hit, group.value)].filter(Boolean).join(" · ");
    }

    for (const [canvas, select] of panes) {
      select.replaceChildren(...Object.entries(modes)
        .filter(([key]) => key !== "normals" || profile === "assembly" || profile === "candidates")
        .map(([value, [title]]) => new Option(title, value)));
      select.value = canvas === el("Left") ? "studio" : "base";
      select.onchange = changeMode;
      canvas.width = width;
      canvas.height = height;
      canvas.onpointerdown = e => {
        canvas.setPointerCapture(e.pointerId);
        drag = { x, y, u: e.clientX, v: e.clientY };
      };
      canvas.onpointermove = e => {
        if (!drag || zoom === 1) return;
        x = drag.x - (e.clientX-drag.u)/canvas.clientWidth/zoom;
        y = drag.y - (e.clientY-drag.v)/canvas.clientHeight/zoom;
        schedule();
      };
      canvas.onpointerup = e => {
        if (drag && Math.hypot(e.clientX-drag.u, e.clientY-drag.v) < 4)
          pick(e.offsetX/canvas.clientWidth, e.offsetY/canvas.clientHeight, select.value);
        drag = null;
      };
      canvas.onlostpointercapture = () => { drag = null; };
      canvas.onwheel = e => {
        e.preventDefault();
        const old = zoom;
        zoom = THREE.MathUtils.clamp(zoom*Math.exp(-e.deltaY*.003), 1, 16);
        x += (e.offsetX/canvas.clientWidth-.5)*(1/old-1/zoom);
        y += (e.offsetY/canvas.clientHeight-.5)*(1/old-1/zoom);
        el("Zoom").value = zoom;
        schedule();
      };
    }
    el("Zoom").oninput = e => { zoom = +e.target.value; paint(); };
    el("Reset").onclick = () => { el("Zoom").value = zoom = 1; paint(); };
    el("Save").onclick = () => {
      if (pending) paint();
      const out = document.createElement("canvas");
      out.width = width*2+36;
      out.height = height+96+markers.length*28 + (hasNormals() ? 30 : 0);
      const ctx = out.getContext("2d");
      ctx.fillStyle = "#fff";
      ctx.fillRect(0, 0, out.width, out.height);
      ctx.fillStyle = "#292844";
      ctx.font = "20px sans-serif";
      ctx.fillText(identity + " · " + el("Factor").textContent, 12, 28, out.width-24);
      panes.forEach(([canvas, select], i) => {
        const pos = 12+i*(width+12);
        const mode = modes[select.value];
        ctx.fillText(mode[0] + (select.value === "normals" ? " · " + mode[1] : ""), pos, 62, width);
        ctx.drawImage(canvas, pos, 76);
      });
      Array.from(samples.children).forEach((row, i) => {
        ctx.fillText(row.textContent, 12, height+102+28*i, out.width-24);
      });
      const a = document.createElement("a");
      if (hasNormals()) ctx.fillText((group.value || "全部网格") + " · " + el("Counts").textContent, 12, out.height-12, out.width-24);
      a.download = [id, revision, ...panes.map(([, s]) => s.value)].join("-") + ".png";
      a.href = out.toDataURL();
      a.click();
    };
    function relight() {
      updateIdentity();
      resetSamples();
      schedule();
    }
    dialog.addEventListener("lightingchange", relight);
    dialog.onclose = () => {
      dialog.removeEventListener("lightingchange", relight);
      cancelAnimationFrame(pending);
      normals?.dispose();
      group.onchange = el("Report").onclick = el("Sample").onclick = null;
      for (const [canvas, select] of panes) {
        canvas.width = canvas.height = 1;
        select.onchange = canvas.onpointerdown = canvas.onpointermove = canvas.onpointerup =
          canvas.onlostpointercapture = canvas.onwheel = null;
      }
      el("UV").onclick = el("Zoom").oninput = el("Reset").onclick = el("Save").onclick = dialog.onclose = null;
    };
    updateNormals();
    dialog.showModal();
    updateIdentity();
    paint();
  };
  return () => dialog.open;
}
