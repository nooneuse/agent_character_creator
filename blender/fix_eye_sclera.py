# SPDX-License-Identifier: GPL-3.0-or-later
"""Non-destructively pull recessed eye sclera vertices forward to match iris curvature cleanly."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
import math
import os
import shutil
import sys
from tempfile import TemporaryDirectory
from pathlib import Path
from typing import List

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

if __package__:
    from .qa_render import render_qa_frames
    from .face_geometry import audit_mouth, face_components, face_mesh, head_meshes, world_bbox
else:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from qa_render import render_qa_frames
    from face_geometry import audit_mouth, face_components, face_mesh, head_meshes, world_bbox


def _iris_score(lo, hi, count, head_min, head_max, sign):
    height = max(head_max[2] - head_min[2], 1e-6)
    depth = max(head_max[1] - head_min[1], 1e-6)
    center_x = (head_min[0] + head_max[0]) / 2
    center = (lo + hi) / 2
    dims = (hi - lo) / height
    offset = sign * (center.x - center_x) / height
    if (
        40 <= count <= 250
        and 0.05 < offset < 0.32
        and 0.055 < dims.x < 0.25
        and 0.08 < dims.z < 0.29
        and 0.30 <= (center.z - head_min[2]) / height <= 0.73
        and (center.y - head_min[1]) / depth < 0.55
    ):
        return dims.z - 0.5 * abs(offset - 0.18)
    return None


def _detect_irises(head_meshes):
    """Find separate iris objects eligible for the existing depth probe."""
    bounds = [(obj, *world_bbox(obj)) for obj in head_meshes]
    if not bounds:
        return {}
    head_min = [min(lo[i] for _, lo, _ in bounds) for i in range(3)]
    head_max = [max(hi[i] for _, _, hi in bounds) for i in range(3)]
    irises = {}
    for side, sign in (("left", 1), ("right", -1)):
        candidates = []
        for obj, lo, hi in bounds:
            score = _iris_score(lo, hi, len(obj.data.vertices), head_min, head_max, sign)
            if score is not None:
                candidates.append((score, obj.name, obj))
        if candidates:
            irises[side] = max(candidates)[2]
    return irises


def _report_merged_irises(face, results):
    """Give the Agent locations to inspect. Never send a shared mesh to the repair path."""
    missing = [r for r in results if r.get("reason") == "iris_not_found"]
    if face is None or not missing:
        return
    head_min, head_max = world_bbox(face)
    for indices, lo, hi in face_components(face):
        for result in missing:
            sign = 1 if result["side"] == "left" else -1
            if _iris_score(lo, hi, len(indices), head_min, head_max, sign) is None:
                continue
            result["reason"] = "possible_iris_in_shared_mesh"
            result.setdefault("iris_candidates", []).append({
                "mesh": face.name, "seed_vertex": min(indices), "vertex_count": len(indices),
                "bounds_m": [list(lo), list(hi)],
            })


def _surface(obj):
    return BVHTree.FromPolygons(
        [obj.matrix_world @ vert.co for vert in obj.data.vertices],
        [list(face.vertices) for face in obj.data.polygons],
    )


def _ray(surface, x, z, front_y):
    point, _, _, _ = surface.ray_cast((x, front_y, z), (0, 1, 0))
    return None if point is None else point.y


def _probe_eye(iris, surfaces, sclera=None):
    """Sample either side of the iris edge and check that sclera stays behind the iris."""
    lo, hi = world_bbox(iris)
    width = hi.x - lo.x
    iris_surface = surfaces[iris.name]
    front_y = lo.y - max(width * 4, 0.05)
    names = Counter()
    gaps = []
    masked = 0
    edge_crossings = 0
    for z in np.linspace(lo.z + 0.21 * (hi.z - lo.z), hi.z - 0.21 * (hi.z - lo.z), 11):
        row = [(x, _ray(iris_surface, x, z, front_y)) for x in np.linspace(lo.x, hi.x, 81)]
        hits = [(x, y) for x, y in row if y is not None]
        if not hits:
            continue
        for direction, (x, iris_y) in zip((-1, 1), (hits[0], hits[-1])):
            if sclera is not None:
                edge_depth = _ray(surfaces[sclera], x, z, front_y)
                edge_crossings += edge_depth is not None and edge_depth < iris_y - 0.00005
            outside_x = x + direction * width * 0.035
            outside_hits = [
                (depth, name)
                for name, mesh in surfaces.items()
                if name != iris.name and (depth := _ray(mesh, outside_x, z, front_y)) is not None
            ]
            if not outside_hits:
                continue
            depth, name = min(outside_hits)
            if depth < iris_y - width * 0.10:
                # A foreground lash or skin rim hides this point.
                continue
            # Measure at the iris edge itself when the neighboring surface extends under it.
            inside_depth = _ray(surfaces[name], x, z, front_y)
            depth = depth if inside_depth is None else inside_depth
            names[name] += 1
            gaps.append(1000 * (depth - iris_y))

        if sclera is not None:
            for x, iris_y in hits[::3]:
                depth = _ray(surfaces[sclera], x, z, front_y)
                masked += depth is not None and depth < iris_y - 0.00005

    return {
        "surface_hits": dict(names.most_common()),
        "samples": len(gaps),
        "median_gap_mm": round(float(np.median(gaps)), 3) if gaps else None,
        "p90_gap_mm": round(float(np.percentile(gaps, 90)), 3) if gaps else None,
        "edge_crossings": edge_crossings,
        "iris_occlusion_samples": masked,
    }


def _level_eye_sclera(eye_obj, iris_obj, clearance_mm):
    """Move front-facing vertices on a separate sclera along depth, keeping UV seams welded."""
    lo, hi = world_bbox(iris_obj)
    mid = (lo + hi) / 2
    half_width = (hi.x - lo.x) / 2
    half_height = (hi.z - lo.z) / 2

    def terms(x, z):
        return np.stack((np.ones_like(x), x, z, x * x, x * z, z * z), axis=-1)

    points = np.array([tuple(iris_obj.matrix_world @ v.co) for v in iris_obj.data.vertices])
    iris_x = (points[:, 0] - mid.x) / half_width
    iris_z = (points[:, 2] - mid.z) / half_height
    coefficients = np.linalg.lstsq(terms(iris_x, iris_z), points[:, 1], rcond=None)[0]
    iris_surface = _surface(iris_obj)
    front_y = lo.y - max(half_width * 8, 0.05)
    # Sample the visible iris surface; a thick iris may also have hidden back faces.
    iris_front = np.array([
        (x, depth, z) for x, _, z in points
        if (depth := _ray(iris_surface, x, z, front_y)) is not None
    ]).reshape(-1, 3)
    neighbor_radius = min(0.009, 0.5 * min(half_width, half_height))
    mw = eye_obj.matrix_world
    inv = mw.inverted()
    normal_matrix = inv.to_3x3().transposed()
    welded = defaultdict(list)
    for vert in eye_obj.data.vertices:
        point = mw @ vert.co
        welded[tuple(round(value, 6) for value in point)].append(vert)

    moved = 0
    max_shift = 0.0
    clearance = clearance_mm / 1000
    iris_clearance = max(clearance, 0.0012)
    for verts in welded.values():
        p = mw @ verts[0].co
        dx = (p.x - mid.x) / half_width
        dz = (p.z - mid.z) / half_height
        # Fade into the untouched eye socket outside the iris, in both axes.
        falloff = max(0.0, (abs(dx) - 1.0) / 1.4, (abs(dz) - 1.0) / 0.5)
        if falloff >= 1.0:
            continue
        normal = sum((normal_matrix @ vert.normal for vert in verts), Vector())
        if normal.normalized().y > -0.25:
            continue
        r2 = dx * dx + dz * dz
        # Extend the fitted rim with a backward curve outside the iris footprint.
        radius = max(1.0, math.sqrt(r2))
        rim_y = float(terms(dx / radius, dz / radius) @ coefficients)
        target = rim_y + clearance + 0.0004 * max(0.0, r2 - 0.85)
        iris_y = _ray(iris_surface, p.x, p.z, front_y)
        if iris_y is not None:
            target = max(target, iris_y + iris_clearance)
        near = (iris_front[:, 0] - p.x) ** 2 + (iris_front[:, 2] - p.z) ** 2 < neighbor_radius ** 2
        if np.any(near):
            target = max(target, float(iris_front[near, 1].max()) + iris_clearance)
        shift = (p.y - target) * (1.0 - falloff * falloff * (3.0 - 2.0 * falloff))
        if shift > 1e-5:
            p.y -= shift
            for vert in verts:
                vert.co = inv @ p
            moved += len(verts)
            max_shift = max(max_shift, shift)

    eye_obj.data.update()
    return moved, round(max_shift * 1000, 3)


def _resolve_mesh(name, meshes):
    if name not in meshes:
        raise ValueError(f"Unknown or hidden head mesh: {name}")
    return meshes[name]


def _inspect_eye(side, iris, meshes, surfaces, explicit_sclera, target_p90):
    if iris is None:
        return {"side": side, "status": "manual_required", "reason": "iris_not_found"}
    lo, hi = world_bbox(iris)
    if min(hi.x - lo.x, hi.z - lo.z) < 1e-6:
        return {"side": side, "iris_mesh": iris.name, "status": "manual_required", "reason": "invalid_iris_bounds"}
    before = _probe_eye(iris, surfaces)
    owners = before["surface_hits"]
    sclera = explicit_sclera or next(iter(owners), None)
    before = _probe_eye(iris, surfaces, sclera) if sclera else before
    result = {
        "side": side,
        "iris_mesh": iris.name,
        "sclera_mesh": sclera,
        "before": before,
        "verts_moved": 0,
        "max_shift_mm": 0.0,
    }
    if before["samples"] < 8:
        result.update(status="manual_required", reason="too_few_visible_samples")
    elif explicit_sclera and owners.get(sclera, 0) * 2 <= before["samples"]:
        result.update(status="manual_required", reason="selected_mesh_does_not_cover_iris_edge")
    elif _probe_passes(before, target_p90):
        result.update(status="within_target_range")
    elif owners.get(sclera, 0) * 2 <= before["samples"]:
        result.update(status="manual_required", reason="ambiguous_visible_surface")
    else:
        eye_obj = meshes[sclera]
        eye_lo, eye_hi = world_bbox(eye_obj)
        spans_face = (
            eye_hi.x - eye_lo.x > (hi.x - lo.x) * 4
            and eye_hi.z - eye_lo.z > (hi.z - lo.z) * 2.1
        )
        if spans_face or eye_obj.data.shape_keys is not None:
            result.update(status="manual_required", reason="shared_face_or_authored_mesh")
        elif before["iris_occlusion_samples"] or before["edge_crossings"]:
            result.update(status="manual_required", reason="surface_already_crosses_iris")
        else:
            result.update(status="auto_candidate")
    return result


def _probe_passes(probe, target_p90):
    return (
        probe["samples"] >= 8
        and probe["p90_gap_mm"] <= target_p90
        and probe["edge_crossings"] == 0
        and probe["iris_occlusion_samples"] == 0
    )


def _repair_eye(result, meshes, surfaces, clearance, target_p90):
    iris = meshes[result["iris_mesh"]]
    sclera = result["sclera_mesh"]
    eye_obj = meshes[sclera]
    if eye_obj.data.users > 1:
        eye_obj.data = eye_obj.data.copy()
    moved, shift = _level_eye_sclera(eye_obj, iris, clearance)
    surfaces[sclera] = _surface(eye_obj)
    after = _probe_eye(iris, surfaces, sclera)
    result.update(after=after, verts_moved=moved, max_shift_mm=shift)
    if not moved:
        result.update(status="manual_required", reason="zero_displacement")
    elif after["iris_occlusion_samples"] or after["edge_crossings"]:
        result.update(status="manual_required", reason="iris_intersection")
    elif after["samples"] < 8 or after["surface_hits"].get(sclera, 0) * 2 <= after["samples"]:
        result.update(status="manual_required", reason="ambiguous_visible_surface")
    elif after["p90_gap_mm"] > target_p90:
        result.update(status="repaired_with_warning", reason="residual_edge_gap")
    else:
        result.update(status="repaired")


def _render_eye_closeup_qa(
    irises: dict[str, bpy.types.Object], out_path: str, render_engine: str = "auto"
) -> None:
    scene = bpy.context.scene
    orig_cam = scene.camera
    orig_res = (scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage)
    orig_vt = scene.view_settings.view_transform
    orig_format = scene.render.image_settings.file_format

    orig_world = scene.world
    scene.world = bpy.data.worlds.new("Eye QA World")
    scene.world.use_nodes = True
    bg = next((n for n in scene.world.node_tree.nodes if n.type == "BACKGROUND"), None)
    if bg:
        bg.inputs["Color"].default_value = (0.90, 0.91, 0.95, 1.0)
        bg.inputs["Strength"].default_value = 1.0

    ldata = bpy.data.lights.new("EyeQASun", type="SUN")
    ldata.energy = 2.2
    lobj = bpy.data.objects.new("EyeQASun", ldata)
    lobj.rotation_euler = Vector((0.35, -0.35, -0.87)).normalized().to_track_quat("-Z", "Y").to_euler()
    scene.collection.objects.link(lobj)

    cam_data = bpy.data.cameras.new("EyeQACam")
    cam_data.lens = 65.0
    cam_obj = bpy.data.objects.new("EyeQACam", cam_data)
    scene.collection.objects.link(cam_obj)
    scene.camera = cam_obj

    scene.view_settings.view_transform = "Standard"
    scene.render.resolution_x = 512
    scene.render.resolution_y = 512
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"

    out_dir = os.path.dirname(os.path.abspath(out_path))
    os.makedirs(out_dir, exist_ok=True)
    tiles: List[np.ndarray] = []
    scratch = TemporaryDirectory(prefix="eye-qa-", dir=out_dir)

    def frame_paths():
        for side_label, iris_obj in irises.items():
            bmin, bmax = world_bbox(iris_obj)
            ctr = 0.5 * (bmin + bmax)
            # 3/4 oblique view matching the user's inspection angle
            span = max(bmax.x - bmin.x, bmax.z - bmin.z)
            x_off = span * (3.4 if side_label == "left" else -3.4)
            cam_obj.location = Vector((ctr.x + x_off, ctr.y - 4.6 * span, ctr.z - 0.16 * span))
            cam_obj.rotation_euler = (ctr - cam_obj.location).normalized().to_track_quat("-Z", "Y").to_euler()
            yield os.path.join(scratch.name, f"eye_{side_label}.png")

    try:
        for tmp_p in render_qa_frames(scene, frame_paths, render_engine):
            img = bpy.data.images.load(tmp_p, check_existing=False)
            img.colorspace_settings.name = "Non-Color"
            tiles.append(np.array(img.pixels[:], dtype=np.float32).reshape((512, 512, 4))[::-1, :, :])
            bpy.data.images.remove(img)

        if len(tiles) == 1:
            comb = tiles[0][::-1, :, :].copy()
        else:
            div = np.full((512, 6, 4), [0.80, 0.82, 0.88, 1.0], dtype=np.float32)
            comb = np.concatenate([tiles[1], div, tiles[0]], axis=1)[::-1, :, :].copy()

        out_img = bpy.data.images.new(
            os.path.basename(out_path), width=comb.shape[1], height=comb.shape[0], alpha=False
        )
        out_img.colorspace_settings.name = "Non-Color"
        out_img.pixels.foreach_set(comb.ravel())
        out_img.filepath_raw = out_path
        out_img.file_format = "PNG"
        out_img.save()
        bpy.data.images.remove(out_img)
        print(f"Saved eye QA render -> {out_path}")
    finally:
        scratch.cleanup()
        bpy.data.objects.remove(cam_obj, do_unlink=True)
        bpy.data.cameras.remove(cam_data)
        bpy.data.objects.remove(lobj, do_unlink=True)
        bpy.data.lights.remove(ldata)
        qa_world = scene.world
        scene.world = orig_world
        bpy.data.worlds.remove(qa_world)
        scene.render.image_settings.file_format = orig_format
        scene.camera = orig_cam
        scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = orig_res
        scene.view_settings.view_transform = orig_vt


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    parser = argparse.ArgumentParser(description="Level recessed eye sclera behind iris cleanly")
    parser.add_argument("--blend", required=True)
    parser.add_argument("--backup-blend", default="")
    parser.add_argument("--out-vrm", default="")
    parser.add_argument("--out-qa-before", default="")
    parser.add_argument("--out-qa-after", default="")
    parser.add_argument("--out-report-json", type=Path)
    parser.add_argument("--inspect-only", action="store_true", help="Measure without saving or exporting a model")
    parser.add_argument(
        "--eye", action="append", nargs=3, metavar=("SIDE", "IRIS", "SCLERA"),
        help="Override a pair by mesh name. SIDE is left or right. Use 'auto' to detect the sclera.",
    )
    parser.add_argument("--render-engine", choices=("auto", "eevee", "cycles"), default="auto")
    parser.add_argument("--clearance-mm", type=float, default=0.6)
    parser.add_argument("--restore-backup", action="store_true", help="Use the existing backup as the input")
    args = parser.parse_args(argv)
    if not math.isfinite(args.clearance_mm) or args.clearance_mm < 0.1:
        parser.error("--clearance-mm must be a finite value of at least 0.1")
    if args.inspect_only and (args.out_vrm or args.out_qa_after):
        parser.error("--inspect-only supports --out-qa-before and --out-report-json")
    overrides = {}
    for side, iris_name, sclera_name in args.eye or []:
        if side not in ("left", "right") or side in overrides or iris_name == sclera_name:
            parser.error("--eye requires a unique left/right side and different iris and sclera names")
        overrides[side] = (iris_name, sclera_name)

    blend = Path(args.blend).resolve()
    backup = Path(args.backup_blend).resolve() if args.backup_blend else None
    used_paths = [blend]
    if backup is not None:
        used_paths.append(backup)
    used_paths.extend(
        Path(path).resolve()
        for path in (args.out_report_json, args.out_qa_before, args.out_qa_after, args.out_vrm)
        if path
    )
    if len(set(used_paths)) != len(used_paths):
        parser.error("The Blend, backup, report, QA images and VRM must use distinct paths")
    if args.restore_backup and (backup is None or not backup.is_file()):
        parser.error("--restore-backup requires an existing --backup-blend")
    bpy.ops.wm.open_mainfile(filepath=str(backup if args.restore_backup else blend))
    bpy.context.view_layer.update()
    head_objs = head_meshes()
    meshes = {obj.name: obj for obj in head_objs}
    irises = _detect_irises(head_objs)
    explicit_scleras = {}
    for side, (iris_name, sclera_name) in overrides.items():
        irises[side] = _resolve_mesh(iris_name, meshes)
        if sclera_name != "auto":
            explicit_scleras[side] = _resolve_mesh(sclera_name, meshes).name
    if len(set(irises.values())) < len(irises):
        parser.error("Each side must use a different iris mesh")
    if any(name in {obj.name for obj in irises.values()} for name in explicit_scleras.values()):
        parser.error("A sclera mesh cannot also be an iris mesh")

    surfaces = {name: _surface(obj) for name, obj in meshes.items()}
    if args.out_qa_before and irises:
        _render_eye_closeup_qa(irises, os.path.abspath(args.out_qa_before), args.render_engine)
    target_p90 = args.clearance_mm + 0.9
    results = [
        _inspect_eye(side, irises.get(side), meshes, surfaces, explicit_scleras.get(side), target_p90)
        for side in ("left", "right")
    ]
    face = face_mesh(head_objs)
    _report_merged_irises(face, results)
    candidates = [result for result in results if result["status"] == "auto_candidate"]
    if candidates and results[0].get("sclera_mesh") == results[1].get("sclera_mesh"):
        for result in candidates:
            result.update(status="manual_required", reason="both_eyes_share_surface")
    if not args.inspect_only and all(result["status"] != "manual_required" for result in results):
        for result in candidates:
            _repair_eye(result, meshes, surfaces, args.clearance_mm, target_p90)
    needs_manual = any(result["status"] == "manual_required" for result in results)
    changed = any(result["status"] in ("repaired", "repaired_with_warning") for result in results)
    saved = not args.inspect_only and not needs_manual and (changed or args.restore_backup)
    report = {
        "inspect_only": args.inspect_only,
        "target_clearance_mm": args.clearance_mm,
        "target_p90_gap_mm": target_p90,
        "saved_blend": False,
        "eyes": results,
        "mouth_aa": audit_mouth(face),
    }

    if saved:
        if backup is not None and not backup.exists():
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(blend, backup)
        bpy.ops.wm.save_as_mainfile(filepath=str(blend))
        report["saved_blend"] = True

    print("Mouth aa audit:", report["mouth_aa"])
    for result in results:
        print(json.dumps(result, ensure_ascii=False))
    if args.out_report_json:
        args.out_report_json.parent.mkdir(parents=True, exist_ok=True)
        args.out_report_json.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.inspect_only:
        return
    if needs_manual:
        print("Automatic repair needs manual follow-up. The Blend and VRM were not written.", file=sys.stderr)
        sys.exit(2)

    if args.out_qa_after and irises:
        _render_eye_closeup_qa(irises, os.path.abspath(args.out_qa_after), args.render_engine)

    if args.out_vrm:
        arm = next((obj for obj in bpy.data.objects if obj.type == "ARMATURE"), None)
        if arm is None:
            raise RuntimeError("No Armature object found for VRM export")
        vrm_abs = os.path.abspath(args.out_vrm)
        os.makedirs(os.path.dirname(vrm_abs), exist_ok=True)
        status = bpy.ops.export_scene.vrm(
            filepath=vrm_abs,
            export_invisibles=False,
            export_only_selections=False,
            armature_object_name=arm.name,
            ignore_warning=True,
        )
        if status != {"FINISHED"}:
            raise RuntimeError(f"VRM export failed: {status}")


if __name__ == "__main__":
    main()
