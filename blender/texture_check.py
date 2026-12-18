# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only orthographic coverage checks for Stage 4. Run in Blender."""
import json
import struct
import sys
import zlib
from pathlib import Path

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from blender.render_preview import _import_glb_baked
from blender.uv_inspection import atlas_preview, inspect_uv

SIZE = 1024
SIDES = ("front", "back")


def triangles(obj):
    world = obj.matrix_world
    vertices = np.asarray([tuple(world @ v.co) for v in obj.data.vertices])
    indices = np.asarray([tuple(t.vertices) for t in obj.data.loop_triangles], dtype=int)
    return vertices[indices.reshape(-1, 3)]


def signature(tris):
    # Preserve xyz tuples and triangle membership despite face order / UV splits.
    def sort_rows(rows):
        return rows[np.lexsort(rows.T[::-1])]
    rounded = np.rint(tris * 1e5).astype(np.int64)
    order = np.lexsort(np.moveaxis(rounded, 2, 0)[::-1], axis=1)
    return sort_rows(np.take_along_axis(rounded, order[..., None], axis=1).reshape(-1, 9))


def geometry(inputs):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    raw = np.concatenate([triangles(o) for o in _import_glb_baked(inputs["model"])])
    if not raw.size or not np.isfinite(raw).all():
        raise ValueError("纹理组没有可用的三角面")
    fallback = raw, np.ones(len(raw), dtype=int), []
    if not inputs.get("classified"):
        return fallback
    # Only attach part names when the classified scene describes this exact export.
    try:
        bpy.ops.wm.open_mainfile(filepath=inputs["classified"], load_ui=False, use_scripts=False)
    except RuntimeError:
        return fallback
    col = bpy.data.collections.get("Tex_" + inputs["group"])
    if not col:
        return fallback
    objects = sorted((o for o in col.objects if o.type == "MESH"), key=lambda o: o.name)
    if inputs.get("subset"):
        objects = [o for o in objects if o.name in inputs["parts"]]
    keys = [o.name for o in objects]
    if not keys or sorted(inputs["parts"]) != keys:
        return fallback
    pieces = [triangles(o) for o in objects]
    joined = np.concatenate(pieces)
    if joined.shape != raw.shape:
        return fallback

    if not np.array_equal(signature(raw), signature(joined)):
        return fallback
    return joined, np.repeat(np.arange(1, len(keys) + 1), [len(p) for p in pieces]), keys


def project(tris, owners, size=SIZE):
    """Match render_preview guides (+X, Z up). Resolve both visible surfaces in one pass."""
    lo, hi = tris.min(axis=(0, 1)), tris.max(axis=(0, 1))
    scale = size / (max(0.01, float((hi - lo)[1:].max())) * 1.14)
    pixels = (tris - (lo + hi) / 2) * scale + (size - 1) / 2
    depth = np.full((2, size, size), -np.inf)
    labels = np.zeros((2, size, size), dtype=np.int32)
    shade = np.full_like(labels, 255, dtype=np.uint8)
    normals = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    light = np.abs(normals[:, 0]) / np.maximum(np.linalg.norm(normals, axis=1), 1e-20)
    for i, ((a, x, y), (b, s, r), (c, u, v)) in enumerate(pixels):
        x0, x1 = int(np.ceil(min(x, s, u))), int(np.floor(max(x, s, u))) + 1
        y0, y1 = int(np.ceil(min(y, r, v))), int(np.floor(max(y, r, v))) + 1
        det = (s-x)*(v-y) - (u-x)*(r-y)
        if x1 <= x0 or y1 <= y0 or abs(det) < 1e-10:
            continue
        dx, dy = np.arange(x0, x1) - x, np.arange(y0, y1)[:, None] - y
        j, k = (dx*(v-y) - dy*(u-x))/det, (dy*(s-x) - dx*(r-y))/det
        inside = (j >= -1e-9) & (k >= -1e-9) & (j+k <= 1+1e-9)
        z = a + (b-a)*j + (c-a)*k
        for side, signed in enumerate((z, -z)):
            region = (side, slice(y0, y1), slice(x0, x1))
            keep = inside & (signed > depth[region])
            depth[region][keep] = signed[keep]
            labels[region][keep] = owners[i]
            shade[region][keep] = 85 + 125 * light[i]
    return [(labels[0, ::-1], shade[0, ::-1]), (labels[1, ::-1, ::-1], shade[1, ::-1, ::-1])]


def read_rgb(path):
    image = bpy.data.images.load(path, check_existing=False)
    try:
        w, h = image.size
        if min(w, h) < 1:
            raise ValueError("无法读取图片")
        image.colorspace_settings.name = "Non-Color"
        image.alpha_mode = "STRAIGHT"
        # Keep the original framing. Never auto-center the foreground or fit it to the guide.
        factor = SIZE / max(w, h)
        width, height = max(1, round(w*factor)), max(1, round(h*factor))
        image.scale(width, height)
        rgba = np.empty((height, width, 4), np.float32)
        image.pixels.foreach_get(rgba.ravel())
        rgba = rgba[::-1]
        rgb = np.full((SIZE, SIZE, 3), 255, np.uint8)
        x, y = (SIZE-width)//2, (SIZE-height)//2
        rgb[y:y+height, x:x+width] = np.rint(255 * (1 - (1-rgba[:, :, :3])*rgba[:, :, 3:]))
        return rgb, [w, h]
    finally:
        bpy.data.images.remove(image)


