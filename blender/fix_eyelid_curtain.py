# SPDX-License-Identifier: GPL-3.0-or-later
"""Install smooth quad curtain eyelids (Scheme A) to eliminate closed-eyelid texture distortion.

Replaces coarse Tripo upper-eyelid texture stretching during blink/happy/relaxed with:
  1. Calming upper-eyelid vertices on the face skin mesh to a tiny, smooth micro-settle so
     painted double-eyelid creases stay crisp and unwarped.
  2. Syncing the face material's MToon shade multiply texture to the cleaned base color
     texture so no uncleaned lash bleed appears in shadow regions.
  3. Building smooth 28x16 quad curtain eyelids (`head__eyelid_curtain_l` / `r`) that
     hide cleanly behind the face surface in Basis and glide smoothly down across the
     upper-lid crease band to match the closed lash curves (`blink`, `blinkLeft`,
     `blinkRight`, `happy`, `relaxed`), with optional `--crease-style {clean,soft_crease}`.
  4. Tucking independent 3D upper-eyelid contour meshes (`head__tripo_part_108/109/133/135/136/137`)
     down and behind the curtain during closed poses while leaving open eyes untouched.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
from typing import Dict, List, Optional, Tuple

import bmesh
import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

_SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
if _SCRIPT_DIR not in sys.path:
    sys.path.insert(0, _SCRIPT_DIR)

from qa_render import render_qa_frames
from expressions_vrm import (  # noqa: E402
    CLOSED_EYELINER_THICKNESS,
    EXPRESSION_PRESETS,
    UPPER_EYELINER_SIDE,
    _classify_head_meshes,
    _inspect_vrm_binary,
)


CURTAIN_OBJS = ("head__eyelid_curtain_l", "head__eyelid_curtain_r")
CURTAIN_MAT_NAME = "eyelid_curtain_mtoon"
CURTAIN_IMG_NAME = "eyelid_curtain_skin_tex"
CREASE_OBJS = ("head__eyelid_crease_l", "head__eyelid_crease_r")
LEGACY_LASH_OBJS = ("head__closed_lash_l", "head__closed_lash_r")
CREASE_MAT_NAME = "eyelid_crease_mtoon"
CREASE_IMG_NAME = "eyelid_crease_tex"
CLEAN_SKIN_IMG_NAME = "Face skin eyelid clean canvas"
CLOSED_KEYS_LEFT = ("blink", "blinkLeft", "happy", "relaxed")
CLOSED_KEYS_RIGHT = ("blink", "blinkRight", "happy", "relaxed")
KNOWN_UPPER_CREASE_OBJS = (
    "head__tripo_part_108",
    "head__tripo_part_109",
    "head__tripo_part_133",
    "head__tripo_part_135",
    "head__tripo_part_136",
    "head__tripo_part_137",
)
N_U = 28
N_V = 16
N_V_CREASE = 4


def _smoothstep(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)


def _find_armature() -> bpy.types.Object:
    arm = bpy.data.objects.get("AvatarArmature")
    if arm is not None and arm.type == "ARMATURE":
        return arm
    for obj in bpy.data.objects:
        if obj.type == "ARMATURE":
            return obj
    raise RuntimeError("No Armature object found in blend file")


def _find_head_skin_mesh() -> bpy.types.Object:
    exact = bpy.data.objects.get("head__tripo_part_18")
    if exact is not None and exact.type == "MESH" and exact.data.shape_keys:
        return exact

    cands: List[Tuple[int, bpy.types.Object]] = []
    for obj in bpy.data.objects:
        if obj.type != "MESH" or not obj.data.shape_keys:
            continue
        in_head = any(c.name == "Tex_head" for c in obj.users_collection) or obj.get("acc_texture_group") == "head"
        if not in_head:
            continue
        sk_names = {k.name for k in obj.data.shape_keys.key_blocks}
        if not {"blink", "blinkLeft", "blinkRight"}.issubset(sk_names):
            continue
        xs = [(obj.matrix_world @ v.co).x for v in obj.data.vertices]
        if xs and min(xs) < -0.02 and max(xs) > 0.02:
            cands.append((len(obj.data.vertices), obj))
    if not cands:
        raise RuntimeError("Could not locate face skin mesh with blink/blinkLeft/blinkRight shape keys")
    cands.sort(key=lambda item: -item[0])
    return cands[0][1]


def _remove_eye_addons(arm: bpy.types.Object, target_names: tuple[str, ...]) -> None:
    if hasattr(arm.data, "vrm_addon_extension"):
        vrm1 = arm.data.vrm_addon_extension.vrm1
        preset = vrm1.expressions.preset
        for _, preset_attr, _ in EXPRESSION_PRESETS:
            expr = getattr(preset, preset_attr, None)
            if expr is None:
                continue
            for idx in range(len(expr.morph_target_binds) - 1, -1, -1):
                bind = expr.morph_target_binds[idx]
                if bind.node.mesh_object_name in target_names:
                    expr.morph_target_binds.remove(idx)

    for name in target_names:
        old = bpy.data.objects.get(name)
        if old is not None:
            mesh_data = old.data
            bpy.data.objects.remove(old, do_unlink=True)
            if mesh_data is not None and mesh_data.users == 0:
                bpy.data.meshes.remove(mesh_data)


def _get_material_base_image(mat: Optional[bpy.types.Material]) -> Optional[bpy.types.Image]:
    if mat is None or not mat.node_tree:
        return None
    node = mat.node_tree.nodes.get("Mtoon1BaseColorTexture.Image")
    if node is not None and getattr(node, "image", None) is not None:
        return node.image
    for n in mat.node_tree.nodes:
        if n.type == "TEX_IMAGE" and getattr(n, "image", None) is not None and "base" in n.name.lower():
            return n.image
    return None


def _assign_mtoon_base_and_shade_image(
    mat: bpy.types.Material,
    img: bpy.types.Image,
    *,
    update_base: bool = True,
    update_shade: bool = True,
    clear_normal: bool = False,
) -> bool:
    """Assign image to MToon shader nodes and VRM1 material extension properties."""
    changed = False
    if mat.node_tree:
        if update_base:
            node = mat.node_tree.nodes.get("Mtoon1BaseColorTexture.Image")
            if node is not None and getattr(node, "image", None) != img:
                node.image = img
                changed = True
        if update_shade:
            shade_node = mat.node_tree.nodes.get("Mtoon1ShadeMultiplyTexture.Image")
            if shade_node is not None and getattr(shade_node, "image", None) != img:
                shade_node.image = img
                changed = True
        if clear_normal:
            norm_node = mat.node_tree.nodes.get("Mtoon1NormalTexture.Image")
            if norm_node is not None:
                norm_node.image = None
            for link in list(mat.node_tree.links):
                if link.to_node.type == "NORMAL_MAP" or link.from_node.name == "Mtoon1NormalTexture.Image":
                    mat.node_tree.links.remove(link)

    if hasattr(mat, "vrm_addon_extension"):
        mtoon1 = mat.vrm_addon_extension.mtoon1
        ext = mtoon1.extensions.vrmc_materials_mtoon
        if update_base and mtoon1.pbr_metallic_roughness.base_color_texture.index.source != img:
            mtoon1.pbr_metallic_roughness.base_color_texture.index.source = img
            changed = True
        if update_shade and ext.shade_multiply_texture.index.source != img:
            ext.shade_multiply_texture.index.source = img
            changed = True
        if clear_normal:
            mtoon1.normal_texture.index.source = None
    return changed


def _sync_skin_shade_texture(skin_obj: bpy.types.Object) -> bool:
    """Ensure MToon shade multiply texture matches BaseColor texture on the face skin."""
    if not skin_obj.data.materials:
        return False
    mat = skin_obj.data.materials[0]
    base_img = _get_material_base_image(mat)
    if base_img is None:
        return False
    return _assign_mtoon_base_and_shade_image(mat, base_img, update_base=False, update_shade=True)


def _extract_eye_bounds_from_blink(
    skin_obj: bpy.types.Object, sign: float
) -> Tuple[float, float, float, float, float, float]:
    """Return (x_abs_min, x_abs_max, z_min, z_max, y_min, y_max) of moved upper-lid verts on a side."""
    basis = skin_obj.data.shape_keys.key_blocks["Basis"]
    blink = skin_obj.data.shape_keys.key_blocks["blink"]
    mw = skin_obj.matrix_world
    pts: List[Vector] = []
    for i in range(len(basis.data)):
        p = mw @ basis.data[i].co
        if p.x * sign <= 0.008 or p.y > -0.10:
            continue
        bp = mw @ blink.data[i].co
        if bp.z - p.z < -0.002:
            pts.append(p)
    if not pts:
        raise RuntimeError(f"No upper-eyelid blink displacement found on side sign={sign}")
    xs_abs = [abs(p.x) for p in pts]
    ys = [p.y for p in pts]
    zs = [p.z for p in pts]
    return min(xs_abs), max(xs_abs), min(zs), max(zs), min(ys), max(ys)


def _sample_upper_lid_skin_rgb(
    skin_obj: bpy.types.Object,
    eye_bounds_l: Tuple[float, float, float, float, float, float],
    eye_bounds_r: Tuple[float, float, float, float, float, float],
) -> Tuple[float, float, float]:
    """Sample clean upper-eyelid skin color (sRGB float triplet) just above both eyelids."""
    fallback = (0.975, 0.818, 0.800)
    if not skin_obj.data.materials or not skin_obj.data.uv_layers.active:
        return fallback
    base_img = _get_material_base_image(skin_obj.data.materials[0])
    if base_img is None or base_img.size[0] <= 0 or base_img.size[1] <= 0:
        return fallback

    w, h = int(base_img.size[0]), int(base_img.size[1])
    arr = np.empty(w * h * 4, dtype=np.float32)
    base_img.pixels.foreach_get(arr)
    arr = arr.reshape((h, w, 4))

    uv_data = skin_obj.data.uv_layers.active.data
    v_uvs: Dict[int, Vector] = {}
    for poly in skin_obj.data.polygons:
        for li in poly.loop_indices:
            vi = skin_obj.data.loops[li].vertex_index
            if vi not in v_uvs:
                v_uvs[vi] = uv_data[li].uv.copy()

    basis = skin_obj.data.shape_keys.key_blocks["Basis"]
    mw = skin_obj.matrix_world
    samples: List[np.ndarray] = []

    for sign, (x_min, x_max, _, z_max, _, _) in ((1.0, eye_bounds_l), (-1.0, eye_bounds_r)):
        x_lo = x_min + 0.15 * (x_max - x_min)
        x_hi = x_min + 0.78 * (x_max - x_min)
        z_lo = z_max + 0.002
        z_hi = z_max + 0.018
        for i, v in enumerate(basis.data):
            p = mw @ v.co
            if p.x * sign <= 0.0 or p.y > -0.115:
                continue
            if not (x_lo <= abs(p.x) <= x_hi and z_lo <= p.z <= z_hi):
                continue
            uv = v_uvs.get(i)
            if uv is None:
                continue
            px = min(max(int(uv.x * w), 0), w - 1)
            py = min(max(int(uv.y * h), 0), h - 1)
            rgb = arr[py, px, :3]
            # Exclude accidental brow/crease dark pixels
            if float(rgb.mean()) > 0.72 and float(rgb[0]) > 0.85:
                samples.append(rgb)

    if not samples:
        return fallback
    med = np.median(np.stack(samples, axis=0), axis=0)
    return float(med[0]), float(med[1]), float(med[2])


def _find_open_eye_meshes(protected: set[bpy.types.Object]) -> Dict[str, bpy.types.Object]:
    """Locate left (+X) and right (-X) open sclera/lash meshes (`head__tripo_part_9` / `37`)."""
    out: Dict[str, bpy.types.Object] = {}
    for side, name in (("left", "head__tripo_part_9"), ("right", "head__tripo_part_37")):
        obj = bpy.data.objects.get(name)
        if obj is not None and obj not in protected and obj.type == "MESH" and obj.data.shape_keys:
            out[side] = obj
    if len(out) == 2:
        return out

    for obj in bpy.data.objects:
        if obj.type != "MESH" or obj in protected or not obj.data.shape_keys:
            continue
        in_head = any(c.name == "Tex_head" for c in obj.users_collection) or obj.get("acc_texture_group") == "head"
        if not in_head or obj.name in CURTAIN_OBJS + CREASE_OBJS + LEGACY_LASH_OBJS:
            continue
        sks = {k.name for k in obj.data.shape_keys.key_blocks}
        if "blink" not in sks:
            continue
        xs = [(obj.matrix_world @ v.co).x for v in obj.data.vertices]
        if not xs:
            continue
        if min(xs) > 0.008 and "blinkLeft" in sks and "left" not in out:
            out["left"] = obj
        elif max(xs) < -0.008 and "blinkRight" in sks and "right" not in out:
            out["right"] = obj
    return out


def _tuck_open_eye_meshes_behind_curtain(open_eyes: Dict[str, bpy.types.Object]) -> int:
    """Push open-eye sclera/lash meshes slightly backward (+Y) in closed poses so corners never poke."""
    moved = 0
    key_cfg = {
        "blink": {"left", "right"},
        "blinkLeft": {"left"},
        "blinkRight": {"right"},
        "happy": {"left", "right"},
        "relaxed": {"left", "right"},
    }
    for side_name, obj in open_eyes.items():
        if not obj.data.shape_keys:
            continue
        inv_rot = obj.matrix_world.inverted().to_3x3()
        dy_local = inv_rot @ Vector((0.0, 0.0060, 0.0))
        for sk_name, active_sides in key_cfg.items():
            if side_name not in active_sides:
                continue
            kb = obj.data.shape_keys.key_blocks.get(sk_name)
            if kb is None:
                continue
            for item in kb.data:
                item.co = item.co + dy_local
                moved += 1
        obj.data.update()
    return moved


def _build_curtain_material(
    skin_obj: bpy.types.Object, skin_rgb: Tuple[float, float, float], crease_style: str = "clean"
) -> bpy.types.Material:
    """Create/refresh `eyelid_curtain_mtoon` sharing the face MToon shader settings."""
    old_img = bpy.data.images.get(CURTAIN_IMG_NAME)
    if old_img is not None:
        bpy.data.images.remove(old_img, do_unlink=True)

    tw, th = 256, 256
    img = bpy.data.images.new(CURTAIN_IMG_NAME, width=tw, height=th, alpha=False)
    img.colorspace_settings.name = "sRGB"

    r0, g0, b0 = skin_rgb
    # Pure sampled forehead skin across v >= 0.25, subtle warm rosy shading near lash line (v -> 0)
    v_coords = np.linspace(0.0, 1.0, th, dtype=np.float32)[:, None]
    u_coords = np.linspace(0.0, 1.0, tw, dtype=np.float32)[None, :]
    shade_t = np.clip((0.25 - v_coords) / 0.25, 0.0, 1.0)
    shade_t = shade_t * shade_t * (3.0 - 2.0 * shade_t)
    buf = np.ones((th, tw, 4), dtype=np.float32)
    buf[:, :, 0] = np.clip(r0 * (1.0 - 0.015 * shade_t), 0.0, 1.0)
    buf[:, :, 1] = np.clip(g0 * (1.0 - 0.050 * shade_t), 0.0, 1.0)
    buf[:, :, 2] = np.clip(b0 * (1.0 - 0.060 * shade_t), 0.0, 1.0)

    if crease_style == "soft_crease":
        # Delicate horizontally-tapered crease line following the closed lash arc at v ~ 0.14
        u_weight = np.sin(math.pi * u_coords) ** 0.8
        v_gauss = np.exp(-0.5 * ((v_coords - 0.14) / 0.022) ** 2)
        cw = u_weight * v_gauss
        buf[:, :, 0] = np.clip(buf[:, :, 0] * (1.0 - 0.07 * cw), 0.0, 1.0)
        buf[:, :, 1] = np.clip(buf[:, :, 1] * (1.0 - 0.20 * cw), 0.0, 1.0)
        buf[:, :, 2] = np.clip(buf[:, :, 2] * (1.0 - 0.19 * cw), 0.0, 1.0)

    img.pixels.foreach_set(buf.ravel())
    img.pack()

    old_mat = bpy.data.materials.get(CURTAIN_MAT_NAME)
    if old_mat is not None:
        bpy.data.materials.remove(old_mat, do_unlink=True)

    src_mat = skin_obj.data.materials[0]
    mat = src_mat.copy()
    mat.name = CURTAIN_MAT_NAME
    _assign_mtoon_base_and_shade_image(mat, img, update_base=True, update_shade=True, clear_normal=True)
    return mat


def _build_crease_material(
    skin_obj: bpy.types.Object, skin_rgb: Tuple[float, float, float]
) -> bpy.types.Material:
    """Create/refresh `eyelid_crease_mtoon` with a smooth feathered anime double-eyelid line."""
    old_img = bpy.data.images.get(CREASE_IMG_NAME)
    if old_img is not None:
        bpy.data.images.remove(old_img, do_unlink=True)

    tw, th = 256, 64
    img = bpy.data.images.new(CREASE_IMG_NAME, width=tw, height=th, alpha=False)
    img.colorspace_settings.name = "sRGB"

    r0, g0, b0 = skin_rgb
    # Delicate warm rosy-brown anime crease line matching original open-eye double eyelid
    rc, gc, bc = r0 * 0.80, g0 * 0.61, b0 * 0.63
    v_coords = np.linspace(0.0, 1.0, th, dtype=np.float32)[:, None]
    u_coords = np.linspace(0.0, 1.0, tw, dtype=np.float32)[None, :]
    v_gauss = np.exp(-0.5 * ((v_coords - 0.5) / 0.19) ** 2)
    # Zero out smoothly at very top/bottom border so edges blend cleanly into skin
    v_edge = np.clip(np.minimum(v_coords, 1.0 - v_coords) / 0.15, 0.0, 1.0)
    u_taper = np.maximum(0.0, np.sin(math.pi * u_coords)) ** 0.55
    w = v_gauss * v_edge * u_taper

    buf = np.ones((th, tw, 4), dtype=np.float32)
    buf[:, :, 0] = np.clip(r0 * (1.0 - w) + rc * w, 0.0, 1.0)
    buf[:, :, 1] = np.clip(g0 * (1.0 - w) + gc * w, 0.0, 1.0)
    buf[:, :, 2] = np.clip(b0 * (1.0 - w) + bc * w, 0.0, 1.0)
    img.pixels.foreach_set(buf.ravel())
    img.pack()

    old_mat = bpy.data.materials.get(CREASE_MAT_NAME)
    if old_mat is not None:
        bpy.data.materials.remove(old_mat, do_unlink=True)

    mat = skin_obj.data.materials[0].copy()
    mat.name = CREASE_MAT_NAME
    _assign_mtoon_base_and_shade_image(mat, img, update_base=True, update_shade=True, clear_normal=True)
    return mat


def _erase_static_skin_crease_texture(
    skin_obj: bpy.types.Object,
    eye_l: Tuple[float, float, float, float, float, float],
    eye_r: Tuple[float, float, float, float, float, float],
    xs_l: np.ndarray,
    zu_l: np.ndarray,
    xs_r: np.ndarray,
    zu_r: np.ndarray,
    z_brow_min: float,
    skin_rgb: Tuple[float, float, float],
) -> int:
    """Feather out static double-eyelid crease lines from `skin_obj`'s texture cleanly."""
    if not skin_obj.data.materials or not skin_obj.data.uv_layers.active:
        return 0
    mat = skin_obj.data.materials[0]
    base_img = _get_material_base_image(mat)
    if base_img is None or base_img.size[0] <= 0 or base_img.size[1] <= 0:
        return 0

    w, h = int(base_img.size[0]), int(base_img.size[1])
    arr = np.empty(w * h * 4, dtype=np.float32)
    base_img.pixels.foreach_get(arr)
    arr = arr.reshape((h, w, 4)).copy()

    basis = skin_obj.data.shape_keys.key_blocks["Basis"]
    mw = skin_obj.matrix_world
    verts_w = [mw @ item.co for item in basis.data]
    polys = [tuple(p.vertices) for p in skin_obj.data.polygons]
    bvh_basis = BVHTree.FromPolygons(verts_w, polys)
    uv_data = skin_obj.data.uv_layers.active.data

    def _sample_uv_rgb(loc: Vector, poly_idx: int) -> Optional[np.ndarray]:
        poly = skin_obj.data.polygons[poly_idx]
        p0, p1, p2 = verts_w[poly.vertices[0]], verts_w[poly.vertices[1]], verts_w[poly.vertices[2]]
        uv0, uv1, uv2 = uv_data[poly.loop_indices[0]].uv, uv_data[poly.loop_indices[1]].uv, uv_data[poly.loop_indices[2]].uv
        v0 = p1 - p0
        v1 = p2 - p0
        v2 = loc - p0
        d00, d01, d11 = v0.dot(v0), v0.dot(v1), v1.dot(v1)
        d20, d21 = v2.dot(v0), v2.dot(v1)
        denom = d00 * d11 - d01 * d01
        if abs(denom) < 1e-12:
            u_c, v_c = uv0.x, uv0.y
        else:
            b1 = (d11 * d20 - d01 * d21) / denom
            b2 = (d00 * d21 - d01 * d20) / denom
            b0 = 1.0 - b1 - b2
            u_c = b0 * uv0.x + b1 * uv1.x + b2 * uv2.x
            v_c = b0 * uv0.y + b1 * uv1.y + b2 * uv2.y
        px_i = min(max(int(u_c * w), 0), w - 1)
        py_i = min(max(int(v_c * h), 0), h - 1)
        return arr[py_i, px_i, :3]

    # Sample per-column clean forehead skin RGB right above the crease band
    clean_cols: Dict[int, np.ndarray] = {}
    ray_dir = Vector((0.0, 1.0, 0.0))
    z_cap = z_brow_min - 0.0050
    for side_idx, (xs_side, zu_side) in enumerate(((xs_l, zu_l), (xs_r, zu_r))):
        cols_rgb = np.zeros((len(xs_side), 3), dtype=np.float32)
        for iu in range(len(xs_side)):
            z_probe = min(float(zu_side[iu]) + 0.0095, z_cap - 0.0010)
            loc, _, pidx, _ = bvh_basis.ray_cast(Vector((float(xs_side[iu]), -0.30, z_probe)), ray_dir)
            rgb = _sample_uv_rgb(loc, pidx) if loc is not None else None
            if rgb is not None and float(rgb.mean()) > 0.75 and float(rgb[0]) > 0.88:
                cols_rgb[iu] = rgb
            else:
                cols_rgb[iu] = skin_rgb
        # Light horizontal smooth so transitions across columns stay seamless
        sm = cols_rgb.copy()
        sm[1:-1] = 0.25 * cols_rgb[:-2] + 0.50 * cols_rgb[1:-1] + 0.25 * cols_rgb[2:]
        clean_cols[side_idx] = sm

    eye_x_min_l, eye_x_max_l = float(eye_l[0]), float(eye_l[1])
    eye_x_min_r, eye_x_max_r = -float(eye_r[1]), -float(eye_r[0])
    z_band_lo = min(float(eye_l[2]), float(eye_r[2])) - 0.005
    z_band_hi = min(max(float(eye_l[3]), float(eye_r[3])) + 0.013, z_brow_min - 0.0045)

    edited_pixels = 0
    for poly in skin_obj.data.polygons:
        vis = list(poly.vertices)
        lis = list(poly.loop_indices)
        pts = [verts_w[vi] for vi in vis]
        if min(p.y for p in pts) > -0.115:
            continue
        if max(p.z for p in pts) < z_band_lo or min(p.z for p in pts) > z_band_hi:
            continue
        xs_p = [p.x for p in pts]
        in_left = max(xs_p) >= eye_x_min_l - 0.005 and min(xs_p) <= eye_x_max_l + 0.005
        in_right = max(xs_p) >= eye_x_min_r - 0.005 and min(xs_p) <= eye_x_max_r + 0.005
        if not (in_left or in_right):
            continue

        side_idx = 0 if (sum(xs_p) / len(xs_p)) >= 0.0 else 1
        xs_side = xs_l if side_idx == 0 else xs_r
        zu_side = zu_l if side_idx == 0 else zu_r
        poly_x = sum(xs_p) / len(xs_p)
        poly_z_max = max(p.z for p in pts)
        if poly_z_max < float(np.interp(poly_x, xs_side, zu_side)) - 0.0035:
            continue
        ex_lo = eye_x_min_l if side_idx == 0 else eye_x_min_r
        ex_hi = eye_x_max_l if side_idx == 0 else eye_x_max_r
        c_rgb = clean_cols[side_idx]

        for k in range(1, len(vis) - 1):
            tri_pts = (pts[0], pts[k], pts[k + 1])
            tri_uvs = (uv_data[lis[0]].uv, uv_data[lis[k]].uv, uv_data[lis[k + 1]].uv)
            u0, v0 = tri_uvs[0].x * w, tri_uvs[0].y * h
            u1, v1 = tri_uvs[1].x * w, tri_uvs[1].y * h
            u2, v2 = tri_uvs[2].x * w, tri_uvs[2].y * h
            denom = (v1 - v2) * (u0 - u2) + (u2 - u1) * (v0 - v2)
            if abs(denom) < 1e-6:
                continue

            px0 = max(0, int(math.floor(min(u0, u1, u2))) - 2)
            px1 = min(w - 1, int(math.ceil(max(u0, u1, u2))) + 2)
            py0 = max(0, int(math.floor(min(v0, v1, v2))) - 2)
            py1 = min(h - 1, int(math.ceil(max(v0, v1, v2))) + 2)
            if px1 < px0 or py1 < py0:
                continue

            gx, gy = np.meshgrid(
                np.arange(px0, px1 + 1, dtype=np.float64) + 0.5,
                np.arange(py0, py1 + 1, dtype=np.float64) + 0.5,
            )
            b0 = ((v1 - v2) * (gx - u2) + (u2 - u1) * (gy - v2)) / denom
            b1 = ((v2 - v0) * (gx - u2) + (u0 - u2) * (gy - v2)) / denom
            b2 = 1.0 - b0 - b1
            mask = (b0 >= -0.02) & (b1 >= -0.02) & (b2 >= -0.02)
            if not np.any(mask):
                continue

            cb0 = np.clip(b0[mask], 0.0, 1.0)
            cb1 = np.clip(b1[mask], 0.0, 1.0)
            cb2 = np.clip(b2[mask], 0.0, 1.0)
            bsum = np.maximum(cb0 + cb1 + cb2, 1e-8)
            cb0 /= bsum
            cb1 /= bsum
            cb2 /= bsum

            wx_px = cb0 * tri_pts[0].x + cb1 * tri_pts[1].x + cb2 * tri_pts[2].x
            wz_px = cb0 * tri_pts[0].z + cb1 * tri_pts[1].z + cb2 * tri_pts[2].z

            z_u = np.interp(wx_px, xs_side, zu_side)
            z_above = wz_px - z_u
            tz = np.clip((z_above - 0.0072) / (0.0102 - 0.0072), 0.0, 1.0)
            wz = 1.0 - (tz * tz * (3.0 - 2.0 * tz))
            tz_lo = np.clip((z_above + 0.0030) / 0.0020, 0.0, 1.0)
            wz_lo = tz_lo * tz_lo * (3.0 - 2.0 * tz_lo)
            wz = np.where(wz_px >= z_cap, 0.0, wz * wz_lo)

            tx_lo = np.clip((wx_px - (ex_lo - 0.0035)) / 0.0035, 0.0, 1.0)
            tx_hi = np.clip(((ex_hi + 0.0035) - wx_px) / 0.0035, 0.0, 1.0)
            wx_w = (tx_lo * tx_lo * (3.0 - 2.0 * tx_lo)) * (tx_hi * tx_hi * (3.0 - 2.0 * tx_hi))

            w_erase = (wz * wx_w).astype(np.float32)
            active = w_erase > 1e-3
            if not np.any(active):
                continue

            pys_sel = gy[mask].astype(np.int32)[active]
            pxs_sel = gx[mask].astype(np.int32)[active]
            wx_act = wx_px[active]
            we_act = w_erase[active][:, None]

            t_r = np.interp(wx_act, xs_side, c_rgb[:, 0]).astype(np.float32)
            t_g = np.interp(wx_act, xs_side, c_rgb[:, 1]).astype(np.float32)
            t_b = np.interp(wx_act, xs_side, c_rgb[:, 2]).astype(np.float32)
            tgt = np.stack([t_r, t_g, t_b], axis=1)

            arr[pys_sel, pxs_sel, :3] = arr[pys_sel, pxs_sel, :3] * (1.0 - we_act) + tgt * we_act
            edited_pixels += int(active.sum())

    old_clean = bpy.data.images.get(CLEAN_SKIN_IMG_NAME)
    if old_clean is not None:
        bpy.data.images.remove(old_clean, do_unlink=True)
    clean_img = bpy.data.images.new(CLEAN_SKIN_IMG_NAME, width=w, height=h, alpha=False)
    clean_img.colorspace_settings.name = "sRGB"
    clean_img.pixels.foreach_set(arr.ravel())
    clean_img.pack()

    _assign_mtoon_base_and_shade_image(mat, clean_img, update_base=True, update_shade=True)
    return edited_pixels


