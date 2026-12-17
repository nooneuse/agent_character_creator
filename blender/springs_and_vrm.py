# SPDX-License-Identifier: GPL-3.0-or-later
"""Generate VRM 1.0 SpringBone chains, colliders, smooth cloth weights, and export preview VRM.

Pipeline step (Stage 5, part 3):
  1. Open rigged character Blend (`work/character_rigged.blend`, -Y forward, Z up).
  2. Build deforming + `*_end` SpringBone chains directly from physics-grouped meshes:
       - `swing_hair`    -> parent `head`  (up to 7 curtain chains, 4 bones + _end)
       - `swing_skirt`   -> parent `hips`, center `hips` (8 radial chains, 3 bones + _end)
       - `swing_tail`    -> parent `hips`  (1 curved chain, 4 bones + _end)
       - `swing_ribbons` -> parent `spine` (2 chains L/R, 4 bones + _end)
       - `swing_wings`   -> parent `upperChest` (one pivot + _end per side)
  3. Smoothly capsule-skin each physics group onto `{parent_bone} + chain_bones` with
     top-anchor blending, <= 4 influences/vertex, and exact normalization (= 1.0).
  4. Configure VRM 1.0 colliders (`CG_HeadTorso` & `CG_Legs`) converted accurately into
     bone-local coordinates and wire springs + collider groups (`sb.fixup()`).
  5. Preserve Shape Keys + VRM 1.0 MToon materials, write `work/character_vrm_ready.blend`,
     `work/springs.json`, `exports/avatar_preview.vrm`, binary VRM 1.0 audit JSON, and
     a 4-view visual QA overlay (`springbone_chains_4view.png`).
"""

from __future__ import annotations

import argparse
import json
import math
import os
import struct
import sys
import tempfile
from collections import Counter, defaultdict
from mathutils import Matrix, Vector
import bpy

if __package__:
    from .vrm_gaze import inspect_gaze
else:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from vrm_gaze import inspect_gaze


SPRING_PRESETS = {
    "swing_hair": {
        "parent": "head",
        "center": None,
        "stiffness": 0.65,
        "drag_force": 0.45,
        "gravity_power": 0.15,
        "hit_radius": 0.025,
        "collider_group": "CG_HeadTorso",
    },
    "swing_skirt": {
        "parent": "hips",
        "center": "hips",
        "stiffness": 0.85,
        "drag_force": 0.50,
        "gravity_power": 0.10,
        "hit_radius": 0.030,
        "collider_group": "CG_Legs",
    },
    "swing_tail": {
        "parent": "hips",
        "center": None,
        "stiffness": 0.55,
        "drag_force": 0.40,
        "gravity_power": 0.12,
        "hit_radius": 0.035,
        "collider_group": "CG_HeadTorso",
    },
    "swing_ribbons": {
        "parent": "spine",
        "center": None,
        "stiffness": 0.50,
        "drag_force": 0.45,
        "gravity_power": 0.20,
        "hit_radius": 0.022,
        "collider_group": "CG_HeadTorso",
    },
    "swing_wings": {
        "parent": "upperChest",
        "center": None,
        "stiffness": 2.9,
        "drag_force": 0.60,
        "gravity_power": 0.0,
        "hit_radius": 0.012,
        "collider_group": "CG_HeadTorso",
    },
    "swing_sleeves": {
        "parent": "leftLowerArm",
        "center": None,
        "stiffness": 0.95,
        "drag_force": 0.60,
        "gravity_power": 0.22,
        "hit_radius": 0.028,
        "collider_group": "CG_HeadTorso",
    },
}

SPRING_BONE_PREFIXES = ("Hair_", "Skirt_", "Tail_", "Ribbon_", "Sleeve_", "Wing_L_", "Wing_R_")


def _parse_args(argv: list[str]) -> argparse.Namespace:
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    parser = argparse.ArgumentParser(description="Configure SpringBones and export VRM 1.0")
    parser.add_argument("--blend", required=True, help="Input work/character_rigged.blend")
    parser.add_argument("--out-blend", required=True, help="Output work/character_vrm_ready.blend")
    parser.add_argument("--out-vrm", required=True, help="Output exports/avatar_preview.vrm")
    parser.add_argument("--out-springs-json", required=True, help="Output work/springs.json")
    parser.add_argument("--out-vrm-check-json", required=True, help="Output VRM binary check JSON")
    parser.add_argument("--out-qa-image", required=True, help="Output 4-view SpringBone QA PNG")
    parser.add_argument("--vrm-name", default="Gemini-chan (Preview)")
    parser.add_argument("--vrm-version", default="0.1.0-preview")
    parser.add_argument("--vrm-author", default="Creator")
    return parser.parse_args(argv)


