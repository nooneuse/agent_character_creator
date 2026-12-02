# SPDX-License-Identifier: GPL-3.0-or-later
"""Reusable Blender utility to un-normalize textured part GLBs, seat Head onto Body, apply VRM 1.0 MToon, and render assembly QA."""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

import bpy
import numpy as np
from mathutils import Matrix, Vector

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from blender.render_preview import _render_4view_sheet, _setup_world_and_lights


def _bbox_of_objects(objs: List[bpy.types.Object]) -> Tuple[Vector, Vector]:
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


def _part_center_dims(obj: bpy.types.Object) -> Tuple[Vector, Vector]:
    pmin, pmax = _bbox_of_objects([obj])
    return 0.5 * (pmin + pmax), (pmax - pmin)


def _extract_classified_metadata(classified_blend: str) -> Dict[str, Any]:
    bpy.ops.wm.open_mainfile(filepath=classified_blend)
    meta: Dict[str, Any] = {}
    for col in bpy.data.collections:
        if not col.name.startswith("Tex_"):
            continue
        grp = col.name[len("Tex_") :]
        objs = [o for o in col.objects if o.type == "MESH"]
        if not objs:
            continue
        bmin, bmax = _bbox_of_objects(objs)
        parts: List[Dict[str, Any]] = []
        for o in objs:
            ctr, dims = _part_center_dims(o)
            parts.append(
                {
                    "name": o.name,
                    "orig_name": str(o.get("acc_orig_name", o.name)),
                    "source": str(o.get("acc_source", grp)),
                    "physics_group": str(o.get("acc_physics_group", "fixed")),
                    "center": ctr,
                    "dims": dims,
                    "polys": len(o.data.polygons),
                }
            )
        meta[grp] = {"bbox_min": bmin, "bbox_max": bmax, "parts": parts}
    return meta


def _import_glb_baked(glb_path: str) -> List[bpy.types.Object]:
    before = set(bpy.data.objects.keys())
    bpy.ops.import_scene.gltf(filepath=glb_path)
    imported = [bpy.data.objects[name] for name in bpy.data.objects.keys() if name not in before]
    meshes: List[bpy.types.Object] = []
    for obj in imported:
        if obj.type != "MESH":
            continue
        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)
        bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        obj.select_set(False)
        meshes.append(obj)
    for obj in imported:
        if obj.type != "MESH" and obj.name in bpy.data.objects:
            bpy.data.objects.remove(obj, do_unlink=True)
    return meshes


def _fit_objects_bbox(
    objs: List[bpy.types.Object],
    src_min: Vector,
    src_max: Vector,
    dst_min: Vector,
    dst_max: Vector,
) -> None:
    s_ctr = 0.5 * (src_min + src_max)
    d_ctr = 0.5 * (dst_min + dst_max)
    s_dim = src_max - src_min
    d_dim = dst_max - dst_min
    scale = Vector(
        (
            d_dim.x / max(s_dim.x, 1e-6),
            d_dim.y / max(s_dim.y, 1e-6),
            d_dim.z / max(s_dim.z, 1e-6),
        )
    )
    for obj in objs:
        mw = obj.matrix_world
        for v in obj.data.vertices:
            rel = (mw @ v.co) - s_ctr
            v.co = d_ctr + Vector((rel.x * scale.x, rel.y * scale.y, rel.z * scale.z))
        obj.matrix_world.identity()
        obj.data.update()


