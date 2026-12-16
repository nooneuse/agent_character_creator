# SPDX-License-Identifier: GPL-3.0-or-later
"""Reusable Blender headless utility for candidate mesh inspection, 4-view QA renders, and comparison sheets."""

from __future__ import annotations

import argparse
import colorsys
import json
import math
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

import bpy
import numpy as np
from mathutils import Vector


def _clear_scene() -> None:
    bpy.ops.wm.read_homefile(use_empty=True)
    for obj in list(bpy.data.objects):
        bpy.data.objects.remove(obj, do_unlink=True)


def _import_model(path: str) -> None:
    ext = os.path.splitext(path)[1].lower()
    if ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=path)
    elif ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=path)
    elif ext == ".obj":
        bpy.ops.wm.obj_import(filepath=path)
    else:
        raise ValueError(f"Unsupported model extension: {ext}")


def _ensure_single_user_mesh(obj: bpy.types.Object) -> None:
    # glTF nodes can share geometry and material slots but need independent edits.
    if obj.data.users > 1:
        obj.data = obj.data.copy()


def _import_glb_baked(glb_path: str) -> List[bpy.types.Object]:
    """Bake each imported node independently for grouping and assembly."""
    before = set(bpy.data.objects.keys())
    bpy.ops.import_scene.gltf(filepath=glb_path)
    imported = [bpy.data.objects[name] for name in bpy.data.objects.keys() if name not in before]
    # The importer may leave every node selected. Transform operators act on the selection.
    bpy.ops.object.select_all(action="DESELECT")
    meshes: List[bpy.types.Object] = []
    for obj in imported:
        if obj.type != "MESH":
            continue
        _ensure_single_user_mesh(obj)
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


def _collect_stats() -> Tuple[Dict[str, Any], Vector, Vector]:
    meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    total_verts = 0
    total_polys = 0
    tris = 0
    quads = 0
    ngons = 0
    uv_names = set()
    mat_names = set()
    tex_names = set()

    min_co = Vector((1e9, 1e9, 1e9))
    max_co = Vector((-1e9, -1e9, -1e9))

    for obj in meshes:
        mesh = obj.data
        total_verts += len(mesh.vertices)
        total_polys += len(mesh.polygons)
        for poly in mesh.polygons:
            n = len(poly.vertices)
            if n == 3:
                tris += 1
            elif n == 4:
                quads += 1
            else:
                ngons += 1
        for uv in mesh.uv_layers:
            uv_names.add(uv.name)
        for slot in obj.material_slots:
            mat = slot.material
            if not mat:
                continue
            mat_names.add(mat.name)
            if mat.node_tree:
                for node in mat.node_tree.nodes:
                    if node.type == "TEX_IMAGE" and node.image:
                        tex_names.add(f"{node.image.name} ({node.image.size[0]}x{node.image.size[1]})")
        mw = obj.matrix_world
        for vert in mesh.vertices:
            wco = mw @ vert.co
            min_co.x = min(min_co.x, wco.x)
            min_co.y = min(min_co.y, wco.y)
            min_co.z = min(min_co.z, wco.z)
            max_co.x = max(max_co.x, wco.x)
            max_co.y = max(max_co.y, wco.y)
            max_co.z = max(max_co.z, wco.z)

    quad_ratio = (quads / total_polys) if total_polys else 0.0
    dims = max_co - min_co
    stats: Dict[str, Any] = {
        "mesh_objects": [m.name for m in meshes],
        "vertices": total_verts,
        "polygons": total_polys,
        "quads": quads,
        "tris": tris,
        "ngons": ngons,
        "quad_ratio": round(quad_ratio, 4),
        "uv_layers": sorted(uv_names),
        "materials": sorted(mat_names),
        "textures": sorted(tex_names),
        "bbox_min": [round(min_co.x, 4), round(min_co.y, 4), round(min_co.z, 4)],
        "bbox_max": [round(max_co.x, 4), round(max_co.y, 4), round(max_co.z, 4)],
        "dimensions": [round(dims.x, 4), round(dims.y, 4), round(dims.z, 4)],
    }
    return stats, min_co, max_co