def write_png(path, rgb):
    # Lossless sRGB bytes, without a second Blender display transform.
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    h, w, _ = rgb.shape
    rows = b"".join(b"\0" + row.tobytes() for row in rgb)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
                     + chunk(b"IDAT", zlib.compress(rows, 3)) + chunk(b"IEND", b""))


def iou(mask, ref):
    return int((mask & ref).sum()) / max(1, int((mask | ref).sum()))


def focus_point(mask, tile=64):
    """Return a marked pixel in the most populated tile for quick inspection."""
    y, x = np.nonzero(mask)
    if not x.size:
        return None
    cells = (y // tile) * ((mask.shape[1] + tile - 1) // tile) + x // tile
    chosen = cells == np.bincount(cells).argmax()
    y, x = y[chosen], x[chosen]
    closest = ((x - x.mean())**2 + (y - y.mean())**2).argmin()
    return [int(x[closest]), int(y[closest])]


def inspect_view(labels, shade, keys, guide=None, reference=None):
    mask = labels > 0
    current = np.repeat(shade[:, :, None], 3, axis=2)
    images = {"projection": current}
    result = {"parts": [], "metrics": None, "warnings": []}
    if guide is not None:
        images["guide"] = guide
        result["guide_iou"] = iou(mask, guide.min(axis=2) < 248)
    ref = None
    if reference is not None:
        images["reference"] = reference
        ref = reference.min(axis=2) < 248
        missed, spill = mask & ~ref, ref & ~mask
        shift = None
        if ref.any() and mask.any():
            def center(m):
                return np.array([a.mean() for a in np.nonzero(m)])
            shift = float(np.linalg.norm(center(mask) - center(ref))) / len(mask)
        # Separate anti-aliased edges from color well outside the silhouette.
        padded = np.pad(mask, 2)
        near = np.lib.stride_tricks.sliding_window_view(padded, (5, 5)).any(axis=(-2, -1))
        far = spill & ~near
        result["metrics"] = dict(far_outside_px=int(far.sum()), iou=iou(mask, ref), centroid_shift=shift,
                                 missing_px=int(missed.sum()), outside_px=int(spill.sum()),
                                 missing_focus=focus_point(missed), outside_focus=focus_point(far))
        diff = np.full_like(current, 255)
        diff[mask] = (223, 226, 235)
        diff[missed] = (9, 146, 173)
        diff[spill] = (250, 211, 173)
        diff[far] = (230, 102, 42)
        images["difference"] = diff
        base = images.get("guide", current)
        images["overlay"] = ((base.astype(np.uint16) + reference) // 2).astype(np.uint8)
    if keys:
        # Encode the visible part index so the UI can highlight even overlapping islands.
        ids = np.zeros_like(current)
        ids[:, :, 0] = labels & 255
        ids[:, :, 1] = (labels >> 8) & 255
        ids[:, :, 2] = (labels >> 16) & 255
        images["ids"] = ids
    for index, key in enumerate(keys, 1):
        y, x = np.nonzero(labels == index)
        box = [int(x.min()), int(y.min()), int(x.max()+1), int(y.max()+1)] if x.size else None
        coverage = float(ref[y, x].mean()) if ref is not None and x.size else None
        result["parts"].append(dict(id=index, name=key, visible_px=int(x.size), box=box, coverage=coverage))
    return result, images


def run(folder):
    inputs = json.loads((folder / "input.json").read_text())
    tris, owners, keys = geometry(inputs)
    report = {"size": SIZE, "views": {}, "warnings": []}
    if not keys:
        report["warnings"].append("分类场景缺失或与分组 GLB 不匹配，仅检查整体轮廓。请核对阶段 3 的分组导出。")
    for side, (labels, shade) in zip(SIDES, project(tris, owners)):
        if not labels.any():
            raise ValueError("当前视角没有可见的模型投影，请检查朝向和尺度")
        decoded, sizes = {}, {}
        for kind in ("reference", "guide"):
            path = inputs.get(kind + "_" + side)
            if path:
                decoded[kind], sizes[kind] = read_rgb(path)
        view, images = inspect_view(labels, shade, keys, **decoded)
        view["sizes"] = sizes
        if any(w != h for w, h in sizes.values()):
            view["warnings"].append("非方形图片按原比例居中补白，请复核裁切。")
        if view.get("guide_iou", 1) < .95:
            view["warnings"].append("引导图与当前模型轮廓有差异，请检查版本、方向和留白。")
        for kind, image in images.items():
            write_png(folder / f"{side}-{kind}.png", image)
        view["images"] = list(images)
        report["views"][side] = view
    if inputs.get("uv_source"):
        report["uv"], atlas = inspect_uv(inputs, tris, owners, keys, SIZE)
        if atlas is not None:
            write_png(folder / "atlas.png", atlas_preview(atlas, report["uv"]["parts"]))
            # Same RGB IDs as front/back. 0xffffff denotes multiple hits.
            ids = ((atlas[:, :, None] >> [0, 8, 16]) & 255).astype(np.uint8)
            write_png(folder / "atlas-ids.png", ids)
    (folder / "report.json").write_text(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    run(Path(sys.argv[-1]))
