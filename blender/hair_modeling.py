# SPDX-License-Identifier: GPL-3.0-or-later
"""Editable hair control cages. Import inside Blender only, on a working copy.

Each section is (center_xyz, width, depth, roll_degrees) in Blender space.
Width and depth are full extents. A sheet uses depth as its ridge height.
The first width vector fixes orientation. Roll is absolute relative to the
parallel transported frame, so adding a station does not accumulate twist.
"""
import math

import bpy
from mathutils import Quaternion, Vector


def _unit(v):
    if len(v) != 3 or not all(map(math.isfinite, v)) or v.length < 1e-8:
        raise ValueError("Expected a nonzero direction. Check adjacent stations and the initial width axis.")
    return v.normalized()


def _path(sections):
    path = []
    for xyz, width, depth, roll in sections:
        if (len(xyz) != 3 or not all(map(math.isfinite, (*xyz, width, depth, roll)))
                or width <= 0 or depth <= 0):
            raise ValueError("Use finite coordinates and positive dimensions. Taper to a small, nonzero tip.")
        path.append((Vector(xyz), width, depth, roll))
    if len(path) < 2:
        raise ValueError("Mark at least a root and a tip.")
    return path


def _frames(path, axis):
    segments = [_unit(b[0]-a[0]) for a, b in zip(path, path[1:])]
    tangent = segments[0]
    side = _unit(Vector(axis))
    side = _unit(side - tangent * side.dot(tangent))
    for i, (point, width, depth, roll) in enumerate(path):
        new = _unit(segments[max(0, i-1)] + segments[min(i, len(segments)-1)])
        side = tangent.rotation_difference(new) @ side
        tangent = new
        side = _unit(side - tangent * side.dot(tangent))
        x = Quaternion(tangent, math.radians(roll)) @ side
        yield point, x, tangent.cross(x), width, depth


def _cage(path, axis, form, ridge):
    if not math.isfinite(ridge) or abs(ridge) > .6:
        raise ValueError("Keep the ridge offset in [-0.6, 0.6].")
    if form == "sheet":
        profile = [(-1, 0), ((ridge-1)/2, .68), (ridge, 1), ((ridge+1)/2, .68), (1, 0)]
    elif form == "lock":
        profile = [(-1, 0), (-.78, -.58), (0, -.85), (.78, -.58), (1, 0),
                   ((1+ridge)/2, .68), (ridge, 1.15), ((ridge-1)/2, .68)]
    else:
        raise ValueError("Choose lock or sheet.")
    verts, faces = [], []
    n = len(profile)
    for point, x, y, width, depth in _frames(path, axis):
        start = len(verts)
        height = depth if form == "sheet" else depth/2
        verts.extend(point + x*(u*width/2) + y*(v*height) for u, v in profile)
        if not start:
            continue
        for j in range(n if form == "lock" else n-1):
            a, b = start+j, start+(j+1) % n
            face = (a-n, b-n, b, a)
            faces.append(face if form == "lock" else face[::-1])
    if form == "lock":
        faces.extend([tuple(reversed(range(n))), tuple(range(len(verts)-n, len(verts)))])
    return verts, faces


def _objects(cages, collection, material, levels):
    if type(levels) is not int or not 0 <= levels <= 3:
        raise ValueError("Choose a subdivision level between 0 and 3.")
    for name in cages:
        if not name.strip() or len(name.encode()) > 63 or bpy.data.objects.get(name):
            raise ValueError("Give each part a unique Blender object name of at most 63 bytes.")
    result = []
    for name, (verts, faces) in cages.items():
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(verts, [], faces)
        mesh.update()
        for face in mesh.polygons:
            face.use_smooth = True
        if material is not None:
            mesh.materials.append(material)
        obj = bpy.data.objects.new(name, mesh)
        (collection if collection is not None else bpy.context.collection).objects.link(obj)
        if levels:
            sub = obj.modifiers.new("Hair surface", 'SUBSURF')
            sub.levels = sub.render_levels = levels
        result.append(obj)
    return result


def strand(name, sections, *, axis=(1, 0, 0), form="lock", ridge=0, levels=1, collection=None, material=None):
    """Create one closed lock or open sheet, with a movable longitudinal ridge."""
    cage = _cage(_path(sections), axis, form, ridge)
    return _objects({name: cage}, collection, material, levels)[0]


def braid(name, sections, *, turns=3, axis=(1, 0, 0), levels=1, collection=None, material=None):
    """Weave three independently editable locks around a shared 3D guide."""
    if not math.isfinite(turns) or not 0 < abs(turns) <= 64:
        raise ValueError("Choose a signed, nonzero number of turns up to 64.")
    path = _path(sections)
    lengths = [(b[0]-a[0]).length for a, b in zip(path, path[1:])]
    total = sum(lengths)
    if min(lengths) < 1e-8:
        raise ValueError("Braid guide contains repeated stations.")
    # Keep the artist's bends and sample the weave by distance along the guide.
    samples, phases = [], []
    distance = 0.
    for a, b, length in zip(path, path[1:], lengths):
        count = math.ceil(16*abs(turns)*length/total)
        for step in range(count):
            t = step/count
            samples.append(tuple(x+(y-x)*t for x, y in zip(a, b)))
            phases.append(math.tau*turns*(distance+t*length)/total)
        distance += length
    samples.append(path[-1])
    phases.append(math.tau*turns)
    strands = [[], [], []]
    for (p, x, y, w, d), phase in zip(_frames(samples, axis), phases):
        for i, strand_path in enumerate(strands):
            t = phase+i*math.tau/3
            center = p + x*(.32*w*math.sin(t)) + y*(.27*d*math.sin(2*t))
            strand_path.append((center, .36*w, .46*d, 0))
    cages = {f"{name}_{i}": _cage(s, axis, "lock", 0) for i, s in enumerate(strands, 1)}
    return _objects(cages, collection, material, levels)