def _setup_world_and_lights() -> None:
    scene = bpy.context.scene
    for eng in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE", "CYCLES"):
        try:
            scene.render.engine = eng
            break
        except Exception:
            continue

    if not scene.world:
        scene.world = bpy.data.worlds.new("World")
    scene.world.use_nodes = True
    if scene.world.node_tree:
        bg = next((n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND"), None)
        if bg:
            bg.inputs["Color"].default_value = (0.42, 0.43, 0.46, 1.0)
            bg.inputs["Strength"].default_value = 1.0

    scene.view_settings.view_transform = "Standard"

    for name, rot_deg, energy, angle_deg, cast_shadow in (
        ("KeySun", (55, 0, -25), 1.8, 35.0, True),
        ("FillSun", (60, 0, 145), 1.5, 45.0, False),
        ("BackSun", (65, 0, 180), 1.2, 45.0, False),
    ):
        ldata = bpy.data.lights.new(name=name, type="SUN")
        ldata.energy = energy
        ldata.angle = math.radians(angle_deg)
        ldata.use_shadow = cast_shadow
        lobj = bpy.data.objects.new(name, ldata)
        scene.collection.objects.link(lobj)
        lobj.rotation_euler = tuple(math.radians(a) for a in rot_deg)


def _render_4view_sheet(min_co: Vector, max_co: Vector, out_path: str, tw: int, th: int) -> None:
    center = 0.5 * (min_co + max_co)
    dims = max_co - min_co
    span = max(dims.x, dims.y, dims.z, 0.01)

    scene = bpy.context.scene
    cam = scene.objects.get("OrthoCam")
    if cam is None:
        _setup_world_and_lights()
        cam_data = bpy.data.cameras.new("OrthoCam")
        cam_data.type = "ORTHO"
        cam = bpy.data.objects.new("OrthoCam", cam_data)
        scene.collection.objects.link(cam)
        scene.camera = cam
    cam.data.ortho_scale = span * 1.18
    cam.data.clip_start = 0.01
    cam.data.clip_end = span * 20.0

    scene.render.resolution_x = tw
    scene.render.resolution_y = th
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"

    dist = span * 4.0
    views = (
        ("front", Vector((0.0, -dist, 0.0))),
        ("left", Vector((dist, 0.0, 0.0))),
        ("back", Vector((0.0, dist, 0.0))),
        ("right", Vector((-dist, 0.0, 0.0))),
    )

    out_dir = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(out_dir, exist_ok=True)
    tiles: List[np.ndarray] = []
    for label, offset in views:
        cam.location = center + offset
        direction = (center - cam.location).normalized()
        cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        tile_path = os.path.join(out_dir, f"_tmp_{os.path.basename(out_path)}_{label}.png")
        scene.render.filepath = tile_path
        bpy.ops.render.render(write_still=True)

        img = bpy.data.images.load(tile_path, check_existing=False)
        img.colorspace_settings.name = "Non-Color"
        arr = np.array(img.pixels[:], dtype=np.float32).reshape((th, tw, 4))[::-1, :, :]
        bpy.data.images.remove(img)
        tiles.append(arr)
        os.remove(tile_path)

    grid = np.concatenate(tiles, axis=1)[::-1, :, :].copy()
    out_img = bpy.data.images.new(os.path.basename(out_path), width=tw * 4, height=th, alpha=False)
    out_img.colorspace_settings.name = "Non-Color"
    out_img.pixels.foreach_set(grid.ravel())
    out_img.filepath_raw = out_path
    out_img.file_format = "PNG"
    out_img.save()
    bpy.data.images.remove(out_img)
    print(f"Saved 4-view render: {out_path}")


def cmd_render(args: argparse.Namespace) -> None:
    _clear_scene()
    _import_model(args.model)
    stats, min_co, max_co = _collect_stats()
    print("=== MESH STATS ===")
    print(json.dumps(stats, ensure_ascii=False, indent=2))
    if args.stats_json:
        os.makedirs(os.path.dirname(os.path.abspath(args.stats_json)), exist_ok=True)
        with open(args.stats_json, "w", encoding="utf-8") as f:
            json.dump(stats, f, ensure_ascii=False, indent=2)

    _render_4view_sheet(min_co, max_co, args.output, args.tile_width, args.tile_height)


def _part_color_rgb(index: int) -> Tuple[float, float, float]:
    hue = (index * 0.618033988749895) % 1.0
    sat = 0.78 if (index % 2 == 0) else 0.62
    val = 0.90 if (index % 3 != 2) else 0.74
    return colorsys.hsv_to_rgb(hue, sat, val)


def cmd_inspect_parts(args: argparse.Namespace) -> None:
    _clear_scene()
    _import_model(args.model)
    stats, min_co, max_co = _collect_stats()

    meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    meshes.sort(key=lambda o: len(o.data.polygons), reverse=True)

    parts_inv: List[Dict[str, Any]] = []
    for idx, obj in enumerate(meshes):
        mesh = obj.data
        polys = len(mesh.polygons)
        quads = sum(1 for p in mesh.polygons if len(p.vertices) == 4)
        tris = sum(1 for p in mesh.polygons if len(p.vertices) == 3)
        p_min = Vector((1e9, 1e9, 1e9))
        p_max = Vector((-1e9, -1e9, -1e9))
        mw = obj.matrix_world
        for v in mesh.vertices:
            wco = mw @ v.co
            p_min.x = min(p_min.x, wco.x)
            p_min.y = min(p_min.y, wco.y)
            p_min.z = min(p_min.z, wco.z)
            p_max.x = max(p_max.x, wco.x)
            p_max.y = max(p_max.y, wco.y)
            p_max.z = max(p_max.z, wco.z)
        p_dims = p_max - p_min
        p_center = 0.5 * (p_min + p_max)
        r, g, b = _part_color_rgb(idx)
        color_hex = "#{:02X}{:02X}{:02X}".format(int(r * 255), int(g * 255), int(b * 255))
        parts_inv.append(
            {
                "idx": idx,
                "name": obj.name,
                "vertices": len(mesh.vertices),
                "polygons": polys,
                "quads": quads,
                "tris": tris,
                "quad_ratio": round((quads / polys) if polys else 0.0, 4),
                "uv_layers": [uv.name for uv in mesh.uv_layers],
                "materials": [s.material.name for s in obj.material_slots if s.material],
                "bbox_min": [round(p_min.x, 4), round(p_min.y, 4), round(p_min.z, 4)],
                "bbox_max": [round(p_max.x, 4), round(p_max.y, 4), round(p_max.z, 4)],
                "center": [round(p_center.x, 4), round(p_center.y, 4), round(p_center.z, 4)],
                "dimensions": [round(p_dims.x, 4), round(p_dims.y, 4), round(p_dims.z, 4)],
                "color_hex": color_hex,
            }
        )

    report = {"summary": stats, "part_count": len(parts_inv), "parts": parts_inv}
    os.makedirs(os.path.dirname(os.path.abspath(args.inventory_json)), exist_ok=True)
    with open(args.inventory_json, "w", encoding="utf-8") as f:
        json.dump(report, f, ensure_ascii=False, indent=2)
    print(f"Wrote part inventory ({len(parts_inv)} parts) -> {args.inventory_json}")

    if args.textured_output:
        _render_4view_sheet(min_co, max_co, args.textured_output, args.tile_width, args.tile_height)

    # Apply vibrant matte color-ID materials to each mesh object for visual part inspection
    for idx, obj in enumerate(meshes):
        _ensure_single_user_mesh(obj)
        r, g, b = _part_color_rgb(idx)
        mat = bpy.data.materials.new(name=f"PartID_{idx:02d}")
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

    _render_4view_sheet(min_co, max_co, args.color_output, args.tile_width, args.tile_height)


def cmd_compare(args: argparse.Namespace) -> None:
    rows: List[np.ndarray] = []
    width = None
    for path in args.inputs:
        img = bpy.data.images.load(path, check_existing=False)
        img.colorspace_settings.name = "Non-Color"
        w, h = img.size
        if width is None:
            width = w
        elif w != width:
            raise ValueError(f"Mismatched image widths for compare: {w} != {width}")
        arr = np.array(img.pixels[:], dtype=np.float32).reshape((h, w, 4))[::-1, :, :]
        bpy.data.images.remove(img)
        if rows and args.divider_px > 0:
            rows.append(np.ones((args.divider_px, width, 4), dtype=np.float32))
        rows.append(arr)

    combined = np.concatenate(rows, axis=0)[::-1, :, :].copy()
    out_dir = os.path.dirname(os.path.abspath(args.output))
    if out_dir:
        os.makedirs(out_dir, exist_ok=True)
    out_img = bpy.data.images.new("compare", width=combined.shape[1], height=combined.shape[0], alpha=False)
    out_img.colorspace_settings.name = "Non-Color"
    out_img.pixels.foreach_set(combined.ravel())
    out_img.filepath_raw = args.output
    out_img.file_format = "PNG"
    out_img.save()
    bpy.data.images.remove(out_img)
    print(f"Saved comparison sheet: {args.output} ({combined.shape[1]}x{combined.shape[0]})")


def _find_base_color_source(mat: bpy.types.Material) -> Tuple[Optional[bpy.types.Node], Tuple[float, float, float, float]]:
    if not mat or not mat.node_tree:
        return None, (0.85, 0.85, 0.85, 1.0)
    nt = mat.node_tree
    bsdf = next((n for n in nt.nodes if n.type == "BSDF_PRINCIPLED"), None)
    if bsdf and "Base Color" in bsdf.inputs:
        bc_in = bsdf.inputs["Base Color"]
        if bc_in.is_linked:
            src_node = bc_in.links[0].from_node
            if src_node.type == "TEX_IMAGE":
                return src_node, (1.0, 1.0, 1.0, 1.0)
            # Walk 1-2 hops upstream for TEX_IMAGE (e.g., glTF Mix/VertexColor multiplier)
            for inp in src_node.inputs:
                if inp.is_linked and inp.links[0].from_node.type == "TEX_IMAGE":
                    return inp.links[0].from_node, (1.0, 1.0, 1.0, 1.0)
        val = tuple(float(c) for c in bc_in.default_value[:4])
        return None, val
    for node in nt.nodes:
        if node.type == "TEX_IMAGE" and node.image and "base" in node.image.name.lower():
            return node, (1.0, 1.0, 1.0, 1.0)
    return None, (0.85, 0.85, 0.85, 1.0)


def _meshes_have_color_texture(meshes: List[bpy.types.Object]) -> bool:
    for obj in meshes:
        for slot in obj.material_slots:
            mat = slot.material
            if not mat:
                continue
            tex_node, _ = _find_base_color_source(mat)
            if tex_node is not None and getattr(tex_node, "image", None) is not None:
                return True
            if mat.node_tree:
                for node in mat.node_tree.nodes:
                    if node.type == "TEX_IMAGE" and getattr(node, "image", None) is not None:
                        nm = node.image.name.lower()
                        if any(tok in nm for tok in ("base_color", "albedo", "diffuse")):
                            return True
    return False


def _apply_clay_guide_material(meshes: List[bpy.types.Object]) -> None:
    clay_mat = bpy.data.materials.get("ACC_ClayGuideMat") or bpy.data.materials.new("ACC_ClayGuideMat")
    clay_mat.use_nodes = True
    clay_mat.use_backface_culling = False
    nt = clay_mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = (0.48, 0.48, 0.52, 1.0)
    bsdf.inputs["Roughness"].default_value = 0.78
    if "Metallic" in bsdf.inputs:
        bsdf.inputs["Metallic"].default_value = 0.0
    if "Specular IOR Level" in bsdf.inputs:
        bsdf.inputs["Specular IOR Level"].default_value = 0.18
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    for obj in meshes:
        obj.data.materials.clear()
        obj.data.materials.append(clay_mat)


def _setup_clay_guide_world_and_lights(
    scene: bpy.types.Scene, center: Vector, span: float
) -> Tuple[bpy.types.Object, bpy.types.Object, bpy.types.Object]:
    if not scene.world:
        scene.world = bpy.data.worlds.new("World")
    scene.world.use_nodes = True
    wnt = scene.world.node_tree
    wnt.nodes.clear()
    wout = wnt.nodes.new("ShaderNodeOutputWorld")
    lp = wnt.nodes.new("ShaderNodeLightPath")
    mix = wnt.nodes.new("ShaderNodeMixShader")
    bg_amb = wnt.nodes.new("ShaderNodeBackground")
    bg_amb.inputs["Color"].default_value = (0.36, 0.36, 0.40, 1.0)
    bg_amb.inputs["Strength"].default_value = 0.65
    bg_cam = wnt.nodes.new("ShaderNodeBackground")
    bg_cam.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
    bg_cam.inputs["Strength"].default_value = 1.0
    wnt.links.new(lp.outputs["Is Camera Ray"], mix.inputs["Fac"])
    wnt.links.new(bg_amb.outputs["Background"], mix.inputs[1])
    wnt.links.new(bg_cam.outputs["Background"], mix.inputs[2])
    wnt.links.new(mix.outputs["Shader"], wout.inputs["Surface"])

    def _add_sun(name: str, energy: float, angle_deg: float = 18.0) -> bpy.types.Object:
        ldata = bpy.data.lights.new(name=name, type="SUN")
        ldata.energy = energy
        ldata.color = (1.0, 1.0, 1.0)
        ldata.angle = math.radians(angle_deg)
        lobj = bpy.data.objects.new(name=name, object_data=ldata)
        lobj.location = center + Vector((0.0, 0.0, span * 2.0))
        scene.collection.objects.link(lobj)
        return lobj

    return (
        _add_sun("GuideKeyLight", 2.6, 20.0),
        _add_sun("GuideFillLight", 1.1, 35.0),
        _add_sun("GuideRimLight", 0.9, 15.0),
    )


def _convert_materials_to_unlit_emission(meshes: List[bpy.types.Object]) -> None:
    seen_mats = set()
    for obj in meshes:
        for slot in obj.material_slots:
            mat = slot.material
            if not mat or mat.name in seen_mats:
                continue
            seen_mats.add(mat.name)
            mat.use_nodes = True
            nt = mat.node_tree
            tex_node, fallback_rgba = _find_base_color_source(mat)
            out_node = next((n for n in nt.nodes if n.type == "OUTPUT_MATERIAL"), None)
            if out_node is None:
                out_node = nt.nodes.new("ShaderNodeOutputMaterial")
            emit_node = nt.nodes.new("ShaderNodeEmission")
            emit_node.inputs["Strength"].default_value = 1.0
            if tex_node is not None:
                nt.links.new(tex_node.outputs["Color"], emit_node.inputs["Color"])
            else:
                emit_node.inputs["Color"].default_value = fallback_rgba
            for link in list(out_node.inputs["Surface"].links):
                nt.links.remove(link)
            nt.links.new(emit_node.outputs["Emission"], out_node.inputs["Surface"])


def cmd_guides(args: argparse.Namespace) -> None:
    _clear_scene()
    _import_model(args.model)
    meshes = [obj for obj in bpy.context.scene.objects if obj.type == "MESH"]
    if not meshes:
        raise RuntimeError(f"No mesh objects found in {args.model}")
    _, min_co, max_co = _collect_stats()
    center = 0.5 * (min_co + max_co)
    dims = max_co - min_co
    span = max(dims.x, dims.y, dims.z, 0.01)

    scene = bpy.context.scene
    for eng in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE", "CYCLES"):
        try:
            scene.render.engine = eng
            break
        except Exception:
            continue

    use_clay = (args.mode == "clay") or (args.mode == "auto" and not _meshes_have_color_texture(meshes))
    clay_lights: Optional[Tuple[bpy.types.Object, bpy.types.Object, bpy.types.Object]] = None
    if use_clay:
        _apply_clay_guide_material(meshes)
        clay_lights = _setup_clay_guide_world_and_lights(scene, center, span)
    else:
        _convert_materials_to_unlit_emission(meshes)
        if not scene.world:
            scene.world = bpy.data.worlds.new("World")
        scene.world.use_nodes = True
        if scene.world.node_tree:
            bg = next((n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND"), None)
            if bg:
                bg.inputs["Color"].default_value = (1.0, 1.0, 1.0, 1.0)
                bg.inputs["Strength"].default_value = 1.0

    scene.view_settings.view_transform = "Standard"
    scene.render.film_transparent = False

    front_vecs = {
        "+X": (Vector((1.0, 0.0, 0.0)), max(dims.y, dims.z)),
        "-X": (Vector((-1.0, 0.0, 0.0)), max(dims.y, dims.z)),
        "+Y": (Vector((0.0, 1.0, 0.0)), max(dims.x, dims.z)),
        "-Y": (Vector((0.0, -1.0, 0.0)), max(dims.x, dims.z)),
    }
    fdir, plane_span = front_vecs[args.front_axis]
    ortho_scale = max(plane_span, 0.01) * args.padding

    cam_data = bpy.data.cameras.new("GuideOrthoCam")
    cam_data.type = "ORTHO"
    cam_data.ortho_scale = ortho_scale
    cam_data.clip_start = 0.01
    cam_data.clip_end = span * 20.0
    cam = bpy.data.objects.new("GuideOrthoCam", cam_data)
    scene.collection.objects.link(cam)
    scene.camera = cam

    scene.render.resolution_x = args.size
    scene.render.resolution_y = args.size
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"

    dist = span * 4.0
    up_vec = Vector((0.0, 0.0, 1.0))
    for out_path, dir_vec in ((args.out_front, fdir), (args.out_back, -fdir)):
        out_dir = os.path.dirname(os.path.abspath(out_path))
        if out_dir:
            os.makedirs(out_dir, exist_ok=True)
        if clay_lights is not None:
            key_l, fill_l, rim_l = clay_lights
            side_vec = Vector((-dir_vec.y, dir_vec.x, 0.0)).normalized()
            key_dir = (-dir_vec + 0.55 * side_vec - 0.65 * up_vec).normalized()
            fill_dir = (-dir_vec - 0.70 * side_vec - 0.25 * up_vec).normalized()
            rim_dir = (dir_vec + 0.20 * side_vec - 0.80 * up_vec).normalized()
            key_l.rotation_euler = key_dir.to_track_quat("-Z", "Y").to_euler()
            fill_l.rotation_euler = fill_dir.to_track_quat("-Z", "Y").to_euler()
            rim_l.rotation_euler = rim_dir.to_track_quat("-Z", "Y").to_euler()
        cam.location = center + dir_vec * dist
        direction = (center - cam.location).normalized()
        cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
        scene.render.filepath = out_path
        bpy.ops.render.render(write_still=True)
        print(f"Saved guide: {out_path} ({args.size}x{args.size})")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Blender candidate preview & comparison utilities")
    sub = parser.add_subparsers(dest="command", required=True)

    p_r = sub.add_parser("render")
    p_r.add_argument("--model", required=True)
    p_r.add_argument("--output", required=True)
    p_r.add_argument("--stats-json", default="")
    p_r.add_argument("--tile-width", type=int, default=640)
    p_r.add_argument("--tile-height", type=int, default=768)
    p_r.set_defaults(func=cmd_render)

    p_c = sub.add_parser("compare")
    p_c.add_argument("--inputs", nargs="+", required=True)
    p_c.add_argument("--output", required=True)
    p_c.add_argument("--divider-px", type=int, default=8)
    p_c.set_defaults(func=cmd_compare)

    p_i = sub.add_parser("inspect-parts")
    p_i.add_argument("--model", required=True)
    p_i.add_argument("--color-output", required=True)
    p_i.add_argument("--textured-output", default="")
    p_i.add_argument("--inventory-json", required=True)
    p_i.add_argument("--tile-width", type=int, default=640)
    p_i.add_argument("--tile-height", type=int, default=768)
    p_i.set_defaults(func=cmd_inspect_parts)

    p_g = sub.add_parser("guides")
    p_g.add_argument("--model", required=True)
    p_g.add_argument("--out-front", required=True)
    p_g.add_argument("--out-back", required=True)
    p_g.add_argument("--front-axis", default="+X", choices=("+X", "-X", "+Y", "-Y"))
    p_g.add_argument("--size", type=int, default=1024)
    p_g.add_argument("--padding", type=float, default=1.14)
    p_g.add_argument("--mode", default="auto", choices=("auto", "clay", "unlit"))
    p_g.set_defaults(func=cmd_guides)

    return parser


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    args = build_parser().parse_args(argv)
    args.func(args)


if __name__ == "__main__":
    main()
