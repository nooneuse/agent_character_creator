// SPDX-License-Identifier: Apache-2.0
// These are controlled impulses, not locomotion clips. Hold the same neutral
// stance before and after each one so the recovery has a physical reference.
export const attachmentActions = {
  quickLook: ["快速回头", 162, { 26: "回头", 51: "转回", 72: "停稳", 162: "回落" }],
  reversal: ["转身反向", 162, { 28: "转向", 54: "反向", 72: "停稳", 162: "回落" }],
  sideStop: ["横移急停回落", 162, { 24: "横移", 36: "急停", 66: "停后", 162: "回落" }],
};
export const stoppedAt = { quickLook: 72, reversal: 72, sideStop: 36 };

function ramp(t) {
  t = Math.max(0, Math.min(1, t));
  return t*t*(3-2*t);
}

export function attachmentPose(action, f, root, rotate) {
  const look = action === "quickLook";
  const sweep = lag => look
    ? ramp((f-9-lag)/17) - ramp((f-39-lag)/27)
    : action === "reversal"
      ? ramp((f-6-lag)/16) - 2*ramp((f-22-lag)/26) + ramp((f-48-lag)/18)
      : 0;
  // A platform shift leaves the standing pose intact. The last three frames
  // ease out of a constant velocity, with no teleport at either endpoint.
  if (action === "sideStop") {
    const t = Math.max(0, Math.min(30, f-6));
    root.position.x = .022 * (t < 9 ? t*t/18 : t < 27 ? t-4.5 : 24-(30-t)**2/6);
  }
  root.rotation.y = look ? 0 : .93*sweep(6);
  rotate("spine", 0, .14*sweep(5), 0);
  rotate("chest", 0, .21*sweep(3), 0);
  rotate("neck", 0, (look ? .3 : .10)*sweep(1), 0);
  rotate("head", 0, (look ? .63 : .16)*sweep(0), 0);
  for (const sign of [1,-1]) {
    const side = sign === 1 ? "left" : "right";
    rotate(side+"UpperArm", .06 + sign*.15*sweep(6), -sign*.1, -sign*1.28);
    rotate(side+"LowerArm", .22, -sign*.12, 0);
  }
}

// Tip relative to the first joint, expressed in its parent's rotating axes.
// The parent may be a custom mount. Translation and rigid turning cancel out.
export function tipSeries(first, tip) {
  const samples = [], rest = tip.initialLocalChildPosition.clone();
  const point = rest.clone(), base = rest.clone(), q = first.bone.quaternion.clone();
  return {
    samples,
    capture() {
      point.copy(tip.initialLocalChildPosition).applyMatrix4(tip.bone.matrixWorld);
      first.bone.getWorldPosition(base);
      first.bone.parent.getWorldQuaternion(q);
      point.sub(base).applyQuaternion(q.invert());
      if (!samples.length) rest.copy(point);
      samples.push(point.distanceTo(rest)*1000);
    },
  };
}

export function motionSummary(samples, action) {
  if (!samples.length || !samples.every(Number.isFinite)) return null;
  const peakMm = Math.max(...samples), peakFrame = samples.indexOf(peakMm);
  const stop = stoppedAt[action];
  const summary = { peakFrame, peakMm, distanceMm: samples };
  if (stop != null) {
    const tail = samples.slice(stop);
    const afterMm = Math.max(...tail);
    Object.assign(summary, { stop, afterMm, afterFrame: stop+tail.indexOf(afterMm),
      endMm: samples.at(-1), lastHalfSecondMaxMm: Math.max(...samples.slice(-30)) });
  }
  return summary;
}

export function sampleFrames(action, current, series) {
  const [, end, keys] = action;
  return [...new Set([0, ...Object.keys(keys).map(Number), end, current,
    ...series.flatMap(m => [m?.peakFrame, m?.afterFrame, m?.closestFrame])])]
    .filter(f => Number.isInteger(f) && f >= 0 && f <= end).sort((a,b) => a-b);
}

// Only join consecutive tested frames. Never imply contact across a sample gap.
export function crossingRanges(frames) {
  const ranges = [];
  for (const hit of frames) {
    if (!hit.pairs) continue;
    const last = ranges.at(-1);
    if (last?.end + 1 === hit.f) {
      last.end = hit.f;
      if (hit.pairs > last.focus.pairs) last.focus = hit;
    } else ranges.push({ start:hit.f, end:hit.f, focus:hit });
  }
  return ranges;
}
