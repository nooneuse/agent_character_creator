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

from .hair_sections import profile_points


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


def _frames(path, axis, *, initial_tangent=None):
    segments = [_unit(b[0]-a[0]) for a, b in zip(path, path[1:])]
    tangent = segments[0] if initial_tangent is None else initial_tangent
    side = _unit(Vector(axis))
    side = _unit(side - tangent * side.dot(tangent))
    for i, (point, width, depth, roll) in enumerate(path):
        new = _unit(segments[max(0, i-1)] + segments[min(i, len(segments)-1)])
        side = tangent.rotation_difference(new) @ side
        tangent = new
        side = _unit(side - tangent * side.dot(tangent))
        x = Quaternion(tangent, math.radians(roll)) @ side
        yield point, x, tangent.cross(x), width, depth


def _smooth_frames(path, axis, passes):
    # Averaging world vertices contracts even a constant-width twisted lock.
    # Filter the guide before lofting. Keep the original frames at both ends.
    if not passes or len(path) == 2:
        return _frames(path, axis)
    original = list(_frames(path, axis))
    root_tangent = _unit(path[1][0]-path[0][0])
    for _ in range(passes):
        updated = [path[0]]
        for a, b, c in zip(path, path[1:], path[2:]):
            center, width, depth = (b[j]*.5 + (a[j]+c[j])*.25 for j in range(3))
            # Take angular differences in the local branch, including at ±180°.
            roll = b[3] + .25*(math.remainder(a[3]-b[3], 360) + math.remainder(c[3]-b[3], 360))
            updated.append((center, width, depth, roll))
        path = [*updated, path[-1]]

    # Transport the original width direction onto the new root tangent.
    # Reprojecting the user axis here could flip it or make it parallel.
    frames = list(_frames(path, axis, initial_tangent=root_tangent))
    frames[0], frames[-1] = original[0], original[-1]
    return frames


def _bridge(faces, previous, current, closed):
    """Join equal-size rows. Open rows traverse the front in reverse order."""
    n = len(current)
    for j in range(n if closed else n - 1):
        k = (j + 1) % n
        face = (previous[j], previous[k], current[k], current[j])
        faces.append(face if closed else face[::-1])


def _cage(path, axis, form, ridge, section="standard", smooth_passes=0):
    if not math.isfinite(ridge) or abs(ridge) > .6:
        raise ValueError("Keep the ridge offset in [-0.6, 0.6].")
    if type(smooth_passes) is not int or not 0 <= smooth_passes <= 16:
        raise ValueError("Choose 0 to 16 longitudinal smoothing passes.")
    if isinstance(section, tuple):
        # Library rings are expressed in full extents. Older profiles below
        # use half extents and keep their original rail order.
        profile = [(2*u, 2*v) for u, v in section]
    elif form == "lock" and section == "bevel":
        # Keep the back quiet. Two shoulders on either side let the lit
        # surface turn into an offset crest without a hard triangular edge.
        def shoulder(edge, t, h):
            return edge + t*(ridge-edge), h
        profile = [(-1, -.18), (-.76, -.72), (0, -.96), (.76, -.72), (1, -.18),
                   shoulder(1, .25, .33), shoulder(1, .77, .92), (ridge, 1.04),
                   shoulder(-1, .77, .92), shoulder(-1, .25, .33)]
    elif form == "lock" and section == "triangle":
        profile = [(-1, -2/3), (1, -2/3), (ridge, 4/3)]
    elif section != "standard":
        raise ValueError("Use bevel or triangle only on a closed lock, or use standard.")
    elif form == "sheet":
        profile = [(-1, 0), ((ridge-1)/2, .68), (ridge, 1), ((ridge+1)/2, .68), (1, 0)]
    elif form == "lock":
        profile = [(-1, 0), (-.78, -.58), (0, -.85), (.78, -.58), (1, 0),
                   ((1+ridge)/2, .68), (ridge, 1.15), ((ridge-1)/2, .68)]
    else:
        raise ValueError("Choose lock or sheet.")
    verts, faces = [], []
    n = len(profile)
    for point, x, y, width, depth in _smooth_frames(path, axis, smooth_passes):
        start = len(verts)
        height = depth if form == "sheet" else depth/2
        verts.extend(point + x*(u*width/2) + y*(v*height) for u, v in profile)
        if start:
            _bridge(faces, range(start-n, start), range(start, start+n), form == "lock")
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


