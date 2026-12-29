// SPDX-License-Identifier: Apache-2.0
import { attachmentActions, motionSummary, tipSeries } from "./attachment_motion.js";
import { renderMode } from "./visual_inspection.js";
import { applyCrop, drawSilhouette } from "./regression_view.js";
import { createLights } from "/preview_lighting.js";
import * as THREE from "three";
import { GLTFLoader } from "three/addons/loaders/GLTFLoader.js";
import { VRMLoaderPlugin, VRMUtils } from "@pixiv/three-vrm";
import { createTracker, attachmentCenter, drawAnchors, renderSelection } from "./attachment_tracking.js";
import { inspectDeformation, screeningZones } from "./deformation.js";
import { gazeSupport } from "./gaze.js";
import { library, bindMotions, loadMotions } from "./motion_library.js";
import { FPS, WARMUP, handPose, scenarios, poseAt, observeContacts, contactStats, record } from "./skirt_motion.js";

export async function readInspectionVrm(url, signal, embeddedOnly = false) {
  const response = await fetch(url, { cache: "no-store", signal });
  if (!response.ok) throw Error("无法读取当前 VRM，请刷新。");
  const bytes = await response.arrayBuffer();
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  const sha256 = Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");
  signal.throwIfAborted();
  // A locally chosen reference must not cause any remote resource requests.
  const manager = embeddedOnly ? new THREE.LoadingManager().setURLModifier(uri => {
    if (!/^(data|blob):/i.test(uri)) throw Error("原件 VRM 需要内嵌贴图和几何数据。");
    return uri;
  }) : undefined;
  const loader = new GLTFLoader(manager).register(parser => new VRMLoaderPlugin(parser));
  return { gltf: await loader.parseAsync(bytes, ""), sha256 };
}