def _resample_sorted_curve(
    pts: List[Vector], x_samples: np.ndarray, smooth_passes: int = 2
) -> Tuple[np.ndarray, np.ndarray]:
    """Interpolate (x, y, z) points ordered by x onto x_samples with endpoint-anchored smoothing."""
    pts_sorted = sorted(pts, key=lambda p: p.x)
    dedup_x: List[float] = []
    dedup_y: List[float] = []
    dedup_z: List[float] = []
    for p in pts_sorted:
        if dedup_x and abs(p.x - dedup_x[-1]) < 0.0004:
            # Blend coincident seam/double vertices smoothly
            dedup_x[-1] = 0.5 * (dedup_x[-1] + p.x)
            dedup_y[-1] = min(dedup_y[-1], p.y)
            dedup_z[-1] = max(dedup_z[-1], p.z)
        else:
            dedup_x.append(p.x)
            dedup_y.append(p.y)
            dedup_z.append(p.z)

    xs_arr = np.array(dedup_x, dtype=np.float64)
    ys_arr = np.interp(x_samples, xs_arr, np.array(dedup_y, dtype=np.float64))
    zs_arr = np.interp(x_samples, xs_arr, np.array(dedup_z, dtype=np.float64))

    for _ in range(smooth_passes):
        ys_next = ys_arr.copy()
        zs_next = zs_arr.copy()
        ys_next[1:-1] = 0.25 * ys_arr[:-2] + 0.5 * ys_arr[1:-1] + 0.25 * ys_arr[2:]
        zs_next[1:-1] = 0.25 * zs_arr[:-2] + 0.5 * zs_arr[1:-1] + 0.25 * zs_arr[2:]
        ys_arr, zs_arr = ys_next, zs_next

    return ys_arr, zs_arr


