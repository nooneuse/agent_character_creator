# SPDX-License-Identifier: GPL-3.0-or-later
"""Classify segmented head/body GLBs into Texture + Physics groups, nudge floating accessories, export 5 group GLBs, and render QA sheets."""

from __future__ import annotations

import argparse
import colorsys
import json
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

import bpy
from mathutils import Vector

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO_ROOT not in sys.path:
    sys.path.insert(0, REPO_ROOT)

from blender.render_preview import _render_4view_sheet, _setup_world_and_lights
from server.rig_groups import rig_roles_by_part


TEX_COLORS: Dict[str, Tuple[float, float, float]] = {
    "head": (0.95, 0.72, 0.56),
    "hair": (0.35, 0.45, 0.95),
    "upper_body": (0.92, 0.30, 0.55),
    "lower_body": (0.20, 0.78, 0.72),
    "accessories": (0.96, 0.78, 0.18),
}

PHYS_COLORS: Dict[str, Tuple[float, float, float]] = {
    "fixed": (0.62, 0.65, 0.70),
    "swing_hair": (0.28, 0.50, 0.98),
    "swing_skirt": (0.95, 0.32, 0.45),
    "swing_tail": (0.25, 0.85, 0.42),
    "swing_ribbons": (0.98, 0.72, 0.16),
}

MAT_COLORS: Dict[str, Tuple[float, float, float]] = {
    "head": (0.95, 0.72, 0.56),
    "hair": (0.35, 0.45, 0.95),
    "upper_clothes": (0.92, 0.30, 0.55),
    "upper_accessories": (0.98, 0.58, 0.18),
    "upper_skin": (0.99, 0.80, 0.72),
    "lower_clothes": (0.20, 0.78, 0.72),
    "lower_accessories": (0.96, 0.82, 0.22),
    "lower_skin": (0.96, 0.74, 0.65),
    "accessories": (0.68, 0.42, 0.96),
}


def _default_mat_group(tex_grp: str) -> str:
    if tex_grp == "upper_body":
        return "upper_clothes"
    if tex_grp == "lower_body":
        return "lower_clothes"
    return tex_grp


def _clear_scene() -> None:
    bpy.ops.wm.read_homefile(use_empty=True)
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)


def _import_tagged(glb_path: str, prefix: str) -> List[bpy.types.Object]:
    before = set(bpy.data.objects.keys())
    bpy.ops.import_scene.gltf(filepath=glb_path)
    imported = [bpy.data.objects[name] for name in bpy.data.objects.keys() if name not in before]
    meshes: List[bpy.types.Object] = []
    for obj in imported:
        orig_name = obj.name
        if obj.type != "MESH":
            # Keep parent hierarchy transforms baked into children before removing empties
            continue
        # Bake world transform into mesh vertices & reset object transform cleanly
        bpy.context.view_layer.objects.active = obj
        obj.select_set(True)
        bpy.ops.object.parent_clear(type="CLEAR_KEEP_TRANSFORM")
        bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
        obj.select_set(False)
        obj["acc_source"] = prefix
        obj["acc_orig_name"] = orig_name
        obj.name = f"{prefix}__{orig_name}"
        meshes.append(obj)

    for obj in imported:
        if obj.type != "MESH" and obj.name in bpy.data.objects:
            bpy.data.objects.remove(obj, do_unlink=True)
    return meshes


def _mesh_metrics(obj: bpy.types.Object) -> Dict[str, Any]:
    mesh = obj.data
    p_min = Vector((1e9, 1e9, 1e9))
    p_max = Vector((-1e9, -1e9, -1e9))
    mw = obj.matrix_world
    for v in mesh.vertices:
        w = mw @ v.co
        p_min.x = min(p_min.x, w.x)
        p_min.y = min(p_min.y, w.y)
        p_min.z = min(p_min.z, w.z)
        p_max.x = max(p_max.x, w.x)
        p_max.y = max(p_max.y, w.y)
        p_max.z = max(p_max.z, w.z)
    dims = p_max - p_min
    ctr = 0.5 * (p_min + p_max)
    return {
        "source": obj.get("acc_source", ""),
        "orig_name": obj.get("acc_orig_name", obj.name),
        "name": obj.name,
        "polys": len(mesh.polygons),
        "verts": len(mesh.vertices),
        "min": [p_min.x, p_min.y, p_min.z],
        "max": [p_max.x, p_max.y, p_max.z],
        "center": [ctr.x, ctr.y, ctr.z],
        "dims": [dims.x, dims.y, dims.z],
    }