def strand(name, sections, *, axis=(1, 0, 0), form="lock", ridge=0, levels=1, collection=None, material=None,
           profile="standard", smooth_passes=0, transition=False, mirror=False):
    """Create a lock or sheet. Use levels=0 to retain the authored section.

    Closed locks also accept a named hair_sections profile or an ordered
    polygon normalized to unit spans. These profiles define their own ridge location.
    Mirror reflects the finished section across its local depth axis.
    """
    authored = not isinstance(profile, str) or profile not in ("standard", "triangle", "bevel")
    if authored:
        if form != "lock" or ridge != 0:
            raise ValueError("Library and custom sections require form='lock' and define their own ridge.")
        section = profile_points(profile, transition=transition, mirror=mirror)
    else:
        if transition is not False or mirror is not False:
            raise ValueError("Use transition and mirror with a library or custom section.")
        section = profile
    cage = _cage(_path(sections), axis, form, ridge, section, smooth_passes)
    obj = _objects({name: cage}, collection, material, levels)[0]
    if authored:
        obj.data["acc_hair_profile"] = profile if isinstance(profile, str) else "custom"
        obj.data["acc_hair_transition"] = transition
        obj.data["acc_hair_mirror"] = mirror
        if not isinstance(profile, str):
            obj.data["acc_hair_points"] = [float(c) for point in profile for c in point]
    elif profile != "standard":
        obj.data["acc_hair_profile"] = profile
    return obj


def _edge_rows(sections, form, origin=None):
    if form not in ("lock", "sheet"):
        raise ValueError("Choose lock or sheet.")
    rows, centers = [], []
    for left, right, outer, inner in sections:
        if (len(left) != 3 or len(right) != 3 or not all(map(math.isfinite, (*left, *right, outer, inner)))
                or outer <= 0 or (inner <= 0 if form == "lock" else inner != 0)):
            raise ValueError("Use finite edges and positive heights. Set inner to zero for a sheet.")
        a, b = Vector(left), Vector(right)
        rows.append((a, b, outer, inner))
        centers.append((a+b)*.5)
    if len(rows) < 2:
        raise ValueError("Each sweep needs at least two rows.")
    directions = [_unit(q-p) for p, q in zip(centers, centers[1:])]
    start = directions[0] if origin is None else _unit(centers[0]-origin)
    normals = []
    for (a, b, _, _), before, after in zip(rows, [start]+directions, directions+[directions[-1]]):
        # The artist owns both edge positions. Only construct the depth axis.
        normal = _unit(_unit(before+after).cross(_unit(b-a)))
        if normals and normal.dot(normals[-1]) < -.999:
            raise ValueError("A section flips over. Check the edge order or add an intermediate row.")
        normals.append(normal)
    return [(*r, n) for r, n in zip(rows, normals)]


def _ring(row, ridge):
    a, b, outer, inner, normal = row
    peak = .5*(1+ridge)
    front = [a.lerp(b, peak*.5)+normal*(outer*.68), a.lerp(b, peak)+normal*outer,
             a.lerp(b, .5+.5*peak)+normal*(outer*.68)]
    if not inner:
        return [a, *front, b]
    back = [a.lerp(b, u)-normal*(inner*h) for u, h in ((.11, .68), (.5, 1), (.89, .68))]
    return [a, *back, b, *reversed(front)]


def _append(verts, faces, points, previous, closed):
    current = range(len(verts), len(verts)+len(points))
    verts.extend(points)
    if previous is not None:
        _bridge(faces, previous, current, closed)
    elif closed:
        faces.append(tuple(reversed(current)))
    return current


