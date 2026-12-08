# SPDX-License-Identifier: GPL-3.0-or-later
"""Build a clean-room CC0 VRM 1.0 weighted donor body using MPFB2."""

from __future__ import annotations

import argparse
import math
import os
import sys
from typing import Dict, List, Optional, Tuple

import bmesh
import bpy
import numpy as np
from mathutils import Euler, Matrix, Quaternion, Vector

# Standard VRM 1.0 camelCase bone names (52 bones: 22 body + 30 fingers; eyes/jaw merged into head).
MIXAMO_TO_VRM1: Dict[str, str] = {
    "mixamorig:Hips": "hips",
    "mixamorig:Spine": "spine",
    "mixamorig:Spine1": "chest",
    "mixamorig:Spine2": "upperChest",
    "mixamorig:Neck": "neck",
    "mixamorig:Head": "head",
    "mixamorig:LeftShoulder": "leftShoulder",
    "mixamorig:LeftArm": "leftUpperArm",
    "mixamorig:LeftForeArm": "leftLowerArm",
    "mixamorig:LeftHand": "leftHand",
    "mixamorig:RightShoulder": "rightShoulder",
    "mixamorig:RightArm": "rightUpperArm",
    "mixamorig:RightForeArm": "rightLowerArm",
    "mixamorig:RightHand": "rightHand",
    "mixamorig:LeftUpLeg": "leftUpperLeg",
    "mixamorig:LeftLeg": "leftLowerLeg",
    "mixamorig:LeftFoot": "leftFoot",
    "mixamorig:LeftToeBase": "leftToes",
    "mixamorig:RightUpLeg": "rightUpperLeg",
    "mixamorig:RightLeg": "rightLowerLeg",
    "mixamorig:RightFoot": "rightFoot",
    "mixamorig:RightToeBase": "rightToes",
    "mixamorig:LeftHandThumb1": "leftThumbMetacarpal",
    "mixamorig:LeftHandThumb2": "leftThumbProximal",
    "mixamorig:LeftHandThumb3": "leftThumbDistal",
    "mixamorig:LeftHandIndex1": "leftIndexProximal",
    "mixamorig:LeftHandIndex2": "leftIndexIntermediate",
    "mixamorig:LeftHandIndex3": "leftIndexDistal",
    "mixamorig:LeftHandMiddle1": "leftMiddleProximal",
    "mixamorig:LeftHandMiddle2": "leftMiddleIntermediate",
    "mixamorig:LeftHandMiddle3": "leftMiddleDistal",
    "mixamorig:LeftHandRing1": "leftRingProximal",
    "mixamorig:LeftHandRing2": "leftRingIntermediate",
    "mixamorig:LeftHandRing3": "leftRingDistal",
    "mixamorig:LeftHandPinky1": "leftLittleProximal",
    "mixamorig:LeftHandPinky2": "leftLittleIntermediate",
    "mixamorig:LeftHandPinky3": "leftLittleDistal",
    "mixamorig:RightHandThumb1": "rightThumbMetacarpal",
    "mixamorig:RightHandThumb2": "rightThumbProximal",
    "mixamorig:RightHandThumb3": "rightThumbDistal",
    "mixamorig:RightHandIndex1": "rightIndexProximal",
    "mixamorig:RightHandIndex2": "rightIndexIntermediate",
    "mixamorig:RightHandIndex3": "rightIndexDistal",
    "mixamorig:RightHandMiddle1": "rightMiddleProximal",
    "mixamorig:RightHandMiddle2": "rightMiddleIntermediate",
    "mixamorig:RightHandMiddle3": "rightMiddleDistal",
    "mixamorig:RightHandRing1": "rightRingProximal",
    "mixamorig:RightHandRing2": "rightRingIntermediate",
    "mixamorig:RightHandRing3": "rightRingDistal",
    "mixamorig:RightHandPinky1": "rightLittleProximal",
    "mixamorig:RightHandPinky2": "rightLittleIntermediate",
    "mixamorig:RightHandPinky3": "rightLittleDistal",
}

HELPER_MERGE_TARGETS: Dict[str, str] = {
    "mixamorig:Root": "mixamorig:Hips",
    "mixamorig:LeftBreast": "mixamorig:Spine1",
    "mixamorig:RightBreast": "mixamorig:Spine1",
    "mixamorig:LeftButtock": "mixamorig:Hips",
    "mixamorig:RightButtock": "mixamorig:Hips",
    "mixamorig:Jaw": "mixamorig:Head",
    "mixamorig:LeftEye": "mixamorig:Head",
    "mixamorig:RightEye": "mixamorig:Head",
    "mixamorig:LeftOrbicularisTop": "mixamorig:Head",
    "mixamorig:RightOrbicularisTop": "mixamorig:Head",
    "mixamorig:LeftOrbicularisBottom": "mixamorig:Head",
    "mixamorig:RightOrbicularisBottom": "mixamorig:Head",
}

VRM1_CAMEL_TO_SNAKE: Dict[str, str] = {
    "hips": "hips",
    "spine": "spine",
    "chest": "chest",
    "upperChest": "upper_chest",
    "neck": "neck",
    "head": "head",
    "leftShoulder": "left_shoulder",
    "leftUpperArm": "left_upper_arm",
    "leftLowerArm": "left_lower_arm",
    "leftHand": "left_hand",
    "rightShoulder": "right_shoulder",
    "rightUpperArm": "right_upper_arm",
    "rightLowerArm": "right_lower_arm",
    "rightHand": "right_hand",
    "leftUpperLeg": "left_upper_leg",
    "leftLowerLeg": "left_lower_leg",
    "leftFoot": "left_foot",
    "leftToes": "left_toes",
    "rightUpperLeg": "right_upper_leg",
    "rightLowerLeg": "right_lower_leg",
    "rightFoot": "right_foot",
    "rightToes": "right_toes",
    "leftThumbMetacarpal": "left_thumb_metacarpal",
    "leftThumbProximal": "left_thumb_proximal",
    "leftThumbDistal": "left_thumb_distal",
    "leftIndexProximal": "left_index_proximal",
    "leftIndexIntermediate": "left_index_intermediate",
    "leftIndexDistal": "left_index_distal",
    "leftMiddleProximal": "left_middle_proximal",
    "leftMiddleIntermediate": "left_middle_intermediate",
    "leftMiddleDistal": "left_middle_distal",
    "leftRingProximal": "left_ring_proximal",
    "leftRingIntermediate": "left_ring_intermediate",
    "leftRingDistal": "left_ring_distal",
    "leftLittleProximal": "left_little_proximal",
    "leftLittleIntermediate": "left_little_intermediate",
    "leftLittleDistal": "left_little_distal",
    "rightThumbMetacarpal": "right_thumb_metacarpal",
    "rightThumbProximal": "right_thumb_proximal",
    "rightThumbDistal": "right_thumb_distal",
    "rightIndexProximal": "right_index_proximal",
    "rightIndexIntermediate": "right_index_intermediate",
    "rightIndexDistal": "right_index_distal",
    "rightMiddleProximal": "right_middle_proximal",
    "rightMiddleIntermediate": "right_middle_intermediate",
    "rightMiddleDistal": "right_middle_distal",
    "rightRingProximal": "right_ring_proximal",
    "rightRingIntermediate": "right_ring_intermediate",
    "rightRingDistal": "right_ring_distal",
    "rightLittleProximal": "right_little_proximal",
    "rightLittleIntermediate": "right_little_intermediate",
    "rightLittleDistal": "right_little_distal",
}


