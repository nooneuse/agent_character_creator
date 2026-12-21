// SPDX-License-Identifier: Apache-2.0
import { drawCourse } from "./lash_course.js";
import { measureLashes } from "./lash_metrics.js";
import { difference } from "./expression_checks.js";

// Draw the measurements into the exported sheet too. Coordinates in JSON are
// relative to the original high-resolution frame, independent of display size.
export function drawLashSheet(ctx, title, capture, info, markers, courseSpan = null) {
  const w = 1344, h = 576;
  const poses = [{}, { blink: .5 }, { blink: 1 }, { happy: .5 }, { happy: 1 }];
  const frames = poses.map(weights => capture(weights, w, h));
  const pixels = frames.map(frame => frame.getContext("2d").getImageData(0, 0, w, h));
  const eyes = info.blink.binds ? measureLashes(info.happy.binds ? pixels : pixels.slice(0, 3)) : {};
  if (courseSpan != null) return drawCourse(ctx, title, { eyes, poses, markers }, frames, pixels, courseSpan);
  const sides = [["left", "画左"], ["right", "画右"]];
  const alerts = [];
  ctx.canvas.width = 2330;
  ctx.canvas.height = 1192;
  const text = (s, x, y, color = "#39395c", font = "bold 30px system-ui", width = 690) => {
    ctx.fillStyle = color;
    ctx.font = font;
    ctx.fillText(s, x, y, width);
  };
  ctx.fillStyle = "#f6f7fc";
  ctx.fillRect(0, 0, ctx.canvas.width, ctx.canvas.height);
  text(title, 24, 47, "#514976", "bold 28px system-ui", 2260);
  ["原貌", "过渡  50%", "满幅  100%"].forEach((s, i) => text(s, 240 + i*700, 112));
  const rows = [["blink", "眨眼", [0, 1, 2]], ["happy", "开心", [0, 3, 4]]].map(([name, label, indices], row) => {
    const y = 138 + row * 461;
    text(label, 26, y + 126);
    text(name, 26, y + 170, "#6c7395", "26px system-ui");
    if (!info[name].binds) text("缺绑定", 26, y + 219, "#ab480f");
    indices.forEach((index, col) => {
      const x = 240 + col * 700;
      ctx.drawImage(frames[index], x, y, w / 2, h / 2);
      sides.forEach(([side, caption], i) => {
        const eye = eyes[side], width = eye?.widths?.[index];
        const delta = width ? width / eye.widths[0] - 1 : null;
        // Attention cue only, never a quality verdict.
        const flag = delta != null && Math.abs(delta) >= .35;
        if (flag) alerts.push({ name, side, weight: poses[index][name], delta });
        const desc = width ? width.toFixed(1) + " px" + (col ? "   " + (delta > 0 ? "+" : "") + Math.round(delta * 100) + "%" : "") : "未测得";
        const color = flag ? "#a64514" : width ? "#086e68" : "#787991";
        text(caption + "   " + desc, x + i * 345, y + 347, color, "600 29px system-ui", 325);
        if (!markers || !width) return;
        ctx.save();
        ctx.translate(x, y);
        ctx.scale(.5, .5);
        for (const s of eye.samples.filter((_, j) => j % 6 === 2)) {
          const p = s.points[index], dy = p.width / (2 * Math.hypot(1, p.slope)), dx = p.slope * dy;
          ctx.beginPath();
          ctx.moveTo(s.x + dx, p.y - dy);
          ctx.lineTo(s.x - dx, p.y + dy);
          ctx.strokeStyle = "#163147";
          ctx.lineWidth = 8;
          ctx.stroke();
          ctx.strokeStyle = "#61ffe1";
          ctx.lineWidth = 4;
          ctx.stroke();
        }
        ctx.restore();
      });
    });
    return { name, label, weights: indices.map(i => poses[i]) };
  });
  const insufficient = sides.filter(([key]) => !eyes[key]?.widths).map(([, label]) => label);
  const partial = sides.filter(([key]) => eyes[key]?.widths?.length === 3).map(([, label]) => label);
  const issue = !info.blink.binds ? "缺少眨眼绑定，无法定位眼线。" :
    insufficient.length ? insufficient.join("、") + "连续采样不足，请检查遮挡、对比度与开合。" : "";
  const smile = !info.happy.binds ? "缺少开心绑定。" : partial.length ? partial.join("、") + "开心时采样不足。" : "";
  const note = [issue, smile, alerts.length && "眼线粗细变化较大，角色设计需要这样的变化吗？"].filter(Boolean).join(" ");
  text(note || "结合原妆判断厚度与眼尾是否保留。", 24, 1070, note ? "#a64514" : "#086e68", "bold 31px system-ui", 2250);
  text((markers ? "青线标出部分采样。 " : "") + "按画面左右显示，取主笔画宽度中位数。百分比相对本侧原貌。请核实采样落点，读数仅供参考。", 24, 1144, "#636684", "28px system-ui", 2250);
  return { width: w, height: h, rows, measurement: { eyes, poses, markers, alerts, note } };
}

// The first two columns share one projection, including when a reference has
// no expression keys. Avoid independently recentering each version on its lips.
export function drawDetailSheet(ctx, options) {
  const { group, title, width, height, cols, rows, render } = options;
  const gap = 16, left = 188, top = 130;
  ctx.canvas.width = left + (width + gap) * cols.length;
  ctx.canvas.height = top + (height + gap) * rows.length;
  ctx.fillStyle = "#f6f7fc";
  ctx.fillRect(0, 0, ctx.canvas.width, ctx.canvas.height);
  ctx.fillStyle = "#41385f";
  ctx.font = "bold 29px system-ui";
  ctx.fillText(title, 20, 49, ctx.canvas.width - 45);
  ctx.font = "600 30px system-ui";
  cols.forEach((caption, j) => ctx.fillText(caption, left + j * (width + gap), 108, width - 10));
  rows.forEach((row, i) => {
    const y = top + i * (height + gap);
    ctx.fillText(row.label, 20, y + height/2, left - 36);
    cols.forEach((_, j) => {
      const x = left + j * (width + gap);
      if (group === "compare" && j === 2) {
        const read = n => ctx.getImageData(left + n * (width + gap), y, width, height).data;
        const heat = ctx.createImageData(width, height);
        const original = read(0), current = read(1);
        row.changedPixels = difference(original, current, heat.data);
        if (options.third === "original") heat.data.set(original);
        if (options.third === "current") heat.data.set(current);
        ctx.putImageData(heat, x, y);
      } else ctx.drawImage(render(row, j), x, y);
    });
    // Only annotate after reading the unmodified captures for the difference.
    if (options.guide) {
      ctx.save();
      ctx.setLineDash([12, 8]);
      ctx.strokeStyle = "#0483a2";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.moveTo(left, y + height / 2);
      ctx.lineTo(ctx.canvas.width - gap, y + height / 2);
      ctx.stroke();
      ctx.restore();
    }
  });
  return { width, height, cols, rows, layout: { w: width, h: height, left, top, gap } };
}