def _matches_rule(m: Dict[str, Any], cond: Dict[str, Any]) -> bool:
    if not cond:
        return True
    if "source" in cond and m["source"] != cond["source"]:
        return False
    if "orig_names" in cond and m["orig_name"] not in cond["orig_names"]:
        return False
    if "exclude_orig_names" in cond and m["orig_name"] in cond["exclude_orig_names"]:
        return False
    cx, cy, cz = m["center"]
    x0, y0, z0 = m["min"]
    x1, y1, z1 = m["max"]
    dx, dy, dz = m["dims"]
    checks = (
        ("x_center_min", cx >= cond.get("x_center_min", -1e9)),
        ("x_center_max", cx <= cond.get("x_center_max", 1e9)),
        ("y_center_min", cy >= cond.get("y_center_min", -1e9)),
        ("y_center_max", cy <= cond.get("y_center_max", 1e9)),
        ("abs_y_center_min", abs(cy) >= cond.get("abs_y_center_min", 0.0)),
        ("abs_y_center_max", abs(cy) <= cond.get("abs_y_center_max", 1e9)),
        ("z_center_min", cz >= cond.get("z_center_min", -1e9)),
        ("z_center_max", cz <= cond.get("z_center_max", 1e9)),
        ("x_min_ge", x0 >= cond.get("x_min_ge", -1e9)),
        ("z_min_ge", z0 >= cond.get("z_min_ge", -1e9)),
        ("z_min_lt", z0 < cond.get("z_min_lt", 1e9)),
        ("max_dim_lt", max(dx, dy, dz) < cond.get("max_dim_lt", 1e9)),
    )
    return all(ok for _, ok in checks)


def _apply_nudges(meshes: List[bpy.types.Object], nudges: List[Dict[str, Any]]) -> None:
    metrics = {o.name: _mesh_metrics(o) for o in meshes}
    for nudge in nudges:
        delta = Vector(nudge.get("delta", [0.0, 0.0, 0.0]))
        cond = nudge.get("match", {})
        targets = [o for o in meshes if _matches_rule(metrics[o.name], cond)]
        for obj in targets:
            for v in obj.data.vertices:
                v.co += delta
            obj.data.update()
        print(f"Nudge {nudge.get('label', 'unnamed')}: shifted {len(targets)} objects by {tuple(delta)}")


def _export_group_glb(objs: List[bpy.types.Object], out_path: str) -> Dict[str, Any]:
    """Duplicate group objects, join into one clean mesh (preserving UVs & materials), export GLB, and remove clones."""
    bpy.ops.object.select_all(action="DESELECT")
    clones: List[bpy.types.Object] = []
    for obj in objs:
        c = obj.copy()
        c.data = obj.data.copy()
        bpy.context.scene.collection.objects.link(c)
        c.select_set(True)
        clones.append(c)

    bpy.context.view_layer.objects.active = clones[0]
    if len(clones) > 1:
        bpy.ops.object.join()
    joined = bpy.context.view_layer.objects.active
    joined.name = os.path.splitext(os.path.basename(out_path))[0]
    verts = len(joined.data.vertices)
    polys = len(joined.data.polygons)
    os.makedirs(os.path.dirname(os.path.abspath(out_path)), exist_ok=True)
    bpy.ops.object.select_all(action="DESELECT")
    joined.select_set(True)
    bpy.ops.export_scene.gltf(
        filepath=out_path,
        use_selection=True,
        export_format="GLB",
        export_texcoords=True,
        export_materials="EXPORT",
    )
    bpy.data.objects.remove(joined, do_unlink=True)
    return {"path": out_path, "vertices": verts, "polygons": polys}


