# SPDX-License-Identifier: GPL-3.0-or-later
"""Stage 5 rigging helper: export hairless GLB for Tripo VRM rig and transfer weights from CC0 donor."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import bpy
import numpy as np
from mathutils import Euler, Matrix, Quaternion, Vector

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from blender.assemble import _extract_classified_metadata
from blender.donor_build import VRM1_CAMEL_TO_SNAKE
from blender.render_preview import _render_4view_sheet, _setup_world_and_lights
from blender.rig_diagnostics import corrected_bones, inspect_rig
from blender.upper_body_parts import RESTORE_WARNING, distant_islands, restore_upper_body
from server.rig_groups import RIG_ROLES, rig_roles_by_part, wing_mounts_by_part


CORE_RIG_COLLECTIONS = ("Tex_head", "Tex_upper_body", "Tex_lower_body")
HAND_FINGER_PATTERNS = ("Hand", "Thumb", "Index", "Middle", "Ring", "Little")
FINGERTIPS = {
    side: tuple(f"{side}{finger}Distal" for finger in ("Thumb", "Index", "Middle", "Ring", "Little"))
    for side in ("left", "right")
}

TRIPO_J_BIP_TO_VRM1: Dict[str, str] = {
    "J_Bip_C_Hips": "hips",
    "J_Bip_C_Spine": "spine",
    "J_Bip_C_Chest": "chest",
    "J_Bip_C_UpperChest": "upperChest",
    "J_Bip_C_Neck": "neck",
    "J_Bip_C_Head": "head",
    "J_Bip_L_Shoulder": "leftShoulder",
    "J_Bip_L_UpperArm": "leftUpperArm",
    "J_Bip_L_LowerArm": "leftLowerArm",
    "J_Bip_L_Hand": "leftHand",
    "J_Bip_R_Shoulder": "rightShoulder",
    "J_Bip_R_UpperArm": "rightUpperArm",
    "J_Bip_R_LowerArm": "rightLowerArm",
    "J_Bip_R_Hand": "rightHand",
    "J_Bip_L_UpperLeg": "leftUpperLeg",
    "J_Bip_L_LowerLeg": "leftLowerLeg",
    "J_Bip_L_Foot": "leftFoot",
    "J_Bip_L_ToeBase": "leftToes",
    "J_Bip_R_UpperLeg": "rightUpperLeg",
    "J_Bip_R_LowerLeg": "rightLowerLeg",
    "J_Bip_R_Foot": "rightFoot",
    "J_Bip_R_ToeBase": "rightToes",
    "J_Bip_L_Thumb1": "leftThumbMetacarpal",
    "J_Bip_L_Thumb2": "leftThumbProximal",
    "J_Bip_L_Thumb3": "leftThumbDistal",
    "J_Bip_L_Index1": "leftIndexProximal",
    "J_Bip_L_Index2": "leftIndexIntermediate",
    "J_Bip_L_Index3": "leftIndexDistal",
    "J_Bip_L_Middle1": "leftMiddleProximal",
    "J_Bip_L_Middle2": "leftMiddleIntermediate",
    "J_Bip_L_Middle3": "leftMiddleDistal",
    "J_Bip_L_Ring1": "leftRingProximal",
    "J_Bip_L_Ring2": "leftRingIntermediate",
    "J_Bip_L_Ring3": "leftRingDistal",
    "J_Bip_L_Little1": "leftLittleProximal",
    "J_Bip_L_Little2": "leftLittleIntermediate",
    "J_Bip_L_Little3": "leftLittleDistal",
    "J_Bip_R_Thumb1": "rightThumbMetacarpal",
    "J_Bip_R_Thumb2": "rightThumbProximal",
    "J_Bip_R_Thumb3": "rightThumbDistal",
    "J_Bip_R_Index1": "rightIndexProximal",
    "J_Bip_R_Index2": "rightIndexIntermediate",
    "J_Bip_R_Index3": "rightIndexDistal",
    "J_Bip_R_Middle1": "rightMiddleProximal",
    "J_Bip_R_Middle2": "rightMiddleIntermediate",
    "J_Bip_R_Middle3": "rightMiddleDistal",
    "J_Bip_R_Ring1": "rightRingProximal",
    "J_Bip_R_Ring2": "rightRingIntermediate",
    "J_Bip_R_Ring3": "rightRingDistal",
    "J_Bip_R_Little1": "rightLittleProximal",
    "J_Bip_R_Little2": "rightLittleIntermediate",
    "J_Bip_R_Little3": "rightLittleDistal",
}

VRM1_PARENTS: Dict[str, Optional[str]] = {
    "hips": None,
    "spine": "hips",
    "chest": "spine",
    "upperChest": "chest",
    "neck": "upperChest",
    "head": "neck",
    "leftShoulder": "upperChest",
    "leftUpperArm": "leftShoulder",
    "leftLowerArm": "leftUpperArm",
    "leftHand": "leftLowerArm",
    "rightShoulder": "upperChest",
    "rightUpperArm": "rightShoulder",
    "rightLowerArm": "rightUpperArm",
    "rightHand": "rightLowerArm",
    "leftUpperLeg": "hips",
    "leftLowerLeg": "leftUpperLeg",
    "leftFoot": "leftLowerLeg",
    "leftToes": "leftFoot",
    "rightUpperLeg": "hips",
    "rightLowerLeg": "rightUpperLeg",
    "rightFoot": "rightLowerLeg",
    "rightToes": "rightFoot",
}
for _side in ("left", "right"):
    VRM1_PARENTS[f"{_side}ThumbMetacarpal"] = f"{_side}Hand"
    VRM1_PARENTS[f"{_side}ThumbProximal"] = f"{_side}ThumbMetacarpal"
    VRM1_PARENTS[f"{_side}ThumbDistal"] = f"{_side}ThumbProximal"
    for _f in ("Index", "Middle", "Ring", "Little"):
        VRM1_PARENTS[f"{_side}{_f}Proximal"] = f"{_side}Hand"
        VRM1_PARENTS[f"{_side}{_f}Intermediate"] = f"{_side}{_f}Proximal"
        VRM1_PARENTS[f"{_side}{_f}Distal"] = f"{_side}{_f}Intermediate"

CORE_FIT_ORDER = [
    "spine",
    "chest",
    "upperChest",
    "neck",
    "head",
    "leftShoulder",
    "leftUpperArm",
    "leftLowerArm",
    "leftHand",
    "rightShoulder",
    "rightUpperArm",
    "rightLowerArm",
    "rightHand",
    "leftUpperLeg",
    "leftLowerLeg",
    "leftFoot",
    "leftToes",
    "rightUpperLeg",
    "rightLowerLeg",
    "rightFoot",
    "rightToes",
]


def _bbox_of(objs: List[bpy.types.Object]) -> Tuple[Vector, Vector]:
    pmin = Vector((1e9, 1e9, 1e9))
    pmax = Vector((-1e9, -1e9, -1e9))
    for obj in objs:
        mw = obj.matrix_world
        for v in obj.data.vertices:
            w = mw @ v.co
            pmin.x = min(pmin.x, w.x)
            pmin.y = min(pmin.y, w.y)
            pmin.z = min(pmin.z, w.z)
            pmax.x = max(pmax.x, w.x)
            pmax.y = max(pmax.y, w.y)
            pmax.z = max(pmax.z, w.z)
    return pmin, pmax


def _point_to_segment_dist(p: Vector, a: Vector, b: Vector) -> float:
    ab = b - a
    denom = ab.dot(ab)
    if denom < 1e-10:
        return (p - a).length
    t = max(0.0, min(1.0, (p - a).dot(ab) / denom))
    proj = a + ab * t
    return (p - proj).length


def cmd_export_rig_input(args: argparse.Namespace) -> None:
    bpy.ops.wm.open_mainfile(filepath=args.character_blend)

    sources: List[bpy.types.Object] = []
    seen = set()
    included_counts: Dict[str, int] = {}
    for cname in CORE_RIG_COLLECTIONS:
        col = bpy.data.collections.get(cname)
        if not col:
            continue
        cnt = 0
        for obj in col.objects:
            if obj.type == "MESH" and obj.name not in seen:
                seen.add(obj.name)
                sources.append(obj)
                cnt += 1
        included_counts[cname] = cnt

    if not sources:
        raise RuntimeError(f"No mesh objects found in {CORE_RIG_COLLECTIONS} inside {args.character_blend}")

    clay_mat = bpy.data.materials.new("RigInputClay")
    clay_mat.use_nodes = True
    bsdf = next((n for n in clay_mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (0.76, 0.77, 0.82, 1.0)
        if "Roughness" in bsdf.inputs:
            bsdf.inputs["Roughness"].default_value = 0.75
        if "Specular IOR Level" in bsdf.inputs:
            bsdf.inputs["Specular IOR Level"].default_value = 0.15

    bpy.ops.object.select_all(action="DESELECT")
    clones: List[bpy.types.Object] = []
    for src in sources:
        c = src.copy()
        c.data = src.data.copy()
        c.data.materials.clear()
        c.data.materials.append(clay_mat)
        bpy.context.scene.collection.objects.link(c)
        c.select_set(True)
        clones.append(c)

    bpy.context.view_layer.objects.active = clones[0]
    if len(clones) > 1:
        bpy.ops.object.join()
    joined = bpy.context.view_layer.objects.active
    joined.name = "RigInputHairless"

    for o in list(bpy.data.objects):
        if o != joined:
            bpy.data.objects.remove(o, do_unlink=True)

    bmin, bmax = _bbox_of([joined])
    dims = bmax - bmin
    meta: Dict[str, Any] = {
        "character_blend": args.character_blend,
        "included_collections": included_counts,
        "excluded_collections": ["Tex_hair", "Tex_accessories"],
        "vertices": len(joined.data.vertices),
        "polygons": len(joined.data.polygons),
        "bbox_min_m": [round(bmin.x, 4), round(bmin.y, 4), round(bmin.z, 4)],
        "bbox_max_m": [round(bmax.x, 4), round(bmax.y, 4), round(bmax.z, 4)],
        "skull_top_z_m": round(bmax.z, 4),
        "dimensions_m": [round(dims.x, 4), round(dims.y, 4), round(dims.z, 4)],
    }

    os.makedirs(os.path.dirname(os.path.abspath(args.out_glb)), exist_ok=True)
    bpy.ops.object.select_all(action="DESELECT")
    joined.select_set(True)
    bpy.ops.export_scene.gltf(
        filepath=args.out_glb,
        use_selection=True,
        export_format="GLB",
        export_yup=True,
        export_texcoords=False,
        export_materials="EXPORT",
    )
    print(f"Exported hairless rig input -> {args.out_glb}")

    if args.out_meta_json:
        os.makedirs(os.path.dirname(os.path.abspath(args.out_meta_json)), exist_ok=True)
        with open(args.out_meta_json, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
            f.write("\n")
        print(json.dumps(meta, ensure_ascii=False, indent=2))

    if args.qa_4view:
        _setup_world_and_lights()
        _render_4view_sheet(bmin, bmax, args.qa_4view, 640, 880)


def _extract_unnormalized_tripo_bones(
    rig_fbx: str, rig_meta_json: str
) -> Tuple[Dict[str, Tuple[Vector, Vector]], Dict[str, Any]]:
    meta = json.loads(open(rig_meta_json, "r", encoding="utf-8").read())
    tmin = Vector(meta["bbox_min_m"])
    tmax = Vector(meta["bbox_max_m"])

    bpy.ops.wm.read_homefile(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=rig_fbx)
    arm = next((o for o in bpy.context.scene.objects if o.type == "ARMATURE"), None)
    meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if arm is None or not meshes:
        raise RuntimeError(f"Expected ARMATURE and MESH inside {rig_fbx}")

    fmin, fmax = _bbox_of(meshes)
    s = (tmax.z - tmin.z) / max(fmax.z - fmin.z, 1e-6)
    dx = 0.5 * (tmin.x + tmax.x) - s * 0.5 * (fmin.x + fmax.x)
    dy = 0.5 * (tmin.y + tmax.y) - s * 0.5 * (fmin.y + fmax.y)
    dz = tmin.z - s * fmin.z
    offset = Vector((dx, dy, dz))

    mw = arm.matrix_world
    bones_out: Dict[str, Tuple[Vector, Vector]] = {}
    for tripo_name, vrm_name in TRIPO_J_BIP_TO_VRM1.items():
        b = arm.data.bones.get(tripo_name)
        if b is None:
            raise KeyError(f"Missing expected Tripo bone {tripo_name!r} in {rig_fbx}")
        h = (mw @ b.head_local) * s + offset
        t = (mw @ b.tail_local) * s + offset
        vec = t - h
        if vec.length < 0.008:
            t = h + (vec.normalized() if vec.length > 1e-6 else Vector((0.0, 0.0, 1.0))) * 0.008
        bones_out[vrm_name] = (h, t)

    info = {
        "scale": round(s, 6),
        "offset": [round(dx, 5), round(dy, 5), round(dz, 5)],
        "fbx_bbox": [[round(c, 4) for c in fmin], [round(c, 4) for c in fmax]],
        "target_bbox": [[round(c, 4) for c in tmin], [round(c, 4) for c in tmax]],
    }
    return bones_out, info


def _build_vrm1_armature(bones_geom: Dict[str, Tuple[Vector, Vector]]) -> bpy.types.Object:
    arm_data = bpy.data.armatures.new("AvatarArmature")
    arm_obj = bpy.data.objects.new("AvatarArmature", arm_data)
    bpy.context.scene.collection.objects.link(arm_obj)
    bpy.context.view_layer.objects.active = arm_obj
    arm_obj.select_set(True)

    bpy.ops.object.mode_set(mode="EDIT")
    ebones = arm_data.edit_bones
    created: Dict[str, bpy.types.EditBone] = {}
    for name, (h, t) in bones_geom.items():
        eb = ebones.new(name)
        eb.head = h
        eb.tail = t
        created[name] = eb

    for name, parent_name in VRM1_PARENTS.items():
        if parent_name and parent_name in created:
            created[name].parent = created[parent_name]

    # Set clean deterministic bone rolls
    arm_bones = set(bones_geom.keys())
    limb_bones = {
        b for b in arm_bones if ("Shoulder" in b or "Arm" in b or "Hand" in b or "Thumb" in b or "Index" in b or "Middle" in b or "Ring" in b or "Little" in b)
    }
    bpy.ops.armature.select_all(action="DESELECT")
    for name, eb in created.items():
        eb.select = name not in limb_bones
    bpy.ops.armature.calculate_roll(type="GLOBAL_POS_Y")

    bpy.ops.armature.select_all(action="DESELECT")
    for name, eb in created.items():
        eb.select = name in limb_bones
    bpy.ops.armature.calculate_roll(type="GLOBAL_POS_Z")
    bpy.ops.object.mode_set(mode="OBJECT")

    ext = arm_data.vrm_addon_extension
    ext.spec_version = "1.0"
    hb = ext.vrm1.humanoid.human_bones
    for camel, snake in VRM1_CAMEL_TO_SNAKE.items():
        if camel in created:
            getattr(hb, snake).node.bone_name = camel

    return arm_obj


def _append_and_fit_donor(donor_blend: str, avatar_arm: bpy.types.Object) -> bpy.types.Object:
    with bpy.data.libraries.load(donor_blend, link=False) as (data_from, data_to):
        data_to.objects = [n for n in ("DonorArmature", "DonorBody") if n in data_from.objects]
    if len(data_to.objects) != 2:
        raise RuntimeError(f"Expected DonorArmature and DonorBody in {donor_blend}")

    donor_arm = None
    donor_body = None
    for o in data_to.objects:
        bpy.context.scene.collection.objects.link(o)
        if o.type == "ARMATURE":
            donor_arm = o
        elif o.type == "MESH":
            donor_body = o
    if donor_arm is None or donor_body is None:
        raise RuntimeError("Failed to link DonorArmature or DonorBody")

    # Ensure DonorBody follows DonorArmature cleanly when transforming
    if donor_body.parent != donor_arm:
        donor_body.parent = donor_arm
        donor_body.matrix_parent_inverse.identity()

    def bone_world_head_tail(arm_obj: bpy.types.Object, bname: str) -> Tuple[Vector, Vector]:
        b = arm_obj.data.bones[bname]
        return arm_obj.matrix_world @ b.head_local, arm_obj.matrix_world @ b.tail_local

    d_hips_h, _ = bone_world_head_tail(donor_arm, "hips")
    _, d_uc_t = bone_world_head_tail(donor_arm, "upperChest")
    a_hips_h, _ = bone_world_head_tail(avatar_arm, "hips")
    _, a_uc_t = bone_world_head_tail(avatar_arm, "upperChest")

    scale = max(0.5, min(1.5, (a_uc_t - a_hips_h).length / max((d_uc_t - d_hips_h).length, 1e-6)))
    donor_arm.scale = (scale, scale, scale)
    donor_arm.location = a_hips_h - d_hips_h * scale
    bpy.context.view_layer.update()

    # Pose-align DonorArmature bones to match Gemini-chan's A-pose limb angles & segment lengths
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = donor_arm
    donor_arm.select_set(True)
    bpy.ops.object.mode_set(mode="POSE")

    for bname in CORE_FIT_ORDER:
        pb = donor_arm.pose.bones.get(bname)
        ab = avatar_arm.data.bones.get(bname)
        if pb is None or ab is None:
            continue
        pb.rotation_mode = "QUATERNION"
        cur_h = donor_arm.matrix_world @ pb.head
        cur_t = donor_arm.matrix_world @ pb.tail
        cur_vec = cur_t - cur_h
        tgt_h = avatar_arm.matrix_world @ ab.head_local
        tgt_t = avatar_arm.matrix_world @ ab.tail_local
        tgt_vec = tgt_t - tgt_h
        if cur_vec.length < 1e-5 or tgt_vec.length < 1e-5:
            continue

        q_rot = cur_vec.normalized().rotation_difference(tgt_vec.normalized())
        len_ratio = max(0.65, min(1.45, tgt_vec.length / cur_vec.length))
        M_w = donor_arm.matrix_world @ pb.matrix
        R_piv = Matrix.Translation(cur_h) @ q_rot.to_matrix().to_4x4() @ Matrix.Translation(-cur_h)
        M_new_arm = donor_arm.matrix_world.inverted() @ (R_piv @ M_w)
        pb.matrix = M_new_arm @ Matrix.Scale(len_ratio, 4, (0, 1, 0))
        bpy.context.view_layer.update()

    bpy.ops.object.mode_set(mode="OBJECT")

    # Bake posed DonorBody in place and remove DonorArmature
    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = donor_body
    donor_body.select_set(True)
    arm_mod = next((m for m in donor_body.modifiers if m.type == "ARMATURE"), None)
    if arm_mod:
        bpy.ops.object.modifier_apply(modifier=arm_mod.name)
    bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    bpy.data.objects.remove(donor_arm, do_unlink=True)
    return donor_body


def _assign_rigid_weight(obj: bpy.types.Object, weights: Dict[str, float]) -> None:
    obj.vertex_groups.clear()
    n_verts = len(obj.data.vertices)
    all_idx = list(range(n_verts))
    for bname, w in weights.items():
        vg = obj.vertex_groups.new(name=bname)
        vg.add(all_idx, float(w), "REPLACE")


def _transfer_weights_from_donor(
    target_obj: bpy.types.Object, donor_body: bpy.types.Object, bone_names: List[str]
) -> None:
    target_obj.vertex_groups.clear()
    for bname in bone_names:
        target_obj.vertex_groups.new(name=bname)

    mod = target_obj.modifiers.new(name="DonorTransfer", type="DATA_TRANSFER")
    mod.object = donor_body
    mod.use_vert_data = True
    mod.data_types_verts = {"VGROUP_WEIGHTS"}
    mod.vert_mapping = "POLYINTERP_NEAREST"
    mod.mix_mode = "REPLACE"
    mod.layers_vgroup_select_src = "ALL"
    mod.layers_vgroup_select_dst = "NAME"

    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = target_obj
    target_obj.select_set(True)
    # Move DATA_TRANSFER to index 0 before applying so Blender doesn't warn about modifier order
    if len(target_obj.modifiers) > 1:
        bpy.ops.object.modifier_move_to_index(modifier=mod.name, index=0)
    bpy.ops.object.modifier_apply(modifier=mod.name)


def _assign_sleeve_weights(
    obj: bpy.types.Object, avatar_arm: bpy.types.Object, side: str
) -> None:
    """Weight a single-sided sleeve/cuff mesh strictly to {side}Shoulder/{side}UpperArm/{side}LowerArm."""
    obj.vertex_groups.clear()
    mw_arm = avatar_arm.matrix_world
    mw_obj = obj.matrix_world

    sh_b = avatar_arm.data.bones.get(f"{side}Shoulder")
    ua_b = avatar_arm.data.bones[f"{side}UpperArm"]
    la_b = avatar_arm.data.bones[f"{side}LowerArm"]

    u_h = mw_arm @ ua_b.head_local
    u_t = mw_arm @ ua_b.tail_local
    l_h = mw_arm @ la_b.head_local
    l_t = mw_arm @ la_b.tail_local

    ua_dir = (u_t - u_h).normalized()
    la_dir = (l_t - l_h).normalized()
    elbow_axis = (ua_dir + la_dir).normalized()

    vg_sh = obj.vertex_groups.new(name=f"{side}Shoulder") if sh_b else None
    vg_ua = obj.vertex_groups.new(name=f"{side}UpperArm")
    vg_la = obj.vertex_groups.new(name=f"{side}LowerArm")

    half_band = 0.055
    for v in obj.data.vertices:
        wco = mw_obj @ v.co
        s_elbow = (wco - l_h).dot(elbow_axis)
        t_low = max(0.0, min(1.0, (s_elbow + half_band) / (2.0 * half_band)))
        w_la = t_low * t_low * (3.0 - 2.0 * t_low)
        w_ua = 1.0 - w_la

        w_sh = 0.0
        if vg_sh is not None:
            s_sh = (wco - u_h).dot(ua_dir)
            if s_sh < 0.04:
                t_sh = max(0.0, min(1.0, (0.04 - s_sh) / 0.06))
                w_sh = 0.35 * (t_sh * t_sh * (3.0 - 2.0 * t_sh))
                w_ua *= (1.0 - w_sh)
                w_la *= (1.0 - w_sh)

        if vg_sh is not None and w_sh > 1e-4:
            vg_sh.add([v.index], w_sh, "REPLACE")
        if w_ua > 1e-4:
            vg_ua.add([v.index], w_ua, "REPLACE")
        if w_la > 1e-4:
            vg_la.add([v.index], w_la, "REPLACE")


def _assign_hand_weights(
    obj: bpy.types.Object, avatar_arm: bpy.types.Object, side: str
) -> int:
    """Assign crisp wrist->palm->isolated-finger capsule weights across an isolated hand mesh."""
    obj.vertex_groups.clear()
    mw_arm = avatar_arm.matrix_world
    mw_obj = obj.matrix_world

    lower_name = f"{side}LowerArm"
    hand_name = f"{side}Hand"
    hb = avatar_arm.data.bones[hand_name]
    h_h = mw_arm @ hb.head_local
    h_t = mw_arm @ hb.tail_local
    hand_len = max((h_t - h_h).length, 1e-4)
    hand_dir = (h_t - h_h).normalized()
    palm_end = h_h + hand_dir * (hand_len * 0.78)

    finger_chains: Dict[str, List[Tuple[str, Vector, Vector]]] = {}
    all_bones = [lower_name, hand_name]
    for f in ("Thumb", "Index", "Middle", "Ring", "Little"):
        segs = ("Metacarpal", "Proximal", "Distal") if f == "Thumb" else ("Proximal", "Intermediate", "Distal")
        chain: List[Tuple[str, Vector, Vector]] = []
        for seg in segs:
            bn = f"{side}{f}{seg}"
            b = avatar_arm.data.bones.get(bn)
            if b is not None:
                chain.append((bn, mw_arm @ b.head_local, mw_arm @ b.tail_local))
                all_bones.append(bn)
        if chain:
            finger_chains[f] = chain

    vg_map = {bn: obj.vertex_groups.new(name=bn) for bn in all_bones}
    updated = 0

    for v in obj.data.vertices:
        wco = mw_obj @ v.co
        rel = wco - h_h
        proj = rel.dot(hand_dir)
        d_palm = _point_to_segment_dist(wco, h_h, palm_end)

        best_chain: List[Tuple[str, Vector, Vector]] = []
        best_f = ""
        best_d = 999.0
        for f_name, chain in finger_chains.items():
            fd = min(_point_to_segment_dist(wco, a, b) for _, a, b in chain)
            if fd < best_d:
                best_d = fd
                best_f = f_name
                best_chain = chain

        if proj <= 0.012 and not (best_f == "Thumb" and best_d < d_palm * 0.80 and proj > -0.005):
            a = max(0.0, min(1.0, (proj - (-0.025)) / 0.037))
            w_hand = a * a * (3.0 - 2.0 * a)
            w_low = 1.0 - w_hand
            if w_low > 1e-4:
                vg_map[lower_name].add([v.index], w_low, "REPLACE")
            if w_hand > 1e-4:
                vg_map[hand_name].add([v.index], w_hand, "REPLACE")
            updated += 1
            continue

        if best_chain and (best_d < d_palm * 0.92 or proj > hand_len * 0.80):
            raw_w: Dict[str, float] = {}
            for bn, a, b in best_chain:
                d = _point_to_segment_dist(wco, a, b)
                raw_w[bn] = 1.0 / ((d + 0.0025) ** 5)
            # Gentle hand root blend only right at knuckle/thumb base
            knuckle_h, knuckle_t = best_chain[0][1], best_chain[0][2]
            k_dir = (knuckle_t - knuckle_h).normalized()
            if (wco - knuckle_h).dot(k_dir) < 0.010:
                raw_w[hand_name] = 0.28 / ((d_palm + 0.004) ** 4)
            tot = sum(raw_w.values())
            for bn, w in raw_w.items():
                wn = w / tot
                if wn > 1e-4:
                    vg_map[bn].add([v.index], wn, "REPLACE")
            updated += 1
            continue

        # Core palm
        vg_map[hand_name].add([v.index], 1.0, "REPLACE")
        updated += 1

    return updated


def _classify_upper_body_mesh(
    obj: bpy.types.Object, avatar_arm: bpy.types.Object, role: Optional[str] = None
) -> Tuple[str, str]:
    """Use explicit roles first. Only unlabelled parts need geometric classification."""
    if role is not None:
        return RIG_ROLES[role]

    mw_arm = avatar_arm.matrix_world
    mw_obj = obj.matrix_world
    pts = [mw_obj @ v.co for v in obj.data.vertices]
    if not pts:
        return "torso", "center"

    xs = [p.x for p in pts]
    zs = [p.z for p in pts]
    min_x, max_x = min(xs), max(xs)
    min_z, max_z = min(zs), max(zs)

    if max_z < 0.85 and max(abs(min_x), abs(max_x)) < 0.27:
        return "waist_chain", "center"

    if min_x > 0.095:
        side = "left"
    elif max_x < -0.095:
        side = "right"
    else:
        return "torso", "center"

    # Check if this single-sided mesh covers actual fingertips
    hb = avatar_arm.data.bones.get(f"{side}Hand")
    if hb is not None and ((side == "left" and min_x > 0.20) or (side == "right" and max_x < -0.20)):
        h_h = mw_arm @ hb.head_local
        h_t = mw_arm @ hb.tail_local
        hand_dir = (h_t - h_h).normalized()
        f_segs: List[Tuple[Vector, Vector]] = []
        for f in ("Thumb", "Index", "Middle", "Ring", "Little"):
            segs = ("Metacarpal", "Proximal", "Distal") if f == "Thumb" else ("Proximal", "Intermediate", "Distal")
            for seg in segs:
                b = avatar_arm.data.bones.get(f"{side}{f}{seg}")
                if b is not None:
                    f_segs.append((mw_arm @ b.head_local, mw_arm @ b.tail_local))
        finger_hits = 0
        for p in pts:
            if (p - h_h).dot(hand_dir) > 0.055:
                if min((_point_to_segment_dist(p, a, b) for a, b in f_segs), default=99.0) < 0.015:
                    finger_hits += 1
        # Small fingertip attachments can have fewer than 20 vertices in total.
        if finger_hits >= 20 or finger_hits >= 0.8 * len(pts):
            return "hand", side

    # Keep bare upper-shoulder / upper-bicep meshes in 'torso' so they share continuous deltoid blending
    if max(abs(min_x), abs(max_x)) < 0.21 and min_z >= 1.07:
        return "torso", "center"

    return "sleeve", side


def _clear_vertex_weights(obj, vertex):
    # Removing a weight invalidates the other Blender group references on this vertex.
    for index in [g.group for g in vertex.groups]:
        obj.vertex_groups[index].remove([vertex.index])


def _smooth_shoulder_zone(
    obj: bpy.types.Object, avatar_arm: bpy.types.Object
) -> None:
    """Apply a continuous 3D deltoid blend across torso/upper-arm meshes to eliminate shoulder seam bulges."""
    mw_arm = avatar_arm.matrix_world
    mw_obj = obj.matrix_world
    vg_names = {vg.index: vg.name for vg in obj.vertex_groups}

    torso_keep = {"upperChest", "chest", "spine", "neck", "leftShoulder", "rightShoulder"}
    uc_vg = obj.vertex_groups.get("upperChest") or obj.vertex_groups.new(name="upperChest")

    sides = []
    for side, sign in (("left", 1.0), ("right", -1.0)):
        ua_b = avatar_arm.data.bones.get(f"{side}UpperArm")
        if ua_b is None:
            continue
        u_h = mw_arm @ ua_b.head_local
        u_t = mw_arm @ ua_b.tail_local
        ua_dir = (u_t - u_h).normalized()
        ua_vg = obj.vertex_groups.get(f"{side}UpperArm") or obj.vertex_groups.new(name=f"{side}UpperArm")
        sides.append((side, sign, u_h, ua_dir, ua_vg))

    for v in obj.data.vertices:
        wco = mw_obj @ v.co
        if wco.z <= 1.05:
            continue
        for side, sign, u_h, ua_dir, ua_vg in sides:
            if wco.x * sign <= 0.075:
                continue
            s = (wco - u_h).dot(ua_dir)
            t_s = max(0.0, min(1.0, (s + 0.025) / 0.115))
            u_x = max(0.0, min(1.0, (abs(wco.x) - 0.095) / 0.045))
            u_z = max(0.0, min(1.0, (wco.z - 1.14) / 0.05))
            m_x = u_x * u_x * (3.0 - 2.0 * u_x)
            m_z = u_z * u_z * (3.0 - 2.0 * u_z)
            t_arm = (t_s * t_s * (3.0 - 2.0 * t_s)) * max(m_x, m_z)

            # Preserve relative torso weights (falling back to upperChest), zero opposite/lower arm bleed
            torso_w = {}
            for g in v.groups:
                bn = vg_names.get(g.group)
                if bn in torso_keep and g.weight > 1e-5:
                    torso_w[bn] = torso_w.get(bn, 0.0) + float(g.weight)
            t_sum = sum(torso_w.values())
            if t_sum <= 1e-5:
                torso_w = {"upperChest": 1.0}
                t_sum = 1.0

            _clear_vertex_weights(obj, v)

            if 1.0 - t_arm > 1e-4:
                for bn, w in torso_w.items():
                    vg = obj.vertex_groups.get(bn) or uc_vg
                    vg.add([v.index], (1.0 - t_arm) * (w / t_sum), "REPLACE")
            if t_arm > 1e-4:
                ua_vg.add([v.index], t_arm, "REPLACE")
            break


def _is_thigh_ring_mesh(
    obj: bpy.types.Object, avatar_arm: bpy.types.Object
) -> Optional[str]:
    """Return 'left' or 'right' if a swing_skirt mesh is actually a tight thigh ring/buckle."""
    mw_arm = avatar_arm.matrix_world
    mw_obj = obj.matrix_world
    pts = [mw_obj @ v.co for v in obj.data.vertices]
    if not pts:
        return None
    zs = [p.z for p in pts]
    if max(zs) >= 0.75 or min(zs) <= 0.52:
        return None

    c = sum(pts, Vector((0.0, 0.0, 0.0))) / len(pts)
    best_side = None
    best_xy = 999.0
    for side in ("left", "right"):
        b = avatar_arm.data.bones.get(f"{side}UpperLeg")
        if b is None:
            continue
        h = mw_arm @ b.head_local
        t = mw_arm @ b.tail_local
        dz = h.z - t.z
        frac = max(0.0, min(1.0, (h.z - c.z) / dz)) if abs(dz) > 1e-5 else 0.5
        axis_pt = h.lerp(t, frac)
        d_xy = (Vector((c.x, c.y, 0.0)) - Vector((axis_pt.x, axis_pt.y, 0.0))).length
        if d_xy < best_xy:
            best_xy = d_xy
            best_side = side

    if best_side is not None and best_xy < 0.095:
        return best_side
    return None


def _zero_groups_with_fallback(
    obj: bpy.types.Object,
    banned_prefixes_or_names: Tuple[str, ...],
    fallback_bone: str,
    vertex_filter=None,
) -> int:
    banned_idx = {
        vg.index
        for vg in obj.vertex_groups
        if any(pat in vg.name for pat in banned_prefixes_or_names)
    }
    if not banned_idx:
        return 0
    fb_vg = obj.vertex_groups.get(fallback_bone) or obj.vertex_groups.new(name=fallback_bone)
    mw = obj.matrix_world
    fixed_cnt = 0
    for v in obj.data.vertices:
        if vertex_filter is not None and not vertex_filter(mw @ v.co):
            continue
        had_banned = False
        rem_sum = 0.0
        for index, weight in [(g.group, g.weight) for g in v.groups]:
            if index in banned_idx:
                had_banned = True
                obj.vertex_groups[index].remove([v.index])
            else:
                rem_sum += weight
        if had_banned and rem_sum < 1e-4:
            fb_vg.add([v.index], 1.0, "REPLACE")
            fixed_cnt += 1
    return fixed_cnt


def _apply_local_finger_weights(
    obj: bpy.types.Object, avatar_arm: bpy.types.Object
) -> int:
    """Compute crisp capsule weights for 15 finger bones + Hand ONLY inside tight finger envelope; strip finger bleed elsewhere."""
    mw_obj = obj.matrix_world
    mw_arm = avatar_arm.matrix_world
    updated = 0

    side_data = {}
    for side in ("left", "right"):
        hand_name = f"{side}Hand"
        hb = avatar_arm.data.bones.get(hand_name)
        if hb is None:
            continue
        h_head = mw_arm @ hb.head_local
        h_tail = mw_arm @ hb.tail_local
        hand_dir = (h_tail - h_head).normalized()

        finger_segs: List[Tuple[str, Vector, Vector]] = [(hand_name, h_head, h_tail)]
        pure_fingers: List[Tuple[str, Vector, Vector]] = []
        for f in ("Thumb", "Index", "Middle", "Ring", "Little"):
            segs = ("Metacarpal", "Proximal", "Distal") if f == "Thumb" else ("Proximal", "Intermediate", "Distal")
            for seg in segs:
                bn = f"{side}{f}{seg}"
                b = avatar_arm.data.bones.get(bn)
                if b:
                    pair = (bn, mw_arm @ b.head_local, mw_arm @ b.tail_local)
                    finger_segs.append(pair)
                    pure_fingers.append(pair)

        vg_map = {bn: (obj.vertex_groups.get(bn) or obj.vertex_groups.new(name=bn)) for bn, _, _ in finger_segs}
        side_data[side] = (hand_name, h_head, hand_dir, finger_segs, pure_fingers, vg_map)

    finger_pats = ("Thumb", "Index", "Middle", "Ring", "Little")
    for v in obj.data.vertices:
        wco = mw_obj @ v.co
        in_any_finger = False
        for side, (hand_name, h_head, hand_dir, finger_segs, pure_fingers, vg_map) in side_data.items():
            rel = wco - h_head
            proj = rel.dot(hand_dir)
            perp = (rel - hand_dir * proj).length
            # Tight envelope around palm + fingers (prevents catching flared kimono sleeve hanging below wrist)
            min_f_dist = min((_point_to_segment_dist(wco, a, b) for _, a, b in pure_fingers), default=99.0)
            if proj > -0.008 and perp < 0.046 and (min_f_dist < 0.028 or proj < 0.025):
                in_any_finger = True
                alpha = max(0.0, min(1.0, (proj - (-0.008)) / 0.020))
                raw_w: Dict[str, float] = {}
                for bn, a, b in finger_segs:
                    d = _point_to_segment_dist(wco, a, b)
                    raw_w[bn] = 1.0 / ((d + 0.003) ** 4)
                tot = sum(raw_w.values())
                if tot > 0:
                    for bn in raw_w:
                        raw_w[bn] /= tot
                    cur = {obj.vertex_groups[g.group].name: g.weight for g in v.groups}
                    blended = {}
                    for bn in set(cur.keys()) | set(raw_w.keys()):
                        w_val = (1.0 - alpha) * cur.get(bn, 0.0) + alpha * raw_w.get(bn, 0.0)
                        if w_val > 1e-4:
                            blended[bn] = w_val
                    _clear_vertex_weights(obj, v)
                    for bn, w_val in blended.items():
                        (vg_map.get(bn) or obj.vertex_groups.get(bn) or obj.vertex_groups.new(name=bn)).add(
                            [v.index], float(w_val), "REPLACE"
                        )
                    updated += 1
                break

        if not in_any_finger:
            # Strip any donor-transferred finger weights on sleeve cloth / torso
            removed_w = 0.0
            for index, weight in [(g.group, g.weight) for g in v.groups]:
                gname = obj.vertex_groups[index].name
                if any(pat in gname for pat in finger_pats):
                    removed_w += weight
                    obj.vertex_groups[index].remove([v.index])
            if removed_w > 1e-4:
                side = "left" if wco.x >= 0 else "right"
                fb = f"{side}LowerArm"
                (obj.vertex_groups.get(fb) or obj.vertex_groups.new(name=fb)).add([v.index], removed_w, "ADD")

    return updated


def _limit_and_audit_weights(
    obj: bpy.types.Object, avatar_arm: bpy.types.Object
) -> Dict[str, int]:
    """Prune to top 4 VRM bone influences per vertex, normalize sum=1.0, and fallback any unweighted vertex."""
    arm_bones = {b.name: b for b in avatar_arm.data.bones}
    mw_arm = avatar_arm.matrix_world
    mw_obj = obj.matrix_world

    pruned_verts = 0
    zero_fixed = 0
    unweighted = 0

    for v in obj.data.vertices:
        pairs = []
        for g in v.groups:
            bname = obj.vertex_groups[g.group].name
            if bname in arm_bones and g.weight > 1e-5:
                pairs.append((g.group, bname, float(g.weight)))
        pairs.sort(key=lambda x: x[2], reverse=True)
        if len(pairs) > 4:
            pruned_verts += 1
        top4 = pairs[:4]
        tot = sum(w for _, _, w in top4)

        _clear_vertex_weights(obj, v)

        if tot > 1e-5:
            for gidx, _, w in top4:
                obj.vertex_groups[gidx].add([v.index], w / tot, "REPLACE")
        else:
            # Fallback to nearest humanoid bone
            wco = mw_obj @ v.co
            best_b = min(
                arm_bones.values(),
                key=lambda b: _point_to_segment_dist(wco, mw_arm @ b.head_local, mw_arm @ b.tail_local),
            )
            vg = obj.vertex_groups.get(best_b.name) or obj.vertex_groups.new(name=best_b.name)
            vg.add([v.index], 1.0, "REPLACE")
            zero_fixed += 1

        if len(v.groups) == 0:
            unweighted += 1

    return {"pruned_verts": pruned_verts, "zero_fixed": zero_fixed, "unweighted": unweighted}


def _render_pose_qa_4panel(avatar_arm: bpy.types.Object, meshes: List[bpy.types.Object], out_path: str) -> None:
    scene = bpy.context.scene
    _setup_world_and_lights()
    cam = scene.objects.get("OrthoCam")
    if cam is None:
        cam_data = bpy.data.cameras.new("OrthoCam")
        cam_data.type = "ORTHO"
        cam = bpy.data.objects.new("OrthoCam", cam_data)
        scene.collection.objects.link(cam)
    scene.camera = cam

    tw, th = 640, 880
    scene.render.resolution_x = tw
    scene.render.resolution_y = th
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"

    bmin, bmax = _bbox_of(meshes)
    center_body = 0.5 * (bmin + bmax)
    span_body = max(bmax.x - bmin.x, bmax.y - bmin.y, bmax.z - bmin.z) * 1.18

    def reset_pose():
        for pb in avatar_arm.pose.bones:
            pb.rotation_mode = "QUATERNION"
            pb.location = (0.0, 0.0, 0.0)
            pb.rotation_quaternion = (1.0, 0.0, 0.0, 0.0)
            pb.scale = (1.0, 1.0, 1.0)
        bpy.context.view_layer.update()

    def rotate_bone_world(bname: str, euler_xyz_deg: Tuple[float, float, float]):
        pb = avatar_arm.pose.bones.get(bname)
        if pb is None:
            return
        q = Euler(tuple(math.radians(a) for a in euler_xyz_deg), "XYZ").to_quaternion()
        pb.rotation_mode = "QUATERNION"
        cur_h = avatar_arm.matrix_world @ pb.head
        M_w = avatar_arm.matrix_world @ pb.matrix
        R_piv = Matrix.Translation(cur_h) @ q.to_matrix().to_4x4() @ Matrix.Translation(-cur_h)
        pb.matrix = avatar_arm.matrix_world.inverted() @ (R_piv @ M_w)
        bpy.context.view_layer.update()

    bpy.ops.object.select_all(action="DESELECT")
    bpy.context.view_layer.objects.active = avatar_arm
    avatar_arm.select_set(True)
    bpy.ops.object.mode_set(mode="POSE")

    out_dir = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(out_dir, exist_ok=True)
    tiles: List[np.ndarray] = []

    def shoot(label: str, tgt: Vector, offset: Vector, ortho_s: float):
        cam.data.ortho_scale = ortho_s
        cam.data.clip_start = 0.01
        cam.data.clip_end = 20.0
        cam.location = tgt + offset
        cam.rotation_euler = (tgt - cam.location).normalized().to_track_quat("-Z", "Y").to_euler()
        p = os.path.join(out_dir, f"_tmp_pose_{label}.png")
        scene.render.filepath = p
        bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(p, check_existing=False)
        img.colorspace_settings.name = "Non-Color"
        tiles.append(np.array(img.pixels[:], dtype=np.float32).reshape((th, tw, 4))[::-1, :, :])
        bpy.data.images.remove(img)
        os.remove(p)

    # Panel 1: Rest Front
    reset_pose()
    shoot("1_rest", center_body, Vector((0.0, -3.5, 0.0)), span_body)

    # Panel 2: Raised arms (outward/upward) + head turn
    reset_pose()
    rotate_bone_world("leftUpperArm", (0.0, -48.0, 0.0))
    rotate_bone_world("leftLowerArm", (0.0, -16.0, 10.0))
    rotate_bone_world("rightUpperArm", (0.0, 48.0, 0.0))
    rotate_bone_world("rightLowerArm", (0.0, 16.0, -10.0))
    rotate_bone_world("head", (6.0, 0.0, -24.0))
    shoot("2_arms_head", center_body, Vector((0.0, -3.5, 0.0)), span_body)

    # Panel 3: Walking stride (front 3/4 view)
    reset_pose()
    rotate_bone_world("leftUpperLeg", (28.0, 0.0, 0.0))
    rotate_bone_world("leftLowerLeg", (-24.0, 0.0, 0.0))
    rotate_bone_world("rightUpperLeg", (-22.0, 0.0, 0.0))
    rotate_bone_world("leftUpperArm", (-20.0, 0.0, 0.0))
    rotate_bone_world("rightUpperArm", (20.0, 0.0, 0.0))
    shoot("3_walk", center_body, Vector((2.0, -2.9, 0.0)), span_body)

    # Panel 4: Left hand finger curl closeup
    reset_pose()
    for f in ("Index", "Middle", "Ring", "Little"):
        for seg, ang in (("Proximal", -38.0), ("Intermediate", -45.0), ("Distal", -35.0)):
            rotate_bone_world(f"left{f}{seg}", (0.0, ang, 0.0))
    rotate_bone_world("leftThumbProximal", (18.0, -22.0, -20.0))
    rotate_bone_world("leftThumbDistal", (12.0, -25.0, -18.0))
    lhand = avatar_arm.data.bones["leftHand"]
    hc = avatar_arm.matrix_world @ (0.5 * (lhand.head_local + lhand.tail_local))
    shoot("4_hand", hc + Vector((0.02, 0.0, -0.02)), Vector((0.0, -1.2, 0.12)), 0.28)

    reset_pose()
    bpy.ops.object.mode_set(mode="OBJECT")

    grid = np.concatenate(tiles, axis=1)[::-1, :, :].copy()
    out_img = bpy.data.images.new(os.path.basename(out_path), width=tw * 4, height=th, alpha=False)
    out_img.colorspace_settings.name = "Non-Color"
    out_img.pixels.foreach_set(grid.ravel())
    out_img.filepath_raw = out_path
    out_img.file_format = "PNG"
    out_img.save()
    bpy.data.images.remove(out_img)
    print(f"Saved pose QA sheet -> {out_path}")


def _restore_legacy_upper_body(meshes, reference):
    """Refit the Stage 3 face map after the standard -90 degree turn and body scaling."""
    parts = reference.get("upper_body", {}).get("parts", [])
    upper = [o for o in meshes if o.type == "MESH" and o.get("acc_texture_group") == "upper_body"]
    if len(upper) != 1 or len(parts) < 2 or upper[0].get("acc_recovery_review"):
        return

    # Neck repairs can change the upper bounds. Both groups share the same body transform.
    for group in ("upper_body", "lower_body"):
        anchors = [o for o in meshes if o.type == "MESH" and o.get("acc_texture_group") == group]
        if not anchors or group not in reference:
            continue
        low, high = reference[group]["bbox_min"], reference[group]["bbox_max"]
        origin = Vector((low.y, -high.x, low.z))
        span = Vector((high.y, -low.x, high.z)) - origin
        if min(span) <= 0:
            continue
        start, end = _bbox_of(anchors)
        scale = Vector([(end[i] - start[i]) / span[i] for i in range(3)])

        def transform(point):
            offset = Vector((point.y, -point.x, point.z)) - origin
            return start + Vector([offset[i] * scale[i] for i in range(3)])

        restored = restore_upper_body(upper, parts, transform)
        if restored:
            print(f"Restored {len(restored)} upper-body parts from Stage 3 using {group} bounds")
            return
    print(f"WARNING: {RESTORE_WARNING}", file=sys.stderr)


def _waist_chain_deviation(obj):
    """Report the final weights without undoing an intentional rig-plan edit."""
    names = {group.index: group.name for group in obj.vertex_groups}
    other_bones = set()
    count = 0
    for v in obj.data.vertices:
        if (len(v.groups) == 1 and names[v.groups[0].group] == "hips"
                and abs(v.groups[0].weight - 1.0) <= 1e-5):
            continue
        count += 1
        other_bones.update(names[g.group] for g in v.groups if names[g.group] != "hips")
    if count:
        return {"vertices": count, "other_bones": sorted(other_bones)}
    return None


def _sleeve_violations(obj, side, transition=(), examples=None):
    """Count each vertex once per problem, even when both occur together."""
    allowed = {side + name for name in ("Shoulder", "UpperArm", "LowerArm")}
    names = {g.index: g.name for g in obj.vertex_groups}
    hands = {name for name in names.values() if any(pattern in name for pattern in HAND_FINGER_PATTERNS)}
    non_arm = hand = 0
    for vertex in obj.data.vertices:
        active = {names[g.group] for g in vertex.groups if g.weight > 1e-4}
        extra = active - allowed - hands
        if vertex.index in transition:
            extra -= {"upperChest", "chest"}
        non_arm += bool(extra)
        hand += bool(active & hands)
        if examples is not None and len(examples) < 5 and (extra or active & hands):
            examples.append(dict(vertex=vertex.index, bones=sorted(extra | (active & hands))))
    return non_arm, hand


def _audit_fingertips(counts, bone_names, group_counts):
    if not group_counts.get("upper_body"):
        return
    missing = []
    for tips in FINGERTIPS.values():
        if all(name in bone_names for name in tips):
            missing.extend(name for name in tips if counts.get(name, 0) <= 0)
    if missing:
        raise RuntimeError(
            f"Weight audit failed: no dominant vertices for fingertip bones: {', '.join(missing)}. "
            "Check hand/sleeve separation, work/parts_classified.blend and skeleton alignment."
        )


def _part_key(obj):
    source, original = obj.get("acc_source"), obj.get("acc_orig_name")
    return f"{source}__{original}" if source and original else obj.name


def _unmatched_parts(by_part, texture, parts):
    # A join may keep one original name and an unrelated patch can restore the object count.
    return sorted(key for key in parts
                  if len(by_part.get(key, ())) != 1 or by_part[key][0].get("acc_texture_group") != texture)


def _wing_mounts(meshes, physics, texture_groups=None):
    """Validate both the current assignments and the mesh tags consumed by SpringBone."""
    mounts = wing_mounts_by_part(physics)
    moving = set(physics.get("swing_wings", {}).get("parts", []))
    tagged = {_part_key(o) for o in meshes if o.get("acc_physics_group") == "swing_wings"}
    stale = tagged - moving
    if stale:
        raise RuntimeError(f"swing_wings: stale assembly {sorted(stale)}。"
                           "当前分组未将这些零件设为翅膀轻摆，请重新导出分组并组装。")
    if not moving:
        return set()

    by_part = {}
    for obj in meshes:
        by_part.setdefault(_part_key(obj), []).append(obj)
    expected = {key: "swing_wings" for key in moving}
    expected.update({key: "fixed" for key in mounts.values()})
    for key, group in expected.items():
        if key not in by_part:
            raise RuntimeError(f"swing_wings: missing assembled part {key}。请检查分件并重新组装。")
        obj, *duplicates = by_part[key]
        if duplicates or obj.get("acc_rig_unresolved") or obj.get("acc_physics_group") != group:
            raise RuntimeError(f"swing_wings: ambiguous or stale assembly for {key} "
                               f"({obj.get('acc_texture_group')})。请确认翼面与固定件分开并重新组装。")

    for texture, entry in (texture_groups or {}).items():
        parts = entry.get("parts", [])
        if expected.keys().isdisjoint(parts):
            continue
        unresolved = _unmatched_parts(by_part, texture, parts)
        if unresolved:
            raise RuntimeError(f"swing_wings: {texture} 无法独立匹配 {unresolved}。"
                               "请先恢复翼面与固定件的分件边界并重新组装。")
    return {by_part[key][0].name for key in mounts.values()}


def _resolve_rig_groups(meshes, character_blend, *, inspection_issues=None, coverage=None):
    """Prefer the current project mapping over a standalone Blend's embedded snapshot."""
    body = [o for o in meshes if o.get("acc_texture_group") in ("upper_body", "lower_body")]
    work = Path(character_blend).resolve().parent
    path = work.parent / "parts" / "groups.json"
    if work.name == "work" and path.is_file():
        groups = json.loads(path.read_text(encoding="utf-8"))
        wing_mounts = _wing_mounts(meshes, groups.get("physics_groups", {}), groups.get("texture_groups"))
        if coverage is not None and wing_mounts:
            coverage["wing_mounts"] = sorted(wing_mounts)
        textures = groups.get("texture_groups", {})
        upper = set(textures.get("upper_body", {}).get("parts", []))
        lower = set(textures.get("lower_body", {}).get("parts", []))
        by_part = rig_roles_by_part(groups.get("rig_groups", {}), upper, lower, groups.get("physics_groups"))
        # A joined group may retain one part's original name. Count each texture separately.
        joined = {group for group, parts in (("upper_body", upper), ("lower_body", lower))
                  if len(parts) > 1 and sum(o.get("acc_texture_group") == group for o in body) == 1}
        candidates = {}
        for obj in meshes:
            candidates.setdefault(_part_key(obj), []).append(obj)

        # Only a texture carrying a rigid waist label needs this additional check.
        # A missing unlabelled panel could be part of any chain mesh in that texture.
        chains = {key for key, role in by_part.items() if role == "waist_chain"}
        unresolved = {}
        for group, parts in (("upper_body", upper), ("lower_body", lower)):
            if not chains.isdisjoint(parts):
                lost = _unmatched_parts(candidates, group, parts)
                if lost:
                    unresolved[group] = lost

        # Count original annotated parts, never the number of output objects.
        matched = {}
        ambiguous = []
        for key, role in by_part.items():
            objects = candidates.get(key)
            if not objects:
                continue
            expected = "lower_body" if key in lower else "upper_body"
            if (len(objects) != 1 or objects[0].get("acc_rig_unresolved") or expected in joined
                    or (role == "waist_chain" and expected in unresolved)
                    or objects[0].get("acc_texture_group") != expected):
                ambiguous.append(key)
            else:
                matched[key] = objects[0].name
        missing = sorted(by_part.keys() - candidates.keys())
        ambiguous.sort()
        if coverage is not None:
            coverage.update(requested=len(by_part), matched=len(matched), mesh_by_part=matched,
                            missing=missing, ambiguous=ambiguous)
            if unresolved:
                coverage["waist_chain_unresolved"] = unresolved
        if inspection_issues is None and (missing or ambiguous):
            if unresolved:
                raise RuntimeError(f"waist_chain: ambiguous parts {unresolved}。"
                                   "请核对腰饰同组的原始分件，恢复独立网格后再绑骨。")
            raise RuntimeError(
                f"rig_groups: matched {len(matched)}/{len(by_part)}, missing assembled parts {missing}, "
                f"ambiguous body parts {ambiguous}. Check Stage 3/4 assembly."
            )
        assignments = {mesh: by_part[key] for key, mesh in matched.items()}
    else:
        assignments = {o.name: o["acc_rig_group"] for o in body if o.get("acc_rig_group")}

    if assignments:
        low, high = _bbox_of(meshes)
        issues = []
        for obj in body:
            role = assignments.get(obj.name)
            if not role:
                continue
            if role not in RIG_ROLES:
                raise RuntimeError(f"Unknown rig role {role!r} on {obj.name}")
            if obj.get("acc_texture_group") == "lower_body" and role != "waist_chain":
                raise RuntimeError(f"Invalid lower_body rig role {role!r} on {obj.name}")
            if role == "waist_chain" and (obj.get("acc_physics_group", "fixed") != "fixed"
                                          or obj.get("acc_rig_unresolved")):
                raise RuntimeError(f"waist_chain: expected a separate fixed part for {obj.name}")
            if RIG_ROLES[role][0] in ("hand", "sleeve"):
                issues.extend(distant_islands(obj, high.z - low.z))
        if inspection_issues is not None:
            inspection_issues.extend(issues)
        elif issues:
            raise RuntimeError("rig_groups: inspect distant islands before weighting entire parts:\n" + "\n".join(issues))
    return assignments