def _median(vals: list[float]) -> float:
    s = sorted(vals)
    n = len(s)
    if n == 0:
        return 0.0
    if n % 2 == 1:
        return s[n // 2]
    return 0.5 * (s[n // 2 - 1] + s[n // 2])


def _quantile(vals: list[float], q: float) -> float:
    s = sorted(vals)
    if not s:
        return 0.0
    idx = max(0, min(len(s) - 1, int(round(q * (len(s) - 1)))))
    return s[idx]


def _dist_point_to_segment(p: Vector, a: Vector, b: Vector) -> tuple[float, float]:
    """Return (euclidean_distance, segment_t in [0, 1]) from point p to segment a->b."""
    ab = b - a
    len_sq = ab.length_squared
    if len_sq < 1e-10:
        return (p - a).length, 0.0
    t = max(0.0, min(1.0, (p - a).dot(ab) / len_sq))
    proj = a + ab * t
    return (p - proj).length, t


def _collect_group_meshes(arm: bpy.types.Object) -> dict[str, list[bpy.types.Object]]:
    groups: dict[str, list[bpy.types.Object]] = defaultdict(list)
    for obj in bpy.data.objects:
        if obj.type != "MESH":
            continue
        # Only process meshes parented to armature (or in scene bound to it)
        if obj.parent != arm:
            continue
        pg = str(obj.get("acc_physics_group", "fixed"))
        groups[pg].append(obj)
    return groups


def _mesh_world_points(objs: list[bpy.types.Object]) -> list[Vector]:
    pts: list[Vector] = []
    for obj in objs:
        mw = obj.matrix_world
        pts.extend(mw @ v.co for v in obj.data.vertices)
    return pts


def _trace_z_chain(
    pts: list[Vector],
    n_deform: int,
    top_z: float | None = None,
    min_step_z: float = 0.025,
) -> list[Vector] | None:
    """Trace `n_deform + 1` spine/chain points from top_z down to bottom tip of `pts`."""
    if len(pts) < 10:
        return None
    zs = [p.z for p in pts]
    z_hi = _quantile(zs, 0.96) if top_z is None else min(top_z, max(zs))
    z_lo = _quantile(zs, 0.015)
    if z_hi - z_lo < min_step_z * n_deform:
        # Fallback if compressed cluster
        z_hi = max(zs)
        z_lo = min(zs)
        if z_hi - z_lo < 0.03:
            return None

    chain: list[Vector] = []
    for i in range(n_deform + 1):
        frac = i / n_deform
        target_z = z_hi + (z_lo - z_hi) * frac
        band_half = max(0.025, (z_hi - z_lo) / (n_deform * 1.3))
        band = [p for p in pts if abs(p.z - target_z) <= band_half]
        while len(band) < 3 and band_half < (z_hi - z_lo):
            band_half *= 1.6
            band = [p for p in pts if abs(p.z - target_z) <= band_half]
        if not band:
            band = pts
        cx = _median([p.x for p in band])
        cy = _median([p.y for p in band])
        pt = Vector((cx, cy, target_z))
        if chain and (pt - chain[-1]).length < 0.02:
            pt = chain[-1] + Vector((0.0, 0.0, -0.025))
        chain.append(pt)
    return chain


def _trace_arc_chain(
    pts: list[Vector],
    root_hint: Vector,
    n_deform: int,
) -> list[Vector] | None:
    """Trace a curved 3D chain (e.g. cat tail) sorted along radial distance from root."""
    if len(pts) < 15:
        return None
    # Pick closest vertex to root_hint as actual root anchor
    p_start = min(pts, key=lambda p: (p - root_hint).length_squared)
    # Sort points by combined distance from root + downward Z drop for smooth monotonic progress
    dists = [(p - p_start).length for p in pts]
    max_d = max(dists)
    if max_d < 0.05:
        return None
    # Pick tip as farthest point in the lowest/outermost 10%
    p_end = max(pts, key=lambda p: (p - p_start).length)
    # Trace by evenly spaced fractions of Euclidean projection / distance from start
    chain: list[Vector] = []
    for i in range(n_deform + 1):
        frac = i / n_deform
        d_target = max_d * frac
        tol = max(0.035, max_d / (n_deform * 1.4))
        band = [p for p, d in zip(pts, dists) if abs(d - d_target) <= tol]
        while len(band) < 3 and tol < max_d:
            tol *= 1.5
            band = [p for p, d in zip(pts, dists) if abs(d - d_target) <= tol]
        if i == 0:
            pt = p_start.copy()
        elif i == n_deform:
            # Blend near farthest cluster tip
            far_band = [p for p, d in zip(pts, dists) if d >= max_d - max(0.04, tol)]
            pt = Vector((
                _median([p.x for p in far_band]),
                _median([p.y for p in far_band]),
                _median([p.z for p in far_band]),
            ))
        else:
            pt = Vector((
                _median([p.x for p in band]),
                _median([p.y for p in band]),
                _median([p.z for p in band]),
            ))
        if chain and (pt - chain[-1]).length < 0.02:
            pt = chain[-1] + (p_end - p_start).normalized() * 0.025
        chain.append(pt)
    return chain


def _measure_head_xy(arm: bpy.types.Object, meshes: list[bpy.types.Object]) -> tuple[float, float]:
    pts = []
    head_z = (arm.matrix_world @ arm.data.bones["head"].head_local).z
    for obj in meshes:
        if "head" in obj.name.lower():
            mw = obj.matrix_world
            for v in obj.data.vertices:
                wp = mw @ v.co
                if wp.z >= head_z:
                    pts.append(wp)
    if not pts:
        h = arm.matrix_world @ arm.data.bones["head"].head_local
        return h.x, h.y
    return _median([p.x for p in pts]), _median([p.y for p in pts])


def _wing_chains(arm, objs):
    """Measure span in the rig's lateral axis, independent of world placement."""
    if not objs:
        return []
    chest = arm.matrix_world @ arm.data.bones["upperChest"].head_local
    lateral = (arm.matrix_world.to_3x3() @ Vector((1, 0, 0))).normalized()
    min_span = 0.01
    projected = []
    for obj in objs:
        samples = [((p - chest).dot(lateral), p) for p in _mesh_world_points([obj])]
        if not samples:
            continue
        # A single panel can straddle the spine by a few millimetres.
        # Leave that sliver on upperChest. Never discard a separate tiny panel.
        low, high = min(x for x, _ in samples), max(x for x, _ in samples)
        if -min_span < low < 0 and high >= min_span:
            samples = [(x, p) for x, p in samples if x > 0]
        elif 0 < high < min_span and low <= -min_span:
            samples = [(x, p) for x, p in samples if x < 0]
        projected.extend(samples)

    chains = []
    for side, sign in (("L", 1), ("R", -1)):
        axis = lateral * sign
        samples = [(x * sign, p) for x, p in projected if x * sign > 0]
        if not samples:
            continue
        inner, outer = min(x for x, _ in samples), max(x for x, _ in samples)
        span = outer - inner
        if span < min_span:
            raise RuntimeError(f"swing_wings: check {side} wing span and body alignment")
        # One rigid outer panel. Lock the inner 12% to the back and ease in
        # over the next 23% so the membrane stays taut like the root strut.
        start = inner + 0.12 * span
        near = [p for x, p in samples if abs(x - start) <= 0.035 * span]
        if not near:
            near = [min(samples, key=lambda item: abs(item[0] - start))[1]]
        far = [p for x, p in samples if x >= outer - 0.025 * span]
        pivot = sum(near, Vector()) / len(near)
        pivot += axis * (start - (pivot - chest).dot(axis))
        chains.append(dict(name="Wing_" + side, n_deform=1, axis=axis,
                           points=[pivot, sum(far, Vector()) / len(far)], blend=0.23 * span))
    if not chains:
        raise RuntimeError("swing_wings: no lateral wing geometry")
    return chains


def _skin_wings(objs, chains, bones):
    """No cross-side weights, even when both wings share a mesh."""
    parent = SPRING_PRESETS["swing_wings"]["parent"]
    locked = total = 0
    # Standalone spring rebuilds can bypass project-level rig validation.
    if any(obj.get("acc_rig_unresolved") for obj in objs):
        raise RuntimeError("swing_wings: 翼面分件未能可靠匹配，请先恢复独立网格并重新组装。")
    for obj in objs:
        obj.vertex_groups.clear()
        anchor = obj.vertex_groups.new(name=parent)
        drivers = [(ch, obj.vertex_groups.new(name=names[0])) for ch, names in zip(chains, bones)]
        mw = obj.matrix_world
        for v in obj.data.vertices:
            total += 1
            point = mw @ v.co
            for ch, driver in drivers:
                distance = (point - ch["points"][0]).dot(ch["axis"])
                if distance <= 0:
                    continue
                t = min(1.0, distance / ch["blend"])
                w = t * t * (3 - 2 * t)
                driver.add([v.index], w, "REPLACE")
                if w < 1:
                    anchor.add([v.index], 1 - w, "REPLACE")
                break
            else:
                anchor.add([v.index], 1.0, "REPLACE")
                locked += 1
    return {"meshes": len(objs), "verts": total, "locked": locked, "unweighted": 0}


def _build_chain_specs(arm: bpy.types.Object, groups: dict[str, list[bpy.types.Object]]) -> dict[str, list[dict]]:
    """Compute world-space control points for every physics chain from geometry."""
    mw = arm.matrix_world
    head_bone = mw @ arm.data.bones["head"].head_local
    hips_bone = mw @ arm.data.bones["hips"].head_local
    spine_bone = mw @ arm.data.bones["spine"].head_local

    all_meshes = [o for objs in groups.values() for o in objs]
    head_cx, head_cy = _measure_head_xy(arm, all_meshes)

    specs: dict[str, list[dict]] = {}

    # 1. Hair (7 curtain chains, 4 deforming bones + _end each, parent = head)
    hair_pts = _mesh_world_points(groups.get("swing_hair", []))
    hair_root_z = head_bone.z + 0.01  # keep scalp, bangs crown, ears, and top buns locked to head
    hair_sectors = [
        ("Hair_FrontL", lambda p: p.z <= hair_root_z and p.x > 0.015 and p.y < head_cy - 0.025),
        ("Hair_FrontR", lambda p: p.z <= hair_root_z and p.x < -0.015 and p.y < head_cy - 0.025),
        ("Hair_SideL",  lambda p: p.z <= hair_root_z and p.x > 0.065 and head_cy - 0.04 <= p.y <= head_cy + 0.06),
        ("Hair_SideR",  lambda p: p.z <= hair_root_z and p.x < -0.065 and head_cy - 0.04 <= p.y <= head_cy + 0.06),
        ("Hair_BackL",  lambda p: p.z <= hair_root_z and p.x > 0.045 and p.y > head_cy + 0.03),
        ("Hair_BackC",  lambda p: p.z <= hair_root_z and -0.065 <= p.x <= 0.065 and p.y > head_cy + 0.03),
        ("Hair_BackR",  lambda p: p.z <= hair_root_z and p.x < -0.045 and p.y > head_cy + 0.03),
    ]
    hair_chains = []
    for cname, pred in hair_sectors:
        sub = [p for p in hair_pts if pred(p)]
        pts = _trace_z_chain(sub, n_deform=4, top_z=hair_root_z - 0.01)
        if pts is not None:
            hair_chains.append({"name": cname, "points": pts, "n_deform": 4})
    specs["swing_hair"] = hair_chains

    # 2. Skirt (8 radial chains, 3 deforming bones + _end each, parent = hips, center = hips)
    skirt_pts = _mesh_world_points(groups.get("swing_skirt", []))
    skirt_cx = _median([p.x for p in skirt_pts]) if skirt_pts else hips_bone.x
    skirt_cy = _median([p.y for p in skirt_pts]) if skirt_pts else hips_bone.y
    skirt_root_z = hips_bone.z + 0.025  # anchor waistband cleanly on hips
    # In -Y forward space: angle 0 = -Y (front), +90deg = +X (left), 180deg = +Y (back), -90deg = -X (right)
    skirt_dirs = [
        ("Skirt_F",   0.0),
        ("Skirt_FL",  45.0),
        ("Skirt_L",   90.0),
        ("Skirt_BL",  135.0),
        ("Skirt_B",   180.0),
        ("Skirt_BR", -135.0),
        ("Skirt_R",  -90.0),
        ("Skirt_FR", -45.0),
    ]
    skirt_chains = []
    for cname, deg in skirt_dirs:
        sub = []
        for p in skirt_pts:
            if p.z > skirt_root_z:
                continue
            ang = math.degrees(math.atan2(p.x - skirt_cx, -(p.y - skirt_cy)))
            diff = abs((ang - deg + 180.0) % 360.0 - 180.0)
            if diff <= 30.0:
                sub.append(p)
        pts = _trace_z_chain(sub, n_deform=3, top_z=skirt_root_z - 0.01)
        if pts is not None:
            skirt_chains.append({"name": cname, "points": pts, "n_deform": 3, "angle_deg": deg})
    specs["swing_skirt"] = skirt_chains

    # 3. Tail (1 curved chain, 4 deforming bones + _end, parent = hips)
    tail_pts = _mesh_world_points(groups.get("swing_tail", []))
    tail_root_hint = Vector((hips_bone.x, hips_bone.y + 0.08, hips_bone.z - 0.03))
    tail_trace = _trace_arc_chain(tail_pts, tail_root_hint, n_deform=4)
    specs["swing_tail"] = (
        [{"name": "Tail", "points": tail_trace, "n_deform": 4}] if tail_trace is not None else []
    )

    # 4. Ribbons (2 chains L/R, 4 deforming bones + _end, parent = spine)
    rib_pts = _mesh_world_points(groups.get("swing_ribbons", []))
    rib_root_z = spine_bone.z + 0.02
    rib_chains = []
    for cname, side_sign in (("Ribbon_L", 1.0), ("Ribbon_R", -1.0)):
        sub = [p for p in rib_pts if (p.x >= 0.0 if side_sign > 0 else p.x < 0.0)]
        pts = _trace_z_chain(sub, n_deform=4, top_z=rib_root_z)
        if pts is not None:
            rib_chains.append({"name": cname, "points": pts, "n_deform": 4, "side_sign": side_sign})
    specs["swing_ribbons"] = rib_chains
    specs["swing_wings"] = _wing_chains(arm, groups.get("swing_wings", []))

    # 5. Wide Bell Sleeves (2 lightweight chains Sleeve_L/R, 2 deforming bones + _end, parent = LowerArm)
    sleeve_chains = []
    hand_finger_markers = ("Hand", "Thumb", "Index", "Middle", "Ring", "Little")
    for side, cname, lower_bone_name in (
        ("left", "Sleeve_L", "leftLowerArm"),
        ("right", "Sleeve_R", "rightLowerArm"),
    ):
        lb = arm.data.bones.get(lower_bone_name)
        if lb is None:
            continue
        l_h = mw @ lb.head_local
        l_t = mw @ lb.tail_local
        la_vec = l_t - l_h
        la_len = la_vec.length
        if la_len < 1e-5:
            continue
        la_dir = la_vec / la_len

        matched_meshes: list[str] = []
        hanging: list[tuple[float, Vector]] = []
        for obj in all_meshes:
            if str(obj.get("acc_texture_group", "")) != "upper_body":
                continue
            vg_names = {vg.name for vg in obj.vertex_groups}
            if lower_bone_name not in vg_names:
                continue
            if any(any(mk in vn for mk in hand_finger_markers) for vn in vg_names):
                continue
            matched_meshes.append(obj.name)
            omw = obj.matrix_world
            for v in obj.data.vertices:
                wp = omw @ v.co
                t_proj = max(0.0, min(1.0, (wp - l_h).dot(la_dir) / la_len))
                axis_p = l_h + la_dir * (t_proj * la_len)
                drop_z = axis_p.z - wp.z
                if drop_z > 0.055:
                    hanging.append((drop_z, wp))

        if len(hanging) >= 40 and max(d for d, _ in hanging) >= 0.12:
            b0 = [p for d, p in hanging if 0.050 <= d <= 0.105] or [p for _, p in hanging]
            b1 = [p for d, p in hanging if 0.105 < d <= 0.170] or [p for _, p in hanging]
            hanging_sorted = sorted(hanging, key=lambda item: item[0], reverse=True)
            n_low = max(5, int(round(0.15 * len(hanging_sorted))))
            b2 = [p for _, p in hanging_sorted[:n_low]]
            p0 = Vector((_median([p.x for p in b0]), _median([p.y for p in b0]), _median([p.z for p in b0])))
            p1 = Vector((_median([p.x for p in b1]), _median([p.y for p in b1]), _median([p.z for p in b1])))
            if (p1 - p0).length < 0.025:
                p1 = p0 + Vector((0.0, 0.0, -0.04))
            p2 = Vector((
                _median([p.x for p in b2]),
                _median([p.y for p in b2]),
                _quantile([p.z for _, p in hanging], 0.03),
            ))
            if (p2 - p1).length < 0.025:
                p2 = p1 + Vector((0.0, 0.0, -0.04))
            sleeve_chains.append({
                "name": cname,
                "parent": lower_bone_name,
                "side": side,
                "points": [p0, p1, p2],
                "n_deform": 2,
                "mesh_names": matched_meshes,
            })
    specs["swing_sleeves"] = sleeve_chains

    return specs


def _clear_old_spring_setup(arm: bpy.types.Object) -> None:
    """Remove any prior SpringBone bones, collider objects, and spring_bone1 entries."""
    ext = arm.data.vrm_addon_extension
    sb = ext.spring_bone1
    for c in list(sb.colliders):
        bpy_obj = getattr(c, "bpy_object", None)
        if bpy_obj is not None and bpy_obj.name in bpy.data.objects:
            bpy.data.objects.remove(bpy_obj, do_unlink=True)
    sb.colliders.clear()
    sb.collider_groups.clear()
    sb.springs.clear()

    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.data.edit_bones
    to_remove = [b for b in eb if b.name.startswith(SPRING_BONE_PREFIXES)]
    for b in to_remove:
        eb.remove(b)
    bpy.ops.object.mode_set(mode="OBJECT")


def _add_spring_bones_to_armature(
    arm: bpy.types.Object,
    specs: dict[str, list[dict]],
) -> dict[str, list[list[str]]]:
    """Create EditBones on AvatarArmature for every chain; return group -> [[bone_names..., end_bone]]."""
    inv_mw = arm.matrix_world.inverted()
    bpy.context.view_layer.objects.active = arm
    arm.select_set(True)
    bpy.ops.object.mode_set(mode="EDIT")
    eb = arm.data.edit_bones

    created: dict[str, list[list[str]]] = defaultdict(list)

    for pg, chain_list in specs.items():
        default_parent = SPRING_PRESETS[pg]["parent"]
        for ch in chain_list:
            parent_name = ch.get("parent", default_parent)
            parent_eb = eb.get(parent_name)
            if parent_eb is None:
                raise RuntimeError(f"Missing parent bone {parent_name} on {arm.name}")
            pts = ch["points"]
            n_def = ch["n_deform"]
            cname = ch["name"]
            bone_names: list[str] = []
            prev_eb = parent_eb
            for i in range(n_def):
                p0 = inv_mw @ pts[i]
                p1 = inv_mw @ pts[i + 1]
                if (p1 - p0).length < 0.005:
                    p1 = p0 + Vector((0.0, 0.0, -0.02))
                bname = f"{cname}_{i}"
                b = eb.new(bname)
                b.head = p0
                b.tail = p1
                b.parent = prev_eb
                b.use_connect = (i > 0)
                b.use_deform = True
                prev_eb = b
                bone_names.append(bname)

            # Tip non-deforming _end bone required by VRM 1.0 SpringBone tail anchor
            p_last = inv_mw @ pts[-1]
            p_prev = inv_mw @ pts[-2]
            tangent = (p_last - p_prev)
            tangent = tangent.normalized() if tangent.length > 1e-6 else Vector((0.0, 0.0, -1.0))
            end_name = f"{cname}_end"
            end_b = eb.new(end_name)
            end_b.head = p_last
            end_b.tail = p_last + tangent * 0.04
            end_b.parent = prev_eb
            end_b.use_connect = True
            end_b.use_deform = False
            bone_names.append(end_name)
            created[pg].append(bone_names)

    bpy.ops.object.mode_set(mode="OBJECT")
    return dict(created)


def _skin_physics_group(
    arm: bpy.types.Object,
    pg: str,
    objs: list[bpy.types.Object],
    chain_specs: list[dict],
    chain_bone_names: list[list[str]],
) -> dict[str, int]:
    """Smoothly weight all vertices in `pg` onto `{parent_bone} + deforming chain bones`."""
    parent_bone = SPRING_PRESETS[pg]["parent"]
    mw_arm = arm.matrix_world
    parent_head_z = (mw_arm @ arm.data.bones[parent_bone].head_local).z

    # Precompute segment tuples for fast distance lookup: (bone_name, head_world, tail_world, chain_idx, seg_idx, root_pt)
    segments: list[tuple[str, Vector, Vector, int, int, Vector]] = []
    for c_idx, (ch, bnames) in enumerate(zip(chain_specs, chain_bone_names)):
        pts = ch["points"]
        for s_idx in range(ch["n_deform"]):
            segments.append((bnames[s_idx], pts[s_idx], pts[s_idx + 1], c_idx, s_idx, pts[0]))

    if not segments:
        return {"meshes": len(objs), "verts": 0, "unweighted": 0}

    allowed_bones = {parent_bone} | {seg[0] for seg in segments}
    head_cy = _measure_head_xy(arm, [o for o in bpy.data.objects if o.type == "MESH"])[1] if pg == "swing_hair" else 0.0
    verts_done = 0
    unweighted = 0

    for obj in objs:
        # Remove obsolete weights on this mesh so cloth responds cleanly to spring chain + root parent
        for vg in list(obj.vertex_groups):
            if vg.name not in allowed_bones:
                obj.vertex_groups.remove(vg)
            else:
                vg.remove(list(range(len(obj.data.vertices))))

        vg_map = {}
        for bname in sorted(allowed_bones):
            vg = obj.vertex_groups.get(bname)
            if vg is None:
                vg = obj.vertex_groups.new(name=bname)
            vg_map[bname] = vg

        omw = obj.matrix_world
        for v in obj.data.vertices:
            wp = omw @ v.co
            verts_done += 1

            # Determine root anchor blend factor (1.0 -> pure parent_bone, 0.0 -> pure chain)
            w_parent = 0.0
            if pg == "swing_hair":
                # Hair above head_bone.z + 0.01 (scalp, bangs, cat ears, top buns) locks 100% to head
                anchor_top = parent_head_z + 0.01
                anchor_bot = parent_head_z - 0.08
                if wp.z >= anchor_top:
                    w_parent = 1.0
                elif wp.z > anchor_bot:
                    t = (wp.z - anchor_bot) / (anchor_top - anchor_bot)
                    w_parent = t * t * (3.0 - 2.0 * t)
            elif pg == "swing_skirt":
                # Waistband z >= hips.z + 0.015 locks to hips
                anchor_top = parent_head_z + 0.02
                anchor_bot = parent_head_z - 0.065
                if wp.z >= anchor_top:
                    w_parent = 1.0
                elif wp.z > anchor_bot:
                    t = (wp.z - anchor_bot) / (anchor_top - anchor_bot)
                    w_parent = t * t * (3.0 - 2.0 * t)
            elif pg == "swing_ribbons":
                anchor_top = parent_head_z + 0.015
                anchor_bot = parent_head_z - 0.055
                if wp.z >= anchor_top:
                    w_parent = 1.0
                elif wp.z > anchor_bot:
                    t = (wp.z - anchor_bot) / (anchor_top - anchor_bot)
                    w_parent = t * t * (3.0 - 2.0 * t)
            elif pg == "swing_tail":
                # Root of tail smoothly anchors into hips
                root_p = segments[0][5]
                d_root = (wp - root_p).length
                if d_root < 0.055:
                    w_parent = max(0.0, min(1.0, (0.055 - d_root) / 0.055)) ** 1.5

            if w_parent >= 0.999:
                vg_map[parent_bone].add([v.index], 1.0, "REPLACE")
                continue

            # Score each segment using tight Gaussian falloff + side/front-back guard
            scores: list[tuple[str, float]] = []
            sigma = 0.045 if pg in ("swing_hair", "swing_skirt") else 0.050
            for bname, a, b, c_idx, s_idx, _ in segments:
                d, _t = _dist_point_to_segment(wp, a, b)
                # Partition guards prevent cross-side pulling
                if pg == "swing_ribbons":
                    side_sign = chain_specs[c_idx].get("side_sign", 1.0)
                    if (side_sign > 0 and wp.x < -0.005) or (side_sign < 0 and wp.x > 0.005):
                        d += 0.50
                elif pg == "swing_hair":
                    is_front_chain = chain_specs[c_idx]["name"].startswith("Hair_Front")
                    is_back_chain = chain_specs[c_idx]["name"].startswith("Hair_Back")
                    if is_front_chain and wp.y > head_cy:
                        d += 0.35
                    elif is_back_chain and wp.y < head_cy - 0.03:
                        d += 0.35
                w = math.exp(-((d / sigma) ** 2))
                scores.append((bname, w))

            scores.sort(key=lambda it: it[1], reverse=True)
            max_slots = 3 if w_parent > 0.001 else 4
            top = scores[:max_slots]
            s_sum = sum(w for _, w in top)
            if s_sum <= 1e-12:
                # Fallback to nearest segment
                nearest_bname = min(segments, key=lambda seg: _dist_point_to_segment(wp, seg[1], seg[2])[0])[0]
                top = [(nearest_bname, 1.0)]
                s_sum = 1.0

            chain_budget = 1.0 - w_parent
            final_weights: list[tuple[str, float]] = []
            if w_parent > 0.001:
                final_weights.append((parent_bone, w_parent))
            for bname, w in top:
                final_weights.append((bname, chain_budget * (w / s_sum)))

            total_w = sum(w for _, w in final_weights)
            if total_w <= 1e-8:
                unweighted += 1
                vg_map[parent_bone].add([v.index], 1.0, "REPLACE")
                continue

            for bname, w in final_weights:
                wn = w / total_w
                if wn > 1e-5:
                    vg_map[bname].add([v.index], wn, "REPLACE")

    return {"meshes": len(objs), "verts": verts_done, "unweighted": unweighted}


def _blend_sleeve_spring_weights(
    arm: bpy.types.Object,
    chain_specs: list[dict],
    chain_bone_names: list[list[str]],
) -> dict[str, int]:
    """Blend lower hanging bell-sleeve hems smoothly onto Sleeve_L/R chains while leaving forearm cuffs intact."""
    mw_arm = arm.matrix_world
    meshes_seen: set[str] = set()
    verts_blended = 0
    unweighted = 0

    for ch, bnames in zip(chain_specs, chain_bone_names):
        parent_bone = ch["parent"]
        lb = arm.data.bones[parent_bone]
        l_h = mw_arm @ lb.head_local
        l_t = mw_arm @ lb.tail_local
        la_vec = l_t - l_h
        la_len = max(la_vec.length, 1e-5)
        la_dir = la_vec / la_len

        p0, _p1, p2 = ch["points"]
        span_z = max(p0.z - p2.z, 0.05)
        b0_name, b1_name = bnames[0], bnames[1]

        for mname in ch.get("mesh_names", []):
            obj = bpy.data.objects.get(mname)
            if obj is None:
                continue
            meshes_seen.add(mname)
            vg0 = obj.vertex_groups.get(b0_name) or obj.vertex_groups.new(name=b0_name)
            vg1 = obj.vertex_groups.get(b1_name) or obj.vertex_groups.new(name=b1_name)
            vg_names = {vg.index: vg.name for vg in obj.vertex_groups}
            omw = obj.matrix_world

            for v in obj.data.vertices:
                wp = omw @ v.co
                t_proj = max(0.0, min(1.0, (wp - l_h).dot(la_dir) / la_len))
                axis_p = l_h + la_dir * (t_proj * la_len)
                drop_z = axis_p.z - wp.z
                if drop_z <= 0.045:
                    continue

                t_drop = max(0.0, min(1.0, (drop_z - 0.045) / 0.125))
                alpha = 0.90 * (t_drop * t_drop * (3.0 - 2.0 * t_drop))
                u = max(0.0, min(1.0, (p0.z - wp.z) / span_z))
                tu = max(0.0, min(1.0, (u - 0.25) / 0.55))
                w1_frac = tu * tu * (3.0 - 2.0 * tu)
                w0_frac = 1.0 - w1_frac

                existing: dict[str, float] = {}
                for g in v.groups:
                    bn = vg_names.get(g.group)
                    if bn and g.weight > 1e-5:
                        existing[bn] = existing.get(bn, 0.0) + float(g.weight)
                ex_sum = sum(existing.values())
                if ex_sum <= 1e-5:
                    existing = {parent_bone: 1.0}
                    ex_sum = 1.0

                combined: dict[str, float] = {
                    bn: (w / ex_sum) * (1.0 - alpha)
                    for bn, w in existing.items()
                }
                combined[b0_name] = combined.get(b0_name, 0.0) + alpha * w0_frac
                combined[b1_name] = combined.get(b1_name, 0.0) + alpha * w1_frac

                # Enforce 4-weight cap and exact normalization (= 1.0)
                top4 = sorted(
                    ((bn, w) for bn, w in combined.items() if w > 1e-5),
                    key=lambda item: item[1],
                    reverse=True,
                )[:4]
                tot = sum(w for _, w in top4)
                for g in list(v.groups):
                    obj.vertex_groups[g.group].remove([v.index])
                if tot <= 1e-8:
                    unweighted += 1
                    vg0.add([v.index], 1.0, "REPLACE")
                else:
                    for bn, w in top4:
                        vg = obj.vertex_groups.get(bn) or obj.vertex_groups.new(name=bn)
                        vg.add([v.index], w / tot, "REPLACE")
                verts_blended += 1

    return {"meshes": len(meshes_seen), "verts_blended": verts_blended, "unweighted": unweighted}


def _world_to_bone_local(arm: bpy.types.Object, bone_name: str, world_pos: Vector) -> Vector:
    bone = arm.data.bones[bone_name]
    bone_world = arm.matrix_world @ bone.matrix_local
    return bone_world.inverted() @ world_pos


def _fixed_geom_center(
    fixed_pts: list[Vector],
    ref_world: Vector,
    z_band: float = 0.04,
    max_xy: float = 0.16,
) -> tuple[Vector, float]:
    near = [p for p in fixed_pts if abs(p.z - ref_world.z) <= z_band and (p.xy - ref_world.xy).length <= max_xy]
    if not near:
        return ref_world.copy(), 0.06
    cx = sum(p.x for p in near) / len(near)
    cy = sum(p.y for p in near) / len(near)
    r_med = _median([(p.xy - Vector((cx, cy))).length for p in near])
    return Vector((cx, cy, ref_world.z)), r_med


# The default setup creates exactly one collider on each of these humanoid bones.
COLLIDER_GROUP_BONES = {
    "CG_HeadTorso": ("head", "neck", "upperChest", "spine", "hips"),
    "CG_Legs": ("leftUpperLeg", "leftLowerLeg", "rightUpperLeg", "rightLowerLeg"),
}


def _link_collider_groups(sb) -> dict[str, str]:
    # Appending to a Blender collection can invalidate earlier RNA handles.
    # Read the finished collection and only carry UUID strings across appends.
    collider_ids = {c.node.bone_name: c.uuid for c in sb.colliders}
    group_ids = {}
    for name, bones in COLLIDER_GROUP_BONES.items():
        group = sb.add_collider_group()
        group.vrm_name = name
        for bone in bones:
            group.add_collider().collider_uuid = collider_ids[bone]
        group_ids[name] = group.uuid
    return group_ids


def _setup_colliders_and_springs(
    arm: bpy.types.Object,
    groups: dict[str, list[bpy.types.Object]],
    chain_specs: dict[str, list[dict]],
    created_bones: dict[str, list[list[str]]],
) -> dict:
    """Create bone-local VRM 1.0 colliders, collider groups, and SpringBone chains."""
    ext = arm.data.vrm_addon_extension
    sb = ext.spring_bone1
    mw = arm.matrix_world

    fixed_pts = _mesh_world_points(groups.get("fixed", []))

    def _bone_pts(bname: str) -> tuple[Vector, Vector, Vector]:
        b = arm.data.bones[bname]
        h = mw @ b.head_local
        t = mw @ b.tail_local
        return h, t, (h + t) * 0.5

    collider_records: list[dict] = []

    def add_sphere_collider(bname: str, world_center: Vector, radius: float, tag: str) -> None:
        col = sb.add_collider(bpy.context, arm)
        col.node.bone_name = bname
        col.shape_type = "Sphere"
        local_pos = _world_to_bone_local(arm, bname, world_center)
        col.shape.sphere.offset = tuple(local_pos)
        col.shape.sphere.radius = float(radius)
        col.reset_bpy_object(bpy.context, arm)
        eval_pos = col.bpy_object.matrix_world.translation if getattr(col, "bpy_object", None) else world_center
        collider_records.append({
            "tag": tag,
            "bone": bname,
            "shape": "sphere",
            "radius": round(float(radius), 4),
            "target_world": [round(float(v), 4) for v in world_center],
            "eval_world": [round(float(v), 4) for v in eval_pos],
        })

    def add_capsule_collider(
        bname: str,
        world_head: Vector,
        world_tail: Vector,
        radius: float,
        tag: str,
    ) -> None:
        col = sb.add_collider(bpy.context, arm)
        col.node.bone_name = bname
        col.shape_type = "Capsule"
        local_head = _world_to_bone_local(arm, bname, world_head)
        local_tail = _world_to_bone_local(arm, bname, world_tail)
        col.shape.capsule.offset = tuple(local_head)
        col.shape.capsule.tail = tuple(local_tail)
        col.shape.capsule.radius = float(radius)
        col.reset_bpy_object(bpy.context, arm)
        eval_pos = col.bpy_object.matrix_world.translation if getattr(col, "bpy_object", None) else world_head
        collider_records.append({
            "tag": tag,
            "bone": bname,
            "shape": "capsule",
            "radius": round(float(radius), 4),
            "target_head_world": [round(float(v), 4) for v in world_head],
            "target_tail_world": [round(float(v), 4) for v in world_tail],
            "eval_world": [round(float(v), 4) for v in eval_pos],
        })

    # --- CG_HeadTorso colliders (conservative inner skin fit to avoid rest-pose push) ---
    h_head, _, _ = _bone_pts("head")
    hc, hr = _fixed_geom_center(fixed_pts, Vector((h_head.x, h_head.y, h_head.z + 0.06)), z_band=0.045)
    add_sphere_collider("head", Vector((hc.x, hc.y, h_head.z + 0.065)), min(0.072, hr * 0.92), "HeadSphere")

    _, _, m_neck = _bone_pts("neck")
    nc, nr = _fixed_geom_center(fixed_pts, m_neck, z_band=0.03)
    add_sphere_collider("neck", nc, min(0.044, nr * 0.85), "NeckSphere")

    _, _, m_uch = _bone_pts("upperChest")
    uc, ur = _fixed_geom_center(fixed_pts, m_uch, z_band=0.04)
    add_sphere_collider("upperChest", uc, min(0.095, ur * 0.86), "UpperChestSphere")

    _, _, m_sp = _bone_pts("spine")
    sc, sr = _fixed_geom_center(fixed_pts, m_sp, z_band=0.04)
    add_sphere_collider("spine", sc, min(0.074, sr * 0.90), "SpineSphere")

    h_hips, _, _ = _bone_pts("hips")
    ipc, ipr = _fixed_geom_center(fixed_pts, h_hips, z_band=0.04)
    add_sphere_collider("hips", ipc, min(0.092, ipr * 0.88), "HipsSphere")

    # --- CG_Legs colliders (capsules along UpperLeg & LowerLeg L/R) ---
    for side, ul_name, ll_name in (
        ("L", "leftUpperLeg", "leftLowerLeg"),
        ("R", "rightUpperLeg", "rightLowerLeg"),
    ):
        ul_h, ul_t, _ = _bone_pts(ul_name)
        ll_h, ll_t, _ = _bone_pts(ll_name)
        c_ul_top, ul_r_top = _fixed_geom_center(fixed_pts, ul_h, z_band=0.035, max_xy=0.10)
        c_ul_mid, ul_r_mid = _fixed_geom_center(fixed_pts, (ul_h + ul_t) * 0.5, z_band=0.05, max_xy=0.10)
        # Keep thigh collider centered along actual bone axis blended slightly toward mesh center
        ul_p0 = ul_h.lerp(c_ul_top, 0.4)
        ul_p1 = ul_t
        add_capsule_collider(
            ul_name, ul_p0, ul_p1, min(0.062, max(0.045, ul_r_mid * 0.90)), f"UpperLeg_{side}"
        )

        _, ll_r_mid = _fixed_geom_center(fixed_pts, (ll_h + ll_t) * 0.5, z_band=0.05, max_xy=0.09)
        add_capsule_collider(
            ll_name, ll_h, ll_t, min(0.046, max(0.036, ll_r_mid * 0.88)), f"LowerLeg_{side}"
        )

    group_ids = _link_collider_groups(sb)

    # --- Create SpringBone chains ---
    spring_records: list[dict] = []
    for pg, chains in chain_specs.items():
        if not chains:
            continue
        preset = SPRING_PRESETS[pg]
        bnames_list = created_bones[pg]
        for ch, bnames in zip(chains, bnames_list):
            sp = sb.add_spring()
            sp.vrm_name = ch["name"]
            if preset["center"]:
                sp.center.bone_name = preset["center"]
            for bname in bnames:
                j = sp.add_joint()
                j.node.bone_name = bname
                j.stiffness = float(preset["stiffness"])
                j.drag_force = float(preset["drag_force"])
                j.gravity_power = float(preset["gravity_power"])
                j.gravity_dir = (0.0, 0.0, -1.0)
                j.hit_radius = float(preset["hit_radius"])
            cg_ref = sp.add_collider_group()
            cg_ref.collider_group_uuid = group_ids[preset["collider_group"]]
            spring_records.append({
                "name": ch["name"],
                "group": pg,
                "parent": ch.get("parent", preset["parent"]),
                "center": preset["center"],
                "collider_group": preset["collider_group"],
                "bones": bnames,
                "points_world": [[round(float(v), 4) for v in p] for p in ch["points"]],
                "stiffness": preset["stiffness"],
                "drag_force": preset["drag_force"],
                "gravity_power": preset["gravity_power"],
                "hit_radius": preset["hit_radius"],
            })

    sb.fixup()
    return {
        "colliders": collider_records,
        "collider_groups": COLLIDER_GROUP_BONES,
        "springs": spring_records,
    }


def _set_preview_metadata(arm: bpy.types.Object, name: str, version: str, author: str) -> None:
    ext = arm.data.vrm_addon_extension
    ext.spec_version = "1.0"
    meta = ext.vrm1.meta
    meta.vrm_name = name
    meta.version = version
    meta.authors.clear()
    a = meta.authors.add()
    a.value = author
    meta.avatar_permission = "onlyAuthor"
    meta.commercial_usage = "personalNonProfit"
    meta.credit_notation = "required"
    meta.allow_redistribution = False
    meta.modification = "prohibited"


def _check_collider_links(sb: dict, human_bones: dict, expected: dict) -> list[dict]:
    """Resolve exported indices against humanoid nodes and the requested spring layout."""
    def indices(owner, refs, size):
        if not isinstance(refs, list) or any(type(i) is not int or not 0 <= i < size for i in refs):
            raise RuntimeError(f"{owner}: invalid collider references {refs}")
        if len(set(refs)) != len(refs):
            raise RuntimeError(f"{owner}: duplicate collider references {refs}")
        return refs

    colliders = sb.get("colliders", [])
    bone_by_node = {v["node"]: name for name, v in human_bones.items()}
    groups = []
    by_name = {}
    for group in sb.get("colliderGroups", []):
        name = group.get("name")
        if not name or name in by_name:
            raise RuntimeError(f"Missing or duplicate collider group name: {name!r}")
        ids = indices(name, group.get("colliders", []), len(colliders))
        bones = [bone_by_node.get(colliders[i].get("node")) for i in ids]
        by_name[name] = bones
        groups.append({"name": name, "colliders": ids, "bones": bones})

    for name, bones in expected["collider_groups"].items():
        actual = by_name.get(name, [])
        if Counter(actual) != Counter(bones):
            raise RuntimeError(f"{name}: expected collider bones {list(bones)}, exported {actual}")

    pending = {s["name"]: s for s in expected["springs"]}
    for spring in sb.get("springs", []):
        name = spring.get("name")
        plan = pending.pop(name, None)
        if plan is None:
            raise RuntimeError(f"Unexpected or duplicate spring: {name!r}")
        ids = indices(name, spring.get("colliderGroups", []), len(groups))
        actual = [groups[i]["name"] for i in ids]
        wanted = plan.get("collider_groups") or [plan["collider_group"]]
        if Counter(actual) != Counter(wanted):
            raise RuntimeError(f"{name}: expected collider groups {wanted}, exported {actual}")
    if pending:
        raise RuntimeError(f"Missing exported springs: {list(pending)}")
    return groups


def _inspect_vrm_binary(vrm_path: str, spring_data: dict) -> dict:
    with open(vrm_path, "rb") as f:
        data = f.read()
    magic, gltf_version, total_len = struct.unpack_from("<III", data, 0)
    if magic != 0x46546C67:
        raise RuntimeError(f"Not a valid GLB/VRM binary: magic=0x{magic:08x}")
    chunk_len, chunk_type = struct.unpack_from("<II", data, 12)
    if chunk_type != 0x4E4F534A:
        raise RuntimeError(f"Chunk 0 is not JSON: 0x{chunk_type:08x}")
    gltf = json.loads(data[20 : 20 + chunk_len].decode("utf-8"))

    nodes = gltf.get("nodes", [])
    exts = gltf.get("extensions", {})
    vrm_ext = exts.get("VRMC_vrm", {})
    sb_ext = exts.get("VRMC_springBone", {})

    human_bones = vrm_ext.get("humanoid", {}).get("humanBones", {})
    collider_groups = _check_collider_links(sb_ext, human_bones, spring_data)
    springs_summary = []
    for sp in sb_ext.get("springs", []):
        center_idx = sp.get("center")
        center_name = nodes[center_idx].get("name") if isinstance(center_idx, int) and 0 <= center_idx < len(nodes) else None
        joint_names = [
            nodes[j["node"]].get("name")
            for j in sp.get("joints", [])
            if isinstance(j.get("node"), int) and 0 <= j["node"] < len(nodes)
        ]
        springs_summary.append({
            "name": sp.get("name"),
            "center_node": center_name,
            "joint_count": len(joint_names),
            "joints": joint_names,
            "collider_groups": sp.get("colliderGroups", []),
        })

    colliders_summary = []
    for col in sb_ext.get("colliders", []):
        n_idx = col.get("node")
        n_name = nodes[n_idx].get("name") if isinstance(n_idx, int) and 0 <= n_idx < len(nodes) else None
        shape = col.get("shape", {})
        colliders_summary.append({
            "node": n_name,
            "shape_type": next(iter(shape.keys()), None),
            "shape": shape,
        })

    mtoon_mats = sum(
        1 for m in gltf.get("materials", [])
        if "VRMC_materials_mtoon" in m.get("extensions", {})
    )

    return {
        "vrm_path": vrm_path,
        "file_size_bytes": len(data),
        "gltf_version": gltf_version,
        "total_length": total_len,
        "extensions_used": gltf.get("extensionsUsed", []),
        "vrm_spec_version": vrm_ext.get("specVersion"),
        "meta_name": vrm_ext.get("meta", {}).get("name"),
        "meta_authors": vrm_ext.get("meta", {}).get("authors"),
        "humanoid_bone_count": len(human_bones),
        "gaze": inspect_gaze(gltf),
        "mesh_count": len(gltf.get("meshes", [])),
        "material_count": len(gltf.get("materials", [])),
        "mtoon_material_count": mtoon_mats,
        "spring_spec_version": sb_ext.get("specVersion"),
        "spring_count": len(springs_summary),
        "collider_count": len(colliders_summary),
        "collider_group_count": len(collider_groups),
        "collider_groups": collider_groups,
        "springs": springs_summary,
        "colliders": colliders_summary,
    }


def _render_springbone_qa(
    arm: bpy.types.Object,
    spring_data: dict,
    out_png: str,
) -> None:
    """Render a 4-view visual QA image overlaying cyan SpringBone chains + green colliders."""
    # Save original material assignments so character can be rendered translucent ghosted
    orig_mats = {}
    ghost_mat = bpy.data.materials.new("_QA_GhostBody")
    ghost_mat.use_nodes = True
    nt = ghost_mat.node_tree
    nt.nodes.clear()
    out_n = nt.nodes.new("ShaderNodeOutputMaterial")
    mix_n = nt.nodes.new("ShaderNodeMixShader")
    transp_n = nt.nodes.new("ShaderNodeBsdfTransparent")
    diff_n = nt.nodes.new("ShaderNodeBsdfDiffuse")
    diff_n.inputs["Color"].default_value = (0.72, 0.72, 0.78, 1.0)
    mix_n.inputs["Fac"].default_value = 0.25
    nt.links.new(transp_n.outputs["BSDF"], mix_n.inputs[1])
    nt.links.new(diff_n.outputs["BSDF"], mix_n.inputs[2])
    nt.links.new(mix_n.outputs["Shader"], out_n.inputs["Surface"])

    # Make overlay emissive materials
    def make_flat_mat(name: str, rgba: tuple[float, float, float, float], alpha: float = 1.0):
        m = bpy.data.materials.new(name)
        m.use_nodes = True
        tree = m.node_tree
        tree.nodes.clear()
        o = tree.nodes.new("ShaderNodeOutputMaterial")
        em = tree.nodes.new("ShaderNodeEmission")
        em.inputs["Color"].default_value = rgba
        em.inputs["Strength"].default_value = 1.2
        if alpha < 0.99:
            mix = tree.nodes.new("ShaderNodeMixShader")
            tr = tree.nodes.new("ShaderNodeBsdfTransparent")
            mix.inputs["Fac"].default_value = alpha
            tree.links.new(tr.outputs["BSDF"], mix.inputs[1])
            tree.links.new(em.outputs["Emission"], mix.inputs[2])
            tree.links.new(mix.outputs["Shader"], o.inputs["Surface"])
        else:
            tree.links.new(em.outputs["Emission"], o.inputs["Surface"])
        return m

    mat_cyan = make_flat_mat("_QA_Cyan", (0.05, 0.88, 1.0, 1.0))
    mat_orange = make_flat_mat("_QA_Orange", (1.0, 0.45, 0.05, 1.0))
    mat_green = make_flat_mat("_QA_GreenCol", (0.15, 0.92, 0.35, 1.0), alpha=0.45)

    qa_objs: list[bpy.types.Object] = []
    for obj in bpy.data.objects:
        if obj.type == "MESH":
            orig_mats[obj.name] = [slot.material for slot in obj.material_slots]
            obj.data.materials.clear()
            obj.data.materials.append(ghost_mat)

    def add_sphere(loc: Vector, radius: float, mat: bpy.types.Material):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=14, ring_count=10, radius=radius, location=loc)
        s = bpy.context.active_object
        s.data.materials.append(mat)
        qa_objs.append(s)

    def add_stick(p0: Vector, p1: Vector, radius: float, mat: bpy.types.Material):
        dv = p1 - p0
        length = dv.length
        if length < 1e-4:
            return
        mid = (p0 + p1) * 0.5
        bpy.ops.mesh.primitive_cylinder_add(vertices=8, radius=radius, depth=length, location=mid)
        cyl = bpy.context.active_object
        cyl.rotation_mode = "QUATERNION"
        cyl.rotation_quaternion = Vector((0.0, 0.0, 1.0)).rotation_difference(dv.normalized())
        cyl.data.materials.append(mat)
        qa_objs.append(cyl)

    # Plot SpringBone chains & joints
    for sp in spring_data["springs"]:
        pts = [Vector(p) for p in sp["points_world"]]
        for i in range(len(pts)):
            add_sphere(pts[i], 0.012 if i < len(pts) - 1 else 0.015, mat_orange)
            if i + 1 < len(pts):
                add_stick(pts[i], pts[i + 1], 0.006, mat_cyan)

    # Plot VRM colliders from actual evaluated world matrices
    for col in arm.data.vrm_addon_extension.spring_bone1.colliders:
        b = arm.data.bones.get(col.node.bone_name)
        if b is None:
            continue
        bw = arm.matrix_world @ b.matrix_local
        if col.shape_type == "Sphere":
            wp = bw @ Vector(col.shape.sphere.offset)
            add_sphere(wp, col.shape.sphere.radius, mat_green)
        elif col.shape_type == "Capsule":
            p0 = bw @ Vector(col.shape.capsule.offset)
            p1 = bw @ Vector(col.shape.capsule.tail)
            r = col.shape.capsule.radius
            add_sphere(p0, r, mat_green)
            add_sphere(p1, r, mat_green)
            add_stick(p0, p1, r, mat_green)

    # Setup lighting & world white background (by node.type!)
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_EEVEE"
    if scene.world is None:
        scene.world = bpy.data.worlds.new("QAWorld")
    scene.world.use_nodes = True
    bg = next((n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg is not None:
        bg.inputs["Color"].default_value = (0.95, 0.96, 0.98, 1.0)
        bg.inputs["Strength"].default_value = 1.0

    # Render 4 orthographic/perspective views and stitch into 2x2 grid
    tmp_dir = os.path.dirname(os.path.abspath(out_png))
    os.makedirs(tmp_dir, exist_ok=True)
    cam_data = bpy.data.cameras.new("_QACam")
    cam_data.lens = 50.0
    cam = bpy.data.objects.new("_QACam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam
    scene.render.resolution_x = 700
    scene.render.resolution_y = 900
    scene.render.image_settings.file_format = "PNG"

    target = Vector((0.0, 0.0, 0.78))
    views = [
        ("front", Vector((0.0, -2.55, 0.80))),
        ("back",  Vector((0.0,  2.55, 0.80))),
        ("left",  Vector((2.55, 0.0,  0.80))),
        ("iso",   Vector((-1.95, -1.85, 1.15))),
    ]
    view_paths = []
    for label, eye in views:
        cam.location = eye
        direction = (target - eye).normalized()
        cam.rotation_mode = "QUATERNION"
        cam.rotation_quaternion = direction.to_track_quat("-Z", "Y")
        p = os.path.join(tmp_dir, f"_tmp_sb_{label}.png")
        scene.render.filepath = p
        bpy.ops.render.render(write_still=True)
        view_paths.append(p)

    # Stitch with Blender bpy.data.images (no external PIL dependency required)
    imgs = [bpy.data.images.load(p) for p in view_paths]
    w, h = imgs[0].size
    canvas = bpy.data.images.new("_QA_Sheet", width=w * 2, height=h * 2, alpha=False)
    out_px = [1.0] * (w * 2 * h * 2 * 4)
    offsets = [(0, h), (w, h), (0, 0), (w, 0)]  # top-left, top-right, bottom-left, bottom-right
    for img, (ox, oy) in zip(imgs, offsets):
        px = list(img.pixels)
        for row in range(h):
            src_start = row * w * 4
            dst_start = ((oy + row) * (w * 2) + ox) * 4
            out_px[dst_start : dst_start + w * 4] = px[src_start : src_start + w * 4]
    canvas.pixels = out_px
    canvas.filepath_raw = out_png
    canvas.file_format = "PNG"
    canvas.save()

    # Clean up temporary QA objects & restore materials (no file mutation)
    for img in imgs:
        bpy.data.images.remove(img)
    bpy.data.images.remove(canvas)
    for p in view_paths:
        if os.path.exists(p):
            os.remove(p)
    bpy.data.objects.remove(cam, do_unlink=True)
    bpy.data.cameras.remove(cam_data)
    for qo in qa_objs:
        mesh_data = qo.data
        bpy.data.objects.remove(qo, do_unlink=True)
        bpy.data.meshes.remove(mesh_data)
    for obj_name, mats in orig_mats.items():
        obj = bpy.data.objects.get(obj_name)
        if obj is not None:
            obj.data.materials.clear()
            for m in mats:
                obj.data.materials.append(m)
    for m in (ghost_mat, mat_cyan, mat_orange, mat_green):
        bpy.data.materials.remove(m)


def main() -> None:
    args = _parse_args(sys.argv)
    bpy.ops.wm.open_mainfile(filepath=os.path.abspath(args.blend))

    arm = bpy.data.objects.get("AvatarArmature")
    if arm is None or arm.type != "ARMATURE":
        raise RuntimeError("AvatarArmature not found in input blend")

    groups = _collect_group_meshes(arm)
    _clear_old_spring_setup(arm)
    chain_specs = _build_chain_specs(arm, groups)
    created_bones = _add_spring_bones_to_armature(arm, chain_specs)

    weight_stats = {}
    for pg in ("swing_hair", "swing_skirt", "swing_tail", "swing_ribbons"):
        if pg in groups and chain_specs.get(pg):
            weight_stats[pg] = _skin_physics_group(
                arm, pg, groups[pg], chain_specs[pg], created_bones[pg]
            )
    if chain_specs.get("swing_wings"):
        weight_stats["swing_wings"] = _skin_wings(
            groups["swing_wings"], chain_specs["swing_wings"], created_bones["swing_wings"]
        )
    if chain_specs.get("swing_sleeves"):
        weight_stats["swing_sleeves"] = _blend_sleeve_spring_weights(
            arm, chain_specs["swing_sleeves"], created_bones["swing_sleeves"]
        )

    spring_data = _setup_colliders_and_springs(arm, groups, chain_specs, created_bones)
    _set_preview_metadata(arm, args.vrm_name, args.vrm_version, args.vrm_author)

    # A failed export or reference check must leave the previous preview and scene intact.
    out_vrm = os.path.abspath(args.out_vrm)
    os.makedirs(os.path.dirname(out_vrm), exist_ok=True)
    with tempfile.TemporaryDirectory(dir=os.path.dirname(out_vrm)) as tmp:
        candidate = os.path.join(tmp, "preview.vrm")
        res = bpy.ops.export_scene.vrm(
            filepath=candidate,
            export_invisibles=False,
            export_only_selections=False,
            armature_object_name=arm.name,
            ignore_warning=True,
        )
        if "FINISHED" not in res:
            raise RuntimeError(f"VRM export failed: {res}")
        vrm_check = _inspect_vrm_binary(candidate, spring_data)
        vrm_check["vrm_path"] = out_vrm
        os.makedirs(os.path.dirname(os.path.abspath(args.out_blend)), exist_ok=True)
        bpy.ops.wm.save_as_mainfile(filepath=os.path.abspath(args.out_blend))
        os.replace(candidate, out_vrm)

    # Save work/springs.json
    springs_json_payload = {
        "armature": arm.name,
        "bone_count_total": len(arm.data.bones),
        "weight_stats": weight_stats,
        **spring_data,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out_springs_json)), exist_ok=True)
    with open(args.out_springs_json, "w", encoding="utf-8") as f:
        json.dump(springs_json_payload, f, indent=2, ensure_ascii=False)

    os.makedirs(os.path.dirname(os.path.abspath(args.out_vrm_check_json)), exist_ok=True)
    with open(args.out_vrm_check_json, "w", encoding="utf-8") as f:
        json.dump(vrm_check, f, indent=2, ensure_ascii=False)

    # 4-view visual QA render of SpringBones + Colliders
    _render_springbone_qa(arm, spring_data, os.path.abspath(args.out_qa_image))
    print(
        f"DONE springs={vrm_check['spring_count']} colliders={vrm_check['collider_count']} "
        f"humanoid_bones={vrm_check['humanoid_bone_count']} mtoon_mats={vrm_check['mtoon_material_count']}"
    )


if __name__ == "__main__":
    main()