def parse_args() -> argparse.Namespace:
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    parser = argparse.ArgumentParser(description="Build CC0 VRM 1.0 donor body via MPFB2.")
    parser.add_argument(
        "--output",
        default="assets/donor/donor-vrm.blend",
        help="Output .blend path",
    )
    parser.add_argument(
        "--preview-dir",
        default="",
        help="Optional directory to render 6 QA poses and contact sheet",
    )
    parser.add_argument(
        "--target-height",
        type=float,
        default=1.60,
        help="Target character height in meters (default: 1.60)",
    )
    parser.add_argument(
        "--save-editable",
        default="",
        help="Save an unbaked, unrigged MPFB2 .blend with live sliders for interactive editing",
    )
    parser.add_argument(
        "--from-editable",
        default="",
        help="Load a user-edited MPFB2 .blend and convert it into the final VRM 1.0 donor",
    )
    return parser.parse_args(argv)


def clear_scene(keep_ui: bool = False) -> None:
    bpy.ops.wm.read_homefile(use_empty=not keep_ui)
    if keep_ui:
        for obj in list(bpy.data.objects):
            if obj.type == "MESH":
                bpy.data.objects.remove(obj, do_unlink=True)
    if not hasattr(bpy.types.Armature, "vrm_addon_extension"):
        for mod in list(bpy.context.preferences.addons.keys()):
            if "vrm" in mod.lower():
                bpy.ops.preferences.addon_enable(module=mod)


def set_active(obj: bpy.types.Object) -> None:
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj


def find_target_file(relative_fragment: str) -> Optional[str]:
    from bl_ext.blender_org.mpfb.services.locationservice import LocationService

    targets_root = LocationService.get_mpfb_data("targets")
    candidate = os.path.join(targets_root, relative_fragment)
    if os.path.exists(candidate):
        return candidate
    return None


def apply_anime_targets(basemesh: bpy.types.Object) -> None:
    """Apply anime pear-shaped girl proportions (narrow shoulders, slim waist, wide hips, long legs)."""
    from bl_ext.blender_org.mpfb.services.targetservice import TargetService

    desired_targets: List[Tuple[str, float]] = [
        # Narrow shoulders & petite upper torso (balanced, not overly narrow)
        ("torso/measure-shoulder-dist-decr.target.gz", 0.28),
        ("torso/torso-vshape-decr.target.gz", 0.25),
        ("torso/torso-scale-horiz-decr.target.gz", 0.10),
        ("torso/torso-scale-vert-decr.target.gz", 0.28),
        ("torso/measure-napetowaist-dist-decr.target.gz", 0.22),
        # Fuller rounded bust
        ("breast/breast-volume-vert-up.target.gz", 0.35),
        ("breast/breast-dist-decr.target.gz", 0.22),
        # Slim waist -> smooth natural pear hips & rounded buttocks
        ("torso/measure-waist-circ-decr.target.gz", 0.30),
        ("torso/measure-hips-circ-incr.target.gz", 0.20),
        ("hip/hip-scale-horiz-incr.target.gz", 0.06),
        ("hip/hip-scale-depth-incr.target.gz", 0.12),
        ("hip/hip-waist-down.target.gz", 0.08),
        ("buttocks/buttocks-volume-incr.target.gz", 0.28),
        ("pelvis/pelvis-tone-decr.target.gz", 0.25),
        ("stomach/stomach-tone-decr.target.gz", 0.15),
        # Slimmer upper arm & gentle forearm line
        ("arms/measure-upperarm-circ-incr.target.gz", 0.08),
        ("arms/l-upperarm-fat-incr.target.gz", 0.06),
        ("arms/r-upperarm-fat-incr.target.gz", 0.06),
        ("arms/l-upperarm-muscle-incr.target.gz", 0.10),
        ("arms/r-upperarm-muscle-incr.target.gz", 0.10),
        ("arms/l-lowerarm-muscle-incr.target.gz", 0.14),
        ("arms/r-lowerarm-muscle-incr.target.gz", 0.14),
        # Long legs (>50% height), boosted calf ratio, fuller thighs, defined knee taper
        ("legs/upperlegs-height-incr.target.gz", 0.42),
        ("legs/lowerlegs-height-incr.target.gz", 0.65),
        ("legs/measure-lowerleg-height-incr.target.gz", 0.30),
        ("legs/measure-thigh-circ-incr.target.gz", 0.38),
        ("legs/l-upperleg-fat-incr.target.gz", 0.24),
        ("legs/r-upperleg-fat-incr.target.gz", 0.24),
        ("legs/l-upperleg-muscle-incr.target.gz", 0.16),
        ("legs/r-upperleg-muscle-incr.target.gz", 0.16),
        ("legs/measure-knee-circ-decr.target.gz", 0.38),
        ("legs/l-lowerleg-muscle-incr.target.gz", 0.22),
        ("legs/r-lowerleg-muscle-incr.target.gz", 0.22),
        # Anime head (~6 heads tall) & slender neck
        ("head/head-scale-horiz-incr.target.gz", 0.26),
        ("head/head-scale-vert-incr.target.gz", 0.22),
        ("head/head-scale-depth-incr.target.gz", 0.22),
        ("head/head-round.target.gz", 0.26),
        ("head/head-oval.target.gz", 0.20),
        ("chin/chin-bones-decr.target.gz", 0.35),
        ("neck/measure-neck-circ-decr.target.gz", 0.25),
        ("neck/neck-scale-horiz-decr.target.gz", 0.18),
        ("neck/neck-scale-depth-decr.target.gz", 0.16),
    ]
    for rel_path, weight in desired_targets:
        full_path = find_target_file(rel_path)
        if not full_path:
            print(f"[INFO] Target skipped (not found): {rel_path}")
            continue
        sk_name = TargetService.filename_to_shapekey_name(full_path)
        TargetService.load_target(basemesh, full_path, weight=weight, name=sk_name)
        print(f"[INFO] Applied target {rel_path} = {weight}")


