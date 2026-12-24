# SPDX-License-Identifier: GPL-3.0-or-later
"""Orthographic X-rays. Reuse each mesh render for both sets of bone coordinates."""

import bpy
import numpy as np
from mathutils import Vector


COLORS = {"ok": (.03, .68, .46), "review": (1., .59, .03), "alert": (.99, .12, .23)}


def _line(image, a, b, radius, color):
    # Rasterize a capsule in Blender's bottom-up pixel coordinates.
    h, w = image.shape[:2]
    x0, y0 = np.maximum(0, np.minimum(a, b) - radius - 1).astype(int)
    x1, y1 = np.minimum((w, h), np.maximum(a, b) + radius + 2).astype(int)
    if x1 <= x0 or y1 <= y0:
        return
    y, x = np.ogrid[y0:y1, x0:x1]
    dx, dy = b - a
    t = np.clip(((x - a[0]) * dx + (y - a[1]) * dy) / max(1e-8, dx * dx + dy * dy), 0, 1)
    d = np.hypot(x - a[0] - t * dx, y - a[1] - t * dy)
    alpha = np.clip(radius + .5 - d, 0, 1)[..., None]
    rgb = image[y0:y1, x0:x1, :3]
    rgb += alpha * (color - rgb)


def _save(path, tiles):
    pixels = np.concatenate(tiles, axis=1)
    h, w = pixels.shape[:2]
    image = bpy.data.images.new(path.name, width=w, height=h, alpha=False)
    image.colorspace_settings.name = "Non-Color"
    image.pixels.foreach_set(pixels.ravel())
    image.filepath_raw = str(path.resolve())
    image.file_format = "PNG"
    image.save()
    bpy.data.images.remove(image)


def render_overlays(out, report, meshes, groups, hands, bounds):
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.film_transparent = True
    scene.render.use_compositing = False
    scene.render.use_sequencer = False
    shading = scene.display.shading
    shading.light = "STUDIO"
    shading.color_type = "SINGLE"
    shading.single_color = (.47, .55, .66)
    shading.show_cavity = True
    cam = bpy.data.objects.new("Inspection", bpy.data.cameras.new("Inspection"))
    scene.collection.objects.link(cam)
    scene.camera = cam
    cam.data.type = "ORTHO"
    versions = {"": report["raw"]}
    if "corrected" in report:
        versions["_corrected"] = report["corrected"]

    def sheet(stem, center, span, views, side=None, foot=None):
        for obj in meshes:
            obj.hide_render = bool(side and hands[side] and groups.get(obj.name) != side + "_hand")
        tiles = {key: [] for key in versions}
        w, h = (720, 720) if side else (600, 900)
        if foot:
            w, h = 840, 600
        scene.render.resolution_x, scene.render.resolution_y = w, h
        cam.data.ortho_scale = span * max(1, w / h)
        for direction in views:
            cam.location = center + Vector(direction) * 5
            cam.rotation_euler = (-Vector(direction)).to_track_quat("-Z", "Y").to_euler()
            if foot:
                # Stop halfway between the ankles, even on a single joined body mesh.
                cam.data.clip_end = 5 + abs(center.x - mid_x)
            path = out / "_projection.png"
            scene.render.filepath = str(path.resolve())
            bpy.ops.render.render(write_still=True)
            img = bpy.data.images.load(str(path.resolve()), check_existing=False)
            img.colorspace_settings.name = "Non-Color"
            base = np.array(img.pixels[:], dtype=np.float32).reshape(h, w, 4)
            bpy.data.images.remove(img)
            path.unlink()
            base[:, :, :3] = .94 + (base[:, :, :3] - .94) * base[:, :, 3:] * .83
            base[:, :, 3] = 1
            rotation = cam.rotation_euler.to_matrix().transposed()

            def project(point):
                xy = (rotation @ (Vector(point) - center)).xy
                return np.array(xy) * h / span + (w / 2, h / 2)

            for suffix, records in versions.items():
                tile = base.copy()
                if foot:
                    sample = report["feet"]["corrected" if suffix else "raw"][foot]
                    floor = project((center.x, center.y, 0))[1]
                    _line(tile, np.array([0, floor]), np.array([w, floor]), 1.6, (.2, .26, .4))
                    if "upper_m" in sample:
                        pivot = records[foot + "Toes"]["head"]
                        ends = [project((*pivot[:2], sample[k])) for k in ("lower_m", "upper_m")]
                        ink = (.37, .17, .9)
                        _line(tile, *ends, 1.8, ink)
                        for point in ends:
                            _line(tile, point - (15, 0), point + (15, 0), 3, ink)
                for name, record in sorted(records.items(), key=lambda item: list(COLORS).index(item[1]["severity"])):
                    if foot and name not in (foot + "Foot", foot + "Toes"):
                        continue
                    if side and (not name.startswith(side) or name.endswith(("Arm", "Shoulder", "Foot", "Toes", "Leg"))):
                        continue
                    a, b = project(record["head"]), project(record["tail"])
                    color = COLORS[record["severity"]]
                    for offset, ink in ((1.5, (.06, .12, .2)), (0, color)):
                        _line(tile, a, b, (3 if side or foot else 1.8) + offset, ink)
                        _line(tile, a, a, (7 if side or foot else 3) + offset, ink)
                        if foot and name.endswith("Toes"):
                            _line(tile, b, b, 5 + offset, ink)
                tiles[suffix].append(tile)
        for suffix, images in tiles.items():
            _save(out / f"{stem}{suffix}.png", images)

    front, left, back, right = (0, -1, 0), (1, 0, 0), (0, 1, 0), (-1, 0, 0)
    low, high = bounds
    size = high - low
    sheet("rig_skeleton_4view", (low + high) / 2, 1.09 * max(size.z, 1.5 * size.x, 1.5 * size.y),
          [front, left, back, right])
    for side, points in hands.items():
        # Keep the same framing across versions. Ignore tiny remote islands when framing the hand.
        anchors = [bone[key] for records in versions.values() for name, bone in records.items()
                   if name.startswith(side) and name.endswith(("Hand", "Distal")) for key in ("head", "tail")]
        if points:
            anchors.extend(np.percentile(np.array(points), [1, 99], axis=0))
        lo, hi = np.min(anchors, axis=0), np.max(anchors, axis=0)
        span = max(np.max(hi - lo) * 1.18, size.z * (.14 if points else .25))
        sheet(f"rig_{side}_hand", Vector((lo + hi) / 2), span, [front, left if side == "left" else right], side)

    # Share the frame across corrections. Blender world Z=0 remains visible even for raised feet.
    ankles = [r["head"] for name, r in report["raw"].items() if name.endswith("Foot")]
    mid_x = sum(p[0] for p in ankles) / 2 if len(ankles) == 2 else 0
    for side in ("left", "right"):
        anchors = [bone[k] for records in versions.values() for name, bone in records.items()
                   if name in (side + "Foot", side + "Toes") for k in ("head", "tail")]
        ankle = report["raw"].get(side + "Foot", {}).get("head", [mid_x, 0, 0])
        anchors.append(ankle)
        anchors.extend([(ankle[0], ankle[1] + .05 * size.z, 0), (ankle[0], ankle[1] - .13 * size.z, 0)])
        lo, hi = np.min(anchors, axis=0), np.max(anchors, axis=0)
        span = max((hi[1] - lo[1]) / 1.4, hi[2] - lo[2], .14 * size.z) * 1.18
        center = Vector((ankle[0], (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2))
        sheet(f"rig_{side}_foot", center, span, [left if ankle[0] >= mid_x else right], foot=side)