def _load_rig_inputs(args):
    bones_geom, unnorm_info = _extract_unnormalized_tripo_bones(args.rig_fbx, args.rig_meta_json)

    bpy.ops.wm.open_mainfile(filepath=args.character_blend)
    classified = Path(args.character_blend).resolve().with_name("parts_classified.blend")
    char_meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if classified.is_file() and sum(o.get("acc_texture_group") == "upper_body" for o in char_meshes) == 1:
        reference = _extract_classified_metadata(str(classified))
        bpy.ops.wm.open_mainfile(filepath=args.character_blend)
        _restore_legacy_upper_body(bpy.context.scene.objects, reference)
        char_meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
    if not char_meshes:
        raise RuntimeError(f"No meshes found in {args.character_blend}")

    return bones_geom, unnorm_info, char_meshes


def cmd_inspect(args: argparse.Namespace) -> None:
    raw, _, meshes = _load_rig_inputs(args)
    issues = []
    coverage = {}
    groups = _resolve_rig_groups(meshes, args.character_blend, inspection_issues=issues, coverage=coverage)
    inspect_rig(args, meshes, groups, issues, raw, VRM1_PARENTS, FINGERTIPS, _bbox_of(meshes), coverage)


def cmd_transfer(args: argparse.Namespace) -> None:
    raw, unnorm_info, char_meshes = _load_rig_inputs(args)
    plan = json.loads(Path(args.rig_plan).read_text(encoding="utf-8")) if args.rig_plan else None
    coverage = {}
    rig_groups = _resolve_rig_groups(char_meshes, args.character_blend, coverage=coverage)
    bones_geom, _, correction = corrected_bones(args, char_meshes, raw, VRM1_PARENTS)
    protected = set(correction.get("bones", ()))
    if plan and plan.get("joints_m"):
        # Input identity is pinned by Local Core. Reuse the skeleton inspector's
        # name, length, unit and connected-joint checks on this overlay only.
        from blender.rig_diagnostics import apply_corrections
        bones_geom = apply_corrections(bones_geom, VRM1_PARENTS, {}, {"bones": plan["joints_m"]})
        protected.update(plan["joints_m"])
    # Exclude explicit chains from both hip fitting and the leg-weight sampling pass.
    chains = {name for name, role in rig_groups.items() if role == "waist_chain"}
    regional = None
    if args.weight_method == "regional":
        from blender.regional_weights import RegionalTransfer
        fit_meshes = [o for o in char_meshes if o.name not in chains]
        regional = RegionalTransfer(args.donor_blend, fit_meshes, bones_geom, {"bones": sorted(protected)})
        bones_geom = regional.bones
    avatar_arm = _build_vrm1_armature(bones_geom)
    upper_roles = {
        o.name: _classify_upper_body_mesh(o, avatar_arm, rig_groups.get(o.name))
        for o in char_meshes if o.get("acc_texture_group") == "upper_body"
        and o.get("acc_physics_group") != "swing_wings" and o.name not in coverage.get("wing_mounts", ())
    }
    if regional:
        sleeves = {
            side: [np.array([o.matrix_world @ v.co for v in o.data.vertices]) for o in char_meshes
                   if upper_roles.get(o.name) == ("sleeve", side)]
            for side in ("left", "right")
        }
        regional.prepare([
            o for o in fit_meshes
            if (o.name in upper_roles and upper_roles[o.name][0] == "torso")
            or (o.get("acc_texture_group") == "lower_body"
                and o.get("acc_physics_group") not in ("swing_skirt", "swing_wings")
                and o.name not in coverage.get("wing_mounts", ()))
        ], sleeves)
    else:
        donor_body = _append_and_fit_donor(args.donor_blend, avatar_arm)
    bone_names = list(bones_geom.keys())

    # Transfer weights per region
    audit_totals: Dict[str, Any] = {
        "meshes": 0,
        "vertices": 0,
        "pruned_4limit": 0,
        "zero_fixed": 0,
        "unweighted": 0,
        "finger_verts": 0,
        "shield_fixed": 0,
        "rig_groups_by_mesh": rig_groups,
        "rig_group_coverage": coverage or None,
        "hand_meshes": [],
        "sleeve_meshes": [],
        "waist_chain_meshes": [],
        "waist_chain_deviations": {},
        "thigh_fixed_meshes": [],
        "sleeve_shoulder_transitions": {},
        "sleeve_violation_examples": {},
        "sleeve_non_arm_verts": 0,
        "sleeve_hand_or_finger_verts": 0,
        "distal_finger_dominant_counts": {},
    }
    per_group_counts: Dict[str, int] = {}

    distal_counts = {name: 0 for tips in FINGERTIPS.values() for name in tips}

    for obj in char_meshes:
        tex_grp = str(obj.get("acc_texture_group", ""))
        phys_grp = str(obj.get("acc_physics_group", "fixed"))

        # Snapshot the active mapping on the output Blend, including clears on a rerig.
        if tex_grp in ("upper_body", "lower_body"):
            if obj.name in rig_groups:
                obj["acc_rig_group"] = rig_groups[obj.name]
            elif "acc_rig_group" in obj:
                del obj["acc_rig_group"]

        if phys_grp == "swing_wings" or obj.name in coverage.get("wing_mounts", ()):
            # Begin with a rigid attachment. Only the wing surface is reweighted
            # when its SpringBone is constructed, never the fixed ring.
            _assign_rigid_weight(obj, {"upperChest": 1.0})
        elif obj.name in chains or upper_roles.get(obj.name) == RIG_ROLES["waist_chain"]:
            audit_totals["waist_chain_meshes"].append(obj.name)
            _assign_rigid_weight(obj, {"hips": 1.0})
        elif tex_grp in ("head", "hair"):
            _assign_rigid_weight(obj, {"head": 1.0})
        elif tex_grp == "lower_body" and phys_grp == "swing_skirt":
            thigh_side = _is_thigh_ring_mesh(obj, avatar_arm)
            if thigh_side is not None:
                obj["acc_physics_group"] = "fixed"
                _assign_rigid_weight(obj, {f"{thigh_side}UpperLeg": 1.0})
                audit_totals["thigh_fixed_meshes"].append(obj.name)
            else:
                _assign_rigid_weight(obj, {"hips": 1.0})
        elif tex_grp == "accessories":
            if phys_grp == "swing_tail":
                _assign_rigid_weight(obj, {"hips": 1.0})
            elif phys_grp == "swing_ribbons":
                _assign_rigid_weight(obj, {"spine": 1.0})
            else:
                _assign_rigid_weight(obj, {"spine": 0.6, "hips": 0.4})
        elif tex_grp == "upper_body":
            ub_kind, ub_side = upper_roles[obj.name]
            if ub_kind == "hand":
                audit_totals["hand_meshes"].append(obj.name)
                audit_totals["finger_verts"] += _assign_hand_weights(obj, avatar_arm, ub_side)
            elif ub_kind == "sleeve":
                audit_totals["sleeve_meshes"].append(obj.name)
                _assign_sleeve_weights(obj, avatar_arm, ub_side)
            elif regional:
                regional.apply(obj)
            else:
                _transfer_weights_from_donor(obj, donor_body, bone_names)
                audit_totals["shield_fixed"] += _zero_groups_with_fallback(
                    obj,
                    ("Shoulder", "Arm", "Hand", "Thumb", "Index", "Middle", "Ring", "Little"),
                    "hips",
                    vertex_filter=lambda p: abs(p.x) <= 0.25 and p.z < 0.88,
                )
                audit_totals["shield_fixed"] += _zero_groups_with_fallback(
                    obj,
                    HAND_FINGER_PATTERNS,
                    "upperChest",
                )
                _smooth_shoulder_zone(obj, avatar_arm)
        elif regional:
            if obj.name not in regional.results:
                raise ValueError(f"Unsupported regional transfer group: {tex_grp} ({obj.name})")
            regional.apply(obj)
        else:
            _transfer_weights_from_donor(obj, donor_body, bone_names)
            pmin, pmax = _bbox_of([obj])
            cx = 0.5 * (pmin.x + pmax.x)
            if tex_grp == "lower_body" and phys_grp == "fixed":
                side = "left" if cx >= 0 else "right"
                audit_totals["shield_fixed"] += _zero_groups_with_fallback(
                    obj,
                    ("Shoulder", "Arm", "Hand", "Thumb", "Index", "Middle", "Ring", "Little"),
                    f"{side}LowerLeg",
                )

        obj.parent = avatar_arm
        obj.matrix_parent_inverse.identity()
        arm_mod = next((m for m in obj.modifiers if m.type == "ARMATURE"), None)
        if arm_mod is None:
            arm_mod = obj.modifiers.new(name="Armature", type="ARMATURE")
        arm_mod.object = avatar_arm

    if plan:
        from blender.rig_plan import apply
        audit_totals["operations"] = apply(plan["steps"], char_meshes, avatar_arm, coverage.get("wing_mounts", ()))
    for obj in char_meshes:
        tex_grp = str(obj.get("acc_texture_group", ""))
        res = _limit_and_audit_weights(obj, avatar_arm)
        audit_totals["meshes"] += 1
        audit_totals["vertices"] += len(obj.data.vertices)
        audit_totals["pruned_4limit"] += res["pruned_verts"]
        audit_totals["zero_fixed"] += res["zero_fixed"]
        audit_totals["unweighted"] += res["unweighted"]
        per_group_counts[tex_grp or "unknown"] = per_group_counts.get(tex_grp or "unknown", 0) + 1

    # Seam comparisons require both sides normalized regardless of mesh order.
    from blender.rig_plan import shoulder_transition
    torsos = [o for o in char_meshes if upper_roles.get(o.name) == ("torso", "center")
              and o.get("acc_physics_group", "fixed") == "fixed"
              and o.name not in audit_totals["waist_chain_meshes"]]
    for obj in char_meshes:
        if obj.name in audit_totals["waist_chain_meshes"]:
            deviation = _waist_chain_deviation(obj)
            if deviation:
                audit_totals["waist_chain_deviations"][obj.name] = deviation
        elif obj.name in audit_totals["sleeve_meshes"]:
            side = upper_roles[obj.name][1]
            transition, info = shoulder_transition(obj, side, avatar_arm, torsos) if plan else ((), None)
            if info:
                audit_totals["sleeve_shoulder_transitions"][obj.name] = info
            examples = []
            non_arm, hand = _sleeve_violations(obj, side, transition, examples)
            if examples:
                audit_totals["sleeve_violation_examples"][obj.name] = examples
            audit_totals["sleeve_non_arm_verts"] += non_arm
            audit_totals["sleeve_hand_or_finger_verts"] += hand
        elif obj.name in audit_totals["hand_meshes"]:
            vg_names = {vg.index: vg.name for vg in obj.vertex_groups}
            for v in obj.data.vertices:
                if v.groups:
                    top_g = max(v.groups, key=lambda g: g.weight)
                    bn = vg_names[top_g.group]
                    if bn in distal_counts:
                        distal_counts[bn] += 1

    audit_totals["distal_finger_dominant_counts"] = distal_counts

    # Remove temporary DonorBody mesh completely
    if regional:
        audit_totals["regional"] = regional.report
    else:
        donor_mesh = donor_body.data
        bpy.data.objects.remove(donor_body, do_unlink=True)
        if donor_mesh and donor_mesh.users == 0:
            bpy.data.meshes.remove(donor_mesh)

    report = {
        "out_blend": args.out_blend,
        "armature_name": avatar_arm.name,
        "bone_count": len(avatar_arm.data.bones),
        "vrm_spec_version": avatar_arm.data.vrm_addon_extension.spec_version,
        "tripo_unnormalize": unnorm_info,
        "weight_method": args.weight_method,
        "rig_plan": plan,
        "rig_corrections": correction,
        "mesh_counts_by_group": per_group_counts,
        "audit": audit_totals,
    }
    _finish_transfer(args, report, avatar_arm, char_meshes)


