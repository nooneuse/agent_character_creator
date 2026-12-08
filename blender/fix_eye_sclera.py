# SPDX-License-Identifier: GPL-3.0-or-later
"""Non-destructively pull recessed eye sclera vertices forward to match iris curvature cleanly."""

from __future__ import annotations

import argparse
import math
import os
import shutil
import sys
from typing import Dict, List, Optional, Tuple

import bpy
import numpy as np
from mathutils import Vector


def _find_head_meshes() -> List[bpy.types.Object]:
    out: List[bpy.types.Object] = []
    seen = set()
    for obj in bpy.data.objects:
        if obj.type != "MESH" or obj.name in seen:
            continue
        in_head_col = any(c.name == "Tex_head" for c in obj.users_collection)
        if obj.get("acc_texture_group") == "head" or in_head_col:
            seen.add(obj.name)
            out.append(obj)
    return out


def _world_bbox(obj: bpy.types.Object) -> Tuple[Vector, Vector]:
    mw = obj.matrix_world
    pts = [mw @ v.co for v in obj.data.vertices]
    pmin = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    pmax = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return pmin, pmax


def _detect_eye_pairs(head_objs: List[bpy.types.Object]) -> List[Tuple[str, bpy.types.Object, bpy.types.Object]]:
    """Auto-detect paired (sclera_socket_obj, iris_obj) on character left (+X) and right (-X)."""
    stats: List[Dict[str, object]] = []
    all_pts: List[Vector] = []
    for o in head_objs:
        if not o.data.vertices:
            continue
        bmin, bmax = _world_bbox(o)
        all_pts.extend([bmin, bmax])
        dims = bmax - bmin
        ctr = 0.5 * (bmin + bmax)
        stats.append(
            {
                "obj": o,
                "verts": len(o.data.vertices),
                "min": bmin,
                "max": bmax,
                "dims": dims,
                "ctr": ctr,
            }
        )

    if not all_pts:
        return []
    hz_min = min(p.z for p in all_pts)
    hz_max = max(p.z for p in all_pts)
    hz_span = max(hz_max - hz_min, 1e-4)
    hy_min = min(p.y for p in all_pts)
    hy_max = max(p.y for p in all_pts)
    hy_span = max(hy_max - hy_min, 1e-4)

    pairs: List[Tuple[str, bpy.types.Object, bpy.types.Object]] = []
    for side_label, sign in (("left", 1.0), ("right", -1.0)):
        iris_cands = []
        for s in stats:
            ctr: Vector = s["ctr"]  # type: ignore[assignment]
            dims: Vector = s["dims"]  # type: ignore[assignment]
            bmin: Vector = s["min"]  # type: ignore[assignment]
            nverts: int = int(s["verts"])  # type: ignore[arg-type]
            if ctr.x * sign < 0.012:
                continue
            if not (40 <= nverts <= 250):
                continue
            if not (0.012 <= dims.x <= 0.048 and 0.015 <= dims.z <= 0.052):
                continue
            z_norm = (ctr.z - hz_min) / hz_span
            zmin_norm = (bmin.z - hz_min) / hz_span
            y_norm = (ctr.y - hy_min) / hy_span
            if not (0.30 <= z_norm <= 0.68 and zmin_norm < 0.62 and y_norm < 0.50):
                continue
            # Prefer mid-eye iris pieces near |cx| ~ 0.035..0.045 with healthy Z span
            score = dims.z - 0.5 * abs(abs(ctr.x) - 0.038)
            iris_cands.append((score, s))

        if not iris_cands:
            continue
        iris_cands.sort(key=lambda item: -item[0])
        iris_s = iris_cands[0][1]
        iris_obj: bpy.types.Object = iris_s["obj"]  # type: ignore[assignment]
        imin: Vector = iris_s["min"]  # type: ignore[assignment]
        imax: Vector = iris_s["max"]  # type: ignore[assignment]

        sclera_cands = []
        for s in stats:
            obj: bpy.types.Object = s["obj"]  # type: ignore[assignment]
            if obj == iris_obj:
                continue
            ctr = s["ctr"]  # type: ignore[assignment]
            dims = s["dims"]  # type: ignore[assignment]
            bmin = s["min"]  # type: ignore[assignment]
            bmax: Vector = s["max"]  # type: ignore[assignment]
            nverts = int(s["verts"])  # type: ignore[arg-type]
            if ctr.x * sign < 0.012 or nverts < 120:
                continue
            if dims.x > 0.095 or dims.x < 0.030 or dims.z < 0.020 or dims.z > 0.070:
                continue
            # Must overlap iris X/Z bounds
            if bmin.x <= imax.x and bmax.x >= imin.x and bmin.z <= imax.z and bmax.z >= imin.z:
                sclera_cands.append((nverts, obj))

        if not sclera_cands:
            continue
        sclera_cands.sort(key=lambda item: -item[0])
        pairs.append((side_label, sclera_cands[0][1], iris_obj))

    return pairs