def _extract_upper_rim_bounds_and_curve(
    skin_obj: bpy.types.Object,
    sign: float,
    eye_bounds: Tuple[float, float, float, float, float, float],
    x_samples: Optional[np.ndarray] = None,
) -> Tuple[float, float, List[Vector], Optional[Tuple[np.ndarray, np.ndarray]]]:
    """Extract Basis upper eye-socket boundary verts and optionally resample along `x_samples`."""
    x_abs_min, x_abs_max, z_min, z_max, _, _ = eye_bounds
    basis = skin_obj.data.shape_keys.key_blocks["Basis"]
    blink = skin_obj.data.shape_keys.key_blocks["blink"]
    mw = skin_obj.matrix_world

    bm = bmesh.new()
    bm.from_mesh(skin_obj.data)
    bm.verts.ensure_lookup_table()
    boundary_indices = {v.index for v in bm.verts if v.is_boundary}
    bm.free()

    z_mid = 0.5 * (z_min + z_max) - 0.004
    rim_pts: List[Vector] = []
    for vi in boundary_indices:
        p = mw @ basis.data[vi].co
        if p.x * sign <= 0.008 or p.y > -0.105:
            continue
        if not (x_abs_min - 0.008 <= abs(p.x) <= x_abs_max + 0.008):
            continue
        if not (z_min - 0.020 <= p.z <= z_max + 0.015):
            continue
        bp = mw @ blink.data[vi].co
        if (bp.z - p.z) < -0.0015 and p.z >= z_mid - 0.012:
            rim_pts.append(p)

    if len(rim_pts) < 4:
        raise RuntimeError(f"Insufficient upper rim boundary verts on side sign={sign}: {len(rim_pts)}")

    rim_xs = [p.x for p in rim_pts]
    curve = _resample_sorted_curve(rim_pts, x_samples, smooth_passes=2) if x_samples is not None else None
    return min(rim_xs), max(rim_xs), rim_pts, curve


