// SPDX-License-Identifier: Apache-2.0
import * as THREE from "three";

// Older saves can omit individual axes or the entire params object.
const defaults = {
  scale_mul: 1, head_scale_width: 1, head_scale_depth: 1, head_scale_height: 1,
  body_scale_mul: 1, body_scale_width: 1, body_scale_depth: 1, body_scale_height: 1,
  offset_right_m: 0, offset_up_m: 0, offset_front_m: 0, pitch_deg: 0,
};

export function previewParams(saved) {
  const params = { ...defaults };
  for (const key of Object.keys(defaults)) {
    const value = saved?.[key];
    if (value == null || value === "") continue;
    const n = Number(value);
    if (Number.isFinite(n)) params[key] = n;
  }
  return params;
}

export function transformPreview(bodyGroup, headGroup, pivot, saved) {
  const p = previewParams(saved);
  const [px, py, pz] = pivot;
  const bW = p.body_scale_mul * p.body_scale_width;
  const bD = p.body_scale_mul * p.body_scale_depth;
  const bH = p.body_scale_mul * p.body_scale_height;
  const hW = p.scale_mul * p.head_scale_width;
  const hD = p.scale_mul * p.head_scale_depth;
  const hH = p.scale_mul * p.head_scale_height;

  bodyGroup.scale.set(bW, bH, bD);
  headGroup.position.set(
    px * bW + p.offset_right_m,
    py * bH + p.offset_up_m,
    pz * bD + p.offset_front_m
  );
  headGroup.scale.set(hW, hH, hD);
  headGroup.rotation.set(THREE.MathUtils.degToRad(p.pitch_deg), 0, 0);

  return { bH, hH };
}

function defaultMaterialGroupForTexture(texGrp) {
  if (texGrp === "upper_body") return "upper_clothes";
  if (texGrp === "lower_body") return "lower_clothes";
  return texGrp || "";
}

function clonePreviewMaterial(source) {
  if (!source?.clone) return source;
  const copy = source.clone();
  copy.userData.previewSource = source.uuid;
  return copy;
}

export function applyMaterialStylesLive(root, styles) {
  const grpStyles = styles?.groups || {};
  root.traverse((obj) => {
    if (!obj.isMesh || !obj.material) return;
    const texGrp = obj.userData?.acc_texture_group || "";
    const matGrp = obj.userData?.acc_material_group || defaultMaterialGroupForTexture(texGrp);
    const cfg = (matGrp && grpStyles[matGrp]) || (texGrp && grpStyles[texGrp]) || null;
    if (!obj.userData._accMatCloned) {
      if (Array.isArray(obj.material)) {
        obj.material = obj.material.map(clonePreviewMaterial);
      } else if (typeof obj.material.clone === "function") {
        obj.material = clonePreviewMaterial(obj.material);
      }
      obj.userData._accMatCloned = true;
    }
    const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
    mats.forEach((mat) => {
      mat.side = THREE.DoubleSide;
      if (mat.map) mat.map.colorSpace = THREE.SRGBColorSpace;
      const mode = cfg?.mode || "mtoon_matte";
      if (mode === "pbr_gloss") {
        mat.emissiveMap = null;
        mat.emissive = new THREE.Color(0x000000);
        mat.emissiveIntensity = 0.0;
        mat.roughness = Number(cfg?.roughness ?? 0.30);
        mat.metalness = Number(cfg?.metallic ?? 0.08);
        mat.envMapIntensity = 1.25;
      } else {
        if (mat.map) {
          mat.emissiveMap = mat.map;
          mat.emissive = new THREE.Color(0xffffff);
          mat.emissiveIntensity = mode === "mtoon_gloss" ? 0.22 : 0.28;
        }
        mat.roughness = mode === "mtoon_gloss" ? 0.62 : 0.92;
        mat.metalness = 0.0;
        mat.envMapIntensity = mode === "mtoon_gloss" ? 0.45 : 0.15;
      }
      mat.needsUpdate = true;
    });
  });
}
