// SPDX-License-Identifier: Apache-2.0
import * as THREE from "three";
import { angles, backgrounds, presets, previewBackground, profiles, resolveLighting } from "./lighting_settings.js";

const storageKey = "studio.proportion.lighting.v1";
let current = presets.original;
let liveBg = "auto";
const changes = new EventTarget();
const rad = THREE.MathUtils.degToRad;
const up = new THREE.Vector3(0, 1, 0);

export function lightingSnapshot(profile = "vrm") {
  return { profile, ...current, ...(current.native ? angles(profile) : {}),
    ...(profile === "weights" ? { Kelvin: 6500 } : {}) };
}

// Short-lived scenes (comparison pairs and inspection sheets) never subscribe globally.
export function createLights(scene, profile, { background, gray = false } = {}) {
  const p = profiles[profile];
  const fill = p.rim ? new THREE.HemisphereLight(0xffffff, 0xcfd4e3) : new THREE.AmbientLight();
  const key = new THREE.DirectionalLight();
  const rim = p.rim && new THREE.DirectionalLight();
  scene.add(fill, key);
  if (rim) scene.add(rim);
  scene.background = new THREE.Color();
  let previous, wasNeutral, resolved;
  function update(neutral = false, settings = current) {
    if (settings === previous && neutral === wasNeutral) return resolved;
    previous = settings;
    wasNeutral = neutral;
    const { Azimuth, Elevation } = settings;
    resolved = resolveLighting(profile, settings, { background, gray, neutral });
    key.intensity = resolved.direct;
    fill.intensity = resolved.fill;
    scene.environmentIntensity = resolved.environment;
    if (settings.native) key.position.fromArray(p.position);
    else key.position.setFromSphericalCoords(1, rad(90 - Elevation), rad(Azimuth));
    if (rim) {
      rim.intensity = resolved.rim;
      rim.position.fromArray(p.back);
      if (!settings.native) rim.position.applyAxisAngle(up, rad(Azimuth - angles(profile).Azimuth));
    }
    const { kelvin } = resolved;
    const tint = new THREE.Color(kelvin < 6500 ? 0xffb476 : 0xc1d9ff);
    const strength = kelvin < 6500 ? (6500 - kelvin) / 3500 : (kelvin - 6500) / 2500;
    key.color.set(0xffffff).lerp(tint, strength);
    fill.color.set(0xffffff).lerp(tint, strength * 0.7);
    fill.groundColor?.set(0xcfd4e3).multiply(fill.color);
    scene.background.set(resolved.background);
    return resolved;
  }
  update();
  return { update, key };
}

export function connectLights(scene, profile, { renderer, neutral } = {}) {
  const lights = createLights(scene, profile);
  function refresh() {
    const { exposure } = lights.update(neutral?.());
    scene.background.set(previewBackground(profile, liveBg, document.documentElement.dataset.theme));
    if (renderer) renderer.toneMappingExposure = exposure;
  }
  changes.addEventListener("change", refresh);
  window.addEventListener("studio-theme-change", refresh);
  refresh();
  return refresh;
}

export function lightingLabel(profile) {
  const mode = document.getElementById("lightMode").textContent;
  if (mode !== "自定义") return mode;
  const { Power, Contrast, Azimuth, Elevation, Kelvin, bg } = lightingSnapshot(profile);
  return `强度 ${Power}% · 对比 ${Contrast}% · ${Azimuth}° / ${Elevation}° · ${Kelvin} K · ${{ light: "浅灰", mid: "中灰", dark: "深灰" }[bg]}`;
}

