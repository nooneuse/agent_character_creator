// SPDX-License-Identifier: Apache-2.0
// Orthographic Studio rig. Yaw is set independently for every capture.
import { isDeepStrictEqual } from "node:util";

export const optics = {projection:"orthographic", size:1024, zoom:1, angles:[0,-45,45,-80,80]};
const vector = (v,n) => Array.isArray(v) && v.length === n && v.every(Number.isFinite);

export function readCamera({camera,sha256,rig}) {
  if (!/^[0-9a-f]{64}$/.test(sha256) || !vector(camera?.center,3) ||
      !Number.isFinite(camera.span) || camera.span <= 0 || !camera.light ||
      !isDeepStrictEqual(camera.optics, optics) ||
      !vector(camera.projection,16) || !optics.angles.every(yaw=>vector(camera.world?.[yaw],16)) ||
      !vector(rig?.head,16) || !vector(rig.hips,16)) {
    throw Error("机位记录不完整或投影不兼容，请重新拍摄基准 frames.json。");
  }
  return {camera,sha256,rig};
}

export function cameraWarnings(source, {camera,rig}) {
  if (!source) return [];
  // Compare exactly what the manifest stores. Orthographic matrices contain
  // signed zeroes, which JSON serializes as 0.
  const saved = JSON.parse(JSON.stringify(camera));
  if (!isDeepStrictEqual(source.camera, saved)) throw Error("镜头或灯光无法复现，请重新拍摄基准。");
  const changed = (key,indices) => indices.some(i=>Math.abs(source.rig[key][i]-rig[key][i]) > 1e-5);
  const warnings = [];
  if (changed("head",[12,13,14])) warnings.push("头骨世界位置变化");
  if (changed("hips",[12,13,14])) warnings.push("髋骨位置变化，请核对身体比例");
  if (["head","hips"].some(k=>changed(k,[0,1,2,4,5,6,8,9,10])))
    warnings.push("骨骼方向或缩放变化，请核对坐标系");
  return warnings;
}
