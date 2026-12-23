// SPDX-License-Identifier: Apache-2.0
import { measureLashes } from "./lash_metrics.js";

// All coordinates in the report are local to one orthographic cell, y down.
const median = a => a.sort((x, y) => x - y)[Math.floor(a.length / 2)];
const colors = { upper: "#6740a8", lower: "#6740a8", nose: "#00726c", seam: "#ba345f" };
const labels = { upper: "上眼缘", lower: "下眼缘", nose: "鼻尖", seam: "唇缝" };

export function faceSteps(name) {
  if (name === "pair") return [{}, { blink: 1 }, { happy: 1 }];
  const levels = ["aa", "ih", "ou", "ee", "oh"].includes(name) ? [.3, .5, .7, .85, 1] : [.5, 1];
  return [{}, ...levels.map(value => ({ [name]: value }))];
}

// Estimate the visible eye band from the middle of each open eye. Ignore
// contrast confined to a narrow strand or to just one side.
export function eyeBand(open, blink, center) {
  const { width: w, height: h } = open;
  const sides = [-1, 1].map(sign => {
    const hits = [];
    for (let i = 0; i < 17; i++) {
      const x = Math.round(w * (.5 + sign * (.16 + i * .005)));
      let top, bottom;
      for (let y = Math.max(0, Math.round(center - .12*w)); y < Math.min(h, center + .13*w); y++) {
        const k = (y*w + x)*4;
        const diff = c => Math.abs(open.data[k+c] - blink.data[k+c]);
        if (Math.max(diff(0), diff(1), diff(2)) < 36) continue;
        top ??= y;
        bottom = y;
      }
      if (bottom - top > .035*w && bottom - top < .22*w) hits.push({ top, bottom });
    }
    if (hits.length < 9) return null;
    return [median(hits.map(p => p.top)), median(hits.map(p => p.bottom))];
  });
  const [a, b] = sides;
  if (!a || !b || a.some((y, i) => Math.abs(y - b[i]) > .035*w)) return null;
  return { upper: (a[0]+b[0])/2, lower: (a[1]+b[1])/2 };
}

// A dark central band suggests the seam / opening. This is not a lip contour.
// Drop cropped, weak or fragmented readings rather than guessing missing edges.
export function mouthBand({ width: w, height: h, data }, center) {
  const start = Math.round(center - .065*w), end = Math.round(center + .08*w);
  if (start < 0 || end >= h) return null;
  const profile = [];
  for (let y = start; y <= end; y++) {
    const line = [];
    for (let x = Math.round(w*.493); x <= Math.round(w*.507); x++) {
      const k = (y*w + x)*4;
      line.push((2*data[k]+7*data[k+1]+data[k+2])/10);
    }
    profile.push(median(line));
  }
  const dark = Math.min(...profile), light = Math.min(profile[0], profile.at(-1));
  if (light-dark < 30) return null;
  const inside = v => v < light - (light-dark)*.23;
  const a = profile.findIndex(inside), b = profile.findLastIndex(inside);
  if (a < 1 || b >= profile.length-1 || profile.slice(a, b+1).some(v => !inside(v))) return null;
  return { top: start+a, bottom: start+b, middle: start+(a+b)/2 };
}

export function distances(y, refs, mm) {
  const delta = key => refs[key] == null ? null : (refs[key]-y)*mm;
  return { fromNoseMm: delta("nose"), fromSeamMm: delta("seam"),
    fromEyeMidMm: refs.upper == null || refs.lower == null || refs.upper >= refs.lower ? null :
      ((refs.upper+refs.lower)/2-y)*mm };
}

// Reuse the existing lash tracker, on a crop at its native aspect ratio.
// Require center samples in matching columns. Don't infer a hidden eye or tip.
function lashCenters(render, eyesY, info, w, h) {
  if (!info.blink.binds || eyesY == null) return {};
  const height = Math.round(w*576/1344), y = Math.max(0, Math.round(eyesY-height/2));
  if (eyesY < .25*height || y+height > h) return {};
  const poses = [{}, { blink: .5 }, { blink: 1 }];
  if (info.happy.binds) poses.push({ happy: .5 }, { happy: 1 });
  const eyes = measureLashes(poses.map(p => render(p).getContext("2d").getImageData(0, y, w, height)));
  function center(side, index) {
    const samples = eyes[side].samples.filter(s =>
      s.points[index] && Math.abs(Math.abs(s.x/w-.5)-.205) < .02);
    return samples.length < 3 ? null : {
      x: median(samples.map(s => s.x)), y: y + median(samples.map(s => s.points[index].y)),
    };
  }
  const pair = index => [center("left", index), center("right", index)];
  return { neutral: pair(0), blink: pair(2), happy: pair(4) };
}

export function sampleFace({ capture, frame, eyesY, mouthY, nose, poses, info }) {
  const w = 840, h = 556, left = 22, top = 158, gap = 96;
  const mm = frame.span*1000/w;
  const py = y => h/2 + (frame.center.y-y)*1000/mm;
  const cache = new Map();
  function render(pose) {
    const key = JSON.stringify(pose);
    if (!cache.has(key)) cache.set(key, capture(pose, w, h, 0, false, null, { frame }));
    return cache.get(key);
  }
  const images = poses.map(render);
  const pixels = image => image.getContext("2d").getImageData(0, 0, w, h);
  const rest = pixels(images[0]);
  const band = info.blink.binds && eyesY != null ? eyeBand(rest, pixels(render({ blink: 1 })), py(eyesY)) : null;
  const compareEyes = poses[1]?.blink === 1;
  const centers = compareEyes ? lashCenters(render, eyesY == null ? null : py(eyesY), info, w, h) : {};
  const rows = Array.from({ length: poses.length/3 }, (_, i) => ({ weights: poses.slice(i*3, i*3+3) }));
  const layout = { w, h, left, top, gap };
  const readings = poses.map((weights, i) => {
    const name = Object.keys(weights)[0];
    const mouth = mouthY == null ? null : mouthBand(i ? pixels(images[i]) : rest, py(mouthY));
    const lashes = compareEyes ? centers[name || "neutral"] ?? [null, null] : undefined;
    return { weights, mouth, lashes, missing: !!name && !info[name].binds, binary: !!info[name]?.binary };
  });
  const automatic = { upper: band?.upper ?? null, lower: band?.lower ?? null,
    nose: nose ? py(nose.y) : null, seam: readings[0].mouth?.middle ?? null };
  return { layout, rows, readings, mm, automatic, images };
}