def _finish_transfer(args, report, avatar_arm, char_meshes):
    # Keep failed attempts in the Blender log, out of Studio's last successful report.
    report_json = json.dumps(report, ensure_ascii=False, indent=2)
    print(report_json)
    audit = report["audit"]
    if audit["unweighted"] != 0:
        raise RuntimeError(f"Weight audit failed: {audit['unweighted']} unweighted vertices remain")
    _audit_fingertips(audit["distal_finger_dominant_counts"], avatar_arm.data.bones, report["mesh_counts_by_group"])

    os.makedirs(os.path.dirname(os.path.abspath(args.out_blend)), exist_ok=True)
    if "FINISHED" not in bpy.ops.wm.save_as_mainfile(filepath=args.out_blend):
        raise RuntimeError(f"Failed to save rigged blend: {args.out_blend}")
    print(f"Saved rigged blend -> {args.out_blend}")

    if args.qa_pose_png:
        _render_pose_qa_4panel(avatar_arm, char_meshes, args.qa_pose_png)

    if args.out_report_json:
        target = Path(args.out_report_json)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as temp_dir:
            pending = Path(temp_dir) / target.name
            pending.write_text(report_json + "\n", encoding="utf-8")
            pending.replace(target)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Stage 5 Blender rigging & donor weight transfer utilities")
    sub = parser.add_subparsers(dest="command", required=True)

    p_exp = sub.add_parser("export-rig-input")
    p_exp.add_argument("--character-blend", required=True)
    p_exp.add_argument("--out-glb", required=True)
    p_exp.add_argument("--out-meta-json", default="")
    p_exp.add_argument("--qa-4view", default="")
    p_exp.set_defaults(func=cmd_export_rig_input)

    p_tr = sub.add_parser("transfer")
    p_inspect = sub.add_parser("inspect-rig")
    p_inspect.add_argument("--out-dir", required=True)
    p_inspect.add_argument("--corrections", help="Validate a candidate instead of the saved corrections")
    p_inspect.set_defaults(func=cmd_inspect)
    for command in (p_tr, p_inspect):
        command.add_argument("--character-blend", required=True)
        command.add_argument("--rig-fbx", required=True)
        command.add_argument("--rig-meta-json", required=True)
    p_tr.add_argument("--rig-plan", help="Local Core validated per-character JSON plan")
    p_tr.add_argument("--donor-blend", required=True)
    p_tr.add_argument("--weight-method", choices=("legacy", "regional"), default="legacy",
                      help="Use regional for experimental rest-space anatomical mapping")
    p_tr.add_argument("--out-blend", required=True)
    p_tr.add_argument("--out-report-json", default="")
    p_tr.add_argument("--qa-pose-png", default="")
    p_tr.set_defaults(func=cmd_transfer)

    return parser


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
