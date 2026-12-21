// SPDX-License-Identifier: Apache-2.0
import { lashCourse } from "./lash_metrics.js";

function mm(value) {
  if (value == null) return "—";
  return (value >= .005 ? "+" : "") + value.toFixed(2);
}

// Preserve the same image scale and orientation on both sides. Gaps in
// accepted samples are left blank, including in the comparison plot.
function trace(ctx, points, color, outline) {
  ctx.beginPath();
  points.forEach(({ x, y }, i) => {
    if (!i || Math.abs(x - points[i-1].x) > 8) ctx.moveTo(x, y);
    else ctx.lineTo(x, y);
  });
  if (outline) {
    ctx.strokeStyle = "#28223e";
    ctx.lineWidth = 5;
    ctx.stroke();
  }
  ctx.strokeStyle = color;
  ctx.lineWidth = outline ? 2.5 : 4;
  ctx.stroke();
}

export function drawCourse(ctx, title, measurement, frames, pixels, span) {
  const { eyes, markers } = measurement;
  const course = {};
  ctx.canvas.width = 2130;
  ctx.canvas.height = 1030;
  ctx.fillStyle = "#f6f7fc";
  ctx.fillRect(0, 0, 2130, 1030);
  function text(value, x, y, color = "#403a60", limit = 625) {
    ctx.fillStyle = color;
    ctx.font = "600 27px system-ui";
    ctx.fillText(value, x, y, limit);
  }
  text(title + "   ·   眼线走势   /   mm", 24, 46, "#514976", 2060);
  text("眨眼   100%", 155, 110, "#067e78");
  text("开心   100%", 812, 110, "#ac427a");
  text("中线叠合    ·    眨眼与开心", 1469, 110);
  const rows = ["left", "right"].map((side, row) => {
    const item = lashCourse(eyes[side], pixels, span);
    course[side] = item;
    const y = 133 + row * 384, start = row ? 672 : 32;
    const ys = [item?.blink, item?.happy].flatMap(p => p ? [...p.points, ...p.fold].map(q => q.y) : []);
    const mid = ys.length ? (Math.min(...ys) + Math.max(...ys)) / 2 : 288;
    const top = Math.min(310, Math.max(0, Math.round(mid) - 133));
    text(row ? "画右" : "画左", 26, y + 141);
    for (let col = 0; col < 3; col++) {
      const x = 155 + col * 657, plot = col === 2;
      ctx.save();
      ctx.translate(x, y);
      ctx.beginPath();
      ctx.rect(0, 0, 640, 266);
      ctx.clip();
      if (plot) {
        ctx.fillStyle = "#fff";
        ctx.fillRect(0, 0, 640, 266);
        ctx.fillStyle = "#e1dff0";
        for (let i = 13; i < 266; i += 30) ctx.fillRect(0, i, 640, 2);
      } else ctx.drawImage(frames[col ? 4 : 2], start, top, 640, 266, 0, 0, 640, 266);
      ctx.translate(-start, -top);
      for (const [i, p] of [item?.blink, item?.happy].entries()) {
        if (!p || (!plot && (!markers || col !== i))) continue;
        trace(ctx, p.points, plot ? (i ? "#ce5289" : "#008e87") : (i ? "#ff97cd" : "#64ffe6"), !plot);
        if (plot) {
          for (const point of [p.inner, p.middle, p.outer]) {
            if (!point) continue;
            ctx.beginPath();
            ctx.arc(point.x, point.y, 6, 0, 2 * Math.PI);
            ctx.fillStyle = i ? "#ce5289" : "#008e87";
            ctx.fill();
          }
        } else {
          ctx.fillStyle = "#ffca45";
          for (const q of p.fold) ctx.fillRect(q.x - 1.5, q.y - 2, 3, 4);
        }
      }
      ctx.restore();
      const p = col ? item?.happy : item?.blink;
      const desc = !p ? "未测得" : plot ? "开心相对眨眼    " + mm(item.happyRiseMm) + " mm" :
        "中弧 " + mm(p.archMm) + "    外段 " + mm(p.outerRiseMm) + "    细线间距 " + (p.foldGapMm?.toFixed(2) ?? "—");
      text(desc, x, y + 313, p ? "#403a60" : "#956136");
    }
    return { name: side, label: row ? "画右" : "画左", sourceRect: [start, top, 640, 266] };
  });
  text("向上为正。中弧相对内外段连线，外段相对内段。圆点取自可见主笔的内、中、外三段。", 24, 933, "#575879", 2060);
  text((markers ? "黄点为上方细线候选，请核对落点。 " : "") + "缺样留空。开心是否闭眼、眼线高度和弧度应结合角色设计判断。", 24, 989, "#575879", 2060);
  return { width: 1344, height: 576, rows, measurement: { ...measurement, course } };
}