def _assign_physics_metadata(
    objs: List[bpy.types.Object],
    grp: str,
    ref_parts: List[Dict[str, Any]],
) -> None:
    """Match fitted textured sub-meshes to original classified parts for physics_group propagation."""
    pairs: List[Tuple[float, int, int]] = []
    fitted_info = [_part_center_dims(o) for o in objs]
    for i, (ctr, dims) in enumerate(fitted_info):
        for j, rp in enumerate(ref_parts):
            dist = (ctr - rp["center"]).length + 0.5 * (dims - rp["dims"]).length
            pairs.append((dist, i, j))
    pairs.sort(key=lambda x: x[0])

    used_i = set()
    used_j = set()
    assigned: Dict[int, Dict[str, Any]] = {}
    for dist, i, j in pairs:
        if i in used_i or j in used_j:
            continue
        used_i.add(i)
        used_j.add(j)
        assigned[i] = ref_parts[j]

    for i, obj in enumerate(objs):
        rp = assigned.get(i)
        if rp is None and ref_parts:
            ctr, dims = fitted_info[i]
            rp = min(
                ref_parts,
                key=lambda r: (ctr - r["center"]).length + 0.5 * (dims - r["dims"]).length,
            )
        obj["acc_texture_group"] = grp
        if rp:
            obj["acc_physics_group"] = rp["physics_group"]
            obj["acc_orig_name"] = rp["orig_name"]
            obj["acc_source"] = rp["source"]
        else:
            obj["acc_physics_group"] = "fixed"


def _find_base_color_image(mat: bpy.types.Material) -> Optional[bpy.types.Image]:
    if not mat or not mat.node_tree:
        return None
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf and "Base Color" in bsdf.inputs:
        bc_in = bsdf.inputs["Base Color"]
        if bc_in.is_linked:
            src = bc_in.links[0].from_node
            if src.type == "TEX_IMAGE" and src.image:
                return src.image
            for inp in src.inputs:
                if inp.is_linked and inp.links[0].from_node.type == "TEX_IMAGE" and inp.links[0].from_node.image:
                    return inp.links[0].from_node.image
    for node in nt.nodes:
        if node.type == "TEX_IMAGE" and node.image and "base_color" in node.image.name.lower():
            return node.image
    return None


def _convert_to_mtoon1(mat: bpy.types.Material, is_head: bool) -> None:
    if not mat:
        return
    base_img = _find_base_color_image(mat)
    ext = getattr(mat, "vrm_addon_extension", None)
    if not ext or not getattr(ext, "mtoon1", None):
        raise RuntimeError("VRM Add-on for Blender mtoon1 extension not available on material")

    m1 = ext.mtoon1
    m1.enabled = True
    m1.alpha_mode = "OPAQUE"
    m1.double_sided = True
    m1.pbr_metallic_roughness.base_color_factor = (1.0, 1.0, 1.0, 1.0)

    v = m1.extensions.vrmc_materials_mtoon
    v.outline_width_mode = "none"

    if base_img is not None:
        base_img.colorspace_settings.name = "sRGB"
        m1.pbr_metallic_roughness.base_color_texture.index.source = base_img
        v.shade_multiply_texture.index.source = base_img

    if is_head:
        v.shade_color_factor = (0.91, 0.85, 0.86)
        v.shading_toony_factor = 0.82
        v.shading_shift_factor = -0.18
        v.gi_equalization_factor = 0.85
        v.parametric_rim_color_factor = (0.0, 0.0, 0.0)
    else:
        v.shade_color_factor = (0.84, 0.82, 0.89)
        v.shading_toony_factor = 0.85
        v.shading_shift_factor = -0.10
        v.gi_equalization_factor = 0.78
        v.parametric_rim_color_factor = (0.10, 0.09, 0.16)
        v.parametric_rim_fresnel_power_factor = 4.0
        v.parametric_rim_lift_factor = 0.05