def bake_all_shape_keys(basemesh: bpy.types.Object) -> None:
    """Evaluate current shape key mix into mesh vertices and remove all shape keys."""
    if not basemesh.data.shape_keys or not basemesh.data.shape_keys.key_blocks:
        return
    try:
        from bl_ext.blender_org.mpfb.services.targetservice import TargetService

        TargetService.bake_targets(basemesh)
    except Exception as exc:
        print(f"[WARN] TargetService.bake_targets fallback ({exc}); baking manually")
        depsgraph = bpy.context.evaluated_depsgraph_get()
        eval_obj = basemesh.evaluated_get(depsgraph)
        coords = np.empty(len(basemesh.data.vertices) * 3, dtype=np.float32)
        eval_obj.data.vertices.foreach_get("co", coords)
        basemesh.shape_key_clear()
        basemesh.data.vertices.foreach_set("co", coords)
        basemesh.data.update()


def apply_mask_and_clean_groups(basemesh: bpy.types.Object) -> None:
    """Apply MPFB Hide helpers MASK modifier so helper geometry is permanently removed."""
    set_active(basemesh)
    if bpy.context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    for mod in list(basemesh.modifiers):
        if mod.type == "MASK":
            try:
                bpy.ops.object.modifier_move_to_index(modifier=mod.name, index=0)
            except Exception:
                pass
            bpy.ops.object.modifier_apply(modifier=mod.name)
    # Remove any non-bone vertex groups (e.g. helper/joint groups if present)
    valid_groups = set(MIXAMO_TO_VRM1.keys()) | set(HELPER_MERGE_TARGETS.keys())
    for vg in list(basemesh.vertex_groups):
        if vg.name not in valid_groups:
            basemesh.vertex_groups.remove(vg)


def merge_vertex_group_weights(
    mesh_obj: bpy.types.Object, src_name: str, dst_name: str
) -> None:
    src_vg = mesh_obj.vertex_groups.get(src_name)
    if src_vg is None:
        return
    dst_vg = mesh_obj.vertex_groups.get(dst_name)
    if dst_vg is None:
        dst_vg = mesh_obj.vertex_groups.new(name=dst_name)

    src_idx = src_vg.index
    for v in mesh_obj.data.vertices:
        w = 0.0
        for g in v.groups:
            if g.group == src_idx:
                w = g.weight
                break
        if w > 0.0:
            dst_vg.add([v.index], w, "ADD")
    mesh_obj.vertex_groups.remove(src_vg)


def convert_rig_to_vrm1_bones(
    rig: bpy.types.Object, basemesh: bpy.types.Object
) -> None:
    """Merge helper bones into primary bones and rename to VRM 1.0 camelCase."""
    for src_name, dst_name in HELPER_MERGE_TARGETS.items():
        merge_vertex_group_weights(basemesh, src_name, dst_name)

    set_active(rig)
    bpy.ops.object.mode_set(mode="EDIT")
    ebones = rig.data.edit_bones
    for src_name in HELPER_MERGE_TARGETS:
        eb = ebones.get(src_name)
        if eb is not None:
            ebones.remove(eb)

    hips = ebones.get("mixamorig:Hips")
    if hips is None:
        raise RuntimeError("mixamorig:Hips not found in rig")
    hips.parent = None

    for old_name, new_name in MIXAMO_TO_VRM1.items():
        eb = ebones.get(old_name)
        if eb is None:
            raise RuntimeError(f"Expected bone {old_name} missing in rig")
        eb.name = new_name

    bpy.ops.object.mode_set(mode="OBJECT")

    # Verify vertex group names match renamed bones
    bone_names = {b.name for b in rig.data.bones}
    if len(bone_names) != 52:
        raise RuntimeError(f"Expected 52 bones, got {len(bone_names)}")
    for vg in list(basemesh.vertex_groups):
        if vg.name not in bone_names:
            basemesh.vertex_groups.remove(vg)


def _rotate_pose_bone_world(
    rig: bpy.types.Object, bone_name: str, delta_world_rot: Quaternion
) -> None:
    """Apply a world-space delta rotation to a pose bone around its head."""
    pb = rig.pose.bones[bone_name]
    bpy.context.view_layer.update()
    world_mat = rig.matrix_world @ pb.matrix
    _, world_rot, _ = world_mat.decompose()
    new_world_rot = delta_world_rot @ world_rot
    # Convert new world rotation back to local rotation relative to parent pose matrix
    if pb.parent:
        parent_world = rig.matrix_world @ pb.parent.matrix
        _, parent_rot, _ = parent_world.decompose()
        rest_local_rot = (pb.parent.bone.matrix_local.inverted() @ pb.bone.matrix_local).to_quaternion()
        desired_local = parent_rot.inverted() @ new_world_rot
        rot_quat = rest_local_rot.inverted() @ desired_local
    else:
        rest_rot = pb.bone.matrix_local.to_quaternion()
        _, rig_rot, _ = rig.matrix_world.decompose()
        desired_local = rig_rot.inverted() @ new_world_rot
        rot_quat = rest_rot.inverted() @ desired_local
    pb.rotation_mode = "QUATERNION"
    pb.rotation_quaternion = rot_quat
    bpy.context.view_layer.update()


def _align_bone_direction(
    rig: bpy.types.Object, bone_name: str, target_dir: Vector, blend: float = 1.0
) -> None:
    pb = rig.pose.bones[bone_name]
    bpy.context.view_layer.update()
    head_w = rig.matrix_world @ pb.head
    tail_w = rig.matrix_world @ pb.tail
    cur_dir = (tail_w - head_w).normalized()
    tgt_dir = target_dir.normalized()
    rot = cur_dir.rotation_difference(tgt_dir)
    if blend < 1.0:
        rot = Quaternion().slerp(rot, blend)
    _rotate_pose_bone_world(rig, bone_name, rot)


def _twist_forearm_and_hand_palm_down(rig: bpy.types.Object, side: str) -> None:
    """Distribute palm-down pronation across forearm (65%) and hand (35%) to avoid wrist pinch."""
    forearm_name = f"{side}LowerArm"
    hand_name = f"{side}Hand"
    idx_name = f"{side}IndexProximal"
    lit_name = f"{side}LittleProximal"
    axis = Vector((1.0, 0.0, 0.0)) if side == "left" else Vector((-1.0, 0.0, 0.0))

    def _measure_palm_angle() -> float:
        bpy.context.view_layer.update()
        idx_head = rig.matrix_world @ rig.pose.bones[idx_name].head
        lit_head = rig.matrix_world @ rig.pose.bones[lit_name].head
        across = lit_head - idx_head
        across_yz = Vector((0.0, across.y, across.z))
        if across_yz.length < 1e-5:
            return 0.0
        across_yz.normalize()
        desired_yz = Vector((0.0, 1.0, 0.0))
        return math.atan2(
            axis.dot(across_yz.cross(desired_yz)),
            across_yz.dot(desired_yz),
        )

    angle_total = _measure_palm_angle()
    _rotate_pose_bone_world(rig, forearm_name, Quaternion(axis, angle_total * 0.65))
    angle_rem = _measure_palm_angle()
    _rotate_pose_bone_world(rig, hand_name, Quaternion(axis, angle_rem))