def _extract_closed_lash_curve(
    lash_obj: Optional[bpy.types.Object],
    skin_obj: bpy.types.Object,
    sk_name: str,
    sign: float,
    x_samples: np.ndarray,
) -> Tuple[np.ndarray, np.ndarray]:
    """Extract closed eyelash centerline (y, z) along `x_samples` for expression `sk_name`."""
    if lash_obj is not None and lash_obj.data.shape_keys:
        kb = lash_obj.data.shape_keys.key_blocks.get(sk_name)
        if kb is None and sk_name in ("blinkLeft", "blinkRight"):
            kb = lash_obj.data.shape_keys.key_blocks.get("blink")
        if kb is not None:
            mw = lash_obj.matrix_world
            pts = [mw @ v.co for v in kb.data]
            pts.sort(key=lambda p: p.x)
            # Group 2-row ribbon vertices into columns by ~0.7mm X clusters
            cols: List[Vector] = []
            cur_group: List[Vector] = []
            for p in pts:
                if not cur_group or abs(p.x - cur_group[0].x) < 0.0007:
                    cur_group.append(p)
                else:
                    cols.append(Vector((
                        sum(q.x for q in cur_group) / len(cur_group),
                        min(q.y for q in cur_group),
                        sum(q.z for q in cur_group) / len(cur_group),
                    )))
                    cur_group = [p]
            if cur_group:
                cols.append(Vector((
                    sum(q.x for q in cur_group) / len(cur_group),
                    min(q.y for q in cur_group),
                    sum(q.z for q in cur_group) / len(cur_group),
                )))
            if len(cols) >= 4:
                return _resample_sorted_curve(cols, x_samples, smooth_passes=1)

    # Fallback: sample skin_obj's closed boundary position directly
    kb_skin = skin_obj.data.shape_keys.key_blocks.get(sk_name) or skin_obj.data.shape_keys.key_blocks["blink"]
    mw = skin_obj.matrix_world
    pts = [
        mw @ kb_skin.data[i].co
        for i in range(len(kb_skin.data))
        if (mw @ kb_skin.data[i].co).x * sign >= abs(float(x_samples[0])) - 0.002
    ]
    return _resample_sorted_curve(pts, x_samples, smooth_passes=2)


def _calm_skin_upper_eyelids(
    skin_obj: bpy.types.Object,
    sides: List[Tuple[str, float, Tuple[float, float, float, float, float, float], np.ndarray, np.ndarray]],
) -> int:
    """Replace coarse upper-eyelid drops on `skin_obj` with a tiny, smooth micro-settle."""
    basis = skin_obj.data.shape_keys.key_blocks["Basis"]
    blink = skin_obj.data.shape_keys.key_blocks["blink"]
    mw = skin_obj.matrix_world
    inv_rot = mw.inverted().to_3x3()

    side_verts: Dict[str, List[Tuple[int, Vector, float]]] = {"left": [], "right": []}
    for side_name, sign, bounds, x_samples, z_upper in sides:
        x_min, x_max, z_min, z_max, _, _ = bounds
        z_mid = 0.5 * (z_min + z_max) - 0.006
        x_mid = 0.5 * (x_min + x_max)
        x_half = max(0.5 * (x_max - x_min) + 0.006, 0.015)

        for i in range(len(basis.data)):
            p = mw @ basis.data[i].co
            if p.x * sign <= 0.008 or p.y > -0.105:
                continue
            if abs(p.x) < x_min - 0.010 or abs(p.x) > x_max + 0.010:
                continue
            bp = mw @ blink.data[i].co
            if (bp.z - p.z) >= -0.0004:
                continue
            if p.z < z_mid - 0.010:
                continue
            zu = float(np.interp(p.x, x_samples, z_upper))
            z_above = p.z - zu
            u_norm = max(-1.0, min(1.0, (abs(p.x) - x_mid) / x_half))
            wx = math.cos(u_norm * math.pi * 0.5) ** 1.3
            if z_above <= 0.004:
                wz = 1.0
            elif z_above >= 0.018:
                wz = 0.0
            else:
                wz = 1.0 - _smoothstep((z_above - 0.004) / 0.014)
            weight = wx * wz
            if weight > 1e-4:
                side_verts[side_name].append((i, basis.data[i].co.copy(), weight))

    key_drop_cfg = {
        "blink": (-0.0018, {"left", "right"}),
        "blinkLeft": (-0.0018, {"left"}),
        "blinkRight": (-0.0018, {"right"}),
        "relaxed": (-0.0012, {"left", "right"}),
        "happy": (-0.0005, {"left", "right"}),
    }

    for sk_name, (max_drop, active_sides) in key_drop_cfg.items():
        kb = skin_obj.data.shape_keys.key_blocks.get(sk_name)
        if kb is None:
            continue
        for side_name, verts_list in side_verts.items():
            if side_name not in active_sides:
                continue
            for idx, basis_co, weight in verts_list:
                dw_world = Vector((0.0, 0.0, max_drop * weight))
                kb.data[idx].co = basis_co + (inv_rot @ dw_world)

    skin_obj.data.update()
    return len(side_verts["left"]) + len(side_verts["right"])


def _find_eyebrow_min_z(
    skin_obj: bpy.types.Object, z_upper_max: float
) -> float:
    """Locate minimum world Z of eyebrow meshes above the eyes (fallback `z_upper_max + 0.016`)."""
    brow_zs: List[float] = []
    for name in ("head__tripo_part_70", "head__tripo_part_71"):
        obj = bpy.data.objects.get(name)
        if obj is not None and obj.type == "MESH" and obj.data.vertices:
            mw = obj.matrix_world
            brow_zs.extend((mw @ v.co).z for v in obj.data.vertices)
    if brow_zs:
        return min(brow_zs)

    for obj in bpy.data.objects:
        if obj.type != "MESH" or obj == skin_obj or not obj.data.vertices:
            continue
        in_head = any(c.name == "Tex_head" for c in obj.users_collection) or obj.get("acc_texture_group") == "head"
        if not in_head or not (50 <= len(obj.data.vertices) <= 300):
            continue
        mw = obj.matrix_world
        pts = [mw @ v.co for v in obj.data.vertices]
        z_min = min(p.z for p in pts)
        if z_min >= z_upper_max + 0.012 and min(p.y for p in pts) < -0.11:
            brow_zs.append(z_min)
    return min(brow_zs) if brow_zs else (z_upper_max + 0.016)


def _find_upper_crease_meshes(
    skin_obj: bpy.types.Object,
    eye_l: Tuple[float, float, float, float, float, float],
    eye_r: Tuple[float, float, float, float, float, float],
    z_brow_min: float,
    protected: set[bpy.types.Object],
) -> Dict[str, List[bpy.types.Object]]:
    """Locate independent 3D upper-eyelid contour/crease meshes on left (+X) and right (-X)."""
    out: Dict[str, List[bpy.types.Object]] = {"left": [], "right": []}
    seen = set()

    def _add_obj(obj: bpy.types.Object) -> None:
        if obj.name in seen:
            return
        pts = [obj.matrix_world @ v.co for v in obj.data.vertices]
        if not pts:
            return
        mean_x = sum(p.x for p in pts) / len(pts)
        side = "left" if mean_x >= 0.0 else "right"
        out[side].append(obj)
        seen.add(obj.name)

    for name in KNOWN_UPPER_CREASE_OBJS:
        obj = bpy.data.objects.get(name)
        if obj is not None and obj not in protected and obj.type == "MESH" and obj.data.vertices:
            _add_obj(obj)

    open_eye_objs = set(_find_open_eye_meshes(protected).values())
    z_band_lo = min(eye_l[2], eye_r[2]) - 0.008
    z_band_hi = max(eye_l[3], eye_r[3]) + 0.008
    ex_min = min(eye_l[0], eye_r[0]) - 0.005
    ex_max = max(eye_l[1], eye_r[1]) + 0.012

    for obj in bpy.data.objects:
        if obj.type != "MESH" or obj.name in seen or obj == skin_obj or obj in open_eye_objs or obj in protected:
            continue
        if obj.name in CURTAIN_OBJS or "closed_lash" in obj.name:
            continue
        in_head = any(c.name == "Tex_head" for c in obj.users_collection) or obj.get("acc_texture_group") == "head"
        if not in_head or not (1 <= len(obj.data.vertices) <= 100):
            continue
        if obj.data.shape_keys and "blink" in {k.name for k in obj.data.shape_keys.key_blocks}:
            continue
        pts = [obj.matrix_world @ v.co for v in obj.data.vertices]
        xs = [p.x for p in pts]
        zs = [p.z for p in pts]
        ys = [p.y for p in pts]
        mean_x = sum(xs) / len(xs)
        z_upper_mid = 0.5 * (eye_l[2] + eye_l[3])
        if min(ys) > -0.115:
            continue
        if not (ex_min <= abs(mean_x) <= ex_max):
            continue
        if max(zs) < z_brow_min - 0.004 and min(zs) >= z_upper_mid - 0.002 and min(zs) <= z_band_hi:
            _add_obj(obj)

    return out


def _bind_mesh_keys_to_vrm1(
    arm: bpy.types.Object, obj: bpy.types.Object, key_names: Tuple[str, ...]
) -> None:
    if not hasattr(arm.data, "vrm_addon_extension"):
        return
    preset = arm.data.vrm_addon_extension.vrm1.expressions.preset
    sk_to_attr = {sk: attr for sk, attr, _ in EXPRESSION_PRESETS}
    for sk_name in key_names:
        attr = sk_to_attr.get(sk_name)
        if not attr:
            continue
        expr = getattr(preset, attr, None)
        if expr is None:
            continue
        existing = {(b.node.mesh_object_name, b.index) for b in expr.morph_target_binds}
        if (obj.name, sk_name) not in existing:
            bind = expr.morph_target_binds.add()
            bind.node.mesh_object_name = obj.name
            bind.index = sk_name
            bind.weight = 1.0


def _tuck_upper_crease_meshes(
    arm: bpy.types.Object,
    crease_meshes: Dict[str, List[bpy.types.Object]],
    lash_l: Optional[bpy.types.Object],
    lash_r: Optional[bpy.types.Object],
    skin_obj: bpy.types.Object,
    xs_l: np.ndarray,
    xs_r: np.ndarray,
) -> int:
    """Drop independent 3D crease meshes down & behind the closed curtain (Basis untouched)."""
    moved_objs = 0
    for side_name, objs in crease_meshes.items():
        if not objs:
            continue
        sign = 1.0 if side_name == "left" else -1.0
        lash_obj = lash_l if side_name == "left" else lash_r
        xs_side = xs_l if side_name == "left" else xs_r
        key_names = CLOSED_KEYS_LEFT if side_name == "left" else CLOSED_KEYS_RIGHT

        lash_z_by_key: Dict[str, np.ndarray] = {}
        for sk_name in key_names:
            _, z_lash = _extract_closed_lash_curve(lash_obj, skin_obj, sk_name, sign, xs_side)
            lash_z_by_key[sk_name] = z_lash

        for obj in objs:
            if not obj.data.shape_keys:
                obj.shape_key_add(name="Basis", from_mix=False)
            basis = obj.data.shape_keys.key_blocks["Basis"]
            mw = obj.matrix_world
            inv_mw = mw.inverted()
            basis_world = [mw @ item.co for item in basis.data]

            for sk_name in key_names:
                kb = obj.data.shape_keys.key_blocks.get(sk_name)
                if kb is None:
                    kb = obj.shape_key_add(name=sk_name, from_mix=False)
                kb.value = 0.0
                z_lash_arr = lash_z_by_key[sk_name]
                for i, p in enumerate(basis_world):
                    z_target = float(np.interp(p.x, xs_side, z_lash_arr)) + 0.0010
                    kb.data[i].co = inv_mw @ Vector((p.x, p.y + 0.0055, min(p.z, z_target)))

            obj.data.update()
            _bind_mesh_keys_to_vrm1(arm, obj, key_names)
            moved_objs += 1
    return moved_objs