def _render_group_qa(
    head_meshes: List[bpy.types.Object],
    body_meshes: List[bpy.types.Object],
    attr_key: str,
    palette: Dict[str, Tuple[float, float, float]],
    out_path: str,
) -> None:
    """Render Head (top row) + Body (bottom row) 4-views colored by `attr_key`."""
    saved_mats = {}
    all_meshes = head_meshes + body_meshes
    for obj in all_meshes:
        saved_mats[obj.name] = list(obj.data.materials)
        grp = str(obj.get(attr_key, "fixed"))
        r, g, b = palette.get(grp, (0.5, 0.5, 0.5))
        mat_name = f"_QA_{attr_key}_{grp}"
        mat = bpy.data.materials.get(mat_name)
        if mat is None:
            mat = bpy.data.materials.new(name=mat_name)
            mat.use_nodes = True
            bsdf = mat.node_tree.nodes.get("Principled BSDF")
            if bsdf:
                bsdf.inputs["Base Color"].default_value = (r, g, b, 1.0)
                if "Roughness" in bsdf.inputs:
                    bsdf.inputs["Roughness"].default_value = 0.78
                if "Specular IOR Level" in bsdf.inputs:
                    bsdf.inputs["Specular IOR Level"].default_value = 0.15
        obj.data.materials.clear()
        obj.data.materials.append(mat)

    def bbox_of(objs: List[bpy.types.Object]) -> Tuple[Vector, Vector]:
        pmin = Vector((1e9, 1e9, 1e9))
        pmax = Vector((-1e9, -1e9, -1e9))
        for o in objs:
            mw = o.matrix_world
            for v in o.data.vertices:
                w = mw @ v.co
                pmin.x = min(pmin.x, w.x)
                pmin.y = min(pmin.y, w.y)
                pmin.z = min(pmin.z, w.z)
                pmax.x = max(pmax.x, w.x)
                pmax.y = max(pmax.y, w.y)
                pmax.z = max(pmax.z, w.z)
        return pmin, pmax

    tmp_dir = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(tmp_dir, exist_ok=True)
    head_png = os.path.join(tmp_dir, f"_tmp_{attr_key}_head.png")
    body_png = os.path.join(tmp_dir, f"_tmp_{attr_key}_body.png")

    # Head only visible
    for o in body_meshes:
        o.hide_render = True
    for o in head_meshes:
        o.hide_render = False
    hmin, hmax = bbox_of(head_meshes)
    _render_4view_sheet(hmin, hmax, head_png, 560, 672)

    # Body only visible
    for o in head_meshes:
        o.hide_render = True
    for o in body_meshes:
        o.hide_render = False
    bmin, bmax = bbox_of(body_meshes)
    _render_4view_sheet(bmin, bmax, body_png, 560, 672)

    # Restore visibility & original materials
    for o in all_meshes:
        o.hide_render = False
        o.data.materials.clear()
        for m in saved_mats[o.name]:
            o.data.materials.append(m)

    # Stack head + body via numpy/bpy
    import numpy as np

    def load_top(p: str) -> np.ndarray:
        i = bpy.data.images.load(p, check_existing=False)
        i.colorspace_settings.name = "Non-Color"
        w, h = i.size
        arr = np.array(i.pixels[:], dtype=np.float32).reshape((h, w, 4))[::-1]
        bpy.data.images.remove(i)
        return arr

    a1, a2 = load_top(head_png), load_top(body_png)
    div = np.ones((8, a1.shape[1], 4), dtype=np.float32)
    comb = np.concatenate([a1, div, a2], axis=0)[::-1].copy()
    out_img = bpy.data.images.new(os.path.basename(out_path), width=comb.shape[1], height=comb.shape[0], alpha=False)
    out_img.colorspace_settings.name = "Non-Color"
    out_img.pixels.foreach_set(comb.ravel())
    out_img.filepath_raw = out_path
    out_img.file_format = "PNG"
    out_img.save()
    bpy.data.images.remove(out_img)
    os.remove(head_png)
    os.remove(body_png)
    print(f"Saved QA sheet: {out_path}")