def _level_eye_sclera(
    eye_obj: bpy.types.Object, iris_obj: bpy.types.Object, clearance_mm: float
) -> Dict[str, object]:
    """Pull recessed sclera vertices forward (-Y) so sclera sits ~clearance_mm behind iris surface."""
    iris_mw = iris_obj.matrix_world
    iris_pts = np.array([list(iris_mw @ v.co) for v in iris_obj.data.vertices], dtype=np.float64)
    cx = float(iris_pts[:, 0].mean())
    cz = float(iris_pts[:, 2].mean())
    iris_hw = max(0.5 * float(iris_pts[:, 0].max() - iris_pts[:, 0].min()), 0.008)
    iris_hh = max(0.5 * float(iris_pts[:, 2].max() - iris_pts[:, 2].min()), 0.008)
    iris_z_min = float(iris_pts[:, 2].min())
    iris_z_max = float(iris_pts[:, 2].max())

    # Fit smooth iris plane: y = c0 + c1*(x - cx) + c2*(z - cz)
    design = np.column_stack(
        [np.ones(len(iris_pts)), iris_pts[:, 0] - cx, iris_pts[:, 2] - cz]
    )
    coeffs, _, _, _ = np.linalg.lstsq(design, iris_pts[:, 1], rcond=None)
    c0, c1, c2 = float(coeffs[0]), float(coeffs[1]), float(coeffs[2])

    eye_mw = eye_obj.matrix_world
    eye_inv_mw = eye_mw.inverted()
    rot_w = eye_mw.to_3x3()

    # Average polygon world normal per vertex
    vert_norm_sum: Dict[int, Vector] = {}
    for poly in eye_obj.data.polygons:
        wn = (rot_w @ poly.normal).normalized()
        for vi in poly.vertices:
            if vi in vert_norm_sum:
                vert_norm_sum[vi] += wn
            else:
                vert_norm_sum[vi] = wn.copy()

    clearance_m = max(0.1, float(clearance_mm)) / 1000.0
    max_x_reach = max(iris_hw * 2.15, 0.025)
    z_lo = iris_z_min - 0.008
    z_hi = iris_z_max + 0.001

    moved = 0
    max_shift_mm = 0.0
    for v in eye_obj.data.vertices:
        n_sum = vert_norm_sum.get(v.index)
        if n_sum is None or n_sum.length < 1e-6:
            continue
        avg_ny = n_sum.normalized().y
        # Keep eyelashes, top creases, and steep socket side walls untouched
        if avg_ny > -0.45:
            continue

        p = eye_mw @ v.co
        if abs(p.x - cx) > max_x_reach or abs(p.x) > 0.062:
            continue
        if p.z < z_lo or p.z > z_hi:
            continue

        dx = (p.x - cx) / iris_hw
        dz = (p.z - cz) / iris_hh
        r2 = dx * dx + dz * dz
        y_iris = c0 + c1 * (p.x - cx) + c2 * (p.z - cz)
        # Smooth sclera depth behind iris plane + natural backward curvature toward outer corner
        y_target = y_iris + clearance_m + 0.0004 * max(0.0, r2 - 0.85)

        # Hard backface guard behind actual iris mesh so sclera NEVER pokes through curved iris center
        dist2 = (iris_pts[:, 0] - p.x) ** 2 + (iris_pts[:, 2] - p.z) ** 2
        if float(dist2.min()) < 0.011 ** 2:
            near_mask = dist2 < 0.009 ** 2
            if not np.any(near_mask):
                nearest_idx = np.argsort(dist2)[:6]
                local_iris_back = float(iris_pts[nearest_idx, 1].max())
            else:
                local_iris_back = float(iris_pts[near_mask, 1].max())
            y_target = max(y_target, local_iris_back + 0.0012)

        if p.y > y_target:
            shift_mm = (p.y - y_target) * 1000.0
            max_shift_mm = max(max_shift_mm, shift_mm)
            p.y = y_target
            v.co = eye_inv_mw @ p
            moved += 1

    eye_obj.data.update()
    return {
        "eye_mesh": eye_obj.name,
        "iris_mesh": iris_obj.name,
        "iris_center": [round(cx, 4), round(c0, 4), round(cz, 4)],
        "verts_moved": moved,
        "max_shift_mm": round(max_shift_mm, 2),
    }


