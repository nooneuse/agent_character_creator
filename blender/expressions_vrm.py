# SPDX-License-Identifier: GPL-3.0-or-later
"""Author 13 VRM 1.0 facial expressions (Shape Keys + VRMC_vrm expression binds) and render QA grid.

Stage 6 pipeline step:
  1. Open rigged & SpringBone-ready Blend (`work/character_vrm_ready.blend`) without disturbing
     bones (140), SpringBones (20), colliders (9), or MToon materials (327).
  2. Semantically classify all `head` sub-meshes (skin shell, left/right brows, upper lashes/creases,
     lower lashes, irises/highlights, inner oral cavity, tongue) from geometry bounds.
  3. Generate 13 continuous 3D-field Shape Keys (zero UV-seam cracking):
       - Eyes: blink, blinkLeft, blinkRight
       - Vowels: aa, ih, ou, ee, oh
       - Emotions: happy, relaxed, surprised, angry, sad
  4. Bind all 13 presets onto `vrm1.expressions.preset` (`override_blink = "block"` on `happy`/`relaxed`).
  5. Save updated `work/character_vrm_ready.blend`, export `exports/avatar_preview.vrm`,
     audit binary GLB JSON (`VRMC_vrm.expressions`), and render `stage6_qa/expressions_13_grid.png`.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import struct
import sys
from collections import defaultdict
import bmesh
from mathutils import Vector
import bpy

if __package__:
    from .qa_render import render_qa_frames
    from .vrm_gaze import bind_count, inspect_gaze
    from .face_geometry import audit_mouth, face_mesh, head_meshes
else:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from qa_render import render_qa_frames
    from vrm_gaze import bind_count, inspect_gaze
    from face_geometry import audit_mouth, face_mesh, head_meshes


# Map Shape Key name -> (VRM Blender Add-on preset attr, override_blink)
EXPRESSION_PRESETS: list[tuple[str, str, str]] = [
    ("blink", "blink", "none"),
    ("blinkLeft", "blink_left", "none"),
    ("blinkRight", "blink_right", "none"),
    ("aa", "aa", "none"),
    ("ih", "ih", "none"),
    ("ou", "ou", "none"),
    ("ee", "ee", "none"),
    ("oh", "oh", "none"),
    ("happy", "happy", "block"),
    ("relaxed", "relaxed", "block"),
    ("surprised", "surprised", "none"),
    ("angry", "angry", "none"),
    ("sad", "sad", "none"),
]
UPPER_EYELINER_SIDE = "acc_upper_eyeliner_side"
CLOSED_EYELINER_THICKNESS = 0.48


def _parse_args(argv: list[str]) -> argparse.Namespace:
    if "--" in argv:
        argv = argv[argv.index("--") + 1 :]
    else:
        argv = []
    parser = argparse.ArgumentParser(description="Author 13 VRM 1.0 facial expressions and QA sheet")
    parser.add_argument("--blend", required=True, help="Input/output work/character_vrm_ready.blend")
    parser.add_argument("--backup-blend", default="", help="Optional pre-expression backup path")
    parser.add_argument("--out-vrm", required=True, help="Output exports/avatar_preview.vrm")
    parser.add_argument("--out-vrm-check-json", required=True, help="Output VRM binary check JSON")
    parser.add_argument("--out-qa-image", required=True, help="Output 4x4 expressions QA grid PNG")
    parser.add_argument("--render-engine", choices=("auto", "eevee", "cycles"), default="auto")
    return parser.parse_args(argv)


def _clamp01(v: float) -> float:
    return max(0.0, min(1.0, v))


def _smoothstep(t: float) -> float:
    t = _clamp01(t)
    return t * t * (3.0 - 2.0 * t)


class FaceReviewRequired(RuntimeError):
    """The built-in template cannot reliably target this head."""


def _classify_head_meshes() -> dict[str, list[bpy.types.Object]]:
    """Classify all `head` meshes dynamically by world bounding boxes."""
    head_objs = sorted(head_meshes(), key=lambda o: o.name)
    skin_obj = face_mesh(head_objs)
    if skin_obj is None:
        raise FaceReviewRequired("无法唯一定位面部网格，请检查头部可见对象或交给 Agent 制作。")

    buckets: dict[str, list[bpy.types.Object]] = defaultdict(list)
    buckets["skin"].append(skin_obj)

    for obj in head_objs:
        if obj == skin_obj or "cap" in obj.name.lower():
            continue
        omw = obj.matrix_world
        pts = [omw @ v.co for v in obj.data.vertices]
        if not pts:
            continue
        xs = [p.x for p in pts]
        ys = [p.y for p in pts]
        zs = [p.z for p in pts]
        min_x, max_x = min(xs), max(xs)
        min_y, max_y = min(ys), max(ys)
        min_z, max_z = min(zs), max(zs)
        cx = 0.5 * (min_x + max_x)
        cz = 0.5 * (min_z + max_z)
        dx = max_x - min_x

        if min_y > -0.115:
            # Back-of-head detail
            continue

        # Eyebrows (highest facial strip, z >= 1.390)
        if min_z >= 1.390 and abs(cx) > 0.010:
            buckets["brow_l" if cx >= 0.0 else "brow_r"].append(obj)
            continue

        # Mouth interior pieces (centered around x=0, z < 1.338)
        if abs(cx) < 0.014 and max_z < 1.338:
            if max_y >= -0.095:
                buckets["tongue"].append(obj)
            elif cz >= 1.321:
                buckets["mouth_upper"].append(obj)
            else:
                buckets["mouth_lower"].append(obj)
            continue

        # Eye region pieces (x offset from nose, z in [1.344, 1.388])
        if 0.015 <= abs(cx) <= 0.065 and 1.344 <= min_z and max_z <= 1.388:
            side = "l" if cx >= 0.0 else "r"
            if min_z >= 1.370 and len(obj.data.vertices) < 200:
                buckets[f"eyelid_crease_{side}"].append(obj)
            elif min_z >= 1.353 and max_z >= 1.378 and dx >= 0.032:
                buckets[f"upper_lash_{side}"].append(obj)
            elif max_z <= 1.354 and min_z <= 1.351 and dx >= 0.012:
                buckets[f"lower_lash_{side}"].append(obj)
            else:
                buckets[f"eye_{side}"].append(obj)

    if any(not buckets[f"upper_lash_{side}"] for side in ("l", "r")):
        _classify_scaled_eye_meshes(head_objs, skin_obj, buckets)
    return dict(buckets)


def _classify_scaled_eye_meshes(head_objs, skin_obj, buckets) -> None:
    """Recover upper-liner roles when the nominal eye bands miss a scaled face."""
    if __package__:
        from .fix_eye_sclera import _detect_irises
    else:
        from fix_eye_sclera import _detect_irises

    def bounds(obj):
        points = [obj.matrix_world @ v.co for v in obj.data.vertices]
        return (
            Vector(tuple(min(p[i] for p in points) for i in range(3))),
            Vector(tuple(max(p[i] for p in points) for i in range(3))),
        )

    irises = _detect_irises([obj for obj in head_objs if not obj.hide_render])
    for side, side_name, sign in (("l", "left", 1), ("r", "right", -1)):
        if buckets[f"upper_lash_{side}"]:
            continue
        iris = irises.get(side_name)
        if iris is None:
            continue
        lo, hi = bounds(iris)
        width, height = hi.x - lo.x, hi.z - lo.z
        candidates = []
        for obj in head_objs:
            if obj in (skin_obj, iris) or not obj.data.polygons or obj.hide_render:
                continue
            low, high = bounds(obj)
            if (
                sign * (low.x + high.x) > 0
                and low.x <= lo.x and high.x >= hi.x
                and 1.30 * width <= high.x - low.x <= 3.25 * width
                and low.z < hi.z - 0.12 * height <= high.z <= hi.z + 0.38 * height
                and low.z >= lo.z - 0.50 * height
                and low.y <= lo.y + 0.10 * height
            ):
                candidates.append((high.x - low.x, obj.name, obj))
        if not candidates:
            continue
        liner = max(candidates)[2]
        for group in buckets.values():
            group[:] = [obj for obj in group if obj not in (liner, iris)]
        buckets[f"upper_lash_{side}"] = [liner]
        buckets[f"eye_{side}"].insert(0, iris)
        existing_brows = buckets[f"brow_{side}"]
        verified_brows = [obj for obj in existing_brows if bounds(obj)[0].z > hi.z + 0.14 * height]
        if verified_brows:
            buckets[f"brow_{side}"] = verified_brows


def _clear_mtoon_aux_textures(mat: bpy.types.Material) -> bool:
    """Clear normal/emissive/matcap/rim/outline/uv-anim texture references on textureless MToon1 materials."""
    ext = getattr(mat, "vrm_addon_extension", None)
    m1 = getattr(ext, "mtoon1", None) if ext else None
    if m1 is None:
        return False
    cleared = False
    for holder in (m1.normal_texture, m1.emissive_texture):
        idx = getattr(holder, "index", None)
        if idx is not None and getattr(idx, "source", None) is not None:
            idx.source = None
            cleared = True
    v = m1.extensions.vrmc_materials_mtoon
    for attr in (
        "matcap_texture",
        "rim_multiply_texture",
        "outline_width_multiply_texture",
        "uv_animation_mask_texture",
    ):
        holder = getattr(v, attr, None)
        idx = getattr(holder, "index", None) if holder is not None else None
        if idx is not None and getattr(idx, "source", None) is not None:
            idx.source = None
            cleared = True
    return cleared


def _configure_clean_mtoon_mat(
    mat: bpy.types.Material,
    base_rgba: tuple[float, float, float, float],
    shade_rgb: tuple[float, float, float],
    toony: float = 0.50,
) -> None:
    """Configure a clean textureless luminous anime MToon1 material."""
    mat.use_nodes = True
    ext = getattr(mat, "vrm_addon_extension", None)
    m1 = getattr(ext, "mtoon1", None) if ext else None
    if m1 is None:
        return
    m1.enabled = True
    m1.alpha_mode = "OPAQUE"
    m1.double_sided = True
    m1.pbr_metallic_roughness.base_color_factor = base_rgba
    m1.pbr_metallic_roughness.base_color_texture.index.source = None
    v = m1.extensions.vrmc_materials_mtoon
    v.shade_color_factor = shade_rgb
    v.shade_multiply_texture.index.source = None
    _clear_mtoon_aux_textures(mat)
    v.shading_toony_factor = toony
    v.shading_shift_factor = -0.35
    v.gi_equalization_factor = 0.95
    v.outline_width_mode = "none"
    v.parametric_rim_color_factor = (0.0, 0.0, 0.0)


def sanitize_vrm_materials_and_uvs() -> dict[str, list[str]]:
    """Ensure textureless MToon materials carry no normalTexture and every mesh has valid TEXCOORD_0 UVs."""
    cleared_normal_materials: list[str] = []
    added_uv_meshes: list[str] = []

    for mat in bpy.data.materials:
        ext = getattr(mat, "vrm_addon_extension", None)
        m1 = getattr(ext, "mtoon1", None) if ext else None
        if m1 is None or not getattr(m1, "enabled", False):
            continue
        base_idx = getattr(m1.pbr_metallic_roughness.base_color_texture, "index", None)
        base_src = getattr(base_idx, "source", None) if base_idx is not None else None
        if base_src is None:
            if _clear_mtoon_aux_textures(mat):
                cleared_normal_materials.append(mat.name)

    for obj in sorted([o for o in bpy.data.objects if o.type == "MESH"], key=lambda o: o.name):
        mesh = obj.data
        if len(mesh.uv_layers) > 0:
            continue
        uv_layer = mesh.uv_layers.new(name="UVMap")
        verts = mesh.vertices
        if len(verts) > 0:
            xs = [v.co.x for v in verts]
            zs = [v.co.z for v in verts]
            min_x, max_x = min(xs), max(xs)
            min_z, max_z = min(zs), max(zs)
            span_x = max(max_x - min_x, 1e-6)
            span_z = max(max_z - min_z, 1e-6)
            for loop in mesh.loops:
                co = verts[loop.vertex_index].co
                u = (co.x - min_x) / span_x
                v = (co.z - min_z) / span_z
                uv_layer.data[loop.index].uv = (u, v)
        mesh.update()
        added_uv_meshes.append(obj.name)

    if cleared_normal_materials or added_uv_meshes:
        print(
            f"Sanitized VRM materials/UVs: cleared_normal_materials={cleared_normal_materials}, "
            f"added_uv_meshes={added_uv_meshes}"
        )
    return {
        "cleared_normal_materials": cleared_normal_materials,
        "added_uv_meshes": added_uv_meshes,
    }


def audit_vrm_gltf_uv_normals(gltf: dict) -> tuple[int, int]:
    """Return (uv_normal_mismatch_count, missing_uv_primitive_count) for a parsed glTF JSON dict."""
    mats = gltf.get("materials", [])
    uv_normal_mismatch = 0
    missing_uv = 0
    for mesh in gltf.get("meshes", []):
        for prim in mesh.get("primitives", []):
            attrs = prim.get("attributes", {})
            has_uv = "TEXCOORD_0" in attrs
            if not has_uv:
                missing_uv += 1
            mat_idx = prim.get("material")
            mat = mats[mat_idx] if isinstance(mat_idx, int) and 0 <= mat_idx < len(mats) else {}
            if not has_uv and "normalTexture" in mat:
                uv_normal_mismatch += 1
    return uv_normal_mismatch, missing_uv


def _tint_inner_mouth_materials(buckets: dict[str, list[bpy.types.Object]]) -> None:
    """Replace dark/noisy mouth textures with clean luminous anime MToon materials."""
    targets = [
        (buckets.get("mouth_upper", []) + buckets.get("mouth_lower", []), (0.70, 0.26, 0.31, 1.0), (0.54, 0.18, 0.24), 0.50),
        (buckets.get("tongue", []), (0.96, 0.54, 0.60, 1.0), (0.82, 0.40, 0.48), 0.45),
    ]
    for objs, base_rgba, shade_rgb, toony in targets:
        for obj in objs:
            for slot in obj.material_slots:
                if slot.material is not None:
                    _configure_clean_mtoon_mat(slot.material, base_rgba, shade_rgb, toony)

    skin_objs = buckets.get("skin", [])
    if not skin_objs:
        return
    skin = skin_objs[0]
    if not skin.data.materials:
        return
    base_skin_mat = skin.data.materials[0]
    cavity_mat = bpy.data.materials.get("mouth_cavity_mtoon")
    if cavity_mat is None:
        cavity_mat = base_skin_mat.copy()
        cavity_mat.name = "mouth_cavity_mtoon"
    _configure_clean_mtoon_mat(cavity_mat, (0.68, 0.25, 0.30, 1.0), (0.52, 0.17, 0.23), toony=0.50)

    slot_idx = next((i for i, m in enumerate(skin.data.materials) if m == cavity_mat), -1)
    if slot_idx < 0:
        skin.data.materials.append(cavity_mat)
        slot_idx = len(skin.data.materials) - 1

    omw = skin.matrix_world
    rot = omw.to_3x3()
    assigned = 0
    for poly in skin.data.polygons:
        pts = [omw @ skin.data.vertices[vi].co for vi in poly.vertices]
        n = len(pts)
        cx = sum(p.x for p in pts) / n
        cy = sum(p.y for p in pts) / n
        cz = sum(p.z for p in pts) / n
        nw = (rot @ poly.normal).normalized()
        if (
            abs(cx) < 0.0155
            and 1.3075 < cz < 1.3345
            and (
                (-0.123 < cy < -0.090 and (nw.y > -0.30 or cy > -0.112))
                or (-0.1315 < cy <= -0.123 and nw.y > 0.35)
            )
        ):
            poly.material_index = slot_idx
            assigned += 1
    print(f"Assigned mouth_cavity_mtoon to {assigned} inner mouth faces on {skin.name}")


def _solve_laplace_field(
    keys: set[tuple[int, int, int]],
    adj: dict[tuple[int, int, int], set[tuple[int, int, int]]],
    pins: dict[tuple[int, int, int], float],
    iters: int = 120,
) -> dict[tuple[int, int, int], float]:
    """Solve harmonic scalar field over spatial-welded vertex graph."""
    vals = {k: pins.get(k, 0.0) for k in keys}
    free_keys = [k for k in keys if k not in pins]
    for _ in range(iters):
        for k in free_keys:
            nbs = [nb for nb in adj.get(k, ()) if nb in vals]
            if nbs:
                vals[k] = sum(vals[nb] for nb in nbs) / len(nbs)
    return vals


def _build_skin_topological_fields(skin_obj: bpy.types.Object, eye_defs: dict) -> dict:
    """Build topological upper/lower lip & eyelid signed fields plus smooth analytic eye rim curves."""
    omw = skin_obj.matrix_world
    bm = bmesh.new()
    bm.from_mesh(skin_obj.data)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()

    key_of: dict[int, tuple[int, int, int]] = {}
    pos_of: dict[tuple[int, int, int], Vector] = {}
    adj: dict[tuple[int, int, int], set[tuple[int, int, int]]] = defaultdict(set)

    for v in bm.verts:
        p = omw @ v.co
        k = (round(p.x * 20000), round(p.y * 20000), round(p.z * 20000))
        key_of[v.index] = k
        if k not in pos_of:
            pos_of[k] = p
    for e in bm.edges:
        k1 = key_of[e.verts[0].index]
        k2 = key_of[e.verts[1].index]
        if k1 != k2:
            adj[k1].add(k2)
            adj[k2].add(k1)
    bm.free()

    # 1. Mouth topological lip field (-1 lower lip/cavity .. +1 upper lip/cavity) — UNCHANGED
    mouth_keys = {
        k for k, p in pos_of.items()
        if p.y < -0.095 and abs(p.x) < 0.036 and 1.300 <= p.z <= 1.335
    }
    mouth_pins: dict[tuple[int, int, int], float] = {}
    for k in mouth_keys:
        p = pos_of[k]
        if abs(p.x) >= 0.0165 and 1.3170 <= p.z <= 1.3210:
            mouth_pins[k] = 0.0
        elif p.z >= 1.3212 or (p.y < -0.1355 and p.z >= 1.3198):
            mouth_pins[k] = 1.0
        elif p.z <= 1.3168 or (p.y < -0.1325 and p.z <= 1.3182):
            mouth_pins[k] = -1.0
    mouth_k_vals = _solve_laplace_field(mouth_keys, adj, mouth_pins, iters=120)
    mouth_lip_sign = {
        vi: mouth_k_vals[k]
        for vi, k in key_of.items()
        if k in mouth_k_vals
    }

    # 2. Per-eye eyelid topological fields pinned from smooth iris-centered curves
    eye_lid_sign: dict[str, dict[int, float]] = {}
    for side in ("l", "r"):
        sgn = 1.0 if side == "l" else -1.0
        u_fn = eye_defs[side]["upper_rim_fn"]
        l_fn = eye_defs[side]["lower_rim_fn"]
        e_keys = {
            k for k, p in pos_of.items()
            if p.y < -0.095 and 0.002 <= sgn * p.x <= 0.075 and 1.320 <= p.z <= 1.408
        }
        e_pins: dict[tuple[int, int, int], float] = {}
        for k in e_keys:
            p = pos_of[k]
            mid_z = 0.5 * (u_fn(p.x) + l_fn(p.x))
            if p.z >= mid_z + 0.0020:
                e_pins[k] = 1.0
            elif p.z <= mid_z - 0.0020:
                e_pins[k] = -1.0
        e_vals = _solve_laplace_field(e_keys, adj, e_pins, iters=80)
        eye_lid_sign[side] = {
            vi: e_vals[k]
            for vi, k in key_of.items()
            if k in e_vals
        }

    return {
        "mouth_lip_sign": mouth_lip_sign,
        "eye_lid_sign": eye_lid_sign,
    }


def _make_parabolic_eye_fns(eye_cx: float, eye_hw: float, eye_top_z: float, eye_bot_z: float):
    """Build smooth analytic upper and lower rim curves centered on iris."""
    def u_rim(x: float) -> float:
        d = ((x - eye_cx) / eye_hw) ** 2
        return eye_top_z - 0.0055 * min(1.35, d)

    def l_rim(x: float) -> float:
        d = ((x - eye_cx) / eye_hw) ** 2
        return eye_bot_z - 0.0015 + 0.0040 * min(1.35, d)

    return u_rim, l_rim


def _measure_face_landmarks(buckets: dict[str, list[bpy.types.Object]]) -> dict:
    """Measure dynamic 3D landmarks for eyes, brows, and topological skin fields."""
    def bbox_of(objs: list[bpy.types.Object]) -> tuple[Vector, Vector, Vector]:
        pts = [o.matrix_world @ v.co for o in objs for v in o.data.vertices]
        bmin = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
        bmax = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
        return bmin, bmax, 0.5 * (bmin + bmax)

    landmarks: dict = {}
    eye_defs: dict = {}
    for side in ("l", "r"):
        if not all(buckets.get(f"{role}_{side}") for role in ("upper_lash", "eye", "brow")):
            raise FaceReviewRequired(
                f"无法单独识别{'左' if side == 'l' else '右'}侧上眼线、虹膜和眉毛。"
                "请用 fix_eye_sclera.py --inspect-only 检查合并网格，或交给 Agent 制作。"
            )
        ey_min, ey_max, ey_c = bbox_of(buckets[f"eye_{side}"])
        br_min, br_max, br_c = bbox_of(buckets[f"brow_{side}"])

        eye_cx = 0.5 * (ey_min.x + ey_max.x)
        eye_hw = max(0.018, 0.5 * (ey_max.x - ey_min.x) * 1.45)
        eye_top_z = ey_max.z
        eye_bot_z = ey_min.z
        eye_mid_z = 0.5 * (eye_top_z + eye_bot_z)

        u_fn, l_fn = _make_parabolic_eye_fns(eye_cx, eye_hw, eye_top_z, eye_bot_z)
        eye_defs[side] = {"upper_rim_fn": u_fn, "lower_rim_fn": l_fn}

        landmarks[f"eye_{side}"] = {
            "cx": eye_cx,
            "cy": ey_c.y,
            "half_w": eye_hw,
            "top_z": eye_top_z,
            "bot_z": eye_bot_z,
            "mid_z": eye_mid_z,
            "brow_cx": br_c.x,
            "brow_half_w": max(0.015, 0.5 * (br_max.x - br_min.x)),
            "brow_min_z": br_min.z,
            "upper_rim_fn": u_fn,
            "lower_rim_fn": l_fn,
        }

    skin = buckets["skin"][0]
    landmarks["skin_fields"] = _build_skin_topological_fields(skin, eye_defs)

    landmarks["mouth"] = {
        "cx": 0.0,
        "cy": -0.136,
        "z_split": 1.31945,
        "half_w": 0.0175,
    }
    return landmarks


def _eye_blink_displacement(
    p: Vector,
    role: str,
    side: str,
    lm: dict,
    mode: str,
    v_idx: int = -1,
) -> Vector:
    """Compute synced 3D displacement for eyes/lashes/creases/brows without lid-lash detachment."""
    info = lm[f"eye_{side}"]
    cx = info["cx"]
    hw = info["half_w"]
    top_z = info["top_z"]
    u_rim = info["upper_rim_fn"](p.x)
    l_rim = info["lower_rim_fn"](p.x)
    mid_rim = 0.5 * (u_rim + l_rim)
    lash_mid_z = u_rim - 0.0020
    sgn = 1.0 if side == "l" else -1.0  # +1 left, -1 right; inward toward nose is p.x * sgn smaller

    dx_n = (p.x - cx) / hw  # -1..+1 across eye width
    u_x = _smoothstep(1.0 - min(1.0, (abs(dx_n) / 1.25) ** 2))
    u_x_eye = 1.0 - _smoothstep((abs(dx_n) - 0.95) / 0.65)
    inward = -dx_n * sgn  # +1 near inner corner (nose), -1 near outer corner
    brow_floor = info["brow_min_z"] - 0.001

    if mode in ("blink", "happy", "relaxed"):
        center_l = info["lower_rim_fn"](cx)
        closed_rim = center_l + 0.70 * (l_rim - center_l)
        if mode == "blink":
            seam_z = closed_rim + 0.0025 - 0.0015 * (1.0 - min(1.0, dx_n * dx_n))
            lash_dy = -0.0020
            crease_dy = 0.0065
            lower_lash_dy = 0.0090
            lower_skin_reach = 0.011
            brow_dz = 0.0
        elif mode == "happy":
            raw_arch = mid_rim + 0.0005 - 0.0052 * min(1.25, dx_n * dx_n)
            seam_z = max(l_rim + 0.0020, min(u_rim - 0.0030, raw_arch))
            lash_dy = -0.0024
            crease_dy = 0.0075
            lower_lash_dy = 0.0120
            lower_skin_reach = 0.024
            brow_dz = 0.0014
        else:  # relaxed
            raw_arch = closed_rim + 0.0035 + 0.0015 * min(1.25, dx_n * dx_n)
            seam_z = max(l_rim + 0.0020, min(u_rim - 0.0025, raw_arch))
            lash_dy = -0.0020
            crease_dy = 0.0070
            lower_lash_dy = 0.0100
            lower_skin_reach = 0.013
            brow_dz = -0.0015

        if role == "upper_lash":
            # Translate the original liner to the rim and compress its local thickness.
            # Keeping X and the UVs preserves the original taper and wing silhouette.
            base_dz = seam_z - lash_mid_z
            local_z = p.z - lash_mid_z
            return Vector((0.0, lash_dy, base_dz + (CLOSED_EYELINER_THICKNESS - 1.0) * local_z))
        if role == "eyelid_crease":
            return Vector((0.0, crease_dy, 0.78 * (seam_z - u_rim)))
        if role == "lower_lash":
            return Vector((0.0, lower_lash_dy, (seam_z - p.z) * 0.90))
        if role == "eye":
            # The iris contracts along the closing lid. A rigid recess alone
            # can hide the eye early or leave its upper edge above the lid.
            z_target = seam_z + (p.z - mid_rim) * 0.12
            return Vector((0.0, 0.0030, z_target - p.z))
        if role == "brow":
            return Vector((0.0, 0.0, brow_dz))
        if role == "skin":
            s_eye = lm["skin_fields"]["eye_lid_sign"][side].get(v_idx, 0.0)
            if p.y < -0.102 and abs(dx_n) < 1.65 and (l_rim - lower_skin_reach) <= p.z <= brow_floor:
                disp = Vector((0.0, 0.0, 0.0))
                if s_eye > 0.0:
                    fade_top = _smoothstep((brow_floor - p.z) / max(0.009, brow_floor - u_rim))
                    w_up = u_x_eye * fade_top * _clamp01(s_eye)
                    upper_target = seam_z - 0.0010
                    target_dz = upper_target - p.z if p.z <= u_rim else upper_target - u_rim
                    disp += Vector((0.0, 0.0005 * w_up, target_dz * w_up))
                if s_eye < 0.0:
                    fade_bot = _smoothstep((p.z - (l_rim - lower_skin_reach)) / lower_skin_reach)
                    w_dn = u_x_eye * fade_bot * _clamp01(-s_eye)
                    lower_target = seam_z + 0.0010
                    target_dz = lower_target - p.z if p.z >= l_rim else lower_target - l_rim
                    disp += Vector((0.0, 0.0004 * w_dn, target_dz * w_dn))
                return disp
        return Vector((0.0, 0.0, 0.0))

    if mode == "surprised":
        if role == "upper_lash":
            return Vector((0.0, 0.0, 0.0040 * (0.4 + 0.6 * u_x)))
        if role == "eyelid_crease":
            return Vector((0.0, 0.0, 0.0034 * (0.4 + 0.6 * u_x)))
        if role == "lower_lash":
            return Vector((0.0, 0.0, -0.0014 * u_x))
        if role == "eye":
            return Vector(((cx - p.x) * 0.10, 0.0, (mid_rim - p.z) * 0.10))
        if role == "brow":
            return Vector((0.0, 0.0, 0.0055))
        if role == "skin":
            if p.y < -0.102 and abs(dx_n) < 1.35 and (mid_rim - 0.005) <= p.z <= (top_z + 0.012):
                fade = _smoothstep((top_z + 0.012 - p.z) / 0.014) * _smoothstep((p.z - (mid_rim - 0.005)) / 0.008)
                return Vector((0.0, 0.0, 0.0036 * u_x * fade))
        return Vector((0.0, 0.0, 0.0))

    if mode == "angry":
        dz_furrow = -0.0038 * max(0.0, 0.5 + 0.75 * inward)
        if role == "brow":
            dz = -0.0068 * max(0.0, inward) + 0.0040 * max(0.0, -inward) - 0.0025
            return Vector((-0.0020 * sgn, -0.0008, dz))
        if role == "upper_lash":
            return Vector((0.0, -0.0006, dz_furrow * u_x))
        if role == "eyelid_crease":
            return Vector((0.0, -0.0004, 0.85 * dz_furrow * u_x))
        if role == "skin":
            if p.y < -0.102 and abs(dx_n) < 1.35 and mid_rim <= p.z <= (top_z + 0.011):
                fade = _smoothstep((top_z + 0.011 - p.z) / 0.012) * _smoothstep((p.z - mid_rim) / 0.008)
                dz = -0.0032 * max(0.0, 0.5 + 0.75 * inward)
                return Vector((0.0, 0.0, dz * u_x * fade))
        return Vector((0.0, 0.0, 0.0))

    if mode == "sad":
        dz_droop = 0.0016 * max(0.0, inward) - 0.0034 * max(0.0, -inward)
        if role == "brow":
            dz = 0.0042 * max(0.0, inward) - 0.0055 * max(0.0, -inward) - 0.0020
            return Vector((-0.0014 * sgn, 0.0, dz))
        if role == "upper_lash":
            return Vector((0.0, 0.0, dz_droop * u_x))
        if role == "eyelid_crease":
            return Vector((0.0, 0.0, 0.85 * dz_droop * u_x))
        if role == "skin":
            if p.y < -0.102 and abs(dx_n) < 1.35 and mid_rim <= p.z <= (top_z + 0.011):
                fade = _smoothstep((top_z + 0.011 - p.z) / 0.012) * _smoothstep((p.z - mid_rim) / 0.008)
                dz = 0.0014 * max(0.0, inward) - 0.0028 * max(0.0, -inward)
                return Vector((0.0, 0.0, dz * u_x * fade))
        return Vector((0.0, 0.0, 0.0))

    return Vector((0.0, 0.0, 0.0))


def _mouth_arch(x_abs: float, radius: float, power: float) -> float:
    """Cosine-arch falloff matched to true mouth width for round anime lip curves."""
    return math.cos(0.5 * math.pi * min(1.0, x_abs / radius)) ** power


def _mouth_displacement(
    p: Vector,
    role: str,
    lm: dict,
    up_dz: float = 0.0,
    dn_dz: float = 0.0,
    corner_dz: float = 0.0,
    width_mul: float = 1.0,
    pucker_dy: float = 0.0,
    v_idx: int = -1,
    up_r: float = 0.0130,
    up_p: float = 1.15,
    dn_r: float = 0.0115,
    dn_p: float = 1.35,
) -> Vector:
    """Compute smooth topological lip displacement revealing the 3D oral cavity with zero stretched strips."""
    m = lm["mouth"]
    z0 = m["z_split"]

    if role == "mouth_upper":
        return Vector((p.x * (width_mul - 1.0) * 0.35, 0.0020 + pucker_dy * 0.3, up_dz * 0.40))
    if role == "mouth_lower":
        return Vector((p.x * (width_mul - 1.0) * 0.35, 0.0020 + pucker_dy * 0.3, dn_dz * 0.65))
    if role == "tongue":
        return Vector((0.0, 0.0010, dn_dz * 0.55))
    if role != "skin":
        return Vector((0.0, 0.0, 0.0))

    if p.y > -0.095 or abs(p.x) > 0.044 or p.z > 1.335 or p.z < 1.286:
        return Vector((0.0, 0.0, 0.0))

    x_abs = abs(p.x)
    s_lip = lm["skin_fields"]["mouth_lip_sign"].get(v_idx, 0.0)
    u_up = _smoothstep(s_lip)
    u_dn = _smoothstep(-s_lip)

    chin_mix = _smoothstep((z0 - p.z) / 0.014)
    eff_dn_r = dn_r + 0.009 * chin_mix
    open_up_x = _mouth_arch(x_abs, up_r, up_p)
    open_dn_x = _mouth_arch(x_abs, eff_dn_r, dn_p * (1.0 - 0.25 * chin_mix))
    fade_up = _smoothstep((1.334 - p.z) / (1.334 - z0))
    fade_dn = _smoothstep((p.z - 1.287) / (z0 - 1.287))
    dz_open = up_dz * u_up * open_up_x * fade_up + dn_dz * u_dn * open_dn_x * fade_dn

    mouth_z_bell = math.exp(-(((p.z - z0) / 0.011) ** 2))
    width_x_bell = math.exp(-((x_abs / 0.028) ** 2))
    dx = (width_mul - 1.0) * p.x * mouth_z_bell * width_x_bell
    dy = pucker_dy * math.exp(-((x_abs / 0.020) ** 2)) * mouth_z_bell

    corner_bell_x = _smoothstep((x_abs - 0.004) / 0.011) * math.exp(-(((x_abs - 0.014) / 0.014) ** 2))
    dz_corner = corner_dz * corner_bell_x * mouth_z_bell

    return Vector((dx, dy, dz_open + dz_corner))


def _compute_expression_disp(
    expr_name: str,
    p: Vector,
    role: str,
    side: str,
    lm: dict,
    v_idx: int = -1,
) -> Vector:
    """Dispatch displacement for each of the 13 VRM 1.0 expressions."""
    if expr_name == "blink":
        return _eye_blink_displacement(p, role, side, lm, "blink", v_idx) if side else Vector((0.0, 0.0, 0.0))
    if expr_name == "blinkLeft":
        return _eye_blink_displacement(p, role, "l", lm, "blink", v_idx) if (side == "l" or role == "skin") and p.x >= -0.003 else Vector((0.0, 0.0, 0.0))
    if expr_name == "blinkRight":
        return _eye_blink_displacement(p, role, "r", lm, "blink", v_idx) if (side == "r" or role == "skin") and p.x <= 0.003 else Vector((0.0, 0.0, 0.0))

    if expr_name == "aa":
        return _mouth_displacement(p, role, lm, up_dz=0.0034, dn_dz=-0.0135, width_mul=1.24, pucker_dy=0.0004, v_idx=v_idx, up_r=0.0135, up_p=1.10, dn_r=0.0112, dn_p=1.45)
    if expr_name == "ih":
        return _mouth_displacement(p, role, lm, up_dz=0.0018, dn_dz=-0.0044, corner_dz=0.0028, width_mul=1.52, v_idx=v_idx, up_r=0.0145, up_p=1.05, dn_r=0.0135, dn_p=1.15)
    if expr_name == "ou":
        return _mouth_displacement(p, role, lm, up_dz=0.0028, dn_dz=-0.0076, width_mul=0.62, pucker_dy=-0.0062, v_idx=v_idx, up_r=0.0102, up_p=1.45, dn_r=0.0102, dn_p=1.45)
    if expr_name == "ee":
        return _mouth_displacement(p, role, lm, up_dz=0.0024, dn_dz=-0.0070, corner_dz=0.0024, width_mul=1.40, v_idx=v_idx, up_r=0.0140, up_p=1.05, dn_r=0.0128, dn_p=1.20)
    if expr_name == "oh":
        return _mouth_displacement(p, role, lm, up_dz=0.0046, dn_dz=-0.0112, width_mul=0.74, pucker_dy=-0.0052, v_idx=v_idx, up_r=0.0108, up_p=1.40, dn_r=0.0108, dn_p=1.40)

    if expr_name == "happy":
        e_disp = _eye_blink_displacement(p, role, side, lm, "happy", v_idx) if side else Vector((0.0, 0.0, 0.0))
        m_disp = _mouth_displacement(p, role, lm, up_dz=0.0014, dn_dz=-0.0095, corner_dz=0.0060, width_mul=1.45, v_idx=v_idx, up_r=0.0140, up_p=1.05, dn_r=0.0122, dn_p=1.30)
        return e_disp + m_disp
    if expr_name == "relaxed":
        e_disp = _eye_blink_displacement(p, role, side, lm, "relaxed", v_idx) if side else Vector((0.0, 0.0, 0.0))
        m_disp = _mouth_displacement(p, role, lm, up_dz=0.0004, dn_dz=-0.0004, corner_dz=0.0036, width_mul=1.22, v_idx=v_idx)
        return e_disp + m_disp
    if expr_name == "surprised":
        e_disp = _eye_blink_displacement(p, role, side, lm, "surprised", v_idx) if side else Vector((0.0, 0.0, 0.0))
        m_disp = _mouth_displacement(p, role, lm, up_dz=0.0038, dn_dz=-0.0096, width_mul=0.76, pucker_dy=-0.0040, v_idx=v_idx, up_r=0.0108, up_p=1.40, dn_r=0.0108, dn_p=1.40)
        return e_disp + m_disp
    if expr_name == "angry":
        e_disp = _eye_blink_displacement(p, role, side, lm, "angry", v_idx) if side else Vector((0.0, 0.0, 0.0))
        m_disp = _mouth_displacement(p, role, lm, up_dz=0.0006, dn_dz=0.0006, corner_dz=-0.0026, width_mul=0.90, v_idx=v_idx)
        return e_disp + m_disp
    if expr_name == "sad":
        e_disp = _eye_blink_displacement(p, role, side, lm, "sad", v_idx) if side else Vector((0.0, 0.0, 0.0))
        m_disp = _mouth_displacement(p, role, lm, up_dz=0.0005, dn_dz=-0.0012, corner_dz=-0.0028, width_mul=0.92, v_idx=v_idx)
        return e_disp + m_disp

    return Vector((0.0, 0.0, 0.0))


def _clear_old_expressions(arm: bpy.types.Object, meshes: list[bpy.types.Object]) -> None:
    preset = arm.data.vrm_addon_extension.vrm1.expressions.preset
    for _, attr, _ in EXPRESSION_PRESETS:
        ep = getattr(preset, attr, None)
        if ep is not None:
            ep.morph_target_binds.clear()
            ep.override_blink = "none"

    target_names = {n for n, _, _ in EXPRESSION_PRESETS}
    for obj in meshes:
        if obj.data.shape_keys is None:
            continue
        for kb in list(obj.data.shape_keys.key_blocks):
            if kb.name in target_names:
                obj.shape_key_remove(kb)


def _author_shape_keys_and_bind(
    arm: bpy.types.Object,
    buckets: dict[str, list[bpy.types.Object]],
    lm: dict,
) -> dict[str, list[str]]:
    # Flatten participating meshes with semantic (role, fixed_side)
    role_entries: list[tuple[bpy.types.Object, str, str]] = []
    for bucket_name, objs in buckets.items():
        if bucket_name in ("brow_l", "brow_r"):
            role, side = "brow", bucket_name[-1]
        elif bucket_name in ("upper_lash_l", "upper_lash_r"):
            role, side = "upper_lash", bucket_name[-1]
        elif bucket_name in ("eyelid_crease_l", "eyelid_crease_r"):
            role, side = "eyelid_crease", bucket_name[-1]
        elif bucket_name in ("lower_lash_l", "lower_lash_r"):
            role, side = "lower_lash", bucket_name[-1]
        elif bucket_name in ("eye_l", "eye_r"):
            role, side = "eye", bucket_name[-1]
        else:
            role, side = bucket_name, ""
        for obj in objs:
            if role == "upper_lash":
                obj[UPPER_EYELINER_SIDE] = side
            role_entries.append((obj, role, side))

    all_objs = [o for o, _, _ in role_entries]
    _clear_old_expressions(arm, all_objs)

    # Ensure Basis shape key exists on every participating mesh
    for obj in all_objs:
        if obj.data.shape_keys is None:
            obj.shape_key_add(name="Basis", from_mix=False)

    expr_binds_summary: dict[str, list[str]] = defaultdict(list)
    preset = arm.data.vrm_addon_extension.vrm1.expressions.preset

    for sk_name, preset_attr, override_blink in EXPRESSION_PRESETS:
        ep = getattr(preset, preset_attr)
        ep.override_blink = override_blink

        for obj, role, side in role_entries:
            omw = obj.matrix_world
            inv_omw = omw.inverted()
            inv_rot = inv_omw.to_3x3()

            deltas: list[tuple[int, Vector]] = []
            max_disp = 0.0
            for v in obj.data.vertices:
                wp = omw @ v.co
                v_side = side or ("l" if wp.x >= 0.0 else "r")
                dw = _compute_expression_disp(sk_name, wp, role, v_side, lm, v.index)
                dlen = dw.length
                if dlen > 1e-6:
                    if dlen > max_disp:
                        max_disp = dlen
                    deltas.append((v.index, v.co + (inv_rot @ dw)))

            if max_disp < 1e-4:
                continue

            kb = obj.shape_key_add(name=sk_name, from_mix=False)
            kb.value = 0.0
            for idx, new_local in deltas:
                kb.data[idx].co = new_local

            bind = ep.morph_target_binds.add()
            bind.node.mesh_object_name = obj.name
            bind.index = sk_name
            bind.weight = 1.0
            expr_binds_summary[sk_name].append(obj.name)

    return dict(expr_binds_summary)


def _inspect_vrm_binary(vrm_path: str) -> dict:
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
    expr_preset = vrm_ext.get("expressions", {}).get("preset", {})
    expr_summary = {
        k: {
            "bind_count": bind_count(gltf, v),
            "override_blink": v.get("overrideBlink", "none"),
        }
        for k, v in expr_preset.items()
    }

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
    uv_normal_mismatch, missing_uv = audit_vrm_gltf_uv_normals(gltf)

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
        "expression_count": len(expr_summary),
        "bound_expression_count": sum(info["bind_count"] > 0 for info in expr_summary.values()),
        "base_expression_count": sum(
            expr_summary.get(key, {}).get("bind_count", 0) > 0 for key, _, _ in EXPRESSION_PRESETS
        ),
        "gaze": inspect_gaze(gltf),
        "expressions": expr_summary,
        "mesh_count": len(gltf.get("meshes", [])),
        "material_count": len(gltf.get("materials", [])),
        "mtoon_material_count": mtoon_mats,
        "uv_normal_mismatch_count": uv_normal_mismatch,
        "missing_uv_primitive_count": missing_uv,
        "spring_spec_version": sb_ext.get("specVersion"),
        "spring_count": len(springs_summary),
        "collider_count": len(colliders_summary),
        "collider_group_count": len(sb_ext.get("colliderGroups", [])),
        "springs": springs_summary,
        "colliders": colliders_summary,
    }


def _render_expressions_grid(buckets: dict[str, list[bpy.types.Object]], out_png: str, render_engine: str = "auto") -> None:
    """Render a 4x4 face close-up sheet (with hair visible!) across all 13 expressions."""
    skin = buckets["skin"][0]
    omw = skin.matrix_world
    pts = [omw @ v.co for v in skin.data.vertices]
    cx = 0.5 * (min(p.x for p in pts) + max(p.x for p in pts))
    cy = min(p.y for p in pts)
    cz = 0.5 * (min(p.z for p in pts) + max(p.z for p in pts))

    scene = bpy.context.scene
    if scene.world is None:
        scene.world = bpy.data.worlds.new("ExprQAWorld")
    scene.world.use_nodes = True
    bg = next((n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg:
        bg.inputs["Color"].default_value = (0.93, 0.94, 0.97, 1.0)
        bg.inputs["Strength"].default_value = 1.15

    cam_data = bpy.data.cameras.new("_ExprQACam")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = 0.30
    cam = bpy.data.objects.new("_ExprQACam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam

    target = Vector((cx, cy + 0.04, cz - 0.02))
    cam.location = Vector((cx, cy - 0.85, cz - 0.02))
    cam.rotation_euler = (target - cam.location).normalized().to_track_quat("-Z", "Y").to_euler()

    tw, th = 420, 420
    scene.render.resolution_x = tw
    scene.render.resolution_y = th
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"

    # 15 slots on 4x4 grid (row-major top-left -> bottom-right)
    panels: list[tuple[str, dict[str, float]]] = [
        ("neutral", {}),
        ("blink_half", {"blink": 0.5}),
        ("blink", {"blink": 1.0}),
        ("blinkLeft", {"blinkLeft": 1.0}),
        ("blinkRight", {"blinkRight": 1.0}),
        ("happy", {"happy": 1.0}),
        ("relaxed", {"relaxed": 1.0}),
        ("surprised", {"surprised": 1.0}),
        ("angry", {"angry": 1.0}),
        ("sad", {"sad": 1.0}),
        ("aa", {"aa": 1.0}),
        ("ih", {"ih": 1.0}),
        ("ou", {"ou": 1.0}),
        ("ee", {"ee": 1.0}),
        ("oh", {"oh": 1.0}),
        ("happy_talk", {"happy": 0.85, "aa": 0.45}),
    ]

    head_objs = [o for o in bpy.data.objects if o.type == "MESH" and o.get("acc_texture_group") == "head"]
    out_dir = os.path.dirname(os.path.abspath(out_png))
    os.makedirs(out_dir, exist_ok=True)

    def reset_sk():
        for o in head_objs:
            if o.data.shape_keys:
                for kb in o.data.shape_keys.key_blocks:
                    if kb.name != "Basis":
                        kb.value = 0.0

    def frame_paths():
        for idx, (label, vals) in enumerate(panels):
            reset_sk()
            for sk_name, w in vals.items():
                for o in head_objs:
                    if o.data.shape_keys and sk_name in o.data.shape_keys.key_blocks:
                        o.data.shape_keys.key_blocks[sk_name].value = w
            yield os.path.join(out_dir, f"_tmp_expr_{idx:02d}_{label}.png")

    tmp_paths = render_qa_frames(scene, frame_paths, render_engine)
    reset_sk()

    # Stitch 4x4 grid
    cols, rows = 4, 4
    canvas = bpy.data.images.new("_ExprGrid", width=tw * cols, height=th * rows, alpha=False)
    out_px = [1.0] * (tw * cols * th * rows * 4)
    for idx, p in enumerate(tmp_paths):
        r_top = idx // cols  # 0 = top row
        c_col = idx % cols
        oy = (rows - 1 - r_top) * th
        ox = c_col * tw
        img = bpy.data.images.load(p)
        px = list(img.pixels)
        for row in range(th):
            src_start = row * tw * 4
            dst_start = ((oy + row) * (tw * cols) + ox) * 4
            out_px[dst_start : dst_start + tw * 4] = px[src_start : src_start + tw * 4]
        bpy.data.images.remove(img)
        if os.path.exists(p):
            os.remove(p)

    canvas.pixels = out_px
    canvas.filepath_raw = out_png
    canvas.file_format = "PNG"
    canvas.save()
    bpy.data.images.remove(canvas)
    bpy.data.objects.remove(cam, do_unlink=True)
    bpy.data.cameras.remove(cam_data)


def _check_generated_mouth(skin):
    mouth = audit_mouth(skin)
    print("Mouth aa audit:", mouth)
    if mouth["status"] != "sampled":
        reason = ("最大纵向位移落在嘴部区域外" if mouth["status"] == "inconclusive"
                  else "未采到嘴部纵向运动")
        raise FaceReviewRequired(f"生成的 aa 口型{reason}，已停止写回。请核对唇缘位置，或交给 Agent 制作。")
    return mouth


def main() -> None:
    args = _parse_args(sys.argv)
    blend_path = os.path.abspath(args.blend)
    if args.backup_blend:
        backup_path = os.path.abspath(args.backup_blend)
        if not os.path.exists(backup_path):
            os.makedirs(os.path.dirname(backup_path), exist_ok=True)
            shutil.copy2(blend_path, backup_path)

    bpy.ops.wm.open_mainfile(filepath=blend_path)
    arm = bpy.data.objects.get("AvatarArmature")
    if arm is None or arm.type != "ARMATURE":
        raise RuntimeError("AvatarArmature not found")

    buckets = _classify_head_meshes()
    print("Head buckets:", {k: [o.name for o in v] for k, v in buckets.items()})
    _tint_inner_mouth_materials(buckets)
    lm = _measure_face_landmarks(buckets)
    binds_summary = _author_shape_keys_and_bind(arm, buckets, lm)
    print("Expression binds:", {k: len(v) for k, v in binds_summary.items()})

    mouth = _check_generated_mouth(buckets["skin"][0])

    # Save updated work/character_vrm_ready.blend with all 13 Shape Keys & VRM binds
    sanitize_vrm_materials_and_uvs()
    bpy.ops.wm.save_as_mainfile(filepath=blend_path)

    # Export updated VRM 1.0
    out_vrm = os.path.abspath(args.out_vrm)
    os.makedirs(os.path.dirname(out_vrm), exist_ok=True)
    res = bpy.ops.export_scene.vrm(
        filepath=out_vrm,
        export_invisibles=False,
        export_only_selections=False,
        armature_object_name=arm.name,
        ignore_warning=True,
    )
    print(f"export_scene.vrm result: {res}")

    vrm_check = _inspect_vrm_binary(out_vrm)
    vrm_check["mouth_aa"] = mouth
    # Hint only. Stage 6 re-reads the exported binds before any simplification.
    vrm_check["expression_surfaces"] = sorted(
        o.name for role in ("skin", "mouth_upper", "mouth_lower", "tongue")
        for o in buckets.get(role, []) if o.data.shape_keys
    )
    os.makedirs(os.path.dirname(os.path.abspath(args.out_vrm_check_json)), exist_ok=True)
    with open(args.out_vrm_check_json, "w", encoding="utf-8") as f:
        json.dump(vrm_check, f, indent=2, ensure_ascii=False)

    _render_expressions_grid(buckets, os.path.abspath(args.out_qa_image), args.render_engine)
    print(
        f"DONE expressions={vrm_check['expression_count']} springs={vrm_check['spring_count']} "
        f"colliders={vrm_check['collider_count']} humanoid_bones={vrm_check['humanoid_bone_count']} "
        f"mtoon_mats={vrm_check['mtoon_material_count']}"
    )


if __name__ == "__main__":
    try:
        main()
    except FaceReviewRequired as exc:
        print(f"ACC_FACE_REVIEW: {exc}", file=sys.stderr)
        sys.exit(2)