export async function loadSimulation(url, lighting, signal, embeddedOnly = false) {
  const [{ gltf, sha256 }, banks] = await Promise.all([
    readInspectionVrm(url, signal, embeddedOnly), loadMotions().catch(() => null),
  ]);
  try {
    signal.throwIfAborted();
    const vrm = gltf.userData.vrm;
    if (!vrm?.humanoid) throw Error("请使用带人形骨架的 VRM。");
    const stage = new THREE.Scene();
    stage.environment = lighting.environment;
    const lights = createLights(stage, "vrm");
    const root = new THREE.Group();
    root.add(vrm.scene);
    stage.add(root);
    stage.updateMatrixWorld(true);
    const hips = vrm.humanoid.getNormalizedBoneNode("hips");
    const origin = hips.getWorldPosition(new THREE.Vector3());
    const height = origin.y;
    const restY = hips.position.y;
    const playMotion = banks && bindMotions(vrm.humanoid, banks);
    const nodes = [], meshes = [];
    root.traverse(node => {
      if (node.isMesh) {
        node.frustumCulled = false;
        if (node.material) meshes.push(node);
      } else nodes.push(node);
    });
    const capture = () => {
      const pose = new Float64Array(nodes.length * 7);
      nodes.forEach((node, i) => {
        node.position.toArray(pose, i * 7);
        node.quaternion.toArray(pose, i * 7 + 3);
      });
      return pose;
    };
    const restore = pose => {
      nodes.forEach((node, i) => {
        node.position.fromArray(pose, i * 7);
        node.quaternion.fromArray(pose, i * 7 + 3);
        node.updateMatrix();
      });
      stage.updateMatrixWorld(true);
    };
    const rest = capture();
    const manager = vrm.springBoneManager;
    const nodeId = obj => gltf.parser.associations.get(obj)?.nodes;
    const springs = gltf.parser.json.extensions?.VRMC_springBone?.springs || [];
    const runtime = [...(manager?.joints || [])];
    const allChains = springs.map((spring, id) => {
      const nodes = (spring.joints || []).map(j => j.node);
      const name = spring.name || gltf.parser.json.nodes[nodes[0]]?.name || "";
      const joints = runtime.filter(j => nodes.includes(nodeId(j.bone)));
      joints.sort((a,b) => nodes.indexOf(nodeId(a.bone))-nodes.indexOf(nodeId(b.bone)));
      return { id, name, joints };
    });
    const chains = allChains.filter(c => /^skirt/i.test(c.name));
    const rotate = (name, x, y, z) => vrm.humanoid.getNormalizedBoneNode(name)?.rotation.set(x, y, z);

    const support = gazeSupport(vrm, gltf.parser.json.extensions?.VRMC_vrm?.lookAt);
    function resetPose() {
      restore(rest);
      vrm.expressionManager?.resetValues();
      if (vrm.lookAt) {
        vrm.lookAt.yaw = vrm.lookAt.pitch = 0;
        vrm.lookAt.update(0);
      }
      vrm.expressionManager?.update();
    }

    function still(ctx, shot, x, y, size, renderer, reference) {
      resetPose();
      const { hand, fist, expression, gaze, angle } = shot;
      let warning = "";
      if (hand && fist != null) handPose(rotate, fist);
      if (hand && !vrm.humanoid.getNormalizedBoneNode(hand)) warning = "缺少手骨";
      vrm.humanoid.update();
      if (expression) {
        if (!vrm.expressionManager?.getExpression(expression)?.binds?.length) warning = "缺少表情绑定";
        else vrm.expressionManager.setValue(expression, 1);
      }
      if (gaze) {
        const [h, v] = gaze;
        if ((h && !support.available.includes(h > 0 ? "lookLeft" : "lookRight")) ||
            (v && !support.available.includes(v > 0 ? "lookUp" : "lookDown"))) warning = support.message;
        else {
          const look = vrm.lookAt, a = look.applier;
          look.yaw = h * a.rangeMapHorizontalOuter.inputMaxValue;
          look.pitch = -v * (v > 0 ? a.rangeMapVerticalUp : a.rangeMapVerticalDown).inputMaxValue;
          look.update(0);
        }
      }
      vrm.expressionManager?.update();
      vrm.nodeConstraintManager?.update();
      stage.updateMatrixWorld(true);
      const target = (vrm.humanoid.getNormalizedBoneNode(hand || "head") || hips).getWorldPosition(new THREE.Vector3());
      if (!hand) target.y += height * 0.03;
      const span = height * (hand ? 0.46 : shot.closeup ? 0.29 : 0.39);
      const camera = reference || new THREE.OrthographicCamera(-span/2, span/2, span/2, -span/2, 0.01, 12);
      if (!reference) {
        const rad = angle * Math.PI / 180;
        camera.position.set(4 * Math.sin(rad), hand ? 1.6 : 0, 4 * Math.cos(rad)).add(target);
        camera.lookAt(target);
      }
      lights.update();
      renderer.render(stage, camera);
      ctx.drawImage(renderer.domElement, x, y, size, size);
      return { camera, warning };
    }

    function simulate(action, attachments = false, physicsOffOnly = false) {
      resetPose();
      const clip = library[action];
      if (clip && !playMotion) throw Error("内置动作数据未载入，请刷新。");
      const stress = attachmentActions[action];
      const warmup = stress ? FPS*2 : clip ? FPS : WARMUP;
      const selected = attachments ? allChains : chains;
      const colliders = [...new Set(selected.flatMap(c => c.joints.flatMap(j =>
        j.colliderGroups.flatMap(group => group.colliders))))];
      const series = new Map();
      const end = scenarios[action][1];
      const frames = [[], []];
      const hits = Array.from({ length: end + 1 }, () => new Set());
      const tracking = new Map();
      const stats = selected.map(({ id, name, joints }) => {
        if (attachments && joints.length) series.set(id, tipSeries(joints[0], joints.at(-1)));
        const chain = { id, name, ...contactStats(), pairs: [] };
        for (const joint of joints) {
          const pairs = new Map();
          for (const group of joint.colliderGroups) {
            for (const c of group.colliders) {
              if (pairs.has(c)) continue;
              const pair = { joint: joint.bone.name, collider: colliders.indexOf(c),
                bone: c.parent.name, ...contactStats() };
              pairs.set(c, pair);
              chain.pairs.push(pair);
            }
          }
          tracking.set(joint, { chain, pairs });
        }
        chain.joints = joints.map(j => ({ name: j.bone.name, node: nodeId(j.bone),
          center: j.center?.name ?? null, hitRadius: j.settings.hitRadius }));
        return chain;
      });
      let frame;
      const sample = (joint, collider, distance) => {
        const { chain, pairs } = tracking.get(joint);
        const pair = pairs.get(collider);
        record(chain, frame, pair.joint, pair.collider, distance);
        record(pair, frame, pair.joint, pair.collider, distance);
        if (distance < 0) hits[frame].add(joint);
      };

      // Never integrate backwards or advance the solver while seeking or rendering.
      for (const physics of physicsOffOnly ? [0] : [0, 1]) {
        restore(rest);
        manager?.reset();
        const step = f => {
          if (clip) playMotion(action, f);
          else poseAt(action, f, root, hips, restY, rotate);
          root.updateMatrixWorld(true);
          if (physics) vrm.update(1 / FPS);
          else {
            vrm.humanoid.update();
            vrm.nodeConstraintManager?.update();
          }
          stage.updateMatrixWorld(true);
        };
        if (clip || stress) {
          if (clip) playMotion(action, 0);
          else poseAt(action, 0, root, hips, restY, rotate);
          vrm.humanoid.update();
          stage.updateMatrixWorld(true);
          manager?.reset();
        }
        for (let i = 0; i < warmup; i++) step(0);
        observeContacts(physics ? tracking.keys() : [], sample, () => {
          for (frame = 0; frame <= end; frame++) {
            step(frame);
            frames[physics].push(capture());
            if (physics) for (const line of series.values()) line.capture();
          }
        });
      }
      if (attachments) for (const c of stats) c.motion = motionSummary(series.get(c.id)?.samples || [], action);
      return { frames, hits, report: { sha256, action, fps: FPS, warmup, end,
        chains: attachments ? stats.filter(c => chains.includes(allChains[c.id])) : stats,
        ...(attachments && { attachments: stats }),
        ...(clip && { motion: { version: 1, label: clip.label, source: clip.source } }),
        colliders: colliders.map(c => ({ bone: c.parent.name, node: nodeId(c.parent),
          type: c.shape.type, radius: c.shape.radius, inside: !!c.shape.inside,
          offset: c.shape.offset?.toArray(), tail: c.shape.tail?.toArray() })),
      } };
    }

    const tracker = createTracker(gltf, restore);

    function regionCenter(region) {
      if (region === "hips") {
        const p = hips.getWorldPosition(new THREE.Vector3());
        p.y -= height * .10;
        return p;
      }
      if (region === "shoulders") {
        const arm = side => vrm.humanoid.getNormalizedBoneNode(side + "UpperArm").getWorldPosition(new THREE.Vector3());
        return arm("left").lerp(arm("right"), .5);
      }
    }

    // Track animated joints and scale the close-up to the rest hip height.
    function limbView(region) {
      if (region === "whole") {
        // Fit the deformed mesh including hair, outstretched hands and shoes.
        const bounds = new THREE.Box3().setFromObject(root, true);
        return {center:bounds.getCenter(new THREE.Vector3()), span:bounds.getSize(new THREE.Vector3()).length()*1.04};
      }
      if (region === "torso") {
        const neck = vrm.humanoid.getNormalizedBoneNode("neck") || vrm.humanoid.getNormalizedBoneNode("head");
        const center = hips.getWorldPosition(new THREE.Vector3()).lerp(neck.getWorldPosition(new THREE.Vector3()),.44);
        return {center, span:height*.81};
      }
      if (region === "headNeck") {
        const head = vrm.humanoid.getNormalizedBoneNode("head").getWorldPosition(new THREE.Vector3());
        return {center:head, span:height*.76};
      }
      const match = /^(left|right)(Arm|Sleeve|Leg|Hand|Foot|Elbow|Hip)$/.exec(region);
      if (!match) return;
      const [, side, part] = match;
      const bone = name => vrm.humanoid.getNormalizedBoneNode(side + name)?.getWorldPosition(new THREE.Vector3());
      const unit = Math.max(.1, height);
      if (part === "Hip") return {center:bone("UpperLeg"), span:unit*.51};
      if (part === "Foot") return {center:bone("Foot"), span:unit*.63};
      if (part === "Elbow") return {center:bone("LowerArm"), span:unit*.56};
      if (part === "Sleeve") {
        const center = bone("UpperArm");
        center.y -= unit * .067;
        return { center, span: unit * .32 };
      }
      if (part === "Arm") return { center: bone("LowerArm").lerp(bone("Hand"), .52), span: unit * .79 };
      if (part === "Leg") return { center: bone("LowerLeg").lerp(bone("UpperLeg"), .13), span: unit * .96 };
      const center = bone("Hand"), finger = bone("MiddleProximal");
      return { center: finger ? center.lerp(finger, .78) : center, span: unit * .32 };
    }

    function frameCamera(take, frame, physics, view) {
      restore(take.frames[physics][frame]);
      const setup = view.tracking;
      const anchor = setup?.zoom > 1 && attachmentCenter(setup);
      const limb = limbView(view.region);
      const center = anchor || limb?.center || view.local?.center() || regionCenter(view.region);
      let scale = take.report.action === "jump" ? 1.67 : 1.44;
      if (setup) scale = anchor ? 2.25 / setup.zoom : 2.25;
      else if (attachmentActions[take.report.action] || take.report.motion) scale = view.region ? 1.05 : 2.4;
      const span = limb?.span ?? (view.local && !anchor ? view.local.span / view.zoom : Math.max(0.5, height) * scale);
      const camera = new THREE.OrthographicCamera(-span/2, span/2, span/2, -span/2, 0.01, 12);
      const angle = view.angle * Math.PI / 180;
      const target = origin.clone().applyMatrix4(root.matrixWorld);
      if (center) target.copy(center);
      else target.y = span * 0.45;
      const tilt = (view.tilt || 0) * Math.PI / 180;
      camera.position.setFromSphericalCoords(4, Math.PI/2 - tilt, angle).add(target);
      camera.lookAt(target);
      camera.updateMatrixWorld();
      if (view.crop) applyCrop(camera, view.crop);
      return { camera, span };
    }

    function pick(take, frame, physics, view, pointer) {
      const { camera } = frameCamera(take, frame, physics, view);
      const selected = view.tracking.isolated ? [...new Set(view.tracking.points.filter(Boolean).map(p => p.part))] : null;
      return tracker.pick(camera, pointer, selected);
    }

    function draw(ctx, take, frame, physics, x, y, size, view, renderer) {
      const setup = frameCamera(take, frame, physics, view);
      const camera = view.camera || setup.camera, span = setup.span;
      lights.update();
      const paint = () => renderer.render(stage, camera);
      if (view.silhouette) drawSilhouette(ctx, stage, renderer, paint, x, y, size);
      else {
        if (view.surface && view.surface !== "studio") renderMode(meshes, view.surface, paint);
        else if (view.heat) view.local.render(stage, paint);
        else renderSelection(stage, view.tracking, paint);
        ctx.drawImage(renderer.domElement, x, y, size, size);
      }
      if (!view.surface && ["drag", "brake", "sideStop"].includes(take.report.action)) {
        // A tracking camera can otherwise hide the entire translation when center = hips.
        const dx = root.position.x;
        const mid = x + size / 2, base = y + size - 17;
        const dark = !view.silhouette && stage.background.r < 0.15;
        ctx.fillStyle = dark ? "#d6deef" : "#495372";
        ctx.fillRect(mid - 100, base, 200, 2);
        ctx.fillRect(mid, base - 4, 2, 10);
        ctx.fillStyle = dark ? "#dfd8ff" : "#6952cb";
        ctx.fillRect(mid - 4 + dx * 120, base - 6, 8, 14);
        ctx.font = "17px system-ui";
        ctx.fillText("X " + dx.toFixed(2) + " m", x + 16, base + 5);
      }
      if (view.overlay) {
        const selected = chains.filter(c => view.chain === null || c.id === view.chain);
        overlay(ctx, camera, x, y, size, span, selected.flatMap(c => c.joints), physics && take.hits[frame]);
      }
      if (view.marker) view.local.marker(ctx, camera, x, y, size, frame);
      if (view.tracking) drawAnchors(ctx, camera, x, y, size, view.tracking);
      return camera;
    }
    const strain = (take, options) => inspectDeformation(vrm, tracker, restore, take, options, rest);
    const screening = () => { restore(rest); return screeningZones(vrm, tracker); };
    const rawBone = name => vrm.humanoid.getRawBoneNode(name);
    const boneRoles = new Map(Object.keys(vrm.humanoid.humanBones).map(name=>[rawBone(name),name]));
    return { sha256, rawBone, boneRoles, screening, restore, allChains, hasLibrary: !!banks, simulate, still, draw, frameCamera, tracker, pick, strain, dispose: () => VRMUtils.deepDispose(vrm.scene) };
  } catch (error) {
    VRMUtils.deepDispose(gltf.scene);
    throw error;
  }
}