def _tidy_tpose_hand(rig: bpy.types.Object, side: str) -> None:
    """Align splayed MakeHuman fingers into a clean, anime-friendly T-pose open hand."""
    x_sign = 1.0 if side == "left" else -1.0
    finger_targets = {
        "Index": (-2.0, (-4.0, -6.0, -8.0)),
        "Middle": (2.5, (-4.0, -6.0, -8.0)),
        "Ring": (7.0, (-5.0, -7.0, -9.0)),
        "Little": (11.5, (-6.0, -8.0, -10.0)),
    }
    for finger, (yaw_deg, pitches) in finger_targets.items():
        y_rad = math.radians(yaw_deg)
        for seg, pitch_deg in zip(("Proximal", "Intermediate", "Distal"), pitches):
            p_rad = math.radians(pitch_deg)
            tgt_dir = Vector((
                x_sign * math.cos(p_rad) * math.cos(y_rad),
                math.cos(p_rad) * math.sin(y_rad),
                math.sin(p_rad),
            ))
            _align_bone_direction(rig, f"{side}{finger}{seg}", tgt_dir, blend=1.0)

    thumb_targets = (
        ("Metacarpal", -42.0, -22.0),
        ("Proximal", -32.0, -15.0),
        ("Distal", -22.0, -12.0),
    )
    for seg, yaw_deg, pitch_deg in thumb_targets:
        y_rad = math.radians(yaw_deg)
        p_rad = math.radians(pitch_deg)
        tgt_dir = Vector((
            x_sign * math.cos(p_rad) * math.cos(y_rad),
            math.cos(p_rad) * math.sin(y_rad),
            math.sin(p_rad),
        ))
        _align_bone_direction(rig, f"{side}Thumb{seg}", tgt_dir, blend=0.7)


def convert_to_tpose_and_bake(rig: bpy.types.Object, basemesh: bpy.types.Object) -> None:
    """Pose A-pose rig into clean VRM 1.0 T-pose and bake into permanent rest pose."""
    set_active(rig)
    bpy.ops.object.mode_set(mode="POSE")
    for pb in rig.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = Quaternion()
        pb.location = Vector((0.0, 0.0, 0.0))
        pb.scale = Vector((1.0, 1.0, 1.0))
    bpy.context.view_layer.update()

    # Subtle shoulder lift + horizontal arms + distributed forearm/hand palm-down twist + tidy T-pose fingers
    for side, x_sign in (("left", 1.0), ("right", -1.0)):
        arm_dir = Vector((x_sign, 0.0, 0.0))
        _align_bone_direction(rig, f"{side}Shoulder", Vector((x_sign, 0.0, 0.04)), blend=0.35)
        _align_bone_direction(rig, f"{side}UpperArm", arm_dir, blend=1.0)
        _align_bone_direction(rig, f"{side}LowerArm", arm_dir, blend=1.0)
        _align_bone_direction(rig, f"{side}Hand", arm_dir, blend=1.0)
        _twist_forearm_and_hand_palm_down(rig, side)
        _tidy_tpose_hand(rig, side)

    # Gently straighten legs vertically while preserving natural hip stance width
    for side in ("left", "right"):
        _align_bone_direction(rig, f"{side}UpperLeg", Vector((0.0, 0.0, -1.0)), blend=0.85)
        _align_bone_direction(rig, f"{side}LowerLeg", Vector((0.0, 0.0, -1.0)), blend=1.0)
        # Keep foot pointing forward (-Y) and level
        pb_foot = rig.pose.bones[f"{side}Foot"]
        bpy.context.view_layer.update()
        f_head = rig.matrix_world @ pb_foot.head
        f_tail = rig.matrix_world @ pb_foot.tail
        f_dir = (f_tail - f_head)
        f_flat = Vector((0.0, -abs(f_dir.y) if f_dir.y < 0 else f_dir.y, 0.0))
        if f_flat.length > 1e-5:
            # Make foot horizontal in Z while keeping slight natural toe-out
            desired = Vector((f_dir.x * 0.5, -abs(f_dir.y), f_dir.z * 0.65)).normalized()
            _align_bone_direction(rig, f"{side}Foot", desired, blend=0.6)

    bpy.ops.object.mode_set(mode="OBJECT")

    # Apply Armature modifier on basemesh, apply pose as rest pose, then re-attach Armature
    set_active(basemesh)
    arm_mod = next((m for m in basemesh.modifiers if m.type == "ARMATURE"), None)
    if arm_mod is None:
        raise RuntimeError("Armature modifier missing on basemesh")
    bpy.ops.object.modifier_apply(modifier=arm_mod.name)

    set_active(rig)
    bpy.ops.object.mode_set(mode="POSE")
    bpy.ops.pose.armature_apply(selected=False)
    bpy.ops.object.mode_set(mode="OBJECT")

    new_mod = basemesh.modifiers.new(name="Armature", type="ARMATURE")
    new_mod.object = rig
    new_mod.use_vertex_groups = True


def normalize_scale_and_ground(
    rig: bpy.types.Object, basemesh: bpy.types.Object, target_height: float
) -> Tuple[float, float, float]:
    """Deterministically scale vertices & bones to target_height and ground feet at Z=0."""
    set_active(basemesh)
    bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
    bpy.context.view_layer.update()

    bm_world = basemesh.matrix_world.copy()
    rig_world = rig.matrix_world.copy()

    world_coords = [bm_world @ v.co for v in basemesh.data.vertices]
    xs = [c.x for c in world_coords]
    zs = [c.z for c in world_coords]
    min_z = min(zs)
    max_z = max(zs)
    cur_height = max_z - min_z
    if cur_height <= 0.1:
        raise RuntimeError(f"Invalid mesh height: {cur_height}")

    scale_factor = target_height / cur_height
    center_x = 0.5 * (min(xs) + max(xs))

    def _xform_point(p: Vector) -> Vector:
        return Vector((
            (p.x - center_x) * scale_factor,
            p.y * scale_factor,
            (p.z - min_z) * scale_factor,
        ))

    # Transform mesh vertices directly into final grounded meters
    for v, wco in zip(basemesh.data.vertices, world_coords):
        v.co = _xform_point(wco)
    basemesh.data.update()
    basemesh.location = Vector((0.0, 0.0, 0.0))
    basemesh.rotation_euler = Euler((0.0, 0.0, 0.0))
    basemesh.scale = Vector((1.0, 1.0, 1.0))

    # Transform EditBones with the exact same formula (preserving existing roll)
    set_active(rig)
    bpy.ops.object.mode_set(mode="EDIT")
    for eb in rig.data.edit_bones:
        eb.head = _xform_point(rig_world @ eb.head)
        eb.tail = _xform_point(rig_world @ eb.tail)
    bpy.ops.object.mode_set(mode="OBJECT")
    rig.location = Vector((0.0, 0.0, 0.0))
    rig.rotation_euler = Euler((0.0, 0.0, 0.0))
    rig.scale = Vector((1.0, 1.0, 1.0))

    basemesh.parent = rig
    basemesh.matrix_parent_inverse = Matrix.Identity(4)
    bpy.context.view_layer.update()

    final_coords = [basemesh.matrix_world @ v.co for v in basemesh.data.vertices]
    f_xs = [c.x for c in final_coords]
    f_ys = [c.y for c in final_coords]
    f_zs = [c.z for c in final_coords]
    min_z_final = min(f_zs)
    max_z_final = max(f_zs)

    # Hard alignment assertions between mesh and rig
    assert abs(max_z_final - target_height) < 1e-3, f"Height mismatch: {max_z_final}"
    assert abs(min_z_final) < 1e-3, f"Ground mismatch: {min_z_final}"
    arm_z = rig.data.bones["leftUpperArm"].head_local.z
    head_z = rig.data.bones["head"].tail_local.z
    foot_z = rig.data.bones["leftFoot"].head_local.z
    assert 0.74 * target_height <= arm_z <= 0.88 * target_height, f"Arm Z out of range: {arm_z}"
    assert 0.90 * target_height <= head_z <= 1.02 * target_height, f"Head Z out of range: {head_z}"
    assert 0.03 <= foot_z <= 0.14, f"Foot Z out of range: {foot_z}"

    return (
        max(f_xs) - min(f_xs),
        max(f_ys) - min(f_ys),
        max_z_final - min_z_final,
    )