def _park_upper_crease_meshes_permanently(
    crease_meshes: Dict[str, List[bpy.types.Object]],
) -> int:
    """Hide coarse 3D crease fragments cleanly behind the face in Basis & all shape keys."""
    parked = 0
    for objs in crease_meshes.values():
        for obj in objs:
            inv_rot = obj.matrix_world.inverted().to_3x3()
            dy_local = inv_rot @ Vector((0.0, 0.0080, 0.0))
            if obj.data.shape_keys:
                for kb in obj.data.shape_keys.key_blocks:
                    for item in kb.data:
                        item.co = item.co + dy_local
            else:
                for v in obj.data.vertices:
                    v.co = v.co + dy_local
            obj.data.update()
            parked += 1
    return parked


def _build_skin_bvh(skin_obj: bpy.types.Object, sk_name: Optional[str] = None) -> BVHTree:
    """Build a world-space BVHTree of `skin_obj` evaluated at `Basis` or `sk_name`."""
    kb = (
        skin_obj.data.shape_keys.key_blocks.get(sk_name)
        if sk_name and skin_obj.data.shape_keys
        else None
    )
    if kb is None and skin_obj.data.shape_keys:
        kb = skin_obj.data.shape_keys.key_blocks["Basis"]
    mw = skin_obj.matrix_world
    verts_w = [mw @ (kb.data[i].co if kb is not None else v.co) for i, v in enumerate(skin_obj.data.vertices)]
    polys = [tuple(p.vertices) for p in skin_obj.data.polygons]
    return BVHTree.FromPolygons(verts_w, polys)


def _world_key_points(obj: bpy.types.Object, name: str) -> list[Vector]:
    return [obj.matrix_world @ point.co for point in obj.data.shape_keys.key_blocks[name].data]


def _resolve_eyeliner(
    skin: bpy.types.Object, side: str, explicit: Optional[str], fallback: list[bpy.types.Object],
) -> list[bpy.types.Object]:
    """Use authored upper-liner roles or a verified mesh selected by the artist."""
    flag = "left" if side == "l" else "right"
    required = CLOSED_KEYS_LEFT if side == "l" else CLOSED_KEYS_RIGHT
    candidates = (
        [bpy.data.objects.get(explicit)]
        if explicit
        else [obj for obj in bpy.data.objects if obj.get(UPPER_EYELINER_SIDE) == side]
    )
    if not candidates:
        compatible = [
            obj for obj in fallback if obj.data.shape_keys and not obj.hide_render
            and obj.name not in LEGACY_LASH_OBJS + CURTAIN_OBJS + CREASE_OBJS
            and set(required).issubset(obj.data.shape_keys.key_blocks.keys())
        ]
        if len(compatible) == 1:
            candidates = compatible
            print(f"Using {candidates[0].name} as the {flag} upper eyeliner based on its eye position.")
        else:
            print(f"Warning: cannot identify the {flag} upper eyeliner. Sclera tucking is skipped on this "
                  f"side. Inspect closure or pass --eyeliner-{flag} MESH.", file=sys.stderr)
    for obj in candidates:
        if (
            obj is None
            or obj == skin
            or obj.name in LEGACY_LASH_OBJS + CURTAIN_OBJS + CREASE_OBJS
            or obj.type != "MESH"
            or not obj.data.polygons
            or not obj.data.shape_keys
            or not set(required).issubset(obj.data.shape_keys.key_blocks.keys())
        ):
            raise ValueError(f"Select a {flag} upper eyeliner with all closing keys via --eyeliner-{flag}.")
        xs = [p.x for p in _world_key_points(obj, "Basis")]
        if (max(xs) + min(xs)) * (1 if side == "l" else -1) <= 0:
            raise ValueError(f"{obj.name} is on the opposite side from --eyeliner-{flag}.")
    def width(obj: bpy.types.Object) -> float:
        xs = [p.x for p in _world_key_points(obj, "Basis")]
        return max(xs) - min(xs)
    return sorted(candidates, key=width, reverse=True)


def _subdivide_eyeliner(obj: bpy.types.Object) -> None:
    """Subdivide in place so all keys, weights and UVs interpolate with the original surface."""
    # The fitted rim is sampled in 61 columns. Dense strips already resolve that curve.
    face_count = len(obj.data.polygons)
    if face_count >= 128:
        return
    cuts = 2 if face_count < 32 else 1
    context = bpy.context
    active = context.view_layer.objects.active
    selected = list(context.selected_objects)
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    context.view_layer.objects.active = obj
    try:
        bpy.ops.object.mode_set(mode="EDIT")
        bpy.ops.mesh.select_all(action="SELECT")
        bpy.ops.mesh.subdivide(number_cuts=cuts, smoothness=0.0)
    finally:
        if obj.mode == "EDIT":
            bpy.ops.object.mode_set(mode="OBJECT")
        obj.select_set(False)
        for other in selected:
            other.select_set(True)
        context.view_layer.objects.active = active


def _eyeliner_open_profile(obj: bpy.types.Object, points: list[Vector]) -> tuple[np.ndarray, np.ndarray]:
    """Smooth the open upper envelope, leaving the wing and thickness in the local residual."""
    cols = np.linspace(min(p.x for p in points), max(p.x for p in points), 61)
    envelope = np.full(len(cols), np.nan)
    for i, x in enumerate(cols):
        hits = []
        for edge in obj.data.edges:
            a, b = (points[j] for j in edge.vertices)
            if a.x != b.x and min(a.x, b.x) <= x <= max(a.x, b.x):
                hits.append(a.z + (b.z - a.z) * (x - a.x) / (b.x - a.x))
        if hits:
            envelope[i] = max(hits)
    valid = np.isfinite(envelope)
    if valid.sum() < 4:
        raise ValueError(f"Cannot measure the open eyeliner profile of {obj.name}.")
    profile = np.interp(cols, cols[valid], envelope[valid])
    for _ in range(6):
        profile[1:-1] = 0.25 * profile[:-2] + 0.5 * profile[1:-1] + 0.25 * profile[2:]
    return cols, profile