// Orthographic projection of post-step geometry. Solver distances are measured
// earlier, at each individual collision test, not from these screen positions.
function overlay(ctx, camera, x, y, size, span, joints, hits) {
  ctx.save();
  ctx.translate(x, y);
  ctx.beginPath();
  ctx.rect(0, 0, size, size);
  ctx.clip();
  const pixel = (offset, parent) => {
    const p = offset.clone().applyMatrix4(parent.matrixWorld).project(camera);
    return [(1 + p.x) * size / 2, (1 - p.y) * size / 2];
  };
  ctx.lineCap = "round";
  const colliders = new Set(joints.flatMap(j => j.colliderGroups.flatMap(g => g.colliders)));
  for (const { shape, parent } of colliders) {
    if (!["sphere", "capsule"].includes(shape.type)) continue;
    const start = pixel(shape.offset, parent);
    const end = shape.tail ? pixel(shape.tail, parent) : start;
    const width = Math.max(1, shape.radius * size * 2 / span);
    ctx.beginPath();
    ctx.moveTo(...start);
    ctx.lineTo(...end);
    ctx.strokeStyle = "#1665dd45";
    ctx.lineWidth = width;
    ctx.stroke();
    ctx.lineWidth = 2;
    ctx.strokeStyle = "#1768ce";
    ctx.stroke();
  }
  for (const j of joints) {
    const p = pixel(j.initialLocalChildPosition, j.bone);
    ctx.fillStyle = ctx.strokeStyle = hits && hits.has(j) ? "#ef4a14" : "#008072";
    ctx.beginPath();
    ctx.arc(...p, j.settings.hitRadius * size / span, 0, 2 * Math.PI);
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(...p, 4, 0, 2 * Math.PI);
    ctx.fill();
    ctx.strokeStyle = "white";
    ctx.lineWidth = 1;
    ctx.stroke();
  }
  ctx.restore();
}
