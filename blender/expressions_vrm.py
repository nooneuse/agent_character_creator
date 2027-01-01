# SPDX-License-Identifier: GPL-3.0-or-later
"""Shared face geometry, VRM inspection and QA helpers for authored expressions.

No production entry point. Stage 6 authors shape keys from the project's
confirmed drawings and sets overrides on the corresponding VRM binds.
"""

from __future__ import annotations

import json
import math
import os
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
    ("happy", "happy", "none"),
    ("relaxed", "relaxed", "none"),
    ("surprised", "surprised", "none"),
    ("angry", "angry", "none"),
    ("sad", "sad", "none"),
]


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


if __name__ == "__main__":
    raise SystemExit("Use the Stage 6 expression-art task. This module provides inspection helpers only.")