def smooth_waist_hip_contour(
    rig: bpy.types.Object, basemesh: bpy.types.Object
) -> None:
    """Smooth the waist-to-hip curve horizontally while keeping inner-thigh gap crisp."""
    hips_z = rig.data.bones["hips"].head_local.z
    z_min = hips_z - 0.16
    z_max = hips_z + 0.18

    bm = bmesh.new()
    bm.from_mesh(basemesh.data)
    verts_band = [
        v
        for v in bm.verts
        if z_min <= v.co.z <= z_max and abs(v.co.x) >= 0.04
    ]
    if verts_band:
        for _ in range(4):
            bmesh.ops.smooth_vert(
                bm,
                verts=verts_band,
                factor=0.30,
                use_axis_x=True,
                use_axis_y=True,
                use_axis_z=False,
            )
    bm.to_mesh(basemesh.data)
    bm.free()
    basemesh.data.update()


def measure_proportions(
    rig: bpy.types.Object, basemesh: bpy.types.Object, target_height: float
) -> Dict[str, float]:
    """Measure shoulder/waist/hip widths, leg ratio, calf ratio, head ratio, thigh gap."""
    coords = [basemesh.matrix_world @ v.co for v in basemesh.data.vertices]
    shoulder_z = rig.data.bones["leftUpperArm"].head_local.z
    waist_z = rig.data.bones["spine"].tail_local.z
    hips_z = rig.data.bones["hips"].head_local.z
    leg_top_z = rig.data.bones["leftUpperLeg"].head_local.z
    knee_z = rig.data.bones["leftLowerLeg"].head_local.z
    ankle_z = rig.data.bones["leftFoot"].head_local.z
    chin_z = rig.data.bones["neck"].tail_local.z

    def _x_span(z_lo: float, z_hi: float) -> float:
        xs = [c.x for c in coords if z_lo <= c.z <= z_hi]
        return (max(xs) - min(xs)) if xs else 0.0

    # Shoulder width measured on shoulder/upperChest vertices (excluding outstretched arms)
    shoulder_vgs = {
        basemesh.vertex_groups[n].index
        for n in ("upperChest", "leftShoulder", "rightShoulder")
        if n in basemesh.vertex_groups
    }
    shoulder_xs = [
        (basemesh.matrix_world @ v.co).x
        for v in basemesh.data.vertices
        if (shoulder_z - 0.05) <= (basemesh.matrix_world @ v.co).z <= (shoulder_z + 0.05)
        and any(g.group in shoulder_vgs and g.weight > 0.35 for g in v.groups)
    ]
    shoulder_width = (max(shoulder_xs) - min(shoulder_xs)) if shoulder_xs else 0.0
    waist_width = _x_span(waist_z - 0.02, waist_z + 0.02)
    hip_width = max(
        _x_span(z - 0.015, z + 0.015)
        for z in np.linspace(hips_z - 0.14, hips_z + 0.02, 9)
    )
    thigh_inner = [
        abs(c.x)
        for c in coords
        if (hips_z - 0.25) <= c.z <= (hips_z - 0.08) and abs(c.x) < 0.08
    ]
    min_thigh_gap = (2.0 * min(thigh_inner)) if thigh_inner else 0.0
    leg_ratio = leg_top_z / target_height
    calf_ratio = (knee_z - ankle_z) / max(1e-5, (leg_top_z - ankle_z))
    head_height = target_height - chin_z
    head_to_body_ratio = target_height / max(1e-5, head_height)

    metrics = {
        "shoulder_width_m": round(shoulder_width, 3),
        "waist_width_m": round(waist_width, 3),
        "hip_width_m": round(hip_width, 3),
        "shoulder_to_hip": round(shoulder_width / max(1e-5, hip_width), 3),
        "waist_to_hip": round(waist_width / max(1e-5, hip_width), 3),
        "leg_ratio": round(leg_ratio, 3),
        "calf_ratio": round(calf_ratio, 3),
        "head_to_body": round(head_to_body_ratio, 2),
        "min_thigh_gap_m": round(min_thigh_gap, 4),
    }
    print(f"[PROPORTIONS] {metrics}")
    return metrics


def polish_and_audit_weights(
    rig: bpy.types.Object, basemesh: bpy.types.Object
) -> Dict[str, int]:
    """Lightly smooth transition joints, enforce max 4 influences, normalize, and audit."""
    set_active(basemesh)
    bpy.ops.object.mode_set(mode="WEIGHT_PAINT")

    smooth_groups = [
        "hips",
        "spine",
        "chest",
        "upperChest",
        "neck",
        "leftShoulder",
        "rightShoulder",
        "leftUpperArm",
        "rightUpperArm",
        "leftLowerArm",
        "rightLowerArm",
        "leftUpperLeg",
        "rightUpperLeg",
        "leftLowerLeg",
        "rightLowerLeg",
    ]
    for gname in smooth_groups:
        vg = basemesh.vertex_groups.get(gname)
        if vg is None:
            continue
        basemesh.vertex_groups.active_index = vg.index
        bpy.ops.object.vertex_group_smooth(
            group_select_mode="ACTIVE", factor=0.25, repeat=2, expand=0.0
        )

    bpy.ops.object.vertex_group_limit_total(group_select_mode="ALL", limit=4)
    bpy.ops.object.vertex_group_normalize_all(group_select_mode="ALL", lock_active=False)
    bpy.ops.object.mode_set(mode="OBJECT")

    # Audit every vertex
    zero_verts = 0
    max_inf = 0
    for v in basemesh.data.vertices:
        nonzero = [g.weight for g in v.groups if g.weight > 1e-6]
        if not nonzero:
            zero_verts += 1
        max_inf = max(max_inf, len(nonzero))

    if zero_verts > 0:
        raise RuntimeError(f"Weight audit failed: {zero_verts} unweighted vertices")
    if max_inf > 4:
        raise RuntimeError(f"Weight audit failed: max influences {max_inf} > 4")

    return {
        "vertices": len(basemesh.data.vertices),
        "faces": len(basemesh.data.polygons),
        "bones": len(rig.data.bones),
        "zero_weight_verts": zero_verts,
        "max_influences": max_inf,
    }