def _migrate_legacy_liner(
    arm: bpy.types.Object,
    skin: bpy.types.Object,
    original: bpy.types.Object,
    legacy: bpy.types.Object,
    upper: bpy.types.Object,
    side: str,
) -> None:
    """Restore the original liner through its own keys, using the old rim only for alignment."""
    basis = _world_key_points(original, "Basis")
    columns, profile = _eyeliner_open_profile(original, basis)
    span = float(columns[-1] - columns[0])
    legacy_points = _world_key_points(legacy, "blink")
    legacy_span = max(p.x for p in legacy_points) - min(p.x for p in legacy_points)
    if span < 0.75 * legacy_span:
        raise ValueError(f"{original.name} is narrower than the old closing line. Verify the original eyeliner.")
    profile -= 0.036 * span

    # Keep the open outline and UVs exactly as subdivided. Use the normalized
    # closed span only when needed to seat the very ends inside existing lids.
    _subdivide_eyeliner(original)
    basis = _world_key_points(original, "Basis")
    source = _build_skin_bvh(original)
    lo, hi = columns[0], columns[-1]
    lid_basis = _world_key_points(upper, "Basis")[:N_U + 1]
    lo = max(lo, min(p.x for p in lid_basis) + span * 0.004)
    hi = min(hi, max(p.x for p in lid_basis) - span * 0.012)
    if hi - lo < span * 0.82:
        raise ValueError(f"{original.name} does not align with the existing eye opening. Fit it by hand.")

    sign = 1.0 if side == "l" else -1.0
    inv = original.matrix_world.inverted()
    keys = CLOSED_KEYS_LEFT if side == "l" else CLOSED_KEYS_RIGHT
    lower = bpy.data.objects.get(f"head__eyelid_curtain_lower_{side}")
    crease = bpy.data.objects.get(f"head__eyelid_crease_{side}")
    ray_direction = Vector((0.0, 1.0, 0.0))
    ray_start = min(p.y for p in basis) - 2.0 * span

    def hit_depth(tree: BVHTree, x: float, z: float) -> Optional[float]:
        loc, _, _, _ = tree.ray_cast((x, ray_start, z), ray_direction)
        return loc.y if loc is not None else None

    for key in keys:
        row = sorted(_world_key_points(upper, key)[:N_U + 1], key=lambda p: p.x)
        xs = np.array([p.x for p in row])
        ys = np.array([p.y for p in row])
        seam = np.array([p.z for p in row]) + span * 0.009
        # A shallow closed arc, still anchored to the nose and temple. Taper
        # the correction before the ends so the original lid overlap remains.
        u = np.clip((xs - lo) / (hi - lo), 0.0, 1.0)
        u = u if sign > 0 else 1.0 - u
        inner_x = lo if sign > 0 else hi
        outer_x = inner_x + sign * 0.84 * (hi - lo)
        inner = np.interp(inner_x, xs, seam)
        outer = np.interp(outer_x, xs, seam) - 0.013 * span
        t = np.minimum(1.0, u / 0.90)
        curve = (1.0 - t) * inner + t * outer - 0.083 * span * 4.0 * t * (1.0 - t)
        ease = np.array([_smoothstep((v - 0.012) / 0.12) * _smoothstep((0.97 - v) / 0.17) for v in u])
        shift = np.clip(curve - seam, -0.036 * span, 0.10 * span) * ease
        if key == "happy":
            shift[:] = 0.0

        contact_surfaces = [_build_skin_bvh(skin, key)]
        for obj, upper_lid in ((upper, True), (lower, False), (crease, False)):
            if obj is None:
                continue
            layer = obj.data.shape_keys.key_blocks.get(key) if obj.data.shape_keys else None
            if layer is None:
                continue
            transform = obj.matrix_world.inverted()
            points = _world_key_points(obj, key)
            z_bottom, z_top = min(p.z for p in points), max(p.z for p in points)
            height = max(z_top - z_bottom, 1e-6)
            grid_rows = len(points) // (N_U + 1)
            for i, (vert, p) in enumerate(zip(layer.data, points)):
                if obj == crease:
                    weight = 1.0
                elif grid_rows * (N_U + 1) == len(points) and grid_rows > 1:
                    v = (i // (N_U + 1)) / (grid_rows - 1)
                    weight = 1.0 - _smoothstep(v / 0.74) if upper_lid else _smoothstep(v / 0.81)
                else:
                    z_weight = _smoothstep((p.z - z_bottom) / height)
                    weight = 1.0 - z_weight if upper_lid else z_weight
                p.z += weight * float(np.interp(p.x, xs, shift))
                if obj == crease:
                    u = np.clip((p.x - lo) / (hi - lo), 0.0, 1.0)
                    p.z += 0.0095 * span * math.sin(math.pi * u)
                    y = hit_depth(contact_surfaces[-1], p.x, p.z)
                    if y is not None and abs(y - p.y) < span * 0.035:
                        p.y = y - min(0.00018, span * 0.0032)
                vert.co = transform @ p
            obj.data.update()
            if obj != crease:
                contact_surfaces.append(_build_skin_bvh(obj, key))

        for vert, point in zip(original.data.shape_keys.key_blocks[key].data, basis):
            t_point = (point.x - columns[0]) / span
            x = float(lo + (hi - lo) * t_point)
            local_z = float(np.clip(
                point.z - np.interp(point.x, columns, profile), -0.162 * span, 0.144 * span
            ))
            taper = 0.55 + 0.45 * math.sin(math.pi * max(0.0, min(1.0, t_point))) ** 0.45
            thickness = 0.36 if key == "happy" else CLOSED_EYELINER_THICKNESS
            rim = float(np.interp(x, xs, seam + shift))
            offset = 0.0093 * span if key == "happy" else 0.0009 * span
            z = rim + offset + local_z * thickness * taper
            depths = [y for tree in contact_surfaces if (y := hit_depth(tree, x, z)) is not None]
            y = min(depths) if depths else float(np.interp(x, xs, ys))
            original_y = hit_depth(source, point.x, point.z)
            shell = min(max(point.y - original_y, 0.0), span * 0.065) if original_y is not None else 0.0
            clearance = min(span * 0.0053, 0.00040)
            vert.co = inv @ Vector((x, y - clearance + shell * 0.045, z))

    original.data.update()
    _bind_mesh_keys_to_vrm1(arm, original, keys)


def _compute_side_grid_params(
    side_name: str,
    sign: float,
    skin_obj: bpy.types.Object,
    lash_obj: Optional[bpy.types.Object],
    eye_bounds: Tuple[float, float, float, float, float, float],
    z_brow_min: float,
    crease_style: str = "moving_crease",
) -> Tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Return `(x_samples, y_upper, z_upper, z_top)` covering both lash span & upper rim."""
    if lash_obj is not None and lash_obj.data.shape_keys:
        kb_ref = lash_obj.data.shape_keys.key_blocks.get("blink")
        lash_xs = [(lash_obj.matrix_world @ v.co).x for v in kb_ref.data] if kb_ref else []
    else:
        lash_xs = []

    rim_x_min, rim_x_max, _, _ = _extract_upper_rim_bounds_and_curve(skin_obj, sign, eye_bounds, None)
    if lash_xs:
        x_lo = min(min(lash_xs), rim_x_min) - 0.0020
        x_hi = max(max(lash_xs), rim_x_max) + 0.0020
    else:
        x_lo = rim_x_min - 0.0020
        x_hi = rim_x_max + 0.0020

    x_samples = np.linspace(x_lo, x_hi, N_U + 1, dtype=np.float64)
    _, _, _, curve = _extract_upper_rim_bounds_and_curve(skin_obj, sign, eye_bounds, x_samples)
    assert curve is not None
    y_upper, z_upper = curve
    if crease_style == "moving_crease":
        z_top = z_upper + 0.0022
    else:
        z_top = np.minimum(z_upper + 0.0098, z_brow_min - 0.0045)
    return x_samples, y_upper, z_upper, z_top


def _finalize_head_addon_mesh(
    obj_name: str,
    basis_verts: List[Vector],
    n_u: int,
    n_v: int,
    mat: bpy.types.Material,
    arm: bpy.types.Object,
    ref_collections: List[bpy.types.Collection],
) -> bpy.types.Object:
    """Create quad grid object facing `-Y`, assign clean UVs, and rig to `head`."""
    cols = n_u + 1
    faces: List[Tuple[int, int, int, int]] = []
    for iv in range(n_v):
        for iu in range(n_u):
            v00 = iv * cols + iu
            v10 = iv * cols + (iu + 1)
            v11 = (iv + 1) * cols + (iu + 1)
            v01 = (iv + 1) * cols + iu
            faces.append((v00, v10, v11, v01))

    mesh = bpy.data.meshes.new(obj_name)
    mesh.from_pydata([tuple(p) for p in basis_verts], [], faces)
    mesh.update()

    mean_ny = sum(p.normal.y for p in mesh.polygons) / max(len(mesh.polygons), 1)
    if mean_ny > 0.0:
        bm = bmesh.new()
        bm.from_mesh(mesh)
        bmesh.ops.reverse_faces(bm, faces=bm.faces)
        bm.to_mesh(mesh)
        bm.free()
        mesh.update()

    for poly in mesh.polygons:
        poly.use_smooth = True

    uv_layer = mesh.uv_layers.new(name="UVMap")
    for poly in mesh.polygons:
        for li in poly.loop_indices:
            vi = mesh.loops[li].vertex_index
            iv = vi // cols
            iu = vi % cols
            uv_layer.data[li].uv = (iu / n_u, iv / n_v)

    mesh.materials.append(mat)
    obj = bpy.data.objects.new(obj_name, mesh)
    for col in ref_collections:
        col.objects.link(obj)
    if not ref_collections:
        bpy.context.scene.collection.objects.link(obj)

    obj["acc_texture_group"] = "head"
    obj.parent = arm
    obj.parent_type = "OBJECT"
    obj.matrix_parent_inverse = arm.matrix_world.inverted()

    vg = obj.vertex_groups.new(name="head")
    vg.add(list(range(len(mesh.vertices))), 1.0, "REPLACE")
    arm_mod = obj.modifiers.new(name="Armature", type="ARMATURE")
    arm_mod.object = arm

    obj.shape_key_add(name="Basis", from_mix=False)
    return obj


def _build_side_curtain_mesh(
    side_name: str,
    sign: float,
    arm: bpy.types.Object,
    skin_obj: bpy.types.Object,
    lash_obj: Optional[bpy.types.Object],
    curtain_mat: bpy.types.Material,
    x_samples: np.ndarray,
    y_upper: np.ndarray,
    z_upper: np.ndarray,
    z_top: np.ndarray,
    bvh_basis: BVHTree,
    bvh_closed: Dict[str, BVHTree],
    ref_collections: List[bpy.types.Collection],
    crease_style: str = "moving_crease",
) -> bpy.types.Object:
    """Create `head__eyelid_curtain_{l,r}` covering the crease band in closed poses via BVH."""
    obj_name = "head__eyelid_curtain_l" if side_name == "left" else "head__eyelid_curtain_r"

    u_arr = np.linspace(0.0, 1.0, N_U + 1, dtype=np.float64)
    u_sin = np.sin(math.pi * u_arr)
    ray_dir = Vector((0.0, 1.0, 0.0))

    # Basis coordinates: raycast basis skin BVH and park behind skin (invisible when open)
    basis_verts: List[Vector] = []
    basis_z_offset = 0.0008 if crease_style == "moving_crease" else 0.0020
    basis_y_offset = 0.0024 if crease_style == "moving_crease" else 0.0030
    for iv in range(N_V + 1):
        v = iv / N_V
        for iu in range(N_U + 1):
            x = float(x_samples[iu])
            z_b = float(z_upper[iu] + basis_z_offset + max(0.0010, z_top[iu] - z_upper[iu] - basis_z_offset) * v)
            hit_loc, _, _, _ = bvh_basis.ray_cast(Vector((x, -0.30, z_b)), ray_dir)
            y_base = float(hit_loc.y) if hit_loc is not None else float(y_upper[iu])
            basis_verts.append(Vector((x, y_base + basis_y_offset, z_b)))

    obj = _finalize_head_addon_mesh(
        obj_name, basis_verts, N_U, N_V, curtain_mat, arm, ref_collections
    )
    mesh = obj.data
    cols = N_U + 1

    key_names = CLOSED_KEYS_LEFT if side_name == "left" else CLOSED_KEYS_RIGHT
    for sk_name in key_names:
        base_pose = "blink" if sk_name in ("blinkLeft", "blinkRight") else sk_name
        bvh_k = bvh_closed[base_pose]
        y_lash, z_lash = _extract_closed_lash_curve(lash_obj, skin_obj, sk_name, sign, x_samples)
        bot_margin = 0.0036 if sk_name == "happy" else 0.0014
        z_bot = np.minimum(z_lash - bot_margin, z_upper - 0.0010)
        y_bot = y_lash + 0.00055

        y_top_skin = np.empty(N_U + 1, dtype=np.float64)
        for iu in range(N_U + 1):
            hit_top, _, _, _ = bvh_k.ray_cast(Vector((float(x_samples[iu]), -0.30, float(z_top[iu]))), ray_dir)
            y_top_skin[iu] = float(hit_top.y) if hit_top is not None else float(y_upper[iu])

        kb = obj.shape_key_add(name=sk_name, from_mix=False)
        kb.value = 0.0
        inv_omw = obj.matrix_world.inverted()

        for iv in range(N_V + 1):
            v = iv / N_V
            v_bulge = math.sin(math.pi * v)
            w_top = 1.0 if v <= 0.82 else (1.0 - _smoothstep((v - 0.82) / 0.18))
            for iu in range(N_U + 1):
                u = u_arr[iu]
                if u < 0.08:
                    w_side = _smoothstep(u / 0.08)
                elif u > 0.92:
                    w_side = _smoothstep((1.0 - u) / 0.08)
                else:
                    w_side = 1.0
                w_cover = w_top * w_side

                vi = iv * cols + iu
                x = float(x_samples[iu])
                z = float(z_bot[iu] * (1.0 - v) + z_top[iu] * v)
                t_y = v * v * (3.0 - 2.0 * v)
                y_dome = float(
                    y_bot[iu] * (1.0 - t_y)
                    + y_top_skin[iu] * t_y
                    - 0.0009 * v_bulge * (float(u_sin[iu]) ** 0.7)
                )

                hit_loc, _, _, _ = bvh_k.ray_cast(Vector((x, -0.30, z)), ray_dir)
                if hit_loc is not None:
                    if crease_style == "moving_crease":
                        y_over = float(hit_loc.y) + 0.00015
                    else:
                        y_over = float(hit_loc.y) - 0.00055 * w_cover + 0.00040 * (1.0 - w_cover)
                    if z >= float(z_upper[iu]) - 0.0010 or w_cover < 1.0:
                        y = y_over
                    else:
                        y = min(y_dome, y_over)
                else:
                    y = y_dome

                # Keep closed eyelash ribbon cleanly in front of the curtain around z_lash
                dz_above_lash = z - float(z_lash[iu])
                if dz_above_lash <= 0.0040:
                    w_lash = 1.0 - _smoothstep((dz_above_lash - 0.0012) / 0.0028)
                    y_behind_lash = float(y_lash[iu]) + 0.00050
                    y = max(y, y * (1.0 - w_lash) + y_behind_lash * w_lash)
                kb.data[vi].co = inv_omw @ Vector((x, y, z))

    mesh.update()
    return obj


def _build_side_crease_ribbon(
    side_name: str,
    sign: float,
    arm: bpy.types.Object,
    skin_obj: bpy.types.Object,
    curtain_obj: bpy.types.Object,
    lash_obj: Optional[bpy.types.Object],
    crease_mat: bpy.types.Material,
    x_samples: np.ndarray,
    y_upper: np.ndarray,
    z_upper: np.ndarray,
    bvh_basis: BVHTree,
    ref_collections: List[bpy.types.Collection],
) -> bpy.types.Object:
    """Build smooth moving double-eyelid crease ribbon tracking every blink & expression."""
    obj_name = "head__eyelid_crease_l" if side_name == "left" else "head__eyelid_crease_r"

    if lash_obj is not None and lash_obj.data.shape_keys:
        kb_ref = lash_obj.data.shape_keys.key_blocks.get("blink")
        lash_xs = [(lash_obj.matrix_world @ v.co).x for v in kb_ref.data] if kb_ref else []
    else:
        lash_xs = []

    if lash_xs:
        lash_min, lash_max = min(lash_xs), max(lash_xs)
        w_lash = max(lash_max - lash_min, 0.015)
        if sign > 0:
            x_lo = lash_min + 0.11 * w_lash
            x_hi = lash_max - 0.09 * w_lash
        else:
            x_lo = lash_min + 0.09 * w_lash
            x_hi = lash_max - 0.11 * w_lash
    else:
        span = float(x_samples[-2]) - float(x_samples[1])
        x_lo = float(x_samples[1]) + 0.10 * span
        x_hi = float(x_samples[-2]) - 0.10 * span

    x_crease = np.linspace(x_lo, x_hi, N_U + 1, dtype=np.float64)
    y_up_c = np.interp(x_crease, x_samples, y_upper)
    z_up_c = np.interp(x_crease, x_samples, z_upper)

    u_arr = np.linspace(0.0, 1.0, N_U + 1, dtype=np.float64)
    u_sin = np.maximum(0.0, np.sin(math.pi * u_arr))
    u_in = u_arr if sign > 0 else (1.0 - u_arr)  # 0 at inner corner, 1 at outer corner
    half_h = 0.00072 * (0.25 + 0.75 * (u_sin ** 0.55))

    # Gentle broad anime double-eyelid arch centered smoothly over the iris
    z_peak = float(np.percentile(z_up_c, 92)) + 0.0024
    peak_u = 0.48
    d_in = np.maximum(0.0, (peak_u - u_in) / peak_u)
    d_out = np.maximum(0.0, (u_in - peak_u) / (1.0 - peak_u))
    z_open = z_peak - 0.0068 * (d_in ** 2) - 0.0056 * (d_out ** 2)
    z_open = np.maximum(z_open, z_up_c + 0.0018)
    for _ in range(3):
        z_next = z_open.copy()
        z_next[1:-1] = 0.25 * z_open[:-2] + 0.50 * z_open[1:-1] + 0.25 * z_open[2:]
        z_open = z_next

    ray_dir = Vector((0.0, 1.0, 0.0))

    def _eval_surface_y(bvh: BVHTree, x: float, z: float, y_fallback: float, v: float, front_mm: float) -> float:
        hit_loc, _, _, _ = bvh.ray_cast(Vector((x, -0.30, z)), ray_dir)
        y_surf = float(hit_loc.y) if hit_loc is not None else y_fallback
        edge_t = 1.0 - abs(2.0 * v - 1.0)
        offset = 0.00012 + (front_mm / 1000.0 - 0.00012) * edge_t
        return y_surf - offset

    basis_verts: List[Vector] = []
    for iv in range(N_V_CREASE + 1):
        v = iv / N_V_CREASE
        for iu in range(N_U + 1):
            x = float(x_crease[iu])
            z = float(z_open[iu] + (2.0 * v - 1.0) * half_h[iu])
            y = _eval_surface_y(bvh_basis, x, z, float(y_up_c[iu]), v, front_mm=0.30)
            basis_verts.append(Vector((x, y, z)))

    obj = _finalize_head_addon_mesh(
        obj_name, basis_verts, N_U, N_V_CREASE, crease_mat, arm, ref_collections
    )
    cols = N_U + 1
    inv_omw = obj.matrix_world.inverted()

    # Closed-eye shape keys: follow curtain surface right above the closed lash arc
    closed_keys = CLOSED_KEYS_LEFT if side_name == "left" else CLOSED_KEYS_RIGHT
    for sk_name in closed_keys:
        bvh_curtain = _build_skin_bvh(curtain_obj, sk_name)
        y_lash, z_lash = _extract_closed_lash_curve(lash_obj, skin_obj, sk_name, sign, x_crease)
        z_center = z_lash + 0.0024 * (0.45 + 0.55 * (u_sin ** 0.5))

        kb = obj.shape_key_add(name=sk_name, from_mix=False)
        kb.value = 0.0
        for iv in range(N_V_CREASE + 1):
            v = iv / N_V_CREASE
            for iu in range(N_U + 1):
                vi = iv * cols + iu
                x = float(x_crease[iu])
                z = float(z_center[iu] + (2.0 * v - 1.0) * half_h[iu])
                hit_c, _, _, _ = bvh_curtain.ray_cast(Vector((x, -0.30, z)), ray_dir)
                if hit_c is not None:
                    edge_t = 1.0 - abs(2.0 * v - 1.0)
                    y = float(hit_c.y) - (0.00012 + 0.00023 * edge_t)
                else:
                    y = float(y_lash[iu]) - 0.00035
                kb.data[vi].co = inv_omw @ Vector((x, y, z))

    # Open-eye emotion shape keys: track brow/lid shifts on face surface
    emotion_dz = {
        "surprised": 0.0030 * (u_sin ** 0.6),
        "angry": (-0.0028 * (1.0 - u_in) + 0.0010 * u_in) * (0.35 + 0.65 * u_sin),
        "sad": (0.0018 * (1.0 - u_in) - 0.0026 * u_in) * (0.35 + 0.65 * u_sin),
    }
    for sk_name, dz_arr in emotion_dz.items():
        kb = obj.shape_key_add(name=sk_name, from_mix=False)
        kb.value = 0.0
        for iv in range(N_V_CREASE + 1):
            v = iv / N_V_CREASE
            for iu in range(N_U + 1):
                vi = iv * cols + iu
                x = float(x_crease[iu])
                z = float(z_open[iu] + dz_arr[iu] + (2.0 * v - 1.0) * half_h[iu])
                y = _eval_surface_y(bvh_basis, x, z, float(y_up_c[iu]), v, front_mm=0.30)
                kb.data[vi].co = inv_omw @ Vector((x, y, z))

    obj.data.update()
    all_keys = closed_keys + ("surprised", "angry", "sad")
    _bind_mesh_keys_to_vrm1(arm, obj, all_keys)
    return obj


def _bind_curtains_to_vrm1(
    arm: bpy.types.Object, left_obj: bpy.types.Object, right_obj: bpy.types.Object
) -> None:
    _bind_mesh_keys_to_vrm1(arm, left_obj, CLOSED_KEYS_LEFT)
    _bind_mesh_keys_to_vrm1(arm, right_obj, CLOSED_KEYS_RIGHT)


def _reset_all_shape_keys() -> None:
    for obj in bpy.data.objects:
        if obj.type == "MESH" and obj.data.shape_keys:
            for kb in obj.data.shape_keys.key_blocks[1:]:
                kb.value = 0.0


def _set_expression_pose(sk_name: Optional[str], value: float) -> None:
    _reset_all_shape_keys()
    if not sk_name or value <= 0.0:
        return
    for obj in bpy.data.objects:
        if obj.type == "MESH" and obj.data.shape_keys:
            kb = obj.data.shape_keys.key_blocks.get(sk_name)
            if kb is not None:
                kb.value = value


def _render_eyelid_qa_sheet(
    skin_obj: bpy.types.Object, out_path: str, eyeliners: list[bpy.types.Object], render_engine: str = "auto",
) -> None:
    """Render 6-panel close-up QA grid: Basis, Blink 0.5, Blink 1.0, Blink 3/4, Happy, Relaxed."""
    scene = bpy.context.scene
    orig_cam = scene.camera
    orig_res = (scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage)
    orig_vt = scene.view_settings.view_transform

    if not scene.world:
        scene.world = bpy.data.worlds.new("World")
    scene.world.use_nodes = True
    bg = next((n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg:
        bg.inputs["Color"].default_value = (0.91, 0.92, 0.96, 1.0)
        bg.inputs["Strength"].default_value = 1.0

    ldata = bpy.data.lights.new("EyelidQASun", type="SUN")
    ldata.energy = 2.0
    lobj = bpy.data.objects.new("EyelidQASun", ldata)
    lobj.rotation_euler = Vector((0.20, -0.30, -0.93)).normalized().to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(lobj)

    cam_data = bpy.data.cameras.new("EyelidQACam")
    cam_data.lens = 68.0
    cam_obj = bpy.data.objects.new("EyelidQACam", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    scene.view_settings.view_transform = "Standard"
    tw, th = 420, 320
    scene.render.resolution_x = tw
    scene.render.resolution_y = th
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"

    if eyeliners:
        points = [p for obj in eyeliners for p in _world_key_points(obj, "Basis")]
        target = Vector((
            0.5 * (min(p.x for p in points) + max(p.x for p in points)) if len(eyeliners) > 1 else 0.0,
            0.5 * (min(p.y for p in points) + max(p.y for p in points)),
            0.5 * (min(p.z for p in points) + max(p.z for p in points)) - 0.004,
        ))
    else:
        eye_l = _extract_eye_bounds_from_blink(skin_obj, 1.0)
        target = Vector((0.0, 0.5 * (eye_l[4] + eye_l[5]), 0.5 * (eye_l[2] + eye_l[3]) - 0.002))
    front_cam = Vector((0.0, target.y - 0.255, target.z + 0.004))
    oblique_cam = Vector((0.125, target.y - 0.215, target.z + 0.006))

    panels = [
        ("open", None, 0.0, front_cam),
        ("half_blink", "blink", 0.5, front_cam),
        ("full_blink", "blink", 1.0, front_cam),
        ("blink_3q", "blink", 1.0, oblique_cam),
        ("happy", "happy", 1.0, front_cam),
        ("relaxed", "relaxed", 1.0, front_cam),
    ]

    out_dir = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(out_dir, exist_ok=True)
    tiles: List[np.ndarray] = []
    tmp_files = set()

    def frame_paths():
        for label, sk_name, val, cam_pos in panels:
            _set_expression_pose(sk_name, val)
            bpy.context.view_layer.update()
            cam_obj.location = cam_pos
            cam_obj.rotation_euler = (target - cam_pos).normalized().to_track_quat("-Z", "Y").to_euler()
            tmp_p = os.path.join(out_dir, f"_tmp_eyelid_{label}.png")
            tmp_files.add(tmp_p)
            yield tmp_p

    try:
        for tmp_p in render_qa_frames(scene, frame_paths, render_engine):
            img = bpy.data.images.load(tmp_p, check_existing=False)
            img.colorspace_settings.name = "Non-Color"
            arr = np.array(img.pixels[:], dtype=np.float32).reshape((th, tw, 4))[::-1, :, :]
            tiles.append(arr)
            bpy.data.images.remove(img)

        _reset_all_shape_keys()
        cols, rows = 3, 2
        pad = 6
        cw = cols * tw + (cols - 1) * pad
        ch = rows * th + (rows - 1) * pad
        canvas = np.full((ch, cw, 4), [0.80, 0.82, 0.88, 1.0], dtype=np.float32)
        for idx, tile in enumerate(tiles):
            r = idx // cols
            c = idx % cols
            y0 = r * (th + pad)
            x0 = c * (tw + pad)
            canvas[y0 : y0 + th, x0 : x0 + tw] = tile

        out_img = bpy.data.images.new(os.path.basename(out_path), width=cw, height=ch, alpha=False)
        out_img.colorspace_settings.name = "Non-Color"
        out_img.pixels.foreach_set(canvas[::-1, :, :].ravel())
        out_img.filepath_raw = out_path
        out_img.file_format = "PNG"
        out_img.save()
        bpy.data.images.remove(out_img)
        print(f"Saved eyelid QA grid -> {out_path}")
    finally:
        _reset_all_shape_keys()
        for tp in tmp_files:
            if os.path.exists(tp):
                os.remove(tp)
        bpy.data.objects.remove(cam_obj, do_unlink=True)
        bpy.data.cameras.remove(cam_data)
        bpy.data.objects.remove(lobj, do_unlink=True)
        bpy.data.lights.remove(ldata)
        scene.camera = orig_cam
        scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = orig_res
        scene.view_settings.view_transform = orig_vt


def _install_curtains(
    arm: bpy.types.Object,
    skin_obj: bpy.types.Object,
    eyeliners: dict[str, list[bpy.types.Object]],
    crease_style: str,
) -> None:
    protected = {obj for group in eyeliners.values() for obj in group}
    protected.update(obj for obj in bpy.data.objects if obj.get(UPPER_EYELINER_SIDE) in ("l", "r"))
    _remove_eye_addons(arm, CURTAIN_OBJS + CREASE_OBJS)
    shade_synced = _sync_skin_shade_texture(skin_obj)
    eye_l = _extract_eye_bounds_from_blink(skin_obj, 1.0)
    eye_r = _extract_eye_bounds_from_blink(skin_obj, -1.0)
    z_brow_min = _find_eyebrow_min_z(skin_obj, max(eye_l[3], eye_r[3]))
    skin_rgb = _sample_upper_lid_skin_rgb(skin_obj, eye_l, eye_r)

    lash_l = next(iter(eyeliners["l"]), None)
    lash_r = next(iter(eyeliners["r"]), None)
    ref_obj = lash_l or skin_obj
    ref_cols = [c for c in ref_obj.users_collection if c != bpy.context.scene.collection]
    if not ref_cols:
        tex_head = bpy.data.collections.get("Tex_head")
        if tex_head is not None:
            ref_cols = [tex_head]

    xs_l, yu_l, zu_l, ztop_l = _compute_side_grid_params(
        "left", 1.0, skin_obj, lash_l, eye_l, z_brow_min, crease_style=crease_style
    )
    xs_r, yu_r, zu_r, ztop_r = _compute_side_grid_params(
        "right", -1.0, skin_obj, lash_r, eye_r, z_brow_min, crease_style=crease_style
    )

    erased_px = 0
    if crease_style == "moving_crease":
        erased_px = _erase_static_skin_crease_texture(
            skin_obj, eye_l, eye_r, xs_l, zu_l, xs_r, zu_r, z_brow_min, skin_rgb
        )

    curtain_mat = _build_curtain_material(skin_obj, skin_rgb, crease_style=crease_style)

    bvh_basis = _build_skin_bvh(skin_obj, None)
    calmed_count = _calm_skin_upper_eyelids(
        skin_obj,
        [
            ("left", 1.0, eye_l, xs_l, zu_l),
            ("right", -1.0, eye_r, xs_r, zu_r),
        ],
    )
    bvh_closed = {
        sk: _build_skin_bvh(skin_obj, sk)
        for sk in ("blink", "happy", "relaxed")
    }

    left_obj = _build_side_curtain_mesh(
        "left", 1.0, arm, skin_obj, lash_l, curtain_mat,
        xs_l, yu_l, zu_l, ztop_l, bvh_basis, bvh_closed, ref_cols, crease_style=crease_style,
    )
    right_obj = _build_side_curtain_mesh(
        "right", -1.0, arm, skin_obj, lash_r, curtain_mat,
        xs_r, yu_r, zu_r, ztop_r, bvh_basis, bvh_closed, ref_cols, crease_style=crease_style,
    )

    crease_meshes = _find_upper_crease_meshes(skin_obj, eye_l, eye_r, z_brow_min, protected)
    if crease_style == "moving_crease":
        tucked_crease = _park_upper_crease_meshes_permanently(crease_meshes)
        crease_mat = _build_crease_material(skin_obj, skin_rgb)
        _build_side_crease_ribbon(
            "left", 1.0, arm, skin_obj, left_obj, lash_l, crease_mat,
            xs_l, yu_l, zu_l, bvh_basis, ref_cols,
        )
        _build_side_crease_ribbon(
            "right", -1.0, arm, skin_obj, right_obj, lash_r, crease_mat,
            xs_r, yu_r, zu_r, bvh_basis, ref_cols,
        )
    else:
        tucked_crease = _tuck_upper_crease_meshes(arm, crease_meshes, lash_l, lash_r, skin_obj, xs_l, xs_r)

    # Only tuck secondary eye geometry when the primary liner is identified.
    open_eyes = _find_open_eye_meshes(protected)
    tucked_count = _tuck_open_eye_meshes_behind_curtain({
        side_name: obj for side_name, obj in open_eyes.items() if eyeliners[side_name[0]]
    })
    _bind_curtains_to_vrm1(arm, left_obj, right_obj)
    print(
        f"Installed curtain eyelids ({crease_style}): skin_rgb={skin_rgb} "
        f"shade_synced={shade_synced} erased_px={erased_px} calmed_skin_verts={calmed_count} "
        f"tucked_open_eye={tucked_count} tucked_crease_objs={tucked_crease}"
    )


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    parser = argparse.ArgumentParser(description="Install smooth quad curtain eyelids (Scheme A)")
    parser.add_argument("--blend", required=True)
    parser.add_argument("--backup-blend", default="")
    parser.add_argument("--restore-backup", action="store_true")
    parser.add_argument(
        "--crease-style",
        choices=("moving_crease", "clean", "soft_crease"),
        default="moving_crease",
    )
    parser.add_argument("--eyeliner-left", help="Verified original upper eyeliner mesh on the character's left")
    parser.add_argument("--eyeliner-right", help="Verified original upper eyeliner mesh on the character's right")
    parser.add_argument(
        "--migrate-legacy-eyeliner", action="store_true",
        help="Replace old closed-only liners without rebuilding a scene that already uses continuous eyeliner",
    )
    parser.add_argument("--out-vrm", default="")
    parser.add_argument("--out-vrm-check-json", default="")
    parser.add_argument("--render-engine", choices=("auto", "eevee", "cycles"), default="auto")
    parser.add_argument("--out-qa-before", default="")
    parser.add_argument("--out-qa-after", default="")
    args = parser.parse_args(argv)

    blend_abs = os.path.realpath(args.blend)
    backup = os.path.realpath(args.backup_blend) if args.backup_blend else None
    if backup == blend_abs:
        parser.error("--backup-blend must differ from --blend")
    source = backup if args.restore_backup and backup and os.path.isfile(backup) else blend_abs
    bpy.ops.wm.open_mainfile(filepath=source)
    arm = _find_armature()
    skin_obj = _find_head_skin_mesh()
    legacy = {
        side: obj for side, name in zip(("l", "r"), LEGACY_LASH_OBJS)
        if (obj := bpy.data.objects.get(name)) is not None
    }
    if args.migrate_legacy_eyeliner and not legacy:
        print("No old closed-only eyeliner meshes found. The working file was left intact.")
        return
    if legacy and not args.migrate_legacy_eyeliner:
        raise ValueError(
            "Found old closed-only liners. Inspect the current poses and use "
            "--migrate-legacy-eyeliner on a working copy when the existing lid coverage is sound."
        )
    explicit = {"l": args.eyeliner_left, "r": args.eyeliner_right}
    tagged = {obj.get(UPPER_EYELINER_SIDE) for obj in bpy.data.objects}
    buckets = {}
    if not legacy and any(not explicit[side] and side not in tagged for side in explicit):
        if any(obj.type == "MESH" and obj.get("acc_texture_group") == "head" for obj in bpy.data.objects):
            buckets = _classify_head_meshes()
    eyeliners = {
        side: _resolve_eyeliner(skin_obj, side, name, buckets.get(f"upper_lash_{side}", []))
        for side, name in explicit.items()
    }
    for side in legacy:
        if len(eyeliners[side]) != 1:
            flag = "left" if side == "l" else "right"
            raise ValueError(f"Legacy closed liner found. Pass --eyeliner-{flag} with the verified original mesh.")
    upper = {side: bpy.data.objects.get(name) for side, name in zip(("l", "r"), CURTAIN_OBJS)}
    for side in legacy:
        obj = upper[side]
        required = CLOSED_KEYS_LEFT if side == "l" else CLOSED_KEYS_RIGHT
        if obj is None or obj.type != "MESH" or not obj.data.shape_keys or not set(required).issubset(obj.data.shape_keys.key_blocks.keys()):
            raise ValueError(f"Side {side} needs an intact keyed eyelid before automatic liner migration.")

    refs = [group[0] for group in eyeliners.values() if group]
    if args.out_qa_before:
        _render_eyelid_qa_sheet(skin_obj, os.path.abspath(args.out_qa_before), refs, args.render_engine)

    for side, objects in eyeliners.items():
        for obj in objects:
            obj[UPPER_EYELINER_SIDE] = side
    for side, overlay in legacy.items():
        _migrate_legacy_liner(arm, skin_obj, eyeliners[side][0], overlay, upper[side], side)
    if legacy:
        _remove_eye_addons(arm, tuple(obj.name for obj in legacy.values()))
    if not legacy:
        _install_curtains(arm, skin_obj, eyeliners, args.crease_style)
    else:
        print("Original liners used in draft:", {side: eyeliners[side][0].name for side in legacy})
        print("Draft migration. Inspect lid coverage, liner contact and intermediate blinks before registration.")

    _reset_all_shape_keys()

    if backup and not os.path.exists(backup):
        os.makedirs(os.path.dirname(backup), exist_ok=True)
        shutil.copy2(blend_abs, backup)
        print(f"Created pre-eyelid-fix backup -> {backup}")
    bpy.ops.wm.save_as_mainfile(filepath=blend_abs)

    if args.out_qa_after:
        _render_eyelid_qa_sheet(skin_obj, os.path.abspath(args.out_qa_after), refs, args.render_engine)

    if args.out_vrm:
        vrm_abs = os.path.abspath(args.out_vrm)
        os.makedirs(os.path.dirname(vrm_abs), exist_ok=True)
        res = bpy.ops.export_scene.vrm(
            filepath=vrm_abs,
            export_invisibles=False,
            export_only_selections=False,
            armature_object_name=arm.name,
            ignore_warning=True,
        )
        if res != {"FINISHED"}:
            raise RuntimeError(f"VRM export failed: {res}")
        print(f"Exported VRM 1.0 -> {vrm_abs} (result={res})")
        if args.out_vrm_check_json:
            vrm_check = _inspect_vrm_binary(vrm_abs)
            chk_abs = os.path.abspath(args.out_vrm_check_json)
            os.makedirs(os.path.dirname(chk_abs), exist_ok=True)
            with open(chk_abs, "w", encoding="utf-8") as f:
                json.dump(vrm_check, f, indent=2, ensure_ascii=False)
            print(
                f"VRM check: expressions={vrm_check['expression_count']} "
                f"springs={vrm_check['spring_count']} colliders={vrm_check['collider_count']} "
                f"mtoon_mats={vrm_check['mtoon_material_count']}"
            )


if __name__ == "__main__":
    main()