def _render_eye_closeup_qa(
    pairs: List[Tuple[str, bpy.types.Object, bpy.types.Object]], out_path: str
) -> None:
    scene = bpy.context.scene
    for eng in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE", "CYCLES"):
        try:
            scene.render.engine = eng
            break
        except Exception:
            continue

    orig_cam = scene.camera
    orig_res = (scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage)
    orig_vt = scene.view_settings.view_transform

    if not scene.world:
        scene.world = bpy.data.worlds.new("World")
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
    tmp_files: List[str] = []

    try:
        for side_label, _, iris_obj in pairs:
            bmin, bmax = _world_bbox(iris_obj)
            ctr = 0.5 * (bmin + bmax)
            # 3/4 oblique view matching the user's inspection angle
            x_off = 0.085 if side_label == "left" else -0.085
            cam_obj.location = Vector((ctr.x + x_off, ctr.y - 0.115, ctr.z - 0.004))
            cam_obj.rotation_euler = (ctr - cam_obj.location).normalized().to_track_quat("-Z", "Y").to_euler()
            tmp_p = os.path.join(out_dir, f"_tmp_eye_{side_label}.png")
            tmp_files.append(tmp_p)
            scene.render.filepath = tmp_p
            bpy.ops.render.render(write_still=True)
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


def main() -> None:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else sys.argv[1:]
    parser = argparse.ArgumentParser(description="Level recessed eye sclera behind iris cleanly")
    parser.add_argument("--blend", required=True)
    parser.add_argument("--backup-blend", default="")
    parser.add_argument("--out-vrm", default="")
    parser.add_argument("--out-qa-before", default="")
    parser.add_argument("--out-qa-after", default="")
    parser.add_argument("--clearance-mm", type=float, default=0.6)
    parser.add_argument("--restore-backup", action="store_true", help="Copy existing --backup-blend onto --blend first")
    args = parser.parse_args(argv)

    blend_abs = os.path.abspath(args.blend)
    if args.backup_blend:
        bkp_abs = os.path.abspath(args.backup_blend)
        if not os.path.exists(bkp_abs):
            os.makedirs(os.path.dirname(bkp_abs), exist_ok=True)
            shutil.copy2(blend_abs, bkp_abs)
            print(f"Created pre-eye-fix backup -> {bkp_abs}")
        elif args.restore_backup:
            shutil.copy2(bkp_abs, blend_abs)
            print(f"Restored pre-eye-fix backup -> {blend_abs}")

    bpy.ops.wm.open_mainfile(filepath=blend_abs)
    head_objs = _find_head_meshes()
    pairs = _detect_eye_pairs(head_objs)
    if not pairs:
        raise RuntimeError(f"Could not detect paired eye sclera & iris meshes in {blend_abs}")

    if args.out_qa_before:
        _render_eye_closeup_qa(pairs, os.path.abspath(args.out_qa_before))

    results = []
    for side_label, eye_obj, iris_obj in pairs:
        res = _level_eye_sclera(eye_obj, iris_obj, clearance_mm=args.clearance_mm)
        res["side"] = side_label
        results.append(res)
        print(
            f"[{side_label}] {res['eye_mesh']} leveled behind {res['iris_mesh']}: "
            f"moved={res['verts_moved']} verts, max_shift={res['max_shift_mm']} mm"
        )

    bpy.ops.wm.save_as_mainfile(filepath=blend_abs)
    print(f"Saved updated blend -> {blend_abs}")

    if args.out_qa_after:
        _render_eye_closeup_qa(pairs, os.path.abspath(args.out_qa_after))

    if args.out_vrm:
        arm = next((o for o in bpy.data.objects if o.type == "ARMATURE"), None)
        if arm is None:
            raise RuntimeError("No Armature object found for VRM export")
        vrm_abs = os.path.abspath(args.out_vrm)
        os.makedirs(os.path.dirname(vrm_abs), exist_ok=True)
        res = bpy.ops.export_scene.vrm(
            filepath=vrm_abs,
            export_invisibles=False,
            export_only_selections=False,
            armature_object_name=arm.name,
            ignore_warning=True,
        )
        print(f"Exported VRM 1.0 -> {vrm_abs} (result={res})")


if __name__ == "__main__":
    main()
