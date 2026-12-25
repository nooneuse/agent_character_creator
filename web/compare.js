// SPDX-License-Identifier: Apache-2.0
import * as T from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { createLights } from "./preview_lighting.js";
import { presets, previewBackground } from "./lighting_settings.js";
import { readPair, localPair, partsFor } from "./comparison_models.js";
import { framing, watchViews, cameraRect } from "./comparison_core.js";

const ui = id => document.getElementById(id);
const stage = ui("stage"), line = ui("line"), canvas = stage.querySelector("canvas");
const query = new URLSearchParams(location.search);
const local = !query.has("project");
const { clamp, degToRad } = T.MathUtils;
const status = text => { ui("status").textContent = text; };
const pressed = (button, on) => button.setAttribute("aria-pressed", String(on));
function button(host, label, click) {
  const b = document.createElement("button");
  b.textContent = label;
  b.onclick = click;
  host.append(b);
  return b;
}

function components(parts, refresh) {
  const panel = ui("parts"), search = panel.querySelector("input");
  function expand(open) {
    panel.hidden = !open;
    ui("partsButton").setAttribute("aria-expanded", String(open));
    if (open) search.focus();
    else ui("partsButton").focus();
  }
  ui("partsButton").onclick = () => expand(panel.hidden);
  ui("close").onclick = () => expand(false);
  document.addEventListener("keydown", e => { if (e.key === "Escape" && !panel.hidden) expand(false); });
  const checks = parts.map(p => {
    const label = document.createElement("label"), box = document.createElement("input");
    box.type = "checkbox";
    box.onchange = () => { p.shown = box.checked; sync(); };
    label.append(box, p.name);
    ui("items").append(label);
    return { box, label, p };
  });
  search.oninput = () => {
    for (const { label, p } of checks) label.hidden = !p.name.toLowerCase().includes(search.value.toLowerCase());
  };
  const groups = [];
  function group(b, label, members, shortcut = false) {
    b.hidden = !members.length;
    b.onclick = () => {
      const show = members.every(p => !p.shown);
      members.forEach(p => { p.shown = show; });
      sync();
    };
    groups.push(() => {
      const n = members.filter(p => p.shown).length;
      b.textContent = shortcut ? (n ? "隐藏" : "显示") + label : label + " " + n + "/" + members.length;
      pressed(b, !n);
    });
  }
  const names = { head: "头部", hair: "头发组", upper_body: "上身", lower_body: "下身",
    upper_clothes: "上装", lower_clothes: "下装", upper_skin: "上身皮肤", lower_skin: "下身皮肤",
    accessories: "头饰", upper_accessories: "上身饰品", lower_accessories: "下身饰品" };
  for (const key of new Set(parts.flatMap(p => [...p.groups]))) {
    if (key !== "ornaments") group(button(ui("groups"), "", null), names[key] || key, parts.filter(p => p.groups.has(key)));
  }
  group(ui("hair"), "头发", parts.filter(p => p.groups.has("hair") && !p.groups.has("ornaments")), true);
  group(ui("ornaments"), "饰品", parts.filter(p => [...p.groups].some(k => /accessories|ornaments/.test(k))), true);
  function sync() {
    for (const { box, p } of checks) box.checked = p.shown;
    for (const update of groups) update();
    refresh();
  }
  ui("show").onclick = () => {
    parts.forEach(p => { p.shown = true; });
    search.value = "";
    search.oninput();
    sync();
  };
  sync();
}