export function setupLightingControls() {
  const panel = document.getElementById("lightPanel");
  const compare = document.getElementById("lightCompare");
  const sliders = [...panel.querySelectorAll("input")];
  const toggles = [...document.querySelectorAll("[data-lighting]")];
  const groupMode = document.getElementById("grpColorMode");
  const settings = { ...presets.original };
  const keyOf = input => input.id.slice("light".length);
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey));
    if (saved && Object.hasOwn(backgrounds, saved.bg)) {
      for (const input of sliders) {
        const name = keyOf(input), n = saved[name];
        if (Number.isInteger(n) && n >= +input.min && n <= +input.max) settings[name] = n;
      }
      settings.bg = saved.bg;
      // Older saves had just one background, defaulting to light.
      liveBg = saved.liveBg === "auto" || Object.hasOwn(backgrounds, saved.liveBg)
        ? saved.liveBg : saved.bg === "light" ? "auto" : saved.bg;
      settings.native = saved.native !== false && settings.Azimuth === 22 && settings.Elevation === 34;
    }
  } catch { /* Preferences are optional in private browsing. */ }

  let comparing = false, active;
  function syncPanel() {
    const profile = active?.dataset.lighting || "assembly";
    const values = lightingSnapshot(profile);
    const neutral = profile === "weights" || (profile === "groups" && groupMode.value !== "textured");
    if (neutral) values.Kelvin = 6500;
    let mode = "自定义";
    for (const button of panel.querySelectorAll("[data-light]")) {
      const preset = presets[button.dataset.light];
      const selected = Object.keys(preset).every(k => preset[k] === current[k]);
      button.setAttribute("aria-pressed", String(selected));
      if (selected) mode = button.textContent;
    }
    const inspection = !!active?.closest("dialog");
    const bg = inspection ? current.bg : liveBg;
    const group = panel.querySelector(".light-background");
    group.querySelector("span").textContent = inspection ? "检查图背景" : "预览背景";
    for (const button of panel.querySelectorAll("[data-bg]")) {
      button.hidden = inspection && button.dataset.bg === "auto";
      if (button.dataset.bg !== "auto") button.style.setProperty("--sample", backgrounds[button.dataset.bg]);
      button.setAttribute("aria-pressed", String(button.dataset.bg === bg));
    }
    for (const input of sliders) {
      const name = keyOf(input);
      input.value = values[name];
      const unit = { Power: "%", Contrast: "%", Kelvin: " K" }[name] || "°";
      input.nextElementSibling.value = input.value + unit;
    }
    for (const button of toggles) button.querySelector("span").textContent = mode;
    for (const control of panel.querySelectorAll("input, [data-bg], [data-light]")) control.disabled = comparing;
    document.getElementById("lightKelvin").disabled = comparing || neutral;
    panel.querySelector("p").textContent = profile === "weights" ? "各视角以镜头方向为 0°。权重图保持白光，便于读色。" :
      profile === "groups" ? "分组着色保持白光。切到原贴图可查看色温。" :
      "0° 为角色正前方。各视窗共用打光，仅影响预览和检查图。";
    if (!inspection) panel.querySelector("p").textContent += " 预览背景不影响检查图。";
    compare.disabled = !comparing && mode === "原光";
    compare.textContent = comparing ? "返回调光" : "对照原光";
    compare.setAttribute("aria-pressed", String(comparing));
  }

  groupMode.addEventListener("change", syncPanel);

  function render() {
    current = comparing ? presets.original : { ...settings };
    syncPanel();
    changes.dispatchEvent(new Event("change"));
    const dialog = active?.closest("dialog");
    if (dialog?.open) dialog.dispatchEvent(new Event("lightingchange"));
  }
  function change(values) {
    if (!("native" in values) && ("Azimuth" in values || "Elevation" in values)) {
      if (settings.native) Object.assign(settings, angles(active.dataset.lighting));
      settings.native = false;
    }
    Object.assign(settings, values);
    render();
    try { localStorage.setItem(storageKey, JSON.stringify({ ...settings, liveBg })); } catch { /* session only */ }
  }
  for (const input of sliders) input.oninput = () => change({ [keyOf(input)]: Number(input.value) });
  for (const button of panel.querySelectorAll("[data-light]")) button.onclick = () => change(presets[button.dataset.light]);
  for (const button of panel.querySelectorAll("[data-bg]")) button.onclick = () => {
    if (active.closest("dialog")) return change({ bg: button.dataset.bg });
    liveBg = button.dataset.bg;
    change({});
  };
  compare.onclick = () => { comparing = !comparing; render(); };

  function close() {
    panel.hidden = true;
    active?.setAttribute("aria-expanded", "false");
    if (comparing) { comparing = false; render(); }
    active = null;
  }
  const template = document.getElementById("lightToggle");
  for (const button of toggles) {
    const dialog = button.closest("dialog");
    const host = dialog || button.closest(".viewport-pane").querySelector(".stage-container");
    if (button !== template) {
      button.append(...template.cloneNode(true).childNodes);
      button.querySelector("span").removeAttribute("id");
    }
    button.classList.add("ghost-btn", "small-btn", "light-toggle");
    button.setAttribute("aria-expanded", "false");
    button.setAttribute("aria-controls", panel.id);
    button.onclick = () => {
      if (active === button) return close();
      close();
      active = button;
      host.append(panel);
      button.setAttribute("aria-expanded", "true");
      syncPanel();
      panel.hidden = false;
    };
    dialog?.addEventListener("close", () => { if (active === button) close(); });
  }
  function dismiss() {
    active?.focus();
    close();
  }
  document.getElementById("lightClose").onclick = dismiss;
  document.addEventListener("keydown", e => {
    if (e.key !== "Escape" || !active) return;
    if (!active.closest("dialog") && document.querySelector("dialog[open]")) return;
    e.preventDefault(); // Leave the enclosing inspection dialog open.
    dismiss();
  });
  document.addEventListener("beforetoggle", e => {
    if (e.target.tagName === "DIALOG" && e.newState === "open" && active) close();
  }, true);
  render();
  return close;
}
