// SPDX-License-Identifier: Apache-2.0
import * as THREE from "three";

const modes = {
  studio: ["正常材质", "当前场景的灯光与材质"],
  base: ["无光照底色", "底色贴图与颜色因子，检查串色与残影"],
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
  const key = mode === "material" ? (source.userData.previewSource ?? source) : partOf(mesh);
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
        const key = mode === "part" ? mesh.id + "/" + source.id : source;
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
    const { camera, roots, id, revision, label, inspectUV } = snapshot();
    el("UV").hidden = true;
    const meshes = [];
    for (const root of roots) root.traverseVisible(o => { if (o.isMesh && o.material) meshes.push(o); });
    if (!meshes.length) return;
    const view = camera.clone();
    const panes = ["Left", "Right"].map(side => [el(side), el(side + "Mode")]);
    const { width, height } = renderer.domElement;
    let x = .5, y = .5, zoom = 1, drag, pending;
    const identity = [id, "rev " + revision, label].join(" · ");
    el("Identity").textContent = identity;
    el("Pick").textContent = "点击画面查看网格与材质，滚轮放大，拖动平移。";
    el("Zoom").value = 1;

    function schedule() {
      if (!pending) pending = requestAnimationFrame(paint);
    }

    function paint() {
      cancelAnimationFrame(pending);
      pending = null;
      const limit = .5 / zoom;
      x = THREE.MathUtils.clamp(x, limit, 1-limit);
      y = THREE.MathUtils.clamp(y, limit, 1-limit);
      view.setViewOffset(width, height, (x-limit)*width, (y-limit)*height, width/zoom, height/zoom);
      el("Factor").textContent = zoom.toFixed(1) + "×";
      for (const [canvas, select] of panes) {
        const draw = () => renderer.render(scene, view);
        if (select.value === "wire") {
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
        canvas.getContext("2d").drawImage(renderer.domElement, 0, 0, width, height);
        canvas.nextElementSibling.textContent = modes[select.value][1];
      }
    }

    function pick(u, v) {
      if (pending) paint();
      const ray = new THREE.Raycaster();
      ray.setFromCamera(new THREE.Vector2(2*u-1, 1-2*v), view);
      el("UV").hidden = true;
      const hit = ray.intersectObjects(meshes, false)[0];
      if (!hit) { el("Pick").textContent = "此处未命中模型"; return; }
      const obj = hit.object, node = partOf(obj);
      const mat = Array.isArray(obj.material) ? obj.material[hit.face.materialIndex] : obj.material;
      const data = node.userData, image = mat.map?.image;
      const group = data.acc_texture_group;
      const name = data.name || node.name;
      const openUV = group && inspectUV?.(group, name);
      if (openUV) {
        el("UV").hidden = false;
        el("UV").onclick = () => {
          dialog.close();
          openUV();
        };
      }
      el("Pick").textContent = [name || "网格 " + node.id, data.acc_texture_group, mat.name || "材质 " + mat.id,
        image && image.width + " × " + image.height].filter(Boolean).join(" · ");
    }

    for (const [canvas, select] of panes) {
      select.replaceChildren(...Object.entries(modes).map(([value, [title]]) => new Option(title, value)));
      select.value = canvas === el("Left") ? "studio" : "base";
      select.onchange = paint;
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
          pick(e.offsetX/canvas.clientWidth, e.offsetY/canvas.clientHeight);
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
      out.height = height+96;
      const ctx = out.getContext("2d");
      ctx.fillStyle = "#fff";
      ctx.fillRect(0, 0, out.width, out.height);
      ctx.fillStyle = "#292844";
      ctx.font = "20px sans-serif";
      ctx.fillText(identity + " · " + el("Factor").textContent, 12, 28, out.width-24);
      panes.forEach(([canvas, select], i) => {
        const pos = 12+i*(width+12);
        ctx.fillText(modes[select.value][0], pos, 62);
        ctx.drawImage(canvas, pos, 76);
      });
      const a = document.createElement("a");
      a.download = [id, revision, ...panes.map(([, s]) => s.value)].join("-") + ".png";
      a.href = out.toDataURL();
      a.click();
    };
    dialog.onclose = () => {
      cancelAnimationFrame(pending);
      for (const [canvas, select] of panes) {
        canvas.width = canvas.height = 1;
        select.onchange = canvas.onpointerdown = canvas.onpointermove = canvas.onpointerup =
          canvas.onlostpointercapture = canvas.onwheel = null;
      }
      el("UV").onclick = el("Zoom").oninput = el("Reset").onclick = el("Save").onclick = dialog.onclose = null;
    };
    dialog.showModal();
    paint();
  };
  return () => dialog.open;
}
