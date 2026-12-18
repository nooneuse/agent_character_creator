# SPDX-License-Identifier: GPL-3.0-or-later
"""Measure registered UVs against the Stage 3 surface, without changing the scene on disk."""
import bpy
import numpy as np

from blender.render_preview import _import_glb_baked
from blender.texture_parts import Uncertain, correspondence, snapshot


def atlas_ids(uv, owners, size):
    """Sample pixel centers. Negative IDs mark multiple hits, including within one piece."""
    points = uv * [size, -size] + [-.5, size - .5]
    lo = np.maximum(np.ceil(points.min(axis=1)), 0)
    hi = np.minimum(np.floor(points.max(axis=1)) + 1, size)
    if np.prod(np.maximum(hi-lo, 0), axis=1).sum() > size * size * 64:
        return None  # Bound work even for stacked or pathological islands.
    labels = np.zeros((size, size), dtype=np.int32)
    for tri, (x, y), (s, t), owner in zip(points, lo.astype(int), hi.astype(int), owners):
        if x >= s or y >= t:
            continue
        a, b, c = tri
        u, v = b-a, c-a
        det = u[0]*v[1] - u[1]*v[0]
        if not det:
            continue
        if det < 0:
            b, c = c, b
        xx, yy = np.arange(x, s), np.arange(y, t)[:, None]
        inside = np.ones((t-y, s-x), dtype=bool)
        for p, q in ((a, b), (b, c), (c, a)):
            dx, dy = q - p
            edge = dx*(yy-p[1]) - dy*(xx-p[0])
            # Half-open edges so neighboring triangles never both own a shared edge.
            inside &= (edge >= 0) if dy > 0 or (dy == 0 and dx < 0) else (edge > 0)
        region = labels[y:t, x:s]
        region[inside] = np.where(region[inside], -1, owner)
    return labels


def atlas_preview(labels, rows):
    # Human-readable CLI companion to the lossless ID map.
    palette = [[255, 255, 255]]
    for row in rows:
        i = row["id"]
        rgb = np.rint(159 + 80*np.cos(i*2.39996323 + np.arange(3)*2.094 + (i//9)*.45))
        row["color"] = rgb.astype(int).tolist()
        palette.append(row["color"])
    return np.asarray(palette + [[242, 72, 46]], dtype=np.uint8)[labels]


def measure(tris, owners, names, uv=None, resolution=None):
    """Surface dimensions always come from the classified group, not a normalized return."""
    a, b, c = tris.transpose(1, 0, 2)
    areas = np.linalg.norm(np.cross(b-a, c-a), axis=1) / 2
    if not areas.sum():
        raise Uncertain("模型没有有效表面积")
    if uv is not None:
        u, v = uv[:, 1]-uv[:, 0], uv[:, 2]-uv[:, 0]
        flat = np.abs(u[:, 0]*v[:, 1] - u[:, 1]*v[:, 0]) / 2
    parts = []
    for i, name in enumerate(names, 1):
        mask = owners == i
        area = float(areas[mask].sum())
        row = dict(id=i, name=name, area_m2=area, surface_share=float(area / areas.sum()))
        if uv is not None:
            share = float(flat[mask].sum())
            row.update(uv_area=share, collapsed=int((mask & (areas > 0) & (flat == 0)).sum()))
            if resolution and area:
                row["texels_per_mm"] = float(np.sqrt(share * resolution[0] * resolution[1] / area) / 1000)
        parts.append(row)
    return parts


def base_image(material):
    if not material or not material.node_tree:
        return None
    for node in material.node_tree.nodes:
        if node.type == "BSDF_PRINCIPLED":
            for link in node.inputs["Base Color"].links:
                tex = link.from_node
                if tex.type == "TEX_IMAGE" and not tex.inputs["Vector"].is_linked:
                    return tex.image
    return None


def read_uv(path, source):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    objects = _import_glb_baked(path)
    if sum(len(o.data.loop_triangles) for o in objects) != len(source):
        raise Uncertain("三角面数量变化，无法确认分件归属。")
    target, coords, materials = [], [], set()
    for obj in objects:
        mesh = obj.data
        if len(mesh.uv_layers) != 1:
            raise Uncertain("需要恰好一层 UV，请核对各网格。")
        vertices, faces = snapshot(obj)
        target.append(vertices[faces])
        loops = np.array([t.loops[:] for t in mesh.loop_triangles], dtype=int).reshape(-1, 3)
        values = np.empty((len(mesh.loops), 2), dtype=np.float32)
        mesh.uv_layers.active.uv.foreach_get("vector", values.ravel())
        coords.append(values[loops].astype(float))
        for index in {t.material_index for t in mesh.loop_triangles}:
            materials.add(mesh.materials[index] if index < len(mesh.materials) else None)
    chosen, _ = correspondence(source, np.concatenate(target), {})
    uv = np.concatenate(coords)[chosen]
    if not np.isfinite(uv).all() or np.abs(uv).max() > 1e5:
        raise Uncertain("UV 坐标无效或超出检查范围。")
    images = {base_image(m) for m in materials}
    image = next(iter(images)) if len(images) == 1 else None
    resolution = list(image.size) if image and min(image.size) > 0 else None
    return uv, resolution


def inspect_uv(inputs, tris, owners, keys, size):
    kind = inputs["uv_source"]
    result = dict(source=kind, warnings=[], parts=[])
    if not keys:
        result["warnings"].append("没有可确认的分件，无法逐件估算。")
        return result, None
    try:
        result["parts"] = measure(tris, owners, keys)
        if kind == "model":
            return result, None
        if not inputs.get(kind):
            raise Uncertain("没有找到所选结果，请核对登记文件。")
        uv, resolution = read_uv(inputs[kind], tris)
        if kind == "uv":
            resolution = None
        elif not resolution:
            result["warnings"].append("无法确认单张共用底色图，按同一 UV 平面示意，未实测图像分辨率。")
        rows = measure(tris, owners, keys, uv, resolution)
        result.update(parts=rows, resolution=resolution, uv_area=sum(r["uv_area"] for r in rows))
        outside = int(((uv < 0) | (uv > 1)).any(axis=(1, 2)).sum())
        collapsed = sum(p["collapsed"] for p in rows)
        if outside:
            result["warnings"].append(f"{outside} 面超出 0～1，面积含越界，示意图只显示首格。")
        if collapsed:
            result["warnings"].append(f"{collapsed} 个有效几何面的 UV 面积为零。")
        labels = atlas_ids(uv, owners, size)
        if labels is None:
            raise Uncertain("UV 堆叠或跨度较大，跳过示意图。")
        result.update(atlas=True, sampled_overlap=float((labels < 0).mean()),
                      sampled_occupancy=float((labels != 0).mean()))
        return result, labels
    except (Uncertain, RuntimeError, ValueError, OSError, IndexError) as exc:
        result["warnings"].append(str(exc))
        return result, None
