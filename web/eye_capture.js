// SPDX-License-Identifier: Apache-2.0
import * as THREE from "three";
import { chooseSurface } from "./contour_view.js";
import { eyePixels, cornerPixels } from "./eye_checks.js";

// A mesh bound to gaze may also contain the whole head. Do not hide it
// when checking for leakage. Expose all suggestions for manual correction.
export function suggestLayers(gltf, meshes, frame) {
  const vrm = gltf.userData.vrm;
  const selection = document.createElement("select");
  const parts = chooseSurface(gltf, frame, selection);
  const face = new Set(parts[selection.value]?.meshes);
  const moving = new Set();
  for (const dir of ["lookLeft", "lookRight", "lookUp", "lookDown"]) {
    for (const bind of vrm.expressionManager?.getExpression(dir)?.binds || []) {
      for (const mesh of bind.primitives || []) moving.add(mesh);
    }
  }
  const bones = ["leftEye", "rightEye"].map(k => vrm.humanoid.getRawBoneNode(k)).filter(Boolean);
  const eyeName = /iris|pupil|sclera|eyeball|眼球|瞳孔|虹膜|眼白/i;
  const lidName = /canthus|lid.?rim|eyelid|(?:^|_)lid_|眼睑|眼角/i;
  const roles = meshes.map(mesh => {
    if (face.has(mesh)) return "skin";
    const name = [mesh.name, ...[mesh.material].flat().map(m => m.name)].join(" ");
    const linked = bones.some(b => b.getObjectById(mesh.id) || mesh.skeleton?.bones.includes(b));
    if (!linked && !moving.has(mesh) && !eyeName.test(name) && !lidName.test(name)) return "";
    const box = new THREE.Box3().setFromObject(mesh, true);
    const size = box.getSize(new THREE.Vector3()), center = box.getCenter(new THREE.Vector3());
    if (size.x > frame.span * .78 || size.y > frame.span * .4 ||
        center.distanceTo(frame.center) > frame.span * .5) return "";
    if (lidName.test(name)) return "skin";
    if (moving.has(mesh) || eyeName.test(name)) return "eye";
    // A shared skeleton alone does not mean that any vertex follows the eye.
    const index = mesh.geometry.attributes.skinIndex, weight = mesh.geometry.attributes.skinWeight;
    if (bones.some(b => b.getObjectById(mesh.id))) return "eye";
    if (index && weight && mesh.skeleton) {
      let n = 0;
      for (let i = 0; i < index.count; i++) for (let j = 0; j < 4; j++) {
        if (bones.includes(mesh.skeleton.bones[index.getComponent(i, j)])) n += weight.getComponent(i, j);
      }
      if (n > index.count * .5) return "eye";
    }
    return "";
  });
  const driven = meshes.flatMap((mesh, i) => moving.has(mesh) ? [i] : []);
  return { roles, driven };
}

export function eyeCapture({ renderer, stage, meshes, vrm, pose, frame, makeCamera, signal }) {
  const target = new THREE.WebGLRenderTarget(720, 512, { colorSpace: THREE.SRGBColorSpace });
  const solids = new Map(), black = new THREE.Color(0);
  signal.addEventListener("abort", () => {
    target.dispose();
    solids.forEach(m => m.dispose());
  });
  const image = document.createElement("canvas"), out = image.getContext("2d", { willReadFrequently: true });
  const raw = new Uint8Array(target.width * target.height * 4);

  function mask(cam, roles) {
    const bg = stage.background, previous = renderer.getRenderTarget();
    const materials = meshes.map(m => m.material);
    try {
      meshes.forEach((m, i) => {
        m.visible = !!roles[i];
        if (!m.visible) return;
        const side = [m.material].flat()[0].side, key = roles[i] + side;
        if (!solids.has(key)) solids.set(key, new THREE.MeshBasicMaterial({
          side, color: roles[i] === "eye" ? 0x76bff5 : 0xf5dac8, toneMapped: false,
        }));
        m.material = solids.get(key);
      });
      stage.background = black;
      renderer.setRenderTarget(target);
      renderer.render(stage, cam);
      const { width, height } = target;
      renderer.readRenderTargetPixels(target, 0, 0, width, height, raw);
      const data = new Uint8ClampedArray(raw.length), stride = width * 4;
      for (let i = 0; i < height; i++) {
        data.set(raw.subarray(i * stride, (i + 1) * stride), (height - i - 1) * stride);
      }
      return data;
    } finally {
      renderer.setRenderTarget(previous);
      stage.background = bg;
      meshes.forEach((m, i) => { m.material = materials[i]; });
    }
  }

  // A sample never yields with a temporary pose, layer or target active.
  return function capture(kind, sample, roles, review = false) {
    const closure = kind === "closure", { angle, weights, x, y } = sample;
    const width = closure ? 820 : target.width, height = closure ? 290 : target.height;
    const rad = THREE.MathUtils.degToRad(angle);
    const span = frame.span * (closure ? .87 : .28);
    const offset = { zoom: 1, y: 0, x: closure ? 0 : -Math.sign(angle) * frame.span * .27 * Math.cos(rad) };
    const cam = makeCamera({ ...frame, span }, rad, height / width, offset);
    const visibility = meshes.map(m => m.visible);
    const look = vrm.lookAt;
    function aim(h, v) {
      if (!look) return;
      const ap = look.applier;
      look.yaw = h * ap.rangeMapHorizontalOuter.inputMaxValue;
      look.pitch = -v * (v >= 0 ? ap.rangeMapVerticalUp : ap.rangeMapVerticalDown).inputMaxValue;
      vrm.humanoid.update();
      look.update(0);
      vrm.expressionManager?.update();
      vrm.nodeConstraintManager?.update();
      stage.updateMatrixWorld(true);
    }
    function grab() {
      if (renderer.domElement.width !== width || renderer.domElement.height !== height || renderer.getPixelRatio() !== 1) {
        renderer.setDrawingBufferSize(width, height, 1);
      }
      renderer.render(stage, cam);
      if (image.width !== width || image.height !== height) { image.width = width; image.height = height; }
      out.clearRect(0, 0, width, height);
      out.drawImage(renderer.domElement, 0, 0);
      return out.getImageData(0, 0, width, height).data;
    }
    try {
      pose(weights);
      aim(x, y);
      const normal = closure || review ? grab() : null;
      if (closure) meshes.forEach((m, i) => { if (roles[i] === "eye") m.visible = false; });
      const isolated = closure ? grab() : mask(cam, roles);
      const marked = review ? (closure ? normal : isolated).slice() : null;
      const result = closure ? eyePixels(normal, isolated, width, height, marked) :
        cornerPixels(isolated, width, height, marked);
      return { result, width, height, span, offset, images: [normal, isolated, marked] };
    } finally {
      meshes.forEach((m, i) => { m.visible = visibility[i]; });
      pose({});
      aim(0, 0);
    }
  };
}
