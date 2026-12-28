// SPDX-License-Identifier: Apache-2.0
// Run before styles load so even a saved override paints in the right scheme.
(() => {
  const root = document.documentElement;
  const key = "studio.theme.v1";
  const choices = { auto: "自动", light: "浅色", dark: "深色" };
  const dark = window.matchMedia?.("(prefers-color-scheme: dark)");
  const light = window.matchMedia?.("(prefers-color-scheme: light)");
  let preference = "auto", picker;
  try { preference = localStorage.getItem(key); } catch { /* Storage is optional. */ }

  function apply() {
    if (!Object.hasOwn(choices, preference)) preference = "auto";
    // A browser may report light for no preference. Fall back only if neither matches.
    const reported = dark?.matches ? "dark" : light?.matches ? "light" : null;
    const theme = preference === "auto" ? reported || "dark" : preference;
    if (picker) {
      picker.value = preference;
      picker.title = preference === "auto"
        ? reported ? "跟随浏览器 · " + choices[theme] : "未检测到外观偏好，默认深色"
        : "固定使用" + choices[theme] + "主题";
    }
    if (root.dataset.theme === theme) return;
    root.dataset.theme = theme;
    window.dispatchEvent(new Event("studio-theme-change"));
  }

  apply();
  for (const query of [dark, light]) query?.addEventListener?.("change", apply);
  window.addEventListener("storage", event => {
    if (event.key !== key && event.key !== null) return;
    preference = event.newValue;
    apply();
  });
  document.addEventListener("DOMContentLoaded", () => {
    picker = document.querySelector(".theme-picker");
    if (!picker) return; // Read-only comparisons replace the project toolbar.
    for (const [value, label] of Object.entries(choices)) {
      picker.add(new Option("主题 · " + label, value));
    }
    picker.onchange = () => {
      preference = picker.value;
      apply();
      try { localStorage.setItem(key, preference); } catch { /* Keep the tab override. */ }
    };
    apply();
  });
})();
