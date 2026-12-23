# SPDX-License-Identifier: GPL-3.0-or-later
"""Local static mesh inspection and verified geometry-only FBX copies for segmentation."""

import argparse
from collections import Counter, defaultdict
import json
from itertools import combinations
from pathlib import Path
import sys

import bpy
import numpy as np
from mathutils import Vector
from mathutils.kdtree import KDTree

sys.path.insert(0, str(Path(__file__).resolve().parent))
from render_preview import _import_model, _part_color_rgb
from rig_overlay import _save


def normal_report(mesh):
    """Compare imported loop normals to polygon normals in the same local frame."""
    count = len(mesh.loops)
    lengths = np.empty(len(mesh.polygons), dtype=np.int32)
    mesh.polygons.foreach_get("loop_total", lengths)
    face = np.empty((len(lengths), 3), dtype=np.float32)
    mesh.polygons.foreach_get("normal", face.ravel())
    corners = np.zeros((count, 3), dtype=np.float32)
    if count and len(mesh.corner_normals) == count:
        mesh.corner_normals.foreach_get("vector", corners.ravel())
    # Blender may provide a fallback unit normal even on a zero-area polygon.
    area = np.empty(len(lengths), dtype=np.float32)
    mesh.polygons.foreach_get("area", area)
    face[~np.isfinite(area) | (area <= 0)] = 0
    face = np.repeat(face, lengths, axis=0)
    norm = np.linalg.norm(face, axis=1) * np.linalg.norm(corners, axis=1)
    dot = np.sum(face * corners, axis=1)
    valid = np.isfinite(dot) & np.isfinite(norm) & (norm > 0)
    reversed_mask = valid & (dot < 0)
    grazing = valid & (dot >= 0) & (dot < .30 * norm)
    flags = np.select([reversed_mask, grazing, ~valid], [3, 2, 1], default=0)
    severity = np.maximum.reduceat(flags, np.cumsum(lengths) - lengths) if count else flags
    return dict(corners=count, opposed=int(reversed_mask.sum()), grazing=int(grazing.sum()),
                unknown=int((~valid).sum()), custom=mesh.has_custom_normals,
                opposed_faces=np.flatnonzero(severity == 3).tolist(),
                grazing_faces=np.flatnonzero(severity == 2).tolist(),
                unknown_faces=np.flatnonzero(severity == 1).tolist()), severity.tolist()


def read_meshes(path, normals=None):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    _import_model(str(path))
    bpy.context.view_layer.update()
    result = []
    for obj in bpy.context.scene.objects:
        if obj.type != "MESH":
            continue
        mesh = obj.data
        if normals is not None:
            normals.append(normal_report(mesh))
        points = [tuple(obj.matrix_world @ v.co) for v in mesh.vertices]
        # Baking a reflected transform into the coordinates also reverses winding.
        step = -1 if obj.matrix_world.to_3x3().determinant() < 0 else 1
        faces = [tuple(f.vertices)[::step] for f in mesh.polygons]
        triangles = [(tuple(t.vertices)[::step], t.polygon_index) for t in mesh.loop_triangles]
        result.append((obj.name, points, faces, triangles))
    if not result or not any(item[2] for item in result):
        raise ValueError("No mesh faces to inspect")
    return result


def combine(meshes, triangulate=False):
    points, faces = [], []
    for _, verts, polygons, triangles in meshes:
        offset = len(points)
        source = (t for t, _ in triangles) if triangulate else polygons
        faces.extend(tuple(offset + i for i in f) for f in source)
        points.extend(verts)
    return points, faces


def topology(name, points, faces, triangles, first_id):
    # Edge-connected faces are separate islands even where they share a single vertex.
    edges = defaultdict(list)
    for i, face in enumerate(faces):
        for a, b in zip(face, face[1:] + face[:1]):
            edges[min(a, b), max(a, b)].append(i)
    neighbors = [[] for _ in faces]
    for ids in edges.values():
        for i in ids[1:]:
            neighbors[ids[0]].append(i)
            neighbors[i].append(ids[0])
    groups = [None] * len(faces)
    components = []
    incident = defaultdict(set)
    for i in range(len(faces)):
        if groups[i] is not None:
            continue
        cid = first_id + len(components)
        todo = [i]
        groups[i] = cid
        verts = set()
        count = 0
        while todo:
            idx = todo.pop()
            count += 1
            verts.update(faces[idx])
            for j in neighbors[idx]:
                if groups[j] is None:
                    groups[j] = cid
                    todo.append(j)
        for v in verts:
            incident[v].add(cid)
        xyz = np.array([points[v] for v in verts])
        components.append(dict(id=cid, first_face=i, faces=count, vertices=len(verts),
                               min=xyz.min(0).tolist(), max=xyz.max(0).tolist()))
    contacts = [dict(vertex=v, position=points[v], components=sorted(ids))
                for v, ids in sorted(incident.items()) if len(ids) > 1]
    shared = defaultdict(list)
    for contact in contacts:
        for pair in combinations(contact["components"], 2):
            shared[pair].append(contact["vertex"])
    single = []
    for pair, vertices in shared.items():
        if len(vertices) == 1:
            counts = [components[c - first_id]["faces"] for c in pair]
            vertex = vertices[0]
            single.append(dict(vertex=vertex, position=points[vertex], components=pair, face_counts=counts))
    single.sort(key=lambda item: -min(item["face_counts"]))
    degenerate = set()
    for (a, b, c), index in triangles:
        area = (Vector(points[b]) - Vector(points[a])).cross(Vector(points[c]) - Vector(points[a]))
        if area.length_squared == 0:
            degenerate.add(index)
    counts = Counter(len(f) for f in faces)
    report = dict(name=name, vertices=len(points), polygons=len(faces), triangles=len(triangles),
                  tris=counts[3], quads=counts[4], ngons=len(faces) - counts[3] - counts[4],
                  boundary_edges=sum(len(ids) == 1 for ids in edges.values()),
                  nonmanifold_edges=[e for e, ids in edges.items() if len(ids) > 2],
                  loose_vertices=len(points) - len(incident), degenerate_faces=sorted(degenerate),
                  components=components, vertex_contacts=contacts, single_vertex_links=single)
    return report, groups