def strand_from_edges(name, sections, *, form="lock", ridge=0, edge_crease=0, levels=1,
                      collection=None, material=None):
    """Follow paired 3D rails. Rows are (edge_a, edge_b, outer_height, inner_height).

    Both heights are measured from the chord. Outer points along tangent ×
    (edge_b - edge_a). Keep the ordering from root to tip, with inner=0 for
    an open sheet. An optional longitudinal crease separates the two surfaces
    during subdivision. It does not interpolate the positions along the rails.
    """
    if not -.6 <= ridge <= .6 or not 0 <= edge_crease <= 1:
        raise ValueError("Use ridge in [-0.6, 0.6] and edge_crease in [0, 1].")
    rows = _edge_rows(sections, form)
    verts, faces, previous = [], [], None
    for row in rows:
        previous = _append(verts, faces, _ring(row, ridge), previous, form == "lock")
    if form == "lock":
        faces.append(tuple(previous))
    obj = _objects({name: (verts, faces)}, collection, material, levels)[0]
    if edge_crease:
        mesh, stride = obj.data, len(previous)
        creases = mesh.attributes.new("crease_edge", "FLOAT", "EDGE")
        for edge in mesh.edges:
            a, b = edge.vertices
            if abs(b-a) == stride and a % stride in (0, 4):
                creases.data[edge.index].value = edge_crease
        mesh.update()
    return obj


def _trunk_ring(row, split):
    a, b, outer, inner, normal = row
    # The central interval on the last row belongs to both tips. Retain enough
    # columns on either side to continue each branch without extra caps.
    samples = [(0, 0), (.22, .62), (.60, .92), (1, 1)] if inner else [
        (0, 0), (.25, .4), (.5, .72), (.75, .92), (1, 1)]
    profile = [(split*u, h) for u, h in samples]
    profile.extend((1-(1-split)*u, h) for u, h in reversed(samples[:-1]))
    front = [a.lerp(b, u)+normal*(outer*h) for u, h in profile]
    if not inner:
        return front
    back = [a.lerp(b, u)-normal*(inner*h) for u, h in profile]
    return back + front[-2:0:-1]


def _joint_rings(ring, joint):
    if joint is None:
        return ring[:5], ring[4:]
    # A shared two-edge seam from the back to the front. Its orientation
    # is opposite in the two child cycles, so the crotch has no inner cap.
    return [*ring[:4], joint, *ring[9:]], [joint, *ring[3:10]]


def fork_from_edges(name, trunk, first, second, *, split=.5, form="lock", levels=1,
                    collection=None, material=None):
    """Make a connected fork. The last trunk row spans both branches.

    Each branch starts one step beyond the junction. The first takes edge A,
    the second takes B. Both continue in the same A-to-B section order.
    """
    if not .2 <= split <= .8:
        raise ValueError("Leave at least 20% of the joint row for either branch.")
    rows = _edge_rows(trunk, form)
    closed = form == "lock"
    verts, faces, ring = [], [], None
    for i, row in enumerate(rows):
        fraction = .5+(split-.5)*i/(len(rows)-1)
        ring = _append(verts, faces, _trunk_ring(row, fraction), ring, closed)
    a, b = rows[-1][:2]
    center = a.lerp(b, split)
    counts = [len(ring), len(rows)]
    left, right = _joint_rings(ring, len(verts) if closed else None)
    if closed:
        verts.append(center)
    for sections, previous, edge in ((first, left, a), (second, right, b)):
        child = _edge_rows(sections, form, (center+edge)*.5)
        counts.append(len(child))
        if child[0][-1].dot(rows[-1][-1]) <= 0:
            raise ValueError("Check branch orientation at the junction.")
        for row in child:
            previous = _append(verts, faces, _ring(row, 0), previous, closed)
        if closed:
            faces.append(tuple(previous))
    obj = _objects({name: (verts, faces)}, collection, material, levels)[0]
    # Remember the row layout in the editable mesh. Re-read the actual vertices
    # after hand edits, and verify connectivity before interpreting the rows.
    obj.data["acc_fork_rows"] = counts
    return obj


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