def setup_vrm1_humanoid(rig: bpy.types.Object) -> bool:
    ext = rig.data.vrm_addon_extension
    ext.spec_version = "1.0"
    humanoid = ext.vrm1.humanoid
    humanoid.pose = humanoid.POSE_REST_POSITION_POSE.identifier
    human_bones = humanoid.human_bones
    for camel, snake in VRM1_CAMEL_TO_SNAKE.items():
        bone_ref = getattr(human_bones, snake)
        bone_ref.node.bone_name = camel
    valid = bool(human_bones.bones_are_correctly_assigned())
    print(f"[INFO] VRM 1.0 bones_are_correctly_assigned: {valid}")
    if not valid:
        raise RuntimeError("VRM 1.0 humanoid assignment incomplete")
    return valid


def setup_studio_material(basemesh: bpy.types.Object) -> None:
    basemesh.data.materials.clear()
    mat = bpy.data.materials.new(name="DonorMatteSkin")
    if mat.node_tree is None:
        mat.use_nodes = True
    bsdf = next(
        (n for n in mat.node_tree.nodes if n.type == "BSDF_PRINCIPLED"),
        None,
    )
    if bsdf is not None:
        bsdf.inputs["Base Color"].default_value = (0.84, 0.78, 0.75, 1.0)
        if "Roughness" in bsdf.inputs:
            bsdf.inputs["Roughness"].default_value = 0.65
    basemesh.data.materials.append(mat)


