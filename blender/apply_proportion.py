# SPDX-License-Identifier: GPL-3.0-or-later
"""Export separated body/head preview GLBs and apply user head-body proportion adjustments back to character.blend."""

from __future__ import annotations

import argparse
import json
import math
import os
import shutil
import sys
from typing import Any, Dict, List, Optional, Tuple

import bpy
from mathutils import Matrix, Vector


HEAD_COLLECTIONS = ("Tex_head", "Tex_hair")
BODY_COLLECTIONS = ("Tex_upper_body", "Tex_lower_body", "Tex_accessories")


def _collection_meshes(names: Tuple[str, ...]) -> List[bpy.types.Object]:
    out: List[bpy.types.Object] = []
    seen = set()
    for cname in names:
        col = bpy.data.collections.get(cname)
        if not col:
            continue
        for obj in col.objects:
            if obj.type == "MESH" and obj.name not in seen:
                seen.add(obj.name)
                out.append(obj)
    return out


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


def _compute_metrics(
    head_only: List[bpy.types.Object],
    head_and_hair: List[bpy.types.Object],
    body_objs: List[bpy.types.Object],
) -> Dict[str, Any]:
    b_min, b_max = _bbox_of(body_objs)
    h_min, h_max = _bbox_of(head_only or head_and_hair)
    all_min, all_max = _bbox_of(head_and_hair + body_objs)
    head_h = max(h_max.z - h_min.z, 1e-6)
    skull_total = max(h_max.z - all_min.z, 1e-6)
    return {
        "body_z_min": round(b_min.z, 4),
        "chin_z_m": round(h_min.z, 4),
        "skull_z_max": round(h_max.z, 4),
        "head_height_m": round(head_h, 4),
        "skull_total_height_m": round(skull_total, 4),
        "full_total_height_m": round(all_max.z - all_min.z, 4),
        "heads_tall": round(skull_total / head_h, 2),
    }


def _compute_neck_pivot(upper_objs: List[bpy.types.Object]) -> Vector:
    u_min, u_max = _bbox_of(upper_objs)
    neck_pts = [
        o.matrix_world @ v.co
        for o in upper_objs
        for v in o.data.vertices
        if (o.matrix_world @ v.co).z > (u_max.z - 0.05)
    ]
    if not neck_pts:
        return Vector((0.0, 0.0, u_max.z))
    nx = sum(p.x for p in neck_pts) / len(neck_pts)
    ny = sum(p.y for p in neck_pts) / len(neck_pts)
    nz = max(p.z for p in neck_pts)
    return Vector((round(nx, 5), round(ny, 5), round(nz, 5)))


def _find_material_base_image(mat: bpy.types.Material) -> Optional[bpy.types.Image]:
    ext = getattr(mat, "vrm_addon_extension", None)
    if ext and getattr(ext, "mtoon1", None):
        m1 = ext.mtoon1
        pbr_tex = getattr(m1.pbr_metallic_roughness.base_color_texture, "index", None)
        if pbr_tex and getattr(pbr_tex, "source", None):
            return pbr_tex.source
        v = m1.extensions.vrmc_materials_mtoon
        shade_tex = getattr(v.shade_multiply_texture, "index", None)
        if shade_tex and getattr(shade_tex, "source", None):
            return shade_tex.source
    if mat.node_tree:
        for n in mat.node_tree.nodes:
            if n.type == "TEX_IMAGE" and n.image and "base_color" in n.image.name.lower():
                return n.image
    return None


def _convert_scene_to_preview_pbr() -> None:
    """In-memory conversion from MToon1 to clean matte Principled BSDF for Three.js GLB preview, leaving PBR gloss intact."""
    seen = set()
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH":
            continue
        for slot in obj.material_slots:
            mat = slot.material
            if not mat or mat.name in seen:
                continue
            seen.add(mat.name)
            ext = getattr(mat, "vrm_addon_extension", None)
            mtoon_enabled = bool(ext and getattr(ext, "mtoon1", None) and ext.mtoon1.enabled)
            has_bsdf = bool(mat.node_tree and any(n.type == "BSDF_PRINCIPLED" for n in mat.node_tree.nodes))
            if str(mat.get("acc_material_mode") or "") == "pbr_gloss" and not mtoon_enabled and has_bsdf:
                continue
            base_img = _find_material_base_image(mat)
            if ext and getattr(ext, "mtoon1", None):
                ext.mtoon1.enabled = False
            mat.use_nodes = True
            mat.use_backface_culling = False
            nt = mat.node_tree
            nt.nodes.clear()
            out = nt.nodes.new("ShaderNodeOutputMaterial")
            bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
            bsdf.inputs["Roughness"].default_value = 0.88
            if "Specular IOR Level" in bsdf.inputs:
                bsdf.inputs["Specular IOR Level"].default_value = 0.08
            if base_img is not None:
                base_img.colorspace_settings.name = "sRGB"
                tex = nt.nodes.new("ShaderNodeTexImage")
                tex.image = base_img
                nt.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
            else:
                bsdf.inputs["Base Color"].default_value = (0.76, 0.78, 0.84, 1.0)
            nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])