def _render_three_view_comparison(
    all_objs: List[bpy.types.Object],
    ref_image_path: str,
    out_path: str,
) -> None:
    bmin, bmax = _bbox_of_objects(all_objs)
    center = 0.5 * (bmin + bmax)
    dims = bmax - bmin
    span = max(dims.x, dims.y, dims.z, 0.01)

    scene = bpy.context.scene
    # Temporarily set bright white background & flat bright neutral lighting for comparison against white-bg concept sheet
    orig_bg_col = None
    orig_bg_str = None
    if scene.world and scene.world.node_tree:
        bg = next((n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND"), None)
        if bg:
            orig_bg_col = tuple(bg.inputs["Color"].default_value[:])
            orig_bg_str = float(bg.inputs["Strength"].default_value)
            bg.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
            bg.inputs["Strength"].default_value = 1.0

    cam = scene.objects.get("OrthoCam")
    if cam is None:
        cam_data = bpy.data.cameras.new("OrthoCam")
        cam_data.type = "ORTHO"
        cam = bpy.data.objects.new("OrthoCam", cam_data)
        scene.collection.objects.link(cam)
    scene.camera = cam
    cam.data.ortho_scale = span * 1.12
    cam.data.clip_start = 0.01
    cam.data.clip_end = span * 20.0

    tw, th = 640, 880
    scene.render.resolution_x = tw
    scene.render.resolution_y = th
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"

    out_dir = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(out_dir, exist_ok=True)
    dist = span * 4.0
    # concept_three_view order: Front, Left-profile (facing viewer-left), Back
    views = (
        ("front", Vector((0.0, -dist, 0.0))),
        ("side", Vector((dist, 0.0, 0.0))),
        ("back", Vector((0.0, dist, 0.0))),
    )
    tiles: List[np.ndarray] = []
    for label, offset in views:
        cam.location = center + offset
        cam.rotation_euler = (center - cam.location).normalized().to_track_quat("-Z", "Y").to_euler()
        tmp_tile = os.path.join(out_dir, f"_tmp_3v_{label}.png")
        scene.render.filepath = tmp_tile
        bpy.ops.render.render(write_still=True)
        img = bpy.data.images.load(tmp_tile, check_existing=False)
        img.colorspace_settings.name = "Non-Color"
        tiles.append(np.array(img.pixels[:], dtype=np.float32).reshape((th, tw, 4))[::-1, :, :])
        bpy.data.images.remove(img)
        os.remove(tmp_tile)

    if scene.world and scene.world.node_tree and orig_bg_col is not None:
        bg = next((n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND"), None)
        if bg:
            bg.inputs["Color"].default_value = orig_bg_col
            bg.inputs["Strength"].default_value = orig_bg_str

    model_row = np.concatenate(tiles, axis=1)  # height th, width 1920
    ref_img = bpy.data.images.load(ref_image_path, check_existing=False)
    ref_img.colorspace_settings.name = "Non-Color"
    target_w = model_row.shape[1]
    rw, rh = ref_img.size
    scaled_h = max(1, int(round(rh * (target_w / max(1, rw)))))
    ref_img.scale(target_w, scaled_h)
    ref_arr = np.array(ref_img.pixels[:], dtype=np.float32).reshape((scaled_h, target_w, 4))[::-1, :, :]
    bpy.data.images.remove(ref_img)

    div = np.full((8, target_w, 4), [0.80, 0.80, 0.85, 1.0], dtype=np.float32)
    comb = np.concatenate([ref_arr, div, model_row], axis=0)[::-1, :, :].copy()
    out_img = bpy.data.images.new(os.path.basename(out_path), width=comb.shape[1], height=comb.shape[0], alpha=False)
    out_img.colorspace_settings.name = "Non-Color"
    out_img.pixels.foreach_set(comb.ravel())
    out_img.filepath_raw = out_path
    out_img.file_format = "PNG"
    out_img.save()
    bpy.data.images.remove(out_img)
    print(f"Saved three-view comparison -> {out_path}")


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    parser = argparse.ArgumentParser(description="Assemble textured group GLBs into MToon character.blend")
    parser.add_argument("--classified-blend", required=True)
    parser.add_argument("--group-glb", action="append", required=True, help="GROUP=PATH pairs")
    parser.add_argument("--exclude-submeshes", default="", help="Comma-separated sub-mesh names to drop")
    parser.add_argument("--head-scale", type=float, default=0.70)
    parser.add_argument("--head-shift-x", type=float, default=0.0)
    parser.add_argument("--head-shift-y", type=float, default=0.0)
    parser.add_argument("--head-shift-z", type=float, default=0.0)
    parser.add_argument("--target-skull-height", type=float, default=1.56)
    parser.add_argument("--rotate-z-deg", type=float, default=-90.0)
    parser.add_argument("--out-blend", required=True)
    parser.add_argument("--out-params-json", required=True)
    parser.add_argument("--qa-4view", default="")
    parser.add_argument("--qa-closeup", default="")
    parser.add_argument("--qa-three-view-ref", default="")
    parser.add_argument("--qa-three-view-out", default="")
    args = parser.parse_args(argv)

    group_paths: Dict[str, str] = {}
    for item in args.group_glb:
        if "=" not in item:
            raise ValueError(f"Expected GROUP=PATH for --group-glb, got {item!r}")
        k, v = item.split("=", 1)
        group_paths[k.strip()] = v.strip()

    exclude_set = {s.strip() for s in args.exclude_submeshes.split(",") if s.strip()}

    ref_meta = _extract_classified_metadata(args.classified_blend)

    bpy.ops.wm.read_homefile(use_empty=True)
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)

    group_objs: Dict[str, List[bpy.types.Object]] = {}
    excluded_log: List[Dict[str, Any]] = []
    all_meshes: List[bpy.types.Object] = []

    for grp, path in group_paths.items():
        if grp not in ref_meta:
            raise KeyError(f"Group {grp!r} not found in classified blend ({sorted(ref_meta.keys())})")
        imported = _import_glb_baked(path)
        t_min, t_max = _bbox_of_objects(imported)

        kept: List[bpy.types.Object] = []
        for obj in imported:
            if obj.name in exclude_set:
                excluded_log.append(
                    {"group": grp, "name": obj.name, "polygons": len(obj.data.polygons)}
                )
                print(f"Excluded sub-mesh {obj.name} ({len(obj.data.polygons)} polys) from {grp}")
                bpy.data.objects.remove(obj, do_unlink=True)
            else:
                kept.append(obj)

        orig_min = ref_meta[grp]["bbox_min"]
        orig_max = ref_meta[grp]["bbox_max"]
        _fit_objects_bbox(kept, t_min, t_max, orig_min, orig_max)
        _assign_physics_metadata(kept, grp, ref_meta[grp]["parts"])

        col = bpy.data.collections.new(f"Tex_{grp}")
        bpy.context.scene.collection.children.link(col)
        for o in kept:
            for c in list(o.users_collection):
                c.objects.unlink(o)
            col.objects.link(o)

        group_objs[grp] = kept
        all_meshes.extend(kept)

    # Seat head + hair rigidly onto body neck (still in Tripo +X-facing coordinates)
    upper_objs = group_objs.get("upper_body", [])
    head_objs = group_objs.get("head", [])
    hair_objs = group_objs.get("hair", [])
    head_hair = head_objs + hair_objs
    if upper_objs and head_objs:
        u_min, u_max = _bbox_of_objects(upper_objs)
        neck_pts = [
            v.co.copy()
            for o in upper_objs
            for v in o.data.vertices
            if v.co.z > (u_max.z - 0.04)
        ]
        neck_x = sum(p.x for p in neck_pts) / len(neck_pts)
        neck_y = sum(p.y for p in neck_pts) / len(neck_pts)
        neck_z_max = max(p.z for p in neck_pts)

        h_min, h_max = _bbox_of_objects(head_objs)
        socket = Vector(
            (
                h_min.x + 0.42 * (h_max.x - h_min.x),
                0.5 * (h_min.y + h_max.y),
                h_min.z,
            )
        )
        target_socket = Vector(
            (
                neck_x + 0.012 + args.head_shift_x,
                neck_y + args.head_shift_y,
                neck_z_max - 0.030 + args.head_shift_z,
            )
        )
        for o in head_hair:
            for v in o.data.vertices:
                v.co = target_socket + (v.co - socket) * args.head_scale
            o.data.update()

    # Rotate +X facing -> VRM -Y facing
    rot_mat = Matrix.Rotation(math.radians(args.rotate_z_deg), 4, "Z")
    for o in all_meshes:
        for v in o.data.vertices:
            v.co = rot_mat @ v.co
        o.data.update()

    # Center X around body midline, ground Z = 0, scale skull top to target_skull_height
    body_only = group_objs.get("upper_body", []) + group_objs.get("lower_body", [])
    b_min, b_max = _bbox_of_objects(body_only or all_meshes)
    body_cx = 0.5 * (b_min.x + b_max.x)
    _, full_max_all = _bbox_of_objects(all_meshes)
    full_min_all, _ = _bbox_of_objects(all_meshes)
    if head_objs:
        _, skull_max = _bbox_of_objects(head_objs)
        top_z = skull_max.z
    else:
        top_z = full_max_all.z
    meter_scale = args.target_skull_height / max(top_z - full_min_all.z, 1e-6)
    z_floor = full_min_all.z

    for o in all_meshes:
        for v in o.data.vertices:
            v.co = Vector(
                (
                    (v.co.x - body_cx) * meter_scale,
                    v.co.y * meter_scale,
                    (v.co.z - z_floor) * meter_scale,
                )
            )
        o.data.update()

    # Convert all materials to VRM 1.0 MToon
    converted_mats = set()
    head_mat_names = {s.material.name for o in head_objs for s in o.material_slots if s.material}
    for o in all_meshes:
        for s in o.material_slots:
            mat = s.material
            if not mat or mat.name in converted_mats:
                continue
            converted_mats.add(mat.name)
            _convert_to_mtoon1(mat, is_head=(mat.name in head_mat_names))

    # Pack images & save character.blend
    bpy.ops.file.pack_all()
    os.makedirs(os.path.dirname(os.path.abspath(args.out_blend)), exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=args.out_blend)
    print(f"Saved assembled character blend -> {args.out_blend}")

    # Collect stats & persist assembly_params.json
    fmin, fmax = _bbox_of_objects(all_meshes)
    _, skmax = _bbox_of_objects(head_objs or all_meshes)
    tex_stats: Dict[str, Any] = {}
    phys_stats: Dict[str, Any] = {}
    for grp, objs in sorted(group_objs.items()):
        tex_stats[grp] = {
            "parts": len(objs),
            "polygons": sum(len(o.data.polygons) for o in objs),
        }
    for o in all_meshes:
        pg = str(o.get("acc_physics_group", "fixed"))
        d = phys_stats.setdefault(pg, {"parts": 0, "polygons": 0})
        d["parts"] += 1
        d["polygons"] += len(o.data.polygons)

    params_doc = {
        "head_scale": args.head_scale,
        "head_shift": [args.head_shift_x, args.head_shift_y, args.head_shift_z],
        "target_skull_height": args.target_skull_height,
        "rotate_z_deg": args.rotate_z_deg,
        "meter_scale": round(meter_scale, 6),
        "skull_top_z_m": round(skmax.z, 4),
        "total_height_m": round(fmax.z - fmin.z, 4),
        "bbox_min_m": [round(fmin.x, 4), round(fmin.y, 4), round(fmin.z, 4)],
        "bbox_max_m": [round(fmax.x, 4), round(fmax.y, 4), round(fmax.z, 4)],
        "excluded_submeshes": excluded_log,
        "mtoon_materials_converted": len(converted_mats),
        "texture_groups": tex_stats,
        "physics_groups": phys_stats,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out_params_json)), exist_ok=True)
    with open(args.out_params_json, "w", encoding="utf-8") as f:
        json.dump(params_doc, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"Wrote assembly params -> {args.out_params_json}")

    # QA renders
    _setup_world_and_lights()
    if args.qa_4view:
        _render_4view_sheet(fmin, fmax, args.qa_4view, 640, 880)
    if args.qa_closeup and head_objs:
        cmin, cmax = _bbox_of_objects(head_objs)
        cmin.z = max(0.0, cmin.z - 0.16)
        cmax.z = fmax.z + 0.02
        cmin.x -= 0.10
        cmax.x += 0.10
        _render_4view_sheet(cmin, cmax, args.qa_closeup, 640, 640)
    if args.qa_three_view_ref and args.qa_three_view_out:
        _render_three_view_comparison(all_meshes, args.qa_three_view_ref, args.qa_three_view_out)


if __name__ == "__main__":
    main()