export function drawFaceGuides(ctx, sample, { title, labelsByName, edits, point, guides }) {
  const { layout, rows, mm, automatic, images } = sample;
  const { w, h, left, top, gap } = layout;
  const refs = { ...automatic, ...edits };
  const readings = sample.readings.map(r => ({
    ...r, height: r.mouth ? distances(r.mouth.middle, refs, mm) : null,
    lashes: r.lashes?.map(p => p && { ...p, ...distances(p.y, refs, mm) }),
  }));
  const probe = point && { ...point, ...distances(point.y, refs, mm) };
  const fmt = value => value == null ? "—" : (value > .05 ? "+" : "") + value.toFixed(1);
  const values = p => "眼中 " + fmt(p.fromEyeMidMm) + "   鼻尖 " + fmt(p.fromNoseMm) + "   唇缝 " + fmt(p.fromSeamMm);
  ctx.canvas.width = 2*left+3*w+2*gap;
  ctx.canvas.height = top + rows.length*(h+gap) + 8;
  const text = (s, x, y, color = "#373352", max = w) => {
    ctx.fillStyle = color;
    ctx.font = "600 29px system-ui";
    ctx.fillText(s, x, y, max);
  };
  ctx.fillStyle = "#f6f7fc";
  ctx.fillRect(0, 0, ctx.canvas.width, ctx.canvas.height);
  text(title, left, 45, "#514976", 1600);
  text("原貌参照   ·   向上为正   /   mm", 2040, 45);
  Object.keys(labels).forEach((key, i) => {
    const state = key in edits ? (edits[key] == null ? "停用" : "手动") : refs[key] == null ? "未定位" : "估计";
    text(labels[key] + "  " + state, left+i*285, 91, colors[key]);
  });
  const hint = !guides ? "参照线已隐藏" : probe ? "取点相对高度     " + values(probe) :
    readings[0].lashes ? "青点为眼线中段，细点线为原貌眼中，左右按画面" : "红色短线为口部暗区边缘，细点线为原貌眼中";
  text(hint, 1350, 91, "#514976", 1200);
  readings.forEach((entry, i) => {
    const [name, weight] = Object.entries(entry.weights)[0] || [];
    const x = left+(i%3)*(w+gap), y = top+Math.floor(i/3)*(h+gap);
    const label = name ? labelsByName[name]+"   "+Math.round(weight*100)+"%" : "静止原貌";
    text(label + (entry.missing ? "   缺绑定" : entry.binary ? "   二值绑定" : ""), x, y-12);
    ctx.drawImage(images[i], x, y);
    const m = entry.mouth;
    if (entry.lashes) {
      const pair = field => entry.lashes.map(p => fmt(p?.[field])).join(" / ");
      text("眼线中段  左 / 右     眼中 " + pair("fromEyeMidMm") + "     鼻尖 " + pair("fromNoseMm"), x, y+h+40, colors.upper);
    } else if (m) {
      text("口部暗区中心距鼻尖 " + fmt(entry.height.fromNoseMm) + "     相对唇缝 " + fmt(entry.height.fromSeamMm), x, y+h+40, colors.seam);
    } else text("口部暗区未测得", x, y+h+40, "#856442");
    if (!guides) return;
    ctx.save();
    ctx.translate(x, y);
    const line = (v, color, dash) => {
      ctx.strokeStyle = color;
      ctx.lineWidth = 2;
      ctx.setLineDash(dash);
      ctx.beginPath();
      ctx.moveTo(0, v);
      ctx.lineTo(w, v);
      ctx.stroke();
    };
    for (const [key, v] of Object.entries(refs)) if (v != null) line(v, colors[key], [13, 9]);
    if (refs.upper != null && refs.lower != null && refs.upper < refs.lower) line((refs.upper+refs.lower)/2, colors.upper, [3, 7]);
    ctx.setLineDash([]);
    ctx.lineWidth = 3;
    if (refs.nose != null) {
      ctx.strokeStyle = colors.nose;
      ctx.beginPath();
      ctx.arc(w/2, refs.nose, 8, 0, 2*Math.PI);
      ctx.stroke();
    }
    if (entry.lashes) {
      ctx.fillStyle = "#00ead6";
      for (const p of entry.lashes) if (p) ctx.fillRect(p.x-4, p.y-4, 8, 8);
    } else if (m) {
      ctx.fillStyle = colors.seam;
      for (const v of [m.top, m.bottom]) ctx.fillRect(w/2-10, v-1, 20, 2);
    }
    if (probe) {
      line(probe.y, "#1257b1", [22, 5]);
      if (i === probe.index) {
        ctx.fillStyle = "#1257b1";
        ctx.fillRect(probe.x-4, probe.y-4, 8, 8);
      }
    }
    ctx.restore();
  });
  return { rows, layout, guides, automatic, edits, refs, readings, probe, mmPerPixel: mm };
}
