// SPDX-License-Identifier: Apache-2.0
// Subtract a local average, suppressing unlike neighbors so the much
// darker eyeliner does not produce a bright halo on the adjacent skin.
// Work on the display copy only, after the original RGBs were sampled.
export function enhanceLocal({ data, width, height }) {
  const src = data.slice();
  for (let y = 0; y < height; y++) for (let x = 0; x < width; x++) {
    const i = 4 * (y * width + x);
    let r = 0, g = 0, b = 0, weight = 0;
    for (let dy = -16; dy <= 16; dy += 8) for (let dx = -16; dx <= 16; dx += 8) {
      if (x + dx < 0 || x + dx >= width || y + dy < 0 || y + dy >= height) continue;
      const j = i + 4 * (dy * width + dx);
      const dr = src[i] - src[j], dg = src[i+1] - src[j+1], db = src[i+2] - src[j+2];
      const w = Math.max(0, 1 - Math.max(Math.abs(dr), Math.abs(dg), Math.abs(db)) / 24);
      weight += w;
      r += w * dr;
      g += w * dg;
      b += w * db;
    }
    data[i] += r * 5 / weight;
    data[i+1] += g * 5 / weight;
    data[i+2] += b * 5 / weight;
  }
}

// Screen RGB, not a perceptual color difference. Median suppresses
// isolated pixels at antialiased edges. Avoid synthetic RGBs for labels.
export function sampleColors(image, points, material = false) {
  const { data, width, height } = image;
  const samples = points.map(({ x, y }) => {
    const channels = [[], [], []], r = material ? 0 : 2;
    for (let j = Math.max(0, y-r); j <= Math.min(height-1, y+r); j++) {
      for (let i = Math.max(0, x-r); i <= Math.min(width-1, x+r); i++) {
        for (let c = 0; c < 3; c++) channels[c].push(data[4 * (j * width + i) + c]);
      }
    }
    return channels.map(a => a.sort((a, b) => a-b)[a.length >> 1]);
  });
  const delta = !material && samples.length === 2 ? samples[1].map((v, i) => v - samples[0][i]) : null;
  return { samples, delta };
}

const modes = [["studio", "原材质"], ["base", "无光照底色"], ["clay", "灰模"], ["material", "材质分区"]];

export function drawSkinSheet(ctx, capture, result, title, label, weights, points, boost) {
  const w = 960, h = result.region === "face" ? 800 : 365;
  const layout = { w, h, top: 126, left: 22, gap: 72 };
  const { top, left, gap } = layout;
  ctx.canvas.width = 2 * (w + left) + gap;
  ctx.canvas.height = top + 2 * (h + gap);
  ctx.fillStyle = "#f6f7fc";
  ctx.fillRect(0, 0, ctx.canvas.width, ctx.canvas.height);
  function text(value, x, y, limit = w) {
    ctx.fillStyle = "#41385f";
    ctx.font = "600 25px system-ui";
    ctx.fillText(value, x, y, limit);
  }
  text([title, label, result.angle + "°", boost ? "增强微差 · 读数取原图" : ""].filter(Boolean).join("   ·   "),
    left, 47, ctx.canvas.width - left * 2);
  const readings = {};
  modes.forEach(([mode, caption], i) => {
    const x = left + (i % 2) * (w + gap), y = top + Math.floor(i / 2) * (h + gap);
    const image = capture(weights, w, h, result.angle, false, null, { mode });
    const pixels = image.getContext("2d").getImageData(0, 0, w, h);
    const material = mode === "material";
    readings[mode] = sampleColors(pixels, points, material);
    const { samples, delta } = readings[mode];
    if (boost && i < 2) enhanceLocal(pixels);
    ctx.putImageData(pixels, x, y);
    const names = samples.map((rgb, j) => (j ? "B " : "A ") + rgb.join(" "));
    const diff = delta ? "B−A  " + delta.map(d => (d > 0 ? "+" : "") + d).join("  ") : "";
    text([caption, material ? "按材质着色" : [...names, diff].filter(Boolean).join("      ")].join("     "), x, y-20);
    points.forEach((p, j) => {
      ctx.beginPath();
      ctx.arc(x + p.x, y + p.y, 10, 0, 2 * Math.PI);
      ctx.strokeStyle = "white";
      ctx.lineWidth = 7;
      ctx.stroke();
      ctx.strokeStyle = j ? "#c13667" : "#00646e";
      ctx.lineWidth = 4;
      ctx.stroke();
      const dx = p.x > w - 45 || (!j && p.x > 42) ? -36 : 15;
      const dy = p.y < 33 || (j && p.y < h - 40) ? 32 : -13;
      ctx.font = "bold 24px system-ui";
      ctx.fillStyle = ctx.strokeStyle;
      ctx.strokeStyle = "white";
      ctx.strokeText(j ? "B" : "A", x + p.x + dx, y + p.y + dy);
      ctx.fillText(j ? "B" : "A", x + p.x + dx, y + p.y + dy);
    });
  });
  const distanceMm = points.length === 2 ?
    Math.hypot(points[0].x - points[1].x, points[0].y - points[1].y) * result.span * 1000 / (w * result.crop.zoom) : null;
  const scale = distanceMm == null ? "" : "A、B 投影距离 " + distanceMm.toFixed(2) + " mm    ·    ";
  text(scale + "色值取原图邻域的 RGB 中位数。增强会突出边缘，结合原材质判断设计与接缝。", left,
    ctx.canvas.height - 24, ctx.canvas.width - left * 2);
  return { layout, width: w, height: h, rows: [{ weights }, { weights }], cols: [0, 1],
    modes: modes.map(([key]) => key), boost, points, distanceMm, readings };
}
