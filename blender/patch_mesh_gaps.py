# SPDX-License-Identifier: GPL-3.0-or-later
"""Idempotent Blender geometry & texture patcher: adds fitted midriff skin, closes skull back, and darkens hidden white hair cavity."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

import bmesh
import bpy
import numpy as np
from mathutils import Vector

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from blender.assemble import _render_three_view_comparison
from blender.render_preview import _setup_world_and_lights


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


def _remove_if_exists(name: str) -> None:
    obj = bpy.data.objects.get(name)
    if obj is not None:
        mesh = obj.data if obj.type == "MESH" else None
        bpy.data.objects.remove(obj, do_unlink=True)
        if mesh and mesh.users == 0:
            bpy.data.meshes.remove(mesh)


def _create_mtoon_skin_material(mat_name: str, img_name: str, pixels: np.ndarray, width: int, height: int) -> bpy.types.Material:
    old_mat = bpy.data.materials.get(mat_name)
    if old_mat is not None and old_mat.users == 0:
        bpy.data.materials.remove(old_mat)
    old_img = bpy.data.images.get(img_name)
    if old_img is not None and old_img.users == 0:
        bpy.data.images.remove(old_img)

    img = bpy.data.images.new(img_name, width=width, height=height, alpha=False)
    img.colorspace_settings.name = "Non-Color"
    img.pixels.foreach_set(pixels.ravel())
    img.pack()
    img.colorspace_settings.name = "sRGB"

    mat = bpy.data.materials.new(mat_name)
    ext = getattr(mat, "vrm_addon_extension", None)
    if not ext or not getattr(ext, "mtoon1", None):
        raise RuntimeError("VRM Add-on mtoon1 extension unavailable")
    m1 = ext.mtoon1
    m1.enabled = True
    m1.alpha_mode = "OPAQUE"
    m1.double_sided = True
    m1.pbr_metallic_roughness.base_color_factor = (1.0, 1.0, 1.0, 1.0)
    m1.pbr_metallic_roughness.base_color_texture.index.source = img

    v = m1.extensions.vrmc_materials_mtoon
    v.outline_width_mode = "none"
    v.shade_multiply_texture.index.source = img
    v.shade_color_factor = (0.91, 0.85, 0.86)
    v.shading_toony_factor = 0.82
    v.shading_shift_factor = -0.18
    v.gi_equalization_factor = 0.85
    v.parametric_rim_color_factor = (0.0, 0.0, 0.0)
    return mat


def _darken_hair_interior_textures(obj_names: List[str]) -> List[Dict[str, Any]]:
    logs: List[Dict[str, Any]] = []
    target_rgb = np.array([0.34, 0.25, 0.52], dtype=np.float32)
    for name in obj_names:
        obj = bpy.data.objects.get(name)
        if obj is None or not obj.data.materials:
            continue
        mat = obj.data.materials[0]
        ext = getattr(mat, "vrm_addon_extension", None)
        if not ext or not getattr(ext, "mtoon1", None):
            continue
        m1 = ext.mtoon1
        tex = getattr(m1.pbr_metallic_roughness.base_color_texture, "index", None)
        img = getattr(tex, "source", None) if tex else None
        if img is None:
            continue
        w, h = int(img.size[0]), int(img.size[1])
        img.colorspace_settings.name = "Non-Color"
        arr = np.array(img.pixels[:], dtype=np.float32).reshape((h, w, 4))
        rgb = arr[:, :, :3]
        min_c = rgb.min(axis=2)
        sat = rgb.max(axis=2) - min_c
        # Smooth blend mask for bright desaturated white pixels baked from face cutout
        white_mask = np.clip((min_c - 0.58) / 0.18, 0.0, 1.0) * np.clip((0.26 - sat) / 0.12, 0.0, 1.0)
        changed = int((white_mask > 0.05).sum())
        if changed > 0:
            arr[:, :, :3] = rgb * (1.0 - white_mask[:, :, None]) + target_rgb[None, None, :] * white_mask[:, :, None]
            img.pixels.foreach_set(arr.ravel())
            img.pack()
        img.colorspace_settings.name = "sRGB"
        logs.append({"object": name, "image": img.name, "size": [w, h], "pixels_darkened": changed})
    return logs


def _add_head_skull_back_cap() -> Optional[Dict[str, Any]]:
    _remove_if_exists("head_skull_back_cap")
    h_obj = bpy.data.objects.get("group_head_010")
    if h_obj is None:
        return None
    hmin, hmax = _bbox_of([h_obj])
    wx, wy, wz = hmax.x - hmin.x, hmax.y - hmin.y, hmax.z - hmin.z
    rx, ry, rz = 0.42 * wx, 0.36 * wy, 0.41 * wz
    center = Vector((0.5 * (hmin.x + hmax.x), hmin.y + 0.56 * wy, hmin.z + 0.48 * wz))

    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=32, v_segments=16, radius=1.0)
    for v in bm.verts:
        v.co = Vector((center.x + v.co.x * rx, center.y + v.co.y * ry, center.z + v.co.z * rz))
    for f in bm.faces:
        f.smooth = True

    mesh = bpy.data.meshes.new("head_skull_back_cap")
    bm.to_mesh(mesh)
    bm.free()
    mesh.uv_layers.new(name="UVMap")

    obj = bpy.data.objects.new("head_skull_back_cap", mesh)
    col = bpy.data.collections.get("Tex_head") or bpy.context.scene.collection
    col.objects.link(obj)
    obj["acc_texture_group"] = "head"
    obj["acc_physics_group"] = "fixed"
    obj["acc_source"] = "head"
    obj["acc_orig_name"] = "head_skull_back_cap"

    pix = np.zeros((64, 64, 4), dtype=np.float32)
    pix[:, :, :3] = [0.985, 0.805, 0.745]
    pix[:, :, 3] = 1.0
    mat = _create_mtoon_skin_material("head_skull_back_cap_mat", "head_skull_back_cap_base_color", pix, 64, 64)
    obj.data.materials.append(mat)
    return {"object": obj.name, "polygons": len(mesh.polygons), "center": [round(c, 4) for c in center]}


def _add_body_midriff_skin() -> Dict[str, Any]:
    _remove_if_exists("body_midriff_skin")
    # Fitted cross-sections strictly behind front X-belt (-0.18..-0.19) and inside back bodice/bow (-0.041)
    rings = [
        (1.090, 0.066, -0.158, -0.062),
        (1.050, 0.066, -0.163, -0.062),
        (1.015, 0.065, -0.165, -0.062),
        (0.985, 0.064, -0.164, -0.062),
        (0.955, 0.066, -0.161, -0.060),
        (0.925, 0.070, -0.156, -0.056),
        (0.885, 0.075, -0.145, -0.048),
    ]
    n_seg = 32
    bm = bmesh.new()
    uv_layer = bm.loops.layers.uv.new("UVMap")

    ring_verts: List[List[bmesh.types.BMVert]] = []
    for z, rx, y_front, y_back in rings:
        cy = 0.5 * (y_front + y_back)
        ry = 0.5 * (y_back - y_front)
        row: List[bmesh.types.BMVert] = []
        for i in range(n_seg):
            # theta = 0 is front (-Y), pi/2 is +X, pi is back (+Y)
            theta = (2.0 * math.pi * i) / n_seg
            x = rx * math.sin(theta)
            # Subtle anime tummy flattening along front centerline
            flat = 1.0 - 0.04 * math.exp(-((theta if theta <= math.pi else theta - 2.0 * math.pi) / 0.35) ** 2)
            y = cy - ry * math.cos(theta) * flat
            row.append(bm.verts.new((x, y, z)))
        ring_verts.append(row)

    bm.verts.ensure_lookup_table()
    n_rings = len(rings)
    for r in range(n_rings - 1):
        v0 = 1.0 - r / (n_rings - 1)
        v1 = 1.0 - (r + 1) / (n_rings - 1)
        for i in range(n_seg):
            ni = (i + 1) % n_seg
            u0 = i / n_seg
            u1 = (i + 1) / n_seg
            face = bm.faces.new((ring_verts[r][i], ring_verts[r + 1][i], ring_verts[r + 1][ni], ring_verts[r][ni]))
            face.smooth = True
            uvs = ((u0, v0), (u0, v1), (u1, v1), (u1, v0))
            for loop, uv in zip(face.loops, uvs):
                loop[uv_layer].uv = uv

    # Cap top and bottom cleanly
    top_ctr = bm.verts.new((0.0, 0.5 * (rings[0][2] + rings[0][3]), rings[0][0]))
    bot_ctr = bm.verts.new((0.0, 0.5 * (rings[-1][2] + rings[-1][3]), rings[-1][0]))
    for i in range(n_seg):
        ni = (i + 1) % n_seg
        f_top = bm.faces.new((ring_verts[0][i], ring_verts[0][ni], top_ctr))
        f_bot = bm.faces.new((ring_verts[-1][ni], ring_verts[-1][i], bot_ctr))
        for f in (f_top, f_bot):
            f.smooth = True
            for loop in f.loops:
                loop[uv_layer].uv = (0.5, 0.5)

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    mesh = bpy.data.meshes.new("body_midriff_skin")
    bm.to_mesh(mesh)
    bm.free()

    obj = bpy.data.objects.new("body_midriff_skin", mesh)
    col = bpy.data.collections.get("Tex_upper_body") or bpy.context.scene.collection
    col.objects.link(obj)
    obj["acc_texture_group"] = "upper_body"
    obj["acc_physics_group"] = "fixed"
    obj["acc_source"] = "body"
    obj["acc_orig_name"] = "body_midriff_skin"

    # Paint 256x256 warm peach anime skin texture matching chest/thighs + subtle rib/navel shading
    w, h = 256, 256
    arr = np.zeros((h, w, 4), dtype=np.float32)
    ys = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None]  # bottom->top in Blender pixel order
    xs = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :]
    base = np.array([0.962, 0.826, 0.802], dtype=np.float32)
    shade = np.array([0.915, 0.720, 0.715], dtype=np.float32)
    # Soft under-bust shadow near top edge (y ~ 0.90..1.0)
    top_sh = np.clip((ys - 0.80) / 0.20, 0.0, 1.0) * 0.35
    # Subtle soft navel indent near front u=0 (wrapped across x=0 and x=1), v ~ 0.42
    du = np.minimum(xs, 1.0 - xs)
    navel = np.exp(-((du / 0.022) ** 2 + ((ys - 0.42) / 0.032) ** 2)) * 0.45
    t = np.clip(top_sh + navel, 0.0, 0.65)[:, :, None]
    arr[:, :, :3] = base[None, None, :] * (1.0 - t) + shade[None, None, :] * t
    arr[:, :, 3] = 1.0

    mat = _create_mtoon_skin_material("body_midriff_skin_mat", "body_midriff_skin_base_color", arr, w, h)
    obj.data.materials.append(mat)
    return {"object": obj.name, "polygons": len(mesh.polygons), "z_range": [rings[-1][0], rings[0][0]]}


def _render_custom_4view(
    center: Vector,
    ortho_scale: float,
    views: Tuple[Tuple[str, Vector], ...],
    out_path: str,
    tw: int = 640,
    th: int = 640,
) -> None:
    scene = bpy.context.scene
    _setup_world_and_lights()
    cam = scene.objects.get("OrthoCam")
    if cam is None:
        cam_data = bpy.data.cameras.new("OrthoCam")
        cam_data.type = "ORTHO"
        cam = bpy.data.objects.new("OrthoCam", cam_data)
        scene.collection.objects.link(cam)
    scene.camera = cam
    cam.data.ortho_scale = ortho_scale
    cam.data.clip_start = 0.01
    cam.data.clip_end = 20.0

    scene.render.resolution_x = tw
    scene.render.resolution_y = th
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"

    out_dir = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(out_dir, exist_ok=True)
    tiles: List[np.ndarray] = []
    for label, offset in views:
        cam.location = center + offset
        cam.rotation_euler = (center - cam.location).normalized().to_track_quat("-Z", "Y").to_euler()
        tmp_path = os.path.join(out_dir, f"_tmp_{os.path.basename(out_path)}_{label}.png")
        scene.render.filepath = tmp_path
        bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(tmp_path, check_existing=False)
        img.colorspace_settings.name = "Non-Color"
        tiles.append(np.array(img.pixels[:], dtype=np.float32).reshape((th, tw, 4))[::-1, :, :])
        bpy.data.images.remove(img)
        os.remove(tmp_path)

    grid = np.concatenate(tiles, axis=1)[::-1, :, :].copy()
    out_img = bpy.data.images.new(os.path.basename(out_path), width=tw * len(views), height=th, alpha=False)
    out_img.colorspace_settings.name = "Non-Color"
    out_img.pixels.foreach_set(grid.ravel())
    out_img.filepath_raw = out_path
    out_img.file_format = "PNG"
    out_img.save()
    bpy.data.images.remove(out_img)
    print(f"Saved QA sheet -> {out_path}")


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    parser = argparse.ArgumentParser(description="Patch midriff skin, skull back cap, and hair interior white cavity")
    parser.add_argument("--blend", required=True)
    parser.add_argument("--dark-hair-interior", default="group_hair_045,group_hair_059")
    parser.add_argument("--qa-belly", default="")
    parser.add_argument("--qa-underhead", default="")
    parser.add_argument("--qa-three-view-ref", default="")
    parser.add_argument("--qa-three-view-out", default="")
    args = parser.parse_args(argv)

    bpy.ops.wm.open_mainfile(filepath=args.blend)

    hair_targets = [s.strip() for s in args.dark_hair_interior.split(",") if s.strip()]
    hair_logs = _darken_hair_interior_textures(hair_targets)
    skull_log = _add_head_skull_back_cap()
    midriff_log = _add_body_midriff_skin()

    bpy.ops.file.pack_all()
    bpy.ops.wm.save_as_mainfile(filepath=args.blend)

    summary = {
        "blend": args.blend,
        "hair_interior_darkened": hair_logs,
        "head_skull_back_cap": skull_log,
        "body_midriff_skin": midriff_log,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))

    if args.qa_belly:
        d = 2.0
        _render_custom_4view(
            Vector((0.0, -0.09, 0.99)),
            0.46,
            (
                ("front", Vector((0.0, -d, 0.0))),
                ("front_left", Vector((d * math.sin(0.6), -d * math.cos(0.6), 0.0))),
                ("front_right", Vector((-d * math.sin(0.6), -d * math.cos(0.6), 0.0))),
                ("back", Vector((0.0, d, 0.0))),
            ),
            args.qa_belly,
        )

    if args.qa_underhead:
        h_obj = bpy.data.objects.get("group_head_010")
        hmin, hmax = _bbox_of([h_obj] if h_obj else [o for o in bpy.context.scene.objects if o.type == "MESH"])
        hc = Vector((0.0, 0.5 * (hmin.y + hmax.y), hmin.z + 0.06))
        d = 1.6
        elev = math.radians(-28.0)
        dz = d * math.sin(elev)
        r = d * math.cos(elev)
        _render_custom_4view(
            hc,
            0.44,
            (
                ("front_up", Vector((0.0, -r, dz))),
                ("left_up", Vector((r, 0.0, dz))),
                ("back_up", Vector((0.0, r, dz))),
                ("right_up", Vector((-r, 0.0, dz))),
            ),
            args.qa_underhead,
        )

    if args.qa_three_view_ref and args.qa_three_view_out:
        all_meshes = [o for o in bpy.context.scene.objects if o.type == "MESH"]
        _setup_world_and_lights()
        _render_three_view_comparison(all_meshes, args.qa_three_view_ref, args.qa_three_view_out)


if __name__ == "__main__":
    main()
