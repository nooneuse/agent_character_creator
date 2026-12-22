// SPDX-License-Identifier: Apache-2.0

// Recommendations are based on saved artifacts. Visiting a step never marks it done.
export function textureProgress(textures) {
  const rows = Object.values(textures.groups || {});
  const exported = rows.filter(row => row.group_glb?.exists);
  const missing = exported.filter(row => !row.texture_glb?.exists);
  const problem = rows.find(row => row.problem)?.problem;
  const total = exported.length;
  const ready = total > 0 && !missing.length && !problem;
  const assembled = !!(textures.character_blend_exists && textures.preview_exists);
  const current = assembled && !textures.preview_stale && !problem;
  const canAssemble = !!textures.classified_blend_exists && !problem;
  let next = "texture";
  if (ready && current) next = "proportion";
  else if (ready && canAssemble) next = "assemble";
  return { total, finished: total - missing.length, missing, problem, ready,
    assembled, current, canAssemble, next };
}

export function createStepNav(nav, onSelect) {
  const buttons = [...nav.querySelectorAll("button[data-step]")];
  for (const button of buttons) {
    button.addEventListener("click", () => onSelect(button.dataset.step));
  }
  return (selected, done, disabled) => {
    buttons.forEach((button, index) => {
      const step = button.dataset.step;
      button.disabled = disabled.includes(step);
      if (step === selected) button.setAttribute("aria-current", "step");
      else button.removeAttribute("aria-current");
      button.classList.toggle("done", done.includes(step));
      button.querySelector("span").textContent = done.includes(step) ? "✓" : index + 1;
    });
  };
}
