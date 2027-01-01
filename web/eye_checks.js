// SPDX-License-Identifier: Apache-2.0
import { threshold } from "./expression_checks.js";

const closed = [
  ["眨眼", { blink: 1 }], ["开心＋闭", { happy: 1, blink: 1 }],
  ["难过 70%＋闭", { sad: .7, blink: 1 }], ["难过＋闭", { sad: 1, blink: 1 }],
  ["生气＋闭", { angry: 1, blink: 1 }], ["惊讶＋闭", { surprised: 1, blink: 1 }],
  ["放松＋闭", { relaxed: 1, blink: 1 }],
];
const corners = [28, 30, 32, 34, 36, 38, 40, 42, 45, 48, 50, 52, 55, 58, 60];

// Test both diagonal extremes at every closure. Keep the open controls
// separate from the candidate counts and match by angle AND gaze.
export function eyeCases(kind) {
  const cases = [];
  function add(label, weights, angle, x = 0, y = 0, control = false) {
    cases.push({ label, weights, angle, x, y, control });
  }
  if (kind === "closure") {
    for (const angle of [0, -30, 30, -38, 38, -45, 45, -55, 55]) {
      for (const d of [0, -1, 1]) {
        add("睁眼对照", {}, angle, d, -d, true);
        for (const [label, weights] of closed) add(label, weights, angle, d, -d);
      }
    }
  } else {
    for (const a of corners) for (const side of [-1, 1]) {
      const angle = a * side;
      add("原貌", {}, angle);
      cases.at(-1).baseline = true;
      add("半眨", { blink: .5 }, angle);
      add("惊讶上看", { surprised: 1 }, angle, -side, 1);
      add("斜下看", {}, angle, side, -1);
      add("眨眼", { blink: 1 }, angle);
      // Expose the upper iris rim without also rotating the eye sideways.
      if (a === 45) {
        for (const [label, surprised] of [["半幅惊讶", .5], ["满幅惊讶", 1]]) {
          add(label, { surprised }, angle);
          add(label + "下看", { surprised }, angle, 0, -1);
        }
      }
    }
  }
  return cases;
}

export function gazeLabel({ x, y }) {
  if (!x) return y ? (y > 0 ? "↑" : "↓") : "居中";
  return x < 0 ? (y > 0 ? "↖" : "↙") : (y > 0 ? "↗" : "↘");
}

// Sclera can still disappear in the control even if the moving iris
// is part of the face. Do not report that as a complete occlusion test.
export function selectionIssue(roles, driven) {
  if (!roles.includes("eye")) return "缺少独立的眼球或虹膜分件";
  if (driven.some(i => roles[i] !== "eye")) return "视线绑定未全部纳入眼球组，可能与脸部共用网格";
  return "";
}

export function missingInput(sample, info, directions) {
  if (Object.keys(sample.weights).some(k => !info[k]?.binds)) return "缺少表情绑定";
  if ((sample.x && !directions.includes(sample.x > 0 ? "lookLeft" : "lookRight")) ||
      (sample.y && !directions.includes(sample.y > 0 ? "lookUp" : "lookDown"))) return "缺少视线方向";
  return "";
}

// Both tests return a sparse bounding box in the native, unzoomed capture.
// The optional output is painted only when reviewing a selected frame.
export function eyePixels(normal, hidden, width, height, marked) {
  let count = 0, left = 0, x0 = width, y0 = height, x1 = -1, y1 = -1;
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const i = (y * width + x) * 4;
      const d = Math.max(Math.abs(normal[i] - hidden[i]), Math.abs(normal[i+1] - hidden[i+1]),
        Math.abs(normal[i+2] - hidden[i+2]));
      if (d < threshold) continue;
      if (marked) marked.set([255, 42, 62, 255], i);
      if (x < width / 2) left++;
      count++;
      x0 = Math.min(x0, x); y0 = Math.min(y0, y);
      x1 = Math.max(x1, x); y1 = Math.max(y1, y);
    }
  }
  return { count, halves: [left, count - left], box: count ? [x0, y0, x1, y1] : null };
}

export function openControlIssue({ count, halves }, width, height) {
  if (Math.min(...halves) < width * height * .0003) return "睁眼对照未清楚显示双眼";
  if (count > width * height * .45) return "选件范围过大，可能包含面部";
  return "";
}

// In the isolated opaque mask, black is empty. Only count empty runs
// bounded by geometry on BOTH ends, never the outside of the silhouette.
export function cornerPixels(mask, width, height, marked) {
  let count = 0, widest = 0, eye = 0, skin = 0, x0 = width, y0 = height, x1 = -1, y1 = -1;
  for (let y = 0; y < height; y++) {
    let last = -1;
    for (let x = 0; x < width; x++) {
      const i = (y * width + x) * 4;
      if (!mask[i+2]) continue;
      if (mask[i+2] > mask[i]) eye++;
      else skin++;
      if (last >= 0 && last + 1 < x) {
        const gap = x - last - 1;
        count += gap;
        widest = Math.max(widest, gap);
        x0 = Math.min(x0, last + 1); y0 = Math.min(y0, y);
        x1 = Math.max(x1, x - 1); y1 = Math.max(y1, y);
        if (marked) for (let j = i - gap * 4; j < i; j += 4) marked.set([255, 42, 62, 255], j);
      }
      last = x;
    }
  }
  return { count, widest, eye, skin, box: count ? [x0, y0, x1, y1] : null };
}

export function summarizeEyes(samples) {
  const targets = samples.filter(s => !s.control);
  const measured = targets.filter(s => !s.issue && Number.isFinite(s.count));
  const peaks = new Map();
  for (const s of measured) {
    if (!peaks.has(s.label) || s.count > peaks.get(s.label).count) peaks.set(s.label, s);
  }
  return { total: targets.length, measured: measured.length, hits: measured.filter(s => s.count).length,
    peaks: [...peaks.values()].sort((a, b) => b.count - a.count) };
}