function viewer({ labels, models, pairs, index, warning }) {
  if (pairs) {
    ui("warning").hidden = !warning;
    ui("warning").textContent = warning;
    ui("project").textContent = query.get("project");
    pairs.forEach((p, i) => ui("pair").add(new Option((p.changed ? "● " : "") + p.label, i)));
    ui("pair").value = index;
    ui("pair").hidden = pairs.length < 2;
    ui("pair").onchange = () => {
      query.set("index", ui("pair").value);
      location.assign("/compare.html?" + query);
    };
  }
  let views = [];
  const bounds = new T.Box3();
  for (const { model } of models) {
    const box = new T.Box3().setFromObject(model, true);
    if (box.isEmpty()) throw Error("有一版模型没有几何数据。");
    bounds.union(box);
  }
  const frames = framing(bounds.min.toArray(), bounds.max.toArray(), models[0].pivot);
  const { parts, style } = partsFor(models);
  const renderer = new T.WebGLRenderer({ canvas, antialias: true });
  renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
  renderer.toneMapping = T.ACESFilmicToneMapping;
  renderer.setScissorTest(true);
  const pmrem = new T.PMREMGenerator(renderer);
  const room = new RoomEnvironment();
  const env = pmrem.fromScene(room, 0.04).texture;
  room.dispose();
  pmrem.dispose();
  const scenes = models.map(({ model }) => {
    const scene = new T.Scene();
    scene.add(model);
    scene.environment = env;
    return { scene, lights: createLights(scene, "assembly") };
  });
  const camera = new T.OrthographicCamera(), target = new T.Vector3();
  const scale = frames.full[4];
  let mode = "split", divider = 0.5, az, el, span, unit, frame, gray = false, wire = false, mark = false;
  let lighting, pending = false, width = 0, height = 0;
  function request() {
    if (!pending) requestAnimationFrame(() => draw());
    pending = true;
  }
  function draw(exporting = false) {
    pending = false;
    const w = stage.clientWidth, h = stage.clientHeight;
    if (!w || !h) return;
    if (width !== w || height !== h) {
      width = w;
      height = h;
      renderer.setSize(w, h, false);
    }
    const half = Math.max(1, Math.floor(w / 2)), split = mode === "split";
    const cut = split ? half : Math.round(w * divider);
    const rect = cameraRect(split ? half : w, h, span);
    unit = rect.unit;
    const distance = 2 * (scale + target.distanceTo(bounds.getCenter(new T.Vector3())));
    camera.position.setFromSphericalCoords(distance, degToRad(90 - el), degToRad(az)).add(target);
    camera.lookAt(target);
    Object.assign(camera, { left: -rect.x, right: rect.x, top: rect.y, bottom: -rect.y,
      near: distance / 1000, far: distance * 2 });
    camera.updateProjectionMatrix();
    for (const [i, { scene, lights }] of scenes.entries()) {
      if (mode === (i ? "before" : "after")) continue;
      renderer.toneMappingExposure = lights.update(gray, lighting).exposure;
      const bg = ui("bg").value;
      scene.background.set(bg === "auto"
        ? previewBackground("assembly", bg, exporting ? "light" : document.documentElement.dataset.theme)
        : bg);
      renderer.setViewport(split && i ? half : 0, 0, split ? half : w, h);
      const both = split || mode === "wipe";
      renderer.setScissor(both && i ? cut : 0, 0, both ? (i ? w - cut : cut) : w, h);
      renderer.render(scene, camera);
    }
    line.style.left = 100 * divider + "%";
    line.setAttribute("aria-valuenow", Math.round(divider * 100));
    ui("readout").textContent = Math.round(az) + "° / " + Math.round(el) + "°";
    ui("zoom").value = Math.log2(scale / span);
    ui("zoom").nextElementSibling.value = (scale / span).toFixed(2) + "×";
    for (const b of ui("angles").children) pressed(b, +b.dataset.az === az && +b.dataset.el === el);
  }
  function refresh() {
    const counts = style(gray, mark, wire);
    ui("legend").hidden = !mark;
    if (mark) ui("legend").textContent = "局部几何 · 左蓝 " + counts[0] + " 面 / 右橙 " + counts[1] + " 面";
    pressed(ui("wire"), wire);
    pressed(ui("gray"), gray);
    pressed(ui("mark"), mark);
    request();
  }
  function choose(value) {
    mode = value;
    for (const b of ui("mode").children) pressed(b, b.value === value);
    line.hidden = mode !== "wipe";
    ui("left").hidden = mode === "after";
    ui("right").hidden = mode === "before";
    request();
  }
  function setView(view) {
    frame = view;
    target.fromArray(view, 1);
    [span, az, el] = view.slice(4);
    for (const b of ui("regions").children) pressed(b, b.view === view);
    request();
  }
  function addView(view) {
    const b = button(ui("regions"), view[0], () => setView(view));
    b.view = view;
    b.title = view[0];
  }
  for (const [name, a, e] of [["正面",0,0],["左侧",90,0],["左后",135,0],["背面",180,0],
    ["右后",-135,0],["右侧",-90,0],["俯视",0,55],["仰视",0,-55]]) {
    const b = button(ui("angles"), name, () => { az = a; el = e; request(); });
    b.dataset.az = a;
    b.dataset.el = e;
  }
  function currentView(title) {
    return [title, ...[...target.toArray(), span, az, el].map(n => +n.toFixed(7))];
  }
  function saveViews(list) {
    const hash = new URLSearchParams({ views: JSON.stringify(list) });
    history.replaceState(null, "", "#" + hash);
  }
  ui("observe").onclick = () => {
    const shot = currentView("当前视角");
    const rest = views.filter(v => v.slice(1).some((n, i) => Math.abs(n - shot[i + 1]) >= 1e-7));
    const hash = new URLSearchParams({ views: JSON.stringify([shot, ...rest.slice(0, 15)]) });
    ui("observe").href = "/observe.html#" + hash;
  };
  ui("save").onclick = () => {
    if (views.length >= 16) return status("最多可添加 16 个机位。");
    const name = prompt("机位名称（最多 28 字）", "机位 " + (views.length + 1))?.trim();
    if (!name) return;
    const view = currentView(name.slice(0, 28));
    views.push(view);
    addView(view);
    setView(view);
    saveViews(views);
    ui("regions").lastChild.scrollIntoView({ block: "nearest", inline: "nearest" });
  };
  ui("link").hidden = !pairs;
  ui("link").onclick = async () => {
    const shot = currentView("当前视角");
    const same = views.find(v => v.slice(1).every((n, i) => Math.abs(n - shot[i + 1]) < 1e-7));
    const list = [same || shot, ...views.filter(v => v !== same)];
    if (list.length > 16) return status("已满 16 个机位，请选中已有机位再复制。");
    saveViews(list);
    try {
      await navigator.clipboard.writeText(location.href);
      status("机位链接已复制。新开页面时显示两版原始材质与全部组件。");
    } catch { status("机位已写入地址栏，请复制当前网址。"); }
  };
  ui("png").onclick = () => {
    draw(true);
    const output = document.createElement("canvas");
    output.width = canvas.width;
    const noteHeight = warning ? Math.round(32 * canvas.height / height) : 0;
    output.height = canvas.height + noteHeight;
    const ctx = output.getContext("2d");
    if (warning) {
      ctx.fillStyle = "#3d3023";
      ctx.fillRect(0, 0, canvas.width, noteHeight);
      ctx.fillStyle = "#ffdb98";
      ctx.font = Math.round(noteHeight * 0.44) + "px sans-serif";
      ctx.fillText(warning, 12, noteHeight * 0.66, canvas.width - 24);
    }
    ctx.translate(0, noteHeight);
    ctx.drawImage(canvas, 0, 0);
    // Restore before the next paint to avoid flashing a light frame in the dark UI.
    if (ui("bg").value === "auto" && document.documentElement.dataset.theme === "dark") draw();
    ctx.scale(canvas.width / width, canvas.height / height);
    const root = stage.getBoundingClientRect();
    if (!line.hidden) {
      ctx.fillStyle = "white";
      ctx.fillRect(width * divider, 0, 2, height);
    }
    ctx.font = "13px sans-serif";
    for (const badge of stage.querySelectorAll(".badge:not([hidden])")) {
      const r = badge.getBoundingClientRect(), x = r.left - root.left, y = r.top - root.top;
      ctx.fillStyle = "#151928de";
      ctx.fillRect(x, y, r.width, r.height);
      ctx.fillStyle = "white";
      ctx.fillText(badge.textContent, x + 10, y + 19, r.width - 18);
    }
    const a = document.createElement("a");
    a.download = "studio-compare.png";
    a.href = output.toDataURL();
    a.click();
  };
  function light() {
    lighting = { ...presets[ui("light").value], Power: +ui("power").value };
    ui("power").nextElementSibling.value = lighting.Power + "%";
    request();
  }
  ui("power").oninput = light;
  ui("light").onchange = () => {
    ui("power").value = presets[ui("light").value].Power;
    light();
  };
  window.addEventListener("studio-theme-change", request);
  ui("bg").onchange = request;
  ui("wire").onclick = () => { wire = !wire; refresh(); };
  ui("gray").onclick = () => { gray = !gray; refresh(); };
  ui("mark").onclick = () => { mark = !mark; refresh(); };
  for (const b of ui("mode").children) b.onclick = () => choose(b.value);
  ui("left").textContent = labels[0];
  ui("right").textContent = labels[1];
  function resetDisplay() {
    divider = 0.5;
    gray = wire = mark = false;
    ui("bg").selectedIndex = ui("light").selectedIndex = 0;
    ui("light").onchange();
    ui("show").click();
    ui("parts").hidden = true;
    ui("partsButton").setAttribute("aria-expanded", "false");
    choose("split");
  }
  ui("reset").onclick = () => { resetDisplay(); setView(views[0] || frames.full); };
  canvas.ondblclick = () => setView(frame);
  function zoom(value) {
    span = scale / 2 ** clamp(value, -3, 7);
    request();
  }
  ui("zoom").oninput = e => zoom(+e.target.value);
  canvas.onwheel = e => {
    e.preventDefault();
    zoom(Math.log2(scale / span) - e.deltaY * 0.002);
  };
  line.onkeydown = e => {
    if (!["ArrowLeft", "ArrowRight"].includes(e.key)) return;
    e.preventDefault();
    divider = clamp(divider + (e.key === "ArrowLeft" ? -0.02 : 0.02), 0.02, 0.98);
    request();
  };
  const pointers = new Map();
  for (const surface of [canvas, line]) {
    surface.oncontextmenu = e => e.preventDefault();
    surface.onpointerdown = e => {
      surface.setPointerCapture(e.pointerId);
      pointers.set(e.pointerId, { x: e.clientX, y: e.clientY, pan: e.button === 2 || e.shiftKey });
    };
    surface.onpointermove = e => {
      const p = pointers.get(e.pointerId);
      if (!p) return;
      const x = e.clientX, y = e.clientY, dx = x - p.x, dy = y - p.y;
      if (surface === line) divider = clamp((x - stage.getBoundingClientRect().left) / width, 0.02, 0.98);
      else if (pointers.size === 2) {
        const other = [...pointers.values()].find(v => v !== p);
        const dist = (x, y) => Math.max(2, Math.hypot(x - other.x, y - other.y));
        zoom(Math.log2(scale / span * dist(x, y) / dist(p.x, p.y)));
      } else if (p.pan) {
        target.add(new T.Vector3(-dx * unit, dy * unit, 0).applyQuaternion(camera.quaternion));
      } else {
        az = ((az - dx * 0.38 + 540) % 360) - 180;
        el = clamp(el + dy * 0.35, -89, 89);
      }
      p.x = x;
      p.y = y;
      request();
    };
    surface.onlostpointercapture = surface.onpointercancel = surface.onpointerup = e => pointers.delete(e.pointerId);
  }
  components(parts, refresh);
  ui("mode").hidden = false;
  ui("files").hidden = true;
  ui("choose").hidden = !local;
  ui("choose").onclick = () => location.assign("/compare.html");
  for (const el of [ui("workspace"), stage, ui("tools"), ui("controls"), document.querySelector("footer")]) el.hidden = false;
  resetDisplay();
  new ResizeObserver(request).observe(stage);
  watchViews(window, (linked, message) => {
    views = linked;
    ui("regions").replaceChildren();
    for (const view of [...Object.values(frames), ...views]) addView(view);
    setView(views[0] || frames.full);
    status(message);
  });
}

async function start(load) {
  try {
    status("正在读取两版模型…");
    viewer(await load());
  } catch (err) { status("无法对照 · " + err.message); }
}

ui("mode").hidden = true;
if (local) {
  status("");
  ui("files").hidden = false;
  ui("files").onsubmit = e => {
    e.preventDefault();
    const files = [...ui("files").querySelectorAll("input")].map(input => input.files[0]);
    const submit = ui("files").querySelector("button");
    submit.disabled = true;
    start(() => localPair(files)).finally(() => { submit.disabled = false; });
  };
} else start(() => readPair(query));