def _configure_render_engine(scene: bpy.types.Scene) -> None:
    engines = [
        item.identifier
        for item in bpy.types.RenderSettings.bl_rna.properties["engine"].enum_items
    ]
    preferred = ["BLENDER_WORKBENCH", "BLENDER_EEVEE_NEXT", "BLENDER_EEVEE", "CYCLES"]
    for eng in preferred:
        if eng in engines:
            try:
                scene.render.engine = eng
                break
            except TypeError:
                continue
    if scene.render.engine == "BLENDER_WORKBENCH":
        scene.display.shading.light = "STUDIO"
        scene.display.shading.studio_light = "studio.sl"
        scene.display.shading.color_type = "MATERIAL"
        scene.display.shading.show_cavity = True
        scene.display.shading.cavity_type = "WORLD"
    else:
        # Ensure at least basic world/sun lighting for EEVEE/Cycles fallback
        if scene.world is None:
            scene.world = bpy.data.worlds.new("World")
        if scene.world.node_tree is None:
            scene.world.use_nodes = True
        bg = next((n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND"), None)
        if bg:
            bg.inputs["Color"].default_value = (0.35, 0.35, 0.38, 1.0)
            bg.inputs["Strength"].default_value = 1.2
        light_data = bpy.data.lights.new("KeyLight", type="SUN")
        light_data.energy = 2.5
        light_obj = bpy.data.objects.new("KeyLight", light_data)
        light_obj.rotation_euler = (math.radians(45), 0.0, math.radians(-30))
        bpy.context.collection.objects.link(light_obj)


def _reset_pose(rig: bpy.types.Object) -> None:
    for pb in rig.pose.bones:
        pb.rotation_mode = "QUATERNION"
        pb.rotation_quaternion = Quaternion()
        pb.location = Vector((0.0, 0.0, 0.0))
        pb.scale = Vector((1.0, 1.0, 1.0))
    bpy.context.view_layer.update()


def _aim_camera(
    cam_obj: bpy.types.Object, location: Vector, target: Vector, lens: float = 50.0
) -> None:
    cam_obj.location = location
    cam_obj.data.lens = lens
    direction = (target - location).normalized()
    cam_obj.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()


def _rotate_bone_local_axis(
    rig: bpy.types.Object, bone_name: str, world_axis: Vector, degrees: float
) -> None:
    rot = Quaternion(world_axis.normalized(), math.radians(degrees))
    _rotate_pose_bone_world(rig, bone_name, rot)


def apply_fist_pose(rig: bpy.types.Object) -> None:
    """Pose left hand into a tight, parallel anime fist with thumb resting outside curled fingers."""
    # Step A: Close the 4 fingers parallel first (eliminating fan gaps)
    close_yaw = {
        "Index": 8.5,
        "Middle": 1.5,
        "Ring": -5.5,
        "Little": -12.5,
    }
    for finger, yaw_deg in close_yaw.items():
        y_rad = math.radians(yaw_deg)
        flat_dir = Vector((math.cos(y_rad), math.sin(y_rad), 0.0))
        for seg in ("Proximal", "Intermediate", "Distal"):
            _align_bone_direction(rig, f"left{finger}{seg}", flat_dir, blend=1.0)

    # Step B: Curl the parallel fingers cleanly around +Y into the palm
    finger_angles = {
        "Index": (84.0, 92.0, 60.0),
        "Middle": (88.0, 96.0, 64.0),
        "Ring": (92.0, 98.0, 66.0),
        "Little": (95.0, 100.0, 68.0),
    }
    for finger, (a1, a2, a3) in finger_angles.items():
        _rotate_bone_local_axis(rig, f"left{finger}Proximal", Vector((0.0, 1.0, 0.0)), a1)
        _rotate_bone_local_axis(rig, f"left{finger}Intermediate", Vector((0.0, 1.0, 0.0)), a2)
        _rotate_bone_local_axis(rig, f"left{finger}Distal", Vector((0.0, 1.0, 0.0)), a3)

    # Step C: Wrap thumb cleanly on the -Z outside of curled index & middle middle-phalanges
    bpy.context.view_layer.update()
    idx_mid = 0.5 * (
        (rig.matrix_world @ rig.pose.bones["leftIndexIntermediate"].head)
        + (rig.matrix_world @ rig.pose.bones["leftIndexIntermediate"].tail)
    )
    mid_mid = 0.5 * (
        (rig.matrix_world @ rig.pose.bones["leftMiddleIntermediate"].head)
        + (rig.matrix_world @ rig.pose.bones["leftMiddleIntermediate"].tail)
    )
    ring_mid = 0.5 * (
        (rig.matrix_world @ rig.pose.bones["leftRingIntermediate"].head)
        + (rig.matrix_world @ rig.pose.bones["leftRingIntermediate"].tail)
    )

    ip_target = idx_mid + Vector((0.004, -0.014, -0.012))
    meta_head = rig.matrix_world @ rig.pose.bones["leftThumbMetacarpal"].head
    meta_aim = ip_target + Vector((-0.022, -0.006, 0.004))
    _align_bone_direction(rig, "leftThumbMetacarpal", (meta_aim - meta_head).normalized(), blend=1.0)

    bpy.context.view_layer.update()
    prox_head = rig.matrix_world @ rig.pose.bones["leftThumbProximal"].head
    _align_bone_direction(rig, "leftThumbProximal", (ip_target - prox_head).normalized(), blend=1.0)

    bpy.context.view_layer.update()
    tip_target = 0.5 * (mid_mid + ring_mid) + Vector((0.004, -0.002, -0.017))
    dist_head = rig.matrix_world @ rig.pose.bones["leftThumbDistal"].head
    _align_bone_direction(rig, "leftThumbDistal", (tip_target - dist_head).normalized(), blend=1.0)

    bpy.context.view_layer.update()
    pb_prox = rig.pose.bones["leftThumbProximal"]
    pb_dist = rig.pose.bones["leftThumbDistal"]
    v_prox = ((rig.matrix_world @ pb_prox.tail) - (rig.matrix_world @ pb_prox.head)).normalized()
    v_dist = ((rig.matrix_world @ pb_dist.tail) - (rig.matrix_world @ pb_dist.head)).normalized()
    bend_deg = math.degrees(v_prox.angle(v_dist))
    print(f"[FIST_THUMB] bend_deg={bend_deg:.1f}")


def render_qa_contact_sheet(
    rig: bpy.types.Object, basemesh: bpy.types.Object, preview_dir: str
) -> str:
    os.makedirs(preview_dir, exist_ok=True)
    scene = bpy.context.scene
    _configure_render_engine(scene)

    tile_w, tile_h = 512, 640
    scene.render.resolution_x = tile_w
    scene.render.resolution_y = tile_h
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.image_settings.color_mode = "RGBA"

    cam_data = bpy.data.cameras.new("QACam")
    cam_obj = bpy.data.objects.new("QACam", cam_data)
    bpy.context.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    set_active(rig)
    bpy.ops.object.mode_set(mode="POSE")

    def pose_tpose_front() -> None:
        _reset_pose(rig)
        _aim_camera(cam_obj, Vector((0.0, -2.85, 0.84)), Vector((0.0, 0.0, 0.80)), lens=45.0)

    def pose_tpose_side() -> None:
        _reset_pose(rig)
        _aim_camera(cam_obj, Vector((2.65, -0.15, 0.84)), Vector((0.0, 0.0, 0.80)), lens=48.0)

    def pose_tpose_back() -> None:
        _reset_pose(rig)
        _aim_camera(cam_obj, Vector((0.0, 2.85, 0.84)), Vector((0.0, 0.0, 0.80)), lens=45.0)

    def pose_arms_up() -> None:
        _reset_pose(rig)
        _rotate_bone_local_axis(rig, "leftShoulder", Vector((0.0, -1.0, 0.0)), 15.0)
        _rotate_bone_local_axis(rig, "leftUpperArm", Vector((0.0, -1.0, 0.0)), 65.0)
        _rotate_bone_local_axis(rig, "leftLowerArm", Vector((0.0, -1.0, 0.0)), 10.0)
        _rotate_bone_local_axis(rig, "rightShoulder", Vector((0.0, 1.0, 0.0)), 15.0)
        _rotate_bone_local_axis(rig, "rightUpperArm", Vector((0.0, 1.0, 0.0)), 65.0)
        _rotate_bone_local_axis(rig, "rightLowerArm", Vector((0.0, 1.0, 0.0)), 10.0)
        _aim_camera(cam_obj, Vector((0.0, -2.75, 0.95)), Vector((0.0, 0.0, 0.92)), lens=48.0)

    def pose_leg_lift() -> None:
        _reset_pose(rig)
        _rotate_bone_local_axis(rig, "leftUpperLeg", Vector((-1.0, 0.0, 0.0)), 88.0)
        _rotate_bone_local_axis(rig, "leftLowerLeg", Vector((1.0, 0.0, 0.0)), 90.0)
        _rotate_bone_local_axis(rig, "leftUpperArm", Vector((0.0, 1.0, 0.0)), 50.0)
        _rotate_bone_local_axis(rig, "rightUpperArm", Vector((0.0, -1.0, 0.0)), 50.0)
        _aim_camera(cam_obj, Vector((1.8, -2.3, 0.72)), Vector((0.0, -0.05, 0.65)), lens=50.0)

    def pose_torso_bend() -> None:
        _reset_pose(rig)
        _rotate_bone_local_axis(rig, "spine", Vector((1.0, 0.0, 0.0)), 18.0)
        _rotate_bone_local_axis(rig, "chest", Vector((1.0, 0.0, 0.0)), 16.0)
        _rotate_bone_local_axis(rig, "upperChest", Vector((1.0, 0.0, 0.0)), 14.0)
        _rotate_bone_local_axis(rig, "upperChest", Vector((0.0, 0.0, 1.0)), 18.0)
        _rotate_bone_local_axis(rig, "leftUpperArm", Vector((0.0, 1.0, 0.0)), 45.0)
        _rotate_bone_local_axis(rig, "rightUpperArm", Vector((0.0, -1.0, 0.0)), 45.0)
        _aim_camera(cam_obj, Vector((-1.6, -2.3, 1.05)), Vector((0.0, -0.08, 0.85)), lens=50.0)

    def pose_hand_open() -> None:
        _reset_pose(rig)
        bpy.context.view_layer.update()
        hand_pos = rig.matrix_world @ rig.pose.bones["leftHand"].head
        palm_center = hand_pos + Vector((0.065, -0.005, -0.008))
        _aim_camera(
            cam_obj,
            palm_center + Vector((0.06, -0.28, -0.26)),
            palm_center,
            lens=48.0,
        )

    def pose_hand_fist() -> None:
        _reset_pose(rig)
        apply_fist_pose(rig)

        hand_pos = rig.matrix_world @ rig.pose.bones["leftHand"].head
        palm_center = hand_pos + Vector((0.048, 0.0, -0.020))
        _aim_camera(
            cam_obj,
            palm_center + Vector((0.06, -0.25, -0.14)),
            palm_center,
            lens=52.0,
        )

    shots = [
        ("01_tpose_front.png", pose_tpose_front),
        ("02_tpose_side.png", pose_tpose_side),
        ("03_tpose_back.png", pose_tpose_back),
        ("04_pose_arms_up.png", pose_arms_up),
        ("05_pose_leg_lift.png", pose_leg_lift),
        ("06_pose_torso_bend.png", pose_torso_bend),
        ("07_hand_open.png", pose_hand_open),
        ("08_hand_fist.png", pose_hand_fist),
    ]

    rendered_paths: List[str] = []
    for filename, fn in shots:
        fn()
        out_path = os.path.join(preview_dir, filename)
        scene.render.filepath = out_path
        bpy.ops.render.render(write_still=True)
        rendered_paths.append(out_path)

    _reset_pose(rig)
    bpy.ops.object.mode_set(mode="OBJECT")

    # Stitch into a 4x2 contact sheet using bpy.data.images + numpy (Blender images are bottom-up)
    cols, rows = 4, 2
    sheet_w, sheet_h = tile_w * cols, tile_h * rows
    sheet_buf = np.zeros((sheet_h, sheet_w, 4), dtype=np.float32)

    for idx, p in enumerate(rendered_paths):
        img = bpy.data.images.load(p)
        px = np.empty(tile_w * tile_h * 4, dtype=np.float32)
        img.pixels.foreach_get(px)
        tile = px.reshape((tile_h, tile_w, 4))
        grid_r = idx // cols  # 0 = top row, 1 = bottom row
        grid_c = idx % cols
        y_start = (rows - 1 - grid_r) * tile_h
        x_start = grid_c * tile_w
        sheet_buf[y_start : y_start + tile_h, x_start : x_start + tile_w, :] = tile
        bpy.data.images.remove(img)

    sheet_path = os.path.join(preview_dir, "donor-vrm-preview.png")
    sheet_img = bpy.data.images.new(
        "DonorContactSheet", width=sheet_w, height=sheet_h, alpha=True
    )
    sheet_img.pixels.foreach_set(sheet_buf.ravel())
    sheet_img.filepath_raw = sheet_path
    sheet_img.file_format = "PNG"
    sheet_img.save()
    bpy.data.images.remove(sheet_img)

    # Clean temporary QA camera
    bpy.data.objects.remove(cam_obj, do_unlink=True)
    bpy.data.cameras.remove(cam_data)
    return sheet_path


def _find_editable_basemesh() -> bpy.types.Object:
    for obj in bpy.data.objects:
        if obj.type == "MESH" and any(vg.name.startswith("joint-") for vg in obj.vertex_groups):
            return obj
    for obj in bpy.data.objects:
        if obj.type == "MESH":
            return obj
    raise RuntimeError("No MPFB2 basemesh found in editable .blend")


def main() -> None:
    args = parse_args()
    from bl_ext.blender_org.mpfb.services.humanservice import HumanService

    output_path = os.path.abspath(args.output)

    macro = {
        "gender": 0.0,       # female
        "age": 0.30,         # youthful anime girl softness
        "muscle": 0.28,      # subtle healthy limb tone
        "weight": 0.30,
        "proportions": 0.85, # long-legged anime proportion
        "height": 0.50,
        "cupsize": 0.78,
        "firmness": 0.88,
        "race": {"asian": 0.88, "caucasian": 0.12, "african": 0.0},
    }

    if args.save_editable:
        editable_path = os.path.abspath(args.save_editable)
        os.makedirs(os.path.dirname(editable_path), exist_ok=True)
        clear_scene(keep_ui=True)
        basemesh = HumanService.create_human(
            mask_helpers=True,
            detailed_helpers=True,
            extra_vertex_groups=True,
            feet_on_ground=True,
            scale=0.1,
            macro_detail_dict=macro,
        )
        apply_anime_targets(basemesh)
        setup_studio_material(basemesh)
        set_active(basemesh)
        bpy.ops.wm.save_as_mainfile(filepath=editable_path)
        print(f"[EDITABLE] Saved live MPFB2 editable file: {editable_path}")
        return

    os.makedirs(os.path.dirname(output_path), exist_ok=True)

    if args.from_editable:
        editable_src = os.path.abspath(args.from_editable)
        bpy.ops.wm.open_mainfile(filepath=editable_src)
        if not hasattr(bpy.types.Armature, "vrm_addon_extension"):
            for mod in list(bpy.context.preferences.addons.keys()):
                if "vrm" in mod.lower():
                    bpy.ops.preferences.addon_enable(module=mod)
        basemesh = _find_editable_basemesh()
        set_active(basemesh)
        if bpy.context.mode != "OBJECT":
            bpy.ops.object.mode_set(mode="OBJECT")
        bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
        for mod in list(basemesh.modifiers):
            if mod.type == "ARMATURE":
                basemesh.modifiers.remove(mod)
        for obj in list(bpy.data.objects):
            if obj != basemesh and obj.type in {"ARMATURE", "CAMERA", "LIGHT"}:
                bpy.data.objects.remove(obj, do_unlink=True)
        print(f"[EDITABLE] Loaded user-edited basemesh: {basemesh.name} from {editable_src}")
    else:
        clear_scene(keep_ui=False)
        basemesh = HumanService.create_human(
            mask_helpers=True,
            detailed_helpers=True,
            extra_vertex_groups=True,
            feet_on_ground=False,
            scale=0.1,
            macro_detail_dict=macro,
        )
        apply_anime_targets(basemesh)

    rig = HumanService.add_builtin_rig(basemesh, "mixamo_unity", import_weights=True)
    HumanService.refit(basemesh)
    bake_all_shape_keys(basemesh)
    apply_mask_and_clean_groups(basemesh)
    convert_rig_to_vrm1_bones(rig, basemesh)
    convert_to_tpose_and_bake(rig, basemesh)

    dx, dy, dz = normalize_scale_and_ground(rig, basemesh, args.target_height)
    if not args.from_editable:
        smooth_waist_hip_contour(rig, basemesh)
    metrics = measure_proportions(rig, basemesh, args.target_height)

    rig.name = "DonorArmature"
    rig.data.name = "DonorArmatureData"
    basemesh.name = "DonorBody"
    basemesh.data.name = "DonorBodyMesh"
    if bpy.data.collections:
        bpy.data.collections[0].name = "DonorVRM"

    setup_studio_material(basemesh)
    audit = polish_and_audit_weights(rig, basemesh)
    setup_vrm1_humanoid(rig)

    # Save clean rest T-pose .blend before running preview pose renders
    bpy.ops.wm.save_as_mainfile(filepath=output_path)
    print(
        f"[DONE] Saved {output_path} | dims=({dx:.3f}, {dy:.3f}, {dz:.3f})m | audit={audit}"
    )

    if args.preview_dir:
        sheet = render_qa_contact_sheet(rig, basemesh, os.path.abspath(args.preview_dir))
        print(f"[PREVIEW] Saved contact sheet: {sheet}")


if __name__ == "__main__":
    main()
