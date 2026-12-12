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

    def sheet(stem, center, span, views, side=None):
        for obj in meshes:
            obj.hide_render = bool(side and hands[side] and groups.get(obj.name) != side + "_hand")
        tiles = {key: [] for key in versions}
        w, h = (720, 720) if side else (600, 900)
        scene.render.resolution_x, scene.render.resolution_y = w, h
        cam.data.ortho_scale = span
        for direction in views:
            cam.location = center + Vector(direction) * 5
            cam.rotation_euler = (-Vector(direction)).to_track_quat("-Z", "Y").to_euler()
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
                for name, record in sorted(records.items(), key=lambda item: list(COLORS).index(item[1]["severity"])):
                    if side and (not name.startswith(side) or name.endswith(("Arm", "Shoulder", "Foot", "Toes", "Leg"))):
                        continue
                    a, b = project(record["head"]), project(record["tail"])
                    color = COLORS[record["severity"]]
                    for offset, ink in ((1.5, (.06, .12, .2)), (0, color)):
                        _line(tile, a, b, (3 if side else 1.8) + offset, ink)
                        _line(tile, a, a, (6 if side else 3) + offset, ink)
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