def _export_selected_glb(objs: List[bpy.types.Object], out_path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    bpy.ops.object.select_all(action="DESELECT")
    for obj in objs:
        obj.select_set(True)
    bpy.ops.export_scene.gltf(
        filepath=out_path,
        use_selection=True,
        export_format="GLB",
        export_yup=True,
        export_texcoords=True,
        export_extras=True,
        export_materials="EXPORT",
    )


def cmd_export_preview(args: argparse.Namespace) -> None:
    refresh = args.preserve_proportion and os.path.isfile(args.out_state_json)
    if refresh and (args.overwrite_base or args.reset_params or not os.path.isfile(args.base_blend)):
        raise ValueError("Preserving proportions requires the original assembly baseline")
    if args.overwrite_base or not os.path.exists(args.base_blend):
        os.makedirs(os.path.dirname(os.path.abspath(args.base_blend)), exist_ok=True)
        shutil.copy2(args.character_blend, args.base_blend)
        print(f"Created/updated baseline blend -> {args.base_blend}")

    bpy.ops.wm.open_mainfile(filepath=args.base_blend)

    head_only = _collection_meshes(("Tex_head",))
    head_objs = _collection_meshes(HEAD_COLLECTIONS)
    body_objs = _collection_meshes(BODY_COLLECTIONS)
    if not head_objs or not body_objs:
        raise RuntimeError("Baseline blend missing Tex_head/Tex_hair or body collections")

    if refresh:
        # A repaired neck can have a new highest vertex. Its original pivot still
        # defines both the head GLB origin and the saved head/body transform.
        with open(args.out_state_json, encoding="utf-8") as f:
            saved = json.load(f)
        x, y, z = saved["pivot_world"]
        valid = all(type(v) in (int, float) and math.isfinite(v) for v in (x, y, z))
        if not valid or saved.get("pivot_three") != [x, z, -y]:
            raise ValueError("Invalid or inconsistent saved neck pivot")
        pivot = Vector((x, y, z))
    else:
        upper_objs = _collection_meshes(("Tex_upper_body",)) or body_objs
        pivot = _compute_neck_pivot(upper_objs)
        metrics = _compute_metrics(head_only, head_objs, body_objs)

    _convert_scene_to_preview_pbr()

    _export_selected_glb(body_objs, args.out_body_glb)
    print(f"Exported preview body GLB -> {args.out_body_glb}")

    # Shift head + hair so neck pivot sits at (0, 0, 0) for interactive pivot transforms in Three.js
    for obj in head_objs:
        for v in obj.data.vertices:
            v.co = (obj.matrix_world @ v.co) - pivot
        obj.matrix_world.identity()
        obj.data.update()

    _export_selected_glb(head_objs, args.out_head_glb)
    print(f"Exported preview head GLB -> {args.out_head_glb}")

    if refresh:
        return  # Keep the exact saved parameters, measurements and any extra fields.

    existing_params = {
        "scale_mul": 1.0,
        "head_scale_width": 1.0,
        "head_scale_depth": 1.0,
        "head_scale_height": 1.0,
        "body_scale_mul": 1.0,
        "body_scale_width": 1.0,
        "body_scale_depth": 1.0,
        "body_scale_height": 1.0,
        "offset_front_m": 0.0,
        "offset_up_m": 0.0,
        "offset_right_m": 0.0,
        "pitch_deg": 0.0,
    }
    if not args.reset_params and os.path.exists(args.out_state_json):
        try:
            old = json.loads(open(args.out_state_json, "r", encoding="utf-8").read())
            if isinstance(old.get("params"), dict):
                existing_params.update(old["params"])
        except Exception:
            pass

    state = {
        "pivot_world": [round(pivot.x, 5), round(pivot.y, 5), round(pivot.z, 5)],
        "pivot_three": [round(pivot.x, 5), round(pivot.z, 5), round(-pivot.y, 5)],
        "metrics": metrics,
        "params": existing_params,
    }
    os.makedirs(os.path.dirname(os.path.abspath(args.out_state_json)), exist_ok=True)
    with open(args.out_state_json, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(json.dumps(state, ensure_ascii=False, indent=2))


def cmd_apply(args: argparse.Namespace) -> None:
    with open(args.state_json, "r", encoding="utf-8") as f:
        state = json.load(f)
    pivot = Vector(state["pivot_world"])

    bpy.ops.wm.open_mainfile(filepath=args.base_blend)
    head_only = _collection_meshes(("Tex_head",))
    head_objs = _collection_meshes(HEAD_COLLECTIONS)
    body_objs = _collection_meshes(BODY_COLLECTIONS)

    b_w = float(args.body_scale_mul) * float(args.body_scale_width)
    b_d = float(args.body_scale_mul) * float(args.body_scale_depth)
    b_h = float(args.body_scale_mul) * float(args.body_scale_height)
    for obj in body_objs:
        mw = obj.matrix_world
        for v in obj.data.vertices:
            w = mw @ v.co
            v.co = Vector((w.x * b_w, w.y * b_d, w.z * b_h))
        obj.matrix_world.identity()
        obj.data.update()

    scaled_pivot = Vector((pivot.x * b_w, pivot.y * b_d, pivot.z * b_h))
    h_w = float(args.scale_mul) * float(args.head_scale_width)
    h_d = float(args.scale_mul) * float(args.head_scale_depth)
    h_h = float(args.scale_mul) * float(args.head_scale_height)
    rot_x = Matrix.Rotation(math.radians(args.pitch_deg), 4, "X")
    delta = Vector((args.offset_right_m, -args.offset_front_m, args.offset_up_m))
    for obj in head_objs:
        mw = obj.matrix_world
        for v in obj.data.vertices:
            w = mw @ v.co
            rel = w - pivot
            scaled_rel = Vector((rel.x * h_w, rel.y * h_d, rel.z * h_h))
            v.co = scaled_pivot + delta + (rot_x @ scaled_rel)
        obj.matrix_world.identity()
        obj.data.update()

    os.makedirs(os.path.dirname(os.path.abspath(args.out_blend)), exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=args.out_blend)

    metrics = _compute_metrics(head_only, head_objs, body_objs)
    all_min, all_max = _bbox_of(head_objs + body_objs)

    state["params"] = {
        "scale_mul": round(float(args.scale_mul), 4),
        "head_scale_width": round(float(args.head_scale_width), 4),
        "head_scale_depth": round(float(args.head_scale_depth), 4),
        "head_scale_height": round(float(args.head_scale_height), 4),
        "body_scale_mul": round(float(args.body_scale_mul), 4),
        "body_scale_width": round(float(args.body_scale_width), 4),
        "body_scale_depth": round(float(args.body_scale_depth), 4),
        "body_scale_height": round(float(args.body_scale_height), 4),
        "offset_front_m": round(float(args.offset_front_m), 5),
        "offset_up_m": round(float(args.offset_up_m), 5),
        "offset_right_m": round(float(args.offset_right_m), 5),
        "pitch_deg": round(float(args.pitch_deg), 2),
    }
    state["current_metrics"] = metrics
    with open(args.state_json, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False, indent=2)
        f.write("\n")

    if args.out_params_json and os.path.exists(args.out_params_json):
        with open(args.out_params_json, "r", encoding="utf-8") as f:
            asm = json.load(f)
        asm["proportion_adjustment"] = state["params"]
        asm["skull_top_z_m"] = metrics["skull_z_max"]
        asm["total_height_m"] = metrics["full_total_height_m"]
        asm["heads_tall"] = metrics["heads_tall"]
        asm["bbox_min_m"] = [round(all_min.x, 4), round(all_min.y, 4), round(all_min.z, 4)]
        asm["bbox_max_m"] = [round(all_max.x, 4), round(all_max.y, 4), round(all_max.z, 4)]
        with open(args.out_params_json, "w", encoding="utf-8") as f:
            json.dump(asm, f, ensure_ascii=False, indent=2)
            f.write("\n")

    print(json.dumps({"saved_blend": args.out_blend, "params": state["params"], "metrics": metrics}, ensure_ascii=False))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Interactive proportion preview exporter & applier")
    sub = parser.add_subparsers(dest="command", required=True)

    p_exp = sub.add_parser("export-preview")
    p_exp.add_argument("--character-blend", required=True)
    p_exp.add_argument("--base-blend", required=True)
    p_exp.add_argument("--out-body-glb", required=True)
    p_exp.add_argument("--out-head-glb", required=True)
    p_exp.add_argument("--out-state-json", required=True)
    p_exp.add_argument("--overwrite-base", action="store_true")
    p_exp.add_argument("--preserve-proportion", action="store_true",
                       help="Refresh materials in the existing preview coordinate frame")
    p_exp.add_argument(
        "--reset-params",
        action="store_true",
        help="Reset proportion_state params to identity (1.0 / 0.0) when rebasing from an already-proportioned blend",
    )
    p_exp.set_defaults(func=cmd_export_preview)

    p_app = sub.add_parser("apply")
    p_app.add_argument("--base-blend", required=True)
    p_app.add_argument("--state-json", required=True)
    p_app.add_argument("--out-blend", required=True)
    p_app.add_argument("--out-params-json", default="")
    p_app.add_argument("--scale-mul", type=float, default=1.0)
    p_app.add_argument("--head-scale-width", type=float, default=1.0)
    p_app.add_argument("--head-scale-depth", type=float, default=1.0)
    p_app.add_argument("--head-scale-height", type=float, default=1.0)
    p_app.add_argument("--body-scale-mul", type=float, default=1.0)
    p_app.add_argument("--body-scale-width", type=float, default=1.0)
    p_app.add_argument("--body-scale-depth", type=float, default=1.0)
    p_app.add_argument("--body-scale-height", type=float, default=1.0)
    p_app.add_argument("--offset-front-m", type=float, default=0.0)
    p_app.add_argument("--offset-up-m", type=float, default=0.0)
    p_app.add_argument("--offset-right-m", type=float, default=0.0)
    p_app.add_argument("--pitch-deg", type=float, default=0.0)
    p_app.set_defaults(func=cmd_apply)

    return parser


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