def surface(name, points, faces):
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(points, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


def render_views(out, points, faces, groups, markers, normal_flags):
    bpy.ops.wm.read_factory_settings(use_empty=True)
    obj = surface("Inspection", points, faces)
    scene = bpy.context.scene
    scene.render.engine = "BLENDER_WORKBENCH"
    scene.render.image_settings.file_format = "PNG"
    scene.render.film_transparent = True
    n = 576
    scene.render.resolution_x = scene.render.resolution_y = n
    scene.render.resolution_percentage = 100
    shading = scene.display.shading
    shading.light = "STUDIO"
    shading.color_type = "SINGLE"
    shading.single_color = (.45, .54, .68)
    shading.show_cavity = True
    cam = bpy.data.objects.new("Camera", bpy.data.cameras.new("Camera"))
    scene.collection.objects.link(cam)
    scene.camera = cam
    xyz = np.array(points)
    center = Vector((xyz.min(0) + xyz.max(0)) / 2)
    span = max(.0001, np.ptp(xyz, axis=0).max())
    cam.data.type = "ORTHO"
    cam.data.clip_start, cam.data.clip_end = span * .02, span * 10
    cardinal = [(0, -1, 0), (1, 0, 0), (0, 1, 0), (-1, 0, 0)]
    oblique = [(1, -1, .24), (1, 1, .24), (-1, 1, .24), (-1, -1, .24)]

    def row(directions, cull=False, mark=False):
        shading.show_backface_culling = cull
        tiles = []
        path = out / "tile.png"
        for direction in directions:
            axis = Vector(direction).normalized()
            cam.location = center + axis * span * 3
            cam.rotation_euler = (-axis).to_track_quat("-Z", "Y").to_euler()
            rotation = np.array(cam.rotation_euler.to_matrix())
            cam.data.ortho_scale = 2.12 * np.max(np.abs((xyz - np.array(center)) @ rotation[:, :2]))
            scene.render.filepath = str(path)
            bpy.ops.render.render(write_still=True)
            img = bpy.data.images.load(str(path), check_existing=False)
            img.colorspace_settings.name = "Non-Color"
            tile = np.empty(n*n*4, dtype=np.float32)
            img.pixels.foreach_get(tile)
            bpy.data.images.remove(img)
            path.unlink()
            tile = tile.reshape(n, n, 4)
            tile[:, :, :3] = .95 + (tile[:, :, :3] - .95) * tile[:, :, 3:]
            tile[:, :, 3] = 1
            if mark:
                for marker in markers:
                    xy = (np.array(marker["position"]) - np.array(center)) @ rotation[:, :2]
                    x, y = np.rint(n * (.5 + xy / cam.data.ortho_scale)).astype(int)
                    yy, xx = np.ogrid[-9:10, -9:10]
                    r = np.hypot(xx, yy)
                    patch = tile[y-9:y+10, x-9:x+10, :3]
                    patch[(r >= 5) & (r < 9)] = 1.
                    patch[(r >= 6) & (r < 8)] = (1., .08, .23)
            tiles.append(tile)
        return tiles

    both = row(cardinal)
    culled = row(cardinal, True)
    _save(out / "culling.png", [np.vstack((b, a)) for a, b in zip(both, culled)])
    _save(out / "oblique.png", row(oblique))
    shading.color_type = "MATERIAL"
    # Cycle the palette so a fragmented mesh cannot exhaust material slots.
    for i in range(min(128, max(groups) + 1)):
        mat = bpy.data.materials.new(f"Component {i}")
        mat.diffuse_color = (*_part_color_rgb(i), 1.)
        obj.data.materials.append(mat)
    for face, group in zip(obj.data.polygons, groups):
        face.material_index = group % 128
    _save(out / "components.png", row(cardinal, mark=True))

    # Face colours show the strongest corner signal, even on untextured candidates.
    obj.data.materials.clear()
    shading.light = "FLAT"
    shading.show_cavity = False
    scene.view_settings.view_transform = "Standard"
    for rgb in ((.26, .32, .45), (.48, .21, .94), (1., .54, .06), (.96, .045, .065)):
        mat = bpy.data.materials.new("Normal check")
        mat.diffuse_color = (*rgb, 1.)
        obj.data.materials.append(mat)
    for face, flag in zip(obj.data.polygons, normal_flags):
        face.material_index = flag
    _save(out / "normals.png", row(cardinal))


def oriented(face):
    # Only cyclic rotations preserve winding.
    first = min(face)
    return min(face[i:] + face[:i] for i, v in enumerate(face) if v == first)


def verify(expected, actual):
    points, faces = expected
    other, polys = actual
    if len(points) != len(other) or len(faces) != len(polys):
        raise ValueError(f"FBX counts changed: {len(points)}/{len(faces)} -> {len(other)}/{len(polys)}")
    tolerance = max(1e-8, float(np.ptp(points, axis=0).max()) * 1e-6)
    tree = KDTree(len(points))
    for i, point in enumerate(points):
        tree.insert(point, i)
    tree.balance()
    # Coincident points may be distinct vertices. Compare multiplicities as well as faces.
    mapped = []
    peak = 0.
    for point in other:
        _, i, distance = tree.find(point)
        peak = max(peak, distance)
        mapped.append(points[i])
    if peak > tolerance or Counter(mapped) != Counter(points):
        raise ValueError(f"FBX vertex positions or multiplicities changed (peak {peak:g}, limit {tolerance:g})")

    def winding(coords, polygons):
        return Counter(oriented(tuple(coords[i] for i in f)) for f in polygons)

    if winding(points, faces) != winding(mapped, polys):
        raise ValueError("FBX face coverage or winding changed")
    return dict(vertices=len(other), polygons=len(polys), max_vertex_delta=peak,
                tolerance=tolerance, winding_verified=True)


def make_copy(meshes, mode, out):
    triangulate = mode in ("triangulated", "single")
    join = mode in ("joined", "single")
    # An n-gon can overlap triangles already present in the source. FBX import
    # silently drops duplicate index sets. Account for every omission before export.
    excluded = []
    if triangulate:
        prepared = []
        for name, points, faces, triangles in meshes:
            seen, keep = set(), []
            for tri, face in triangles:
                a, b, c = (Vector(points[i]) for i in tri)
                key = oriented(tri)
                if (a - b).cross(b - c).length_squared == 0:
                    reason = "zero_area"
                elif key in seen:
                    reason = "same_winding_duplicate"
                else:
                    seen.add(key)
                    keep.append((tri, face))
                    continue
                excluded.append(dict(object=name, face=face, triangle=tri, reason=reason))
            prepared.append((name, points, faces, keep))
        meshes = prepared
        if not any(mesh[3] for mesh in meshes):
            raise ValueError("Triangulation left no usable faces")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    for group in ([meshes] if join else [[m] for m in meshes]):
        surface("Upload" if join else group[0][0], *combine(group, triangulate))
    path = out / "upload.fbx"
    bpy.ops.export_scene.fbx(filepath=str(path), object_types={"MESH"}, bake_anim=False,
                             use_mesh_modifiers=False, add_leaf_bones=False)
    imported = read_meshes(path)
    if len(imported) != (1 if join else len(meshes)):
        raise ValueError("FBX mesh object count changed")
    result = verify(combine(meshes, triangulate), combine(imported))
    source = dict(mesh_objects=len(meshes), vertices=sum(len(m[1]) for m in meshes),
                  polygons=sum(len(m[2]) for m in meshes))
    return dict(result, mode=mode, mesh_objects=len(imported), source=source, excluded=excluded)


def inspect(path, out, mode=None):
    normals = []
    meshes = read_meshes(path, None if mode else normals)
    if mode:
        return {"copy": make_copy(meshes, mode, out)}
    objects, colors = [], []
    first = 0
    flags = []
    for mesh, (normal, levels) in zip(meshes, normals):
        report, ids = topology(*mesh, first)
        report["normals"] = normal
        flags.extend(levels)
        objects.append(report)
        colors.extend(ids)
        first += len(report["components"])
    links = [link for obj in objects for link in obj["single_vertex_links"]]
    markers = sorted(links, key=lambda item: -min(item["face_counts"]))[:10]
    render_views(out, *combine(meshes), colors, markers, flags)
    totals = {k: sum(item[k] for item, _ in normals) for k in ("corners", "opposed", "grazing", "unknown")}
    return dict(normals=totals, objects=objects, mesh_objects=len(objects), components=first, single_vertex_links=len(links),
                **{key: sum(obj[key] for obj in objects)
                   for key in ("vertices", "polygons", "triangles", "boundary_edges", "loose_vertices")},
                **{key: sum(len(obj[key]) for obj in objects)
                   for key in ("vertex_contacts", "nonmanifold_edges", "degenerate_faces")})


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--copy", choices=("triangulated", "joined", "single"))
    args = parser.parse_args(sys.argv[sys.argv.index("--") + 1:])
    result = inspect(args.model, args.out, args.copy)
    (args.out / "report.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