def _assign_from_groups_json(
    all_meshes: List[bpy.types.Object],
    groups_doc: Dict[str, Any],
    strict_coords: bool,
) -> Tuple[
    Dict[str, List[bpy.types.Object]],
    Dict[str, List[bpy.types.Object]],
    Dict[str, List[bpy.types.Object]],
    Dict[str, List[str]],
    Dict[str, List[str]],
    Dict[str, List[str]],
    Dict[str, str],
    Dict[str, str],
    Dict[str, str],
]:
    tex_by_part: Dict[str, str] = {}
    phys_by_part: Dict[str, str] = {}
    mat_by_part: Dict[str, str] = {}
    tex_notes: Dict[str, str] = {}
    phys_notes: Dict[str, str] = {}
    mat_notes: Dict[str, str] = {}

    for tg, gmeta in (groups_doc.get("texture_groups") or {}).items():
        if isinstance(gmeta, dict):
            if gmeta.get("note"):
                tex_notes[tg] = str(gmeta["note"])
            for p in gmeta.get("parts") or []:
                tex_by_part[str(p)] = str(tg)
    for pg, gmeta in (groups_doc.get("physics_groups") or {}).items():
        if isinstance(gmeta, dict):
            if gmeta.get("note"):
                phys_notes[pg] = str(gmeta["note"])
            for p in gmeta.get("parts") or []:
                phys_by_part[str(p)] = str(pg)
    for mg, gmeta in (groups_doc.get("material_groups") or {}).items():
        if isinstance(gmeta, dict):
            if gmeta.get("note"):
                mat_notes[mg] = str(gmeta["note"])
            for p in gmeta.get("parts") or []:
                mat_by_part[str(p)] = str(mg)

    tex_groups: Dict[str, List[bpy.types.Object]] = {}
    phys_groups: Dict[str, List[bpy.types.Object]] = {}
    mat_groups: Dict[str, List[bpy.types.Object]] = {}
    tex_names: Dict[str, List[str]] = {}
    phys_names: Dict[str, List[str]] = {}
    mat_names: Dict[str, List[str]] = {}

    for obj in all_meshes:
        tg = tex_by_part.get(obj.name, "unassigned")
        pg = phys_by_part.get(obj.name, "fixed")
        mg = mat_by_part.get(obj.name) or _default_mat_group(tg)
        obj["acc_texture_group"] = tg
        obj["acc_physics_group"] = pg
        obj["acc_material_group"] = mg
        tex_groups.setdefault(tg, []).append(obj)
        phys_groups.setdefault(pg, []).append(obj)
        mat_groups.setdefault(mg, []).append(obj)
        tex_names.setdefault(tg, []).append(obj.name)
        phys_names.setdefault(pg, []).append(obj.name)
        mat_names.setdefault(mg, []).append(obj.name)

    if strict_coords:
        for tg, objs in tex_groups.items():
            if tg == "unassigned":
                continue
            sources = {str(o.get("acc_source") or "") for o in objs}
            if len(sources) > 1:
                raise RuntimeError(
                    f"Coordinate collision in texture group '{tg}': mixes head and body parts"
                )

    return (
        tex_groups,
        phys_groups,
        mat_groups,
        tex_names,
        phys_names,
        mat_names,
        tex_notes,
        phys_notes,
        mat_notes,
    )


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    parser = argparse.ArgumentParser(description="Classify segmented parts & export 5 texture-group GLBs")
    parser.add_argument("--head-glb", default="")
    parser.add_argument("--body-glb", default="")
    parser.add_argument("--rules-json", default="")
    parser.add_argument("--from-groups-json", default="")
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--work-blend", required=True)
    parser.add_argument("--groups-json", required=True)
    parser.add_argument("--qa-texture-png", default="")
    parser.add_argument("--qa-physics-png", default="")
    parser.add_argument("--skip-qa", action="store_true")
    parser.add_argument("--strict-coords", action="store_true")
    args = parser.parse_args(argv)

    has_head = bool(args.head_glb and os.path.isfile(args.head_glb))
    has_body = bool(args.body_glb and os.path.isfile(args.body_glb))
    if not has_head and not has_body:
        raise RuntimeError("At least one valid --head-glb or --body-glb must be provided")
    if not args.from_groups_json and not args.rules_json:
        raise RuntimeError("Provide either --rules-json or --from-groups-json")
    if not args.skip_qa and (not args.qa_texture_png or not args.qa_physics_png):
        raise RuntimeError("--qa-texture-png and --qa-physics-png are required unless --skip-qa is passed")

    _clear_scene()
    head_meshes = _import_tagged(args.head_glb, "head") if has_head else []
    body_meshes = _import_tagged(args.body_glb, "body") if has_body else []
    all_meshes = head_meshes + body_meshes
    if not all_meshes:
        raise RuntimeError("No MESH objects found in segmented GLB inputs")

    kept_part_nudges: Dict[str, List[float]] = {}
    rig_groups = {}
    if args.from_groups_json:
        with open(args.from_groups_json, "r", encoding="utf-8") as f:
            in_groups = json.load(f)
        raw_part_nudges = in_groups.get("part_nudges") or {}
        if isinstance(raw_part_nudges, dict) and raw_part_nudges:
            by_name = {o.name: o for o in all_meshes}
            nudged_cnt = 0
            for pname, vec in raw_part_nudges.items():
                if not isinstance(vec, (list, tuple)) or len(vec) != 3:
                    continue
                try:
                    dx, dy, dz = (float(vec[0]), float(vec[1]), float(vec[2]))
                except (TypeError, ValueError):
                    continue
                if abs(dx) <= 1e-6 and abs(dy) <= 1e-6 and abs(dz) <= 1e-6:
                    continue
                kept_part_nudges[str(pname)] = [round(dx, 5), round(dy, 5), round(dz, 5)]
                obj = by_name.get(str(pname))
                if obj is not None:
                    # glTF (+X right, +Y up, +Z front) -> Blender Z-up (+X right, -Z forward, +Y up)
                    delta_bl = Vector((dx, -dz, dy))
                    for v in obj.data.vertices:
                        v.co += delta_bl
                    obj.data.update()
                    nudged_cnt += 1
            print(f"Applied per-part GLTF nudges to {nudged_cnt} objects")
        (
            tex_groups,
            phys_groups,
            mat_groups,
            tex_names_manifest,
            phys_names_manifest,
            mat_names_manifest,
            tex_notes,
            phys_notes,
            mat_notes,
        ) = _assign_from_groups_json(all_meshes, in_groups, args.strict_coords)
        rig_groups = in_groups.get("rig_groups", {})
        upper = {obj.name: obj for obj in tex_groups.get("upper_body", [])}
        for name, role in rig_roles_by_part(rig_groups, upper).items():
            upper[name]["acc_rig_group"] = role
    else:
        with open(args.rules_json, "r", encoding="utf-8") as f:
            rules_cfg = json.load(f)
        _apply_nudges(all_meshes, rules_cfg.get("nudges", []))
        tex_groups = {}
        phys_groups = {}
        mat_groups = {}
        tex_names_manifest = {}
        phys_names_manifest = {}
        mat_names_manifest = {}
        tex_notes = dict(rules_cfg.get("texture_group_notes", {}) or {})
        phys_notes = dict(rules_cfg.get("physics_group_notes", {}) or {})
        mat_notes = dict(rules_cfg.get("material_group_notes", {}) or {})
        rules = rules_cfg["rules"]
        for obj in all_meshes:
            m = _mesh_metrics(obj)
            matched = None
            for rule in rules:
                if _matches_rule(m, rule.get("match", {})):
                    matched = rule
                    break
            if matched is None:
                raise RuntimeError(f"Unclassified mesh part: {m}")
            tg = matched["texture_group"]
            pg = matched["physics_group"]
            mg = matched.get("material_group") or _default_mat_group(tg)
            obj["acc_texture_group"] = tg
            obj["acc_physics_group"] = pg
            obj["acc_material_group"] = mg
            tex_groups.setdefault(tg, []).append(obj)
            phys_groups.setdefault(pg, []).append(obj)
            mat_groups.setdefault(mg, []).append(obj)
            tex_names_manifest.setdefault(tg, []).append(obj.name)
            phys_names_manifest.setdefault(pg, []).append(obj.name)
            mat_names_manifest.setdefault(mg, []).append(obj.name)
        if args.strict_coords:
            for tg, objs in tex_groups.items():
                if tg != "unassigned" and len({str(o.get("acc_source") or "") for o in objs}) > 1:
                    raise RuntimeError(
                        f"Coordinate collision in texture group '{tg}': mixes head and body parts"
                    )

    # Export grouped GLBs (head space & body space stay strictly separated!)
    os.makedirs(args.out_dir, exist_ok=True)
    exported_groups: Dict[str, Any] = {}
    for tg, objs in sorted(tex_groups.items()):
        if not objs or tg == "unassigned":
            continue
        glb_out = os.path.join(args.out_dir, f"group_{tg}.glb")
        info = _export_group_glb(objs, glb_out)
        info["part_count"] = len(objs)
        exported_groups[tg] = info
        print(f"Exported texture group {tg:12s}: parts={len(objs):3d}, polys={info['polygons']:5d} -> {glb_out}")

    # Render QA verification sheets BEFORE saving final clean work blend (materials untouched)
    if not args.skip_qa:
        _setup_world_and_lights()
        _render_group_qa(head_meshes, body_meshes, "acc_texture_group", TEX_COLORS, args.qa_texture_png)
        _render_group_qa(head_meshes, body_meshes, "acc_physics_group", PHYS_COLORS, args.qa_physics_png)

    # Organize collections in work/parts_classified.blend
    for tg, objs in sorted(tex_groups.items()):
        col = bpy.data.collections.new(f"Tex_{tg}")
        bpy.context.scene.collection.children.link(col)
        for o in objs:
            for old_c in list(o.users_collection):
                old_c.objects.unlink(o)
            col.objects.link(o)

    os.makedirs(os.path.dirname(os.path.abspath(args.work_blend)), exist_ok=True)
    bpy.ops.wm.save_as_mainfile(filepath=args.work_blend)
    print(f"Saved classified blend -> {args.work_blend}")

    # Persist groups.json compatible with ProjectStore.set_groups
    tex_doc: Dict[str, Any] = {}
    for tg in sorted(tex_names_manifest.keys()):
        entry: Dict[str, Any] = {
            "parts": sorted(tex_names_manifest[tg]),
            "part_count": len(tex_names_manifest[tg]),
            "note": tex_notes.get(tg, ""),
        }
        if tg in exported_groups:
            entry["polygons"] = exported_groups[tg]["polygons"]
            entry["vertices"] = exported_groups[tg]["vertices"]
            entry["group_glb"] = os.path.relpath(
                exported_groups[tg]["path"], os.path.dirname(os.path.dirname(os.path.abspath(args.groups_json)))
            )
        tex_doc[tg] = entry

    groups_doc = {
        "texture_groups": tex_doc,
        "material_groups": {
            mg: {
                "parts": sorted(mat_names_manifest[mg]),
                "part_count": len(mat_names_manifest[mg]),
                "note": mat_notes.get(mg, ""),
            }
            for mg in sorted(mat_names_manifest.keys())
        },
        "physics_groups": {
            pg: {
                "parts": sorted(phys_names_manifest[pg]),
                "part_count": len(phys_names_manifest[pg]),
                "note": phys_notes.get(pg, ""),
            }
            for pg in sorted(phys_names_manifest.keys())
        },
    }
    if kept_part_nudges:
        groups_doc["part_nudges"] = kept_part_nudges
    if rig_groups:
        groups_doc["rig_groups"] = rig_groups
    os.makedirs(os.path.dirname(os.path.abspath(args.groups_json)), exist_ok=True)
    with open(args.groups_json, "w", encoding="utf-8") as f:
        json.dump(groups_doc, f, ensure_ascii=False, indent=2)
        f.write("\n")
    print(f"Wrote groups.json -> {args.groups_json}")


if __name__ == "__main__":
    main()
