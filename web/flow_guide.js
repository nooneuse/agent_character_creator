// SPDX-License-Identifier: Apache-2.0
import { createStepNav } from "./stage_guide.js";

const roles = ["head", "body"];
export const roleName = role => role === "head" ? "头部" : role === "body" ? "身体" : "通用";

export function approvableSlots(visible, review) {
  const unresolved = new Set(review.defects.filter(d => !d.resolved).map(d => d.slot));
  return visible.filter(i => i.url && !unresolved.has(i.slot) &&
    (review.slots[i.slot]?.status ?? "pending") === "pending").map(i => i.slot);
}

export function referenceProgress(images, review) {
  const present = images.filter(i => i.url);
  const pending = present.filter(i => review.slots[i.slot]?.status !== "approved");
  const fixes = present.filter(i => review.slots[i.slot]?.status === "needs_fix");
  const missing = images.find(i => !i.url);
  const ready = roles.filter(role => ["front", "left", "back", "right"].every(side =>
    present.some(i => i.slot === role + "_" + side)));
  return { count: present.length, pending, fixes, missing, ready,
    step: missing || !present.length ? "make" : pending.length ? "review" : "next" };
}

export function unfinishedJob(jobs, stages, role) {
  return Object.values(jobs || {}).find(job => stages.includes(job.stage) &&
    (!job.params?.role || job.params.role === role) &&
    !["success", "failed", "error", "cancelled", "canceled"].includes(job.status));
}

export function candidateProgress(candidates, selected = {}) {
  const chosen = roles.filter(role => candidates.some(c => c.role === role && c.slot === selected[role]));
  const remaining = roles.filter(role => !chosen.includes(role));
  const available = remaining.find(role => candidates.some(c => c.role === role));
  return { chosen, role: available || remaining[0] || "head",
    step: !remaining.length ? "next" : available ? "compare" : "make" };
}

export function groupProgress(files, groups, exports, selected = {}) {
  const missing = roles.filter(role => !files["parts_" + role + "_glb"]);
  const grouped = Object.values(groups?.texture_groups || {}).some(g => g.parts?.length);
  return { missing, grouped, role: missing.find(role => selected[role]) || missing[0] || "head",
    step: missing.length ? "split" : grouped && exports?.length ? "export" : "group" };
}

export function releaseProgress(files) {
  const downloads = ["release_vrm", "release_blend", "release_bundle"].filter(key => files[key]);
  const preview = !!files.vrm_preview;
  const current = preview && files.vrm_preview === files.release_vrm;
  return { preview, current, downloads, step: downloads.length && (current || !preview) ? "download" : "check" };
}

// Navigation only changes the visible tools. Keep the original controls (including
// disabled state, validation and confirmation handlers) when promoting an action.
export function createFlow(root, label, steps, select) {
  const heading = document.createElement("div");
  heading.className = "flow-head";
  heading.innerHTML = `<nav class="step-nav"></nav>
    <div class="step-focus"><div class="step-info"><span></span></div>
    <div aria-live="polite"><h2></h2><p></p></div>
    <div class="flow-action"></div><div class="step-links"></div></div>`;
  root.classList.add("stage-guide", "flow");
  root.prepend(heading);
  const nav = heading.querySelector("nav");
  nav.setAttribute("aria-label", label);
  function button(parent, text, handler) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = text;
    b.onclick = handler;
    parent.append(b);
    return b;
  }
  for (const [step, text] of Object.entries(steps)) {
    const b = button(nav, text);
    b.disabled = true;
    b.dataset.step = step;
    b.prepend(document.createElement("span"));
  }
  const draw = createStepNav(nav, select);
  const panes = root.querySelectorAll("[data-flow]");
  const slot = heading.querySelector(".flow-action");
  const links = heading.querySelector(".step-links");
  const refresh = root.querySelector("[data-refresh]");
  if (refresh) heading.querySelector(".step-info").append(refresh);
  let last, promoted;
  return (step, { progress, title, hint, done = [], disabled = [], action, more = [] }) => {
    draw(step, done, disabled);
    heading.querySelector(".step-info span").textContent = progress;
    heading.querySelector("h2").textContent = title;
    heading.querySelector("p").textContent = hint;
    if (promoted && promoted.element.id !== action) {
      const { element, marker, original } = promoted;
      marker.replaceWith(element);
      if (promoted.control) {
        promoted.anchor.replaceWith(promoted.control);
        promoted.control.querySelector("select").value = "";
        promoted.control.querySelector("select").dispatchEvent(new Event("change"));
      }
      const hidden = element.classList.contains("hidden");
      element.className = original;
      element.classList.toggle("hidden", hidden);
      promoted = null;
    }
    if (!promoted) {
      slot.replaceChildren();
      if (typeof action === "string") {
        const element = document.getElementById(action);
        const marker = document.createComment(action);
        promoted = { element, marker, original: element.className };
        const control = root.querySelector('[data-for="' + action + '"]');
        if (control) {
          promoted.control = control;
          promoted.anchor = document.createComment("review");
          control.replaceWith(promoted.anchor);
          slot.append(control);
        }
        element.replaceWith(marker);
        element.className = element.classList.contains("hidden") ? "primary-btn hidden" : "primary-btn";
        slot.append(element);
      } else if (action) button(slot, ...action).className = "primary-btn";
    }
    links.replaceChildren();
    for (const link of more) if (link) button(links, ...link);
    for (const panel of panes) panel.hidden = !panel.dataset.flow.split(" ").includes(step);
    if (last !== step) root.closest(".control-pane, aside").scrollTop = 0;
    last = step;
  };
}
