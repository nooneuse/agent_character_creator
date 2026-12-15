// SPDX-License-Identifier: Apache-2.0
// Positive X points right on the front view (the character's left). Positive Y looks up.
const directions = ["lookRight", "lookLeft", "lookUp", "lookDown"];
const labels = ["右", "左", "上", "下"];

export function gazeSupport(vrm, config) {
  const type = config?.type ?? "bone";
  const disabled = (message) => ({ message, available: [] });
  if (!config || !vrm?.lookAt) return disabled("未配置 VRM 视线");
  const bone = type === "bone";
  if (bone) {
    const left = vrm.humanoid.getRawBoneNode("leftEye");
    const right = vrm.humanoid.getRawBoneNode("rightEye");
    if (!left || !right || left === right) return disabled("骨骼驱动 · 缺少独立的左右眼骨");
  } else if (type !== "expression") {
    return disabled("无法识别视线驱动方式");
  }

  // Use the loaded bindings, even when an older project has no check report.
  const available = directions.filter((name, i) => {
    const range = i < 2 ? "HorizontalOuter" : i === 2 ? "VerticalUp" : "VerticalDown";
    if (config["rangeMap" + range]?.outputScale === 0) return false;
    if (bone) return i >= 2 || config.rangeMapHorizontalInner?.outputScale !== 0;
    const expr = vrm.expressionManager?.getExpression(name);
    return (expr?.binds ?? []).some((bind) => (bind.weight ?? 1) > 0);
  });
  const missing = labels.filter((_, i) => !available.includes(directions[i]));
  const status = missing.length ? `缺少${missing.join("、")}方向驱动` : "四向可试演";
  return { message: (bone ? "骨骼" : "表情") + "驱动 · " + status, available };
}

export function createGazePanel(root, canvas) {
  const controls = root.querySelector("fieldset");
  const pad = root.querySelectorAll("[data-gaze]");
  const modes = root.querySelectorAll("[data-gaze-mode]");
  const [horizontal, vertical] = root.querySelectorAll("input");
  const [xLabel, yLabel] = root.querySelectorAll("output");
  let lookAt, available = [], mode = "", phase = 0;
  let x, y;
  const canX = (v) => !v || available.includes(v > 0 ? "lookLeft" : "lookRight");
  const canY = (v) => !v || available.includes(v > 0 ? "lookUp" : "lookDown");

  function position(h, v) {
    const nextX = canX(h) ? Math.round(h) : 0;
    const nextY = canY(v) ? Math.round(v) : 0;
    if (nextX === x && nextY === y) return;
    x = nextX;
    y = nextY;
    horizontal.value = x;
    vertical.value = y;
    xLabel.textContent = x ? (x > 0 ? "角色左 " : "角色右 ") + Math.abs(x) + "%" : "居中";
    yLabel.textContent = y ? (y > 0 ? "上 " : "下 ") + Math.abs(y) + "%" : "居中";
    for (const button of pad) button.setAttribute("aria-pressed", button.dataset.gaze === `${x},${y}`);
  }

  function setMode(next) {
    mode = next;
    phase = 0;
    for (const button of modes) button.setAttribute("aria-pressed", button.dataset.gazeMode === mode);
  }

  function reset() {
    if (lookAt && mode) {
      lookAt.yaw = 0;
      lookAt.pitch = 0;
      lookAt.update(0);
    }
    setMode("");
    position(0, 0);
  }

  function load(vrm, config) {
    reset();
    const support = gazeSupport(vrm, config);
    available = support.available;
    lookAt = vrm?.lookAt;
    root.querySelector("[role=status]").textContent = vrm ? support.message : "等待加载模型";
    controls.disabled = !available.length;
    controls.hidden = !available.length;
    for (const button of pad) {
      const [h, v] = button.dataset.gaze.split(",").map(Number);
      button.disabled = !canX(h) || !canY(v);
    }
    for (const [slider, can] of [[horizontal, canX], [vertical, canY]]) {
      slider.min = can(-1) ? -100 : 0;
      slider.max = can(1) ? 100 : 0;
      slider.disabled = slider.min === slider.max;
    }
  }

  for (const button of pad) button.addEventListener("click", () => {
    const [h, v] = button.dataset.gaze.split(",").map(Number);
    if (!h && !v) return reset();
    setMode("manual");
    position(h, v);
  });
  for (const slider of [horizontal, vertical]) slider.addEventListener("input", () => {
    setMode("manual");
    position(+horizontal.value, +vertical.value);
  });
  for (const button of modes) button.addEventListener("click", () => {
    const next = button.dataset.gazeMode;
    if (next === mode) return reset();
    setMode(next);
    position(0, 0);
  });
  canvas.addEventListener("pointermove", (event) => {
    if (mode !== "pointer" || event.buttons) return;
    const rect = canvas.getBoundingClientRect();
    position(200 * (event.clientX - rect.left) / rect.width - 100,
             100 - 200 * (event.clientY - rect.top) / rect.height);
  });
  canvas.addEventListener("pointerleave", () => {
    if (mode === "pointer") position(0, 0);
  });

  function update(dt) {
    if (!mode || !lookAt) return;
    if (mode === "scan") {
      phase += dt * 1.3;
      position(100 * Math.sin(phase), 72 * Math.sin(phase * 2));
    }
    const applier = lookAt.applier;
    const pitchRange = y >= 0 ? applier.rangeMapVerticalUp : applier.rangeMapVerticalDown;
    lookAt.yaw = x / 100 * applier.rangeMapHorizontalOuter.inputMaxValue;
    lookAt.pitch = -y / 100 * pitchRange.inputMaxValue;
  }

  load(null);
  return { load, reset, update };
}
