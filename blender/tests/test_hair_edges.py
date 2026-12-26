# SPDX-License-Identifier: GPL-3.0-or-later
"""Run with Blender --background --factory-startup --python-exit-code 1 --python <this file>."""
from pathlib import Path
import sys
import tempfile
import unittest

import bpy
import bmesh
from mathutils import Vector
from mathutils.bvhtree import BVHTree

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender.hair_modeling import strand_from_edges, fork_from_edges
from blender.hair_traces import trace, fork_traces


def row(z, a, b, front=.008, back=.005, y=0):
    return (a, y, z), (b, y, z), front, back


def sample(form="lock"):
    trunk = [row(.22, -.017, .023), row(.19, -.023, .029), row(.15, -.026, .027),
             row(.12, -.026, .024)]
    left = [row(.10, -.025, .002, .007), row(.07, -.023, -.001, .006),
            row(.04, -.020, -.005, .004, .003), row(0, -.012, -.011, .0004, .0002)]
    right = [row(.10, .008, .024, .006), row(.082, .011, .024, .005, .003),
             row(.05, .021, .022, .0004, .0002)]
    if form == "sheet":
        return tuple([(a, b, f, 0) for a, b, f, _ in group] for group in (trunk, left, right))
    return trunk, left, right


def geometry(obj):
    new = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    m = new.data
    m.calc_loop_triangles()
    points = [new.matrix_world @ v.co for v in m.vertices]
    faces = [tuple(t.vertices) for t in m.loop_triangles]
    return points, faces, BVHTree.FromPolygons(points, faces, all_triangles=True)


class HairEdges(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def assert_surface(self, obj, closed=True):
        points, faces, tree = geometry(obj)
        bm = bmesh.new()
        bm.from_mesh(obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).data)
        try:
            self.assertTrue(all(e.is_contiguous or e.is_boundary for e in bm.edges))
            self.assertTrue(all(v.is_manifold for v in bm.verts))
            self.assertTrue(all(f.calc_area() > 0 for f in bm.faces))
            self.assertEqual(len(bm.verts)-len(bm.edges)+len(bm.faces), 2 if closed else 1)
            if closed:
                self.assertFalse(any(e.is_boundary for e in bm.edges))
                self.assertGreater(bm.calc_volume(signed=True), 0)
            else:
                self.assertLess(sum(f.normal.y for f in bm.faces), 0)
        finally:
            bm.free()
        hits = [(a, b) for a, b in tree.overlap(tree) if a < b and set(faces[a]).isdisjoint(faces[b])]
        self.assertFalse(hits, hits[:3])
        return len(faces)

    def test_paired_edges_preserve_endpoints_and_cage_export(self):
        sections = [row(.2, -.02, .02), ((-.02, .01, .13), (.03, .01, .11), .009, .003),
                    row(.05, -.007, .012, .004, .002)]
        obj = strand_from_edges("Frame", sections, ridge=.2, edge_crease=.7)
        self.assertEqual(len(obj.data.vertices), 24)
        rows = trace(obj, "lock")["rows"]
        for (a, b, outer, inner), line in zip(sections, rows):
            for col, reference in [(0, a), (4, b)]:
                x, y, z = line[col]
                self.assertLess((Vector((x, -z, y))-Vector(reference)).length, 1e-7)
            direction = (Vector(line[4])-Vector(line[0])).normalized()
            self.assertAlmostEqual(direction.cross(Vector(line[2])-Vector(line[0])).length, outer)
            self.assertAlmostEqual(direction.cross(Vector(line[5])-Vector(line[0])).length, inner)
        creases = obj.data.attributes["crease_edge"].data
        self.assertEqual(sum(d.value > .69 for d in creases), 4)
        self.assert_surface(obj)
        sheet = strand_from_edges("Sheet", [(a, b, h, 0) for a, b, h, _ in sections], form="sheet")
        self.assert_surface(sheet, closed=False)
        for r, s in zip(rows, trace(sheet, "sheet")["rows"]):
            self.assertEqual((r[0], r[4]), (s[0], s[4]))

    def test_thin_inside_only_and_measure_after_subdivision(self):
        def lock(name, h):
            lines = [row(.20-i*.02, -.02, .02, .012, h if 3 <= i <= 7 else .008) for i in range(11)]
            obj = strand_from_edges(name, lines, levels=2, edge_crease=1)
            self.assert_surface(obj)
            return geometry(obj)[2]

        before = lock("Before", .008)
        after = lock("After", .003)
        bpy.ops.mesh.primitive_cube_add(location=(0, .007, .10))
        lash = bpy.context.object
        lash.name = "Lash"
        lash.dimensions = (.022, .004, .002)
        bpy.context.view_layer.update()

        def surface(tree, side, x):
            pos, *_ = tree.ray_cast(Vector((x, side, .10)), Vector((0, -side, 0)))
            return pos.y

        def check_clearance(first, second, obstacle):
            for x in [-.019, -.014, .0, .008, .019]:
                self.assertAlmostEqual(surface(first, -1, x), surface(second, -1, x), places=6)
            self.assertGreater(surface(first, 1, 0), .006)
            self.assertLess(surface(second, 1, 0), .004)
            self.assertTrue(first.overlap(obstacle))
            self.assertFalse(second.overlap(obstacle))

        check_clearance(before, after, geometry(lash)[2])
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "lash.glb")
            bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", export_apply=True)
            bpy.ops.wm.read_factory_settings(use_empty=True)
            bpy.ops.import_scene.gltf(filepath=path)
            check_clearance(*(geometry(bpy.data.objects[name])[2] for name in ("Before", "After", "Lash")))

    def test_shared_stem_is_one_surface_without_inner_caps(self):
        for form in ("lock", "sheet"):
            counts = []
            for level in (0, 1, 2):
                obj = fork_from_edges(f"{form}{level}", *sample(form), split=.62, form=form, levels=level)
                counts.append(self.assert_surface(obj, form == "lock"))
                paths = fork_traces(obj)
                self.assertEqual([p["region"] for p in paths], ["trunk", "first", "second"])
                self.assertEqual([len(p["rows"]) for p in paths], [4, 5, 4])
                trunk, first, second = (p["rows"] for p in paths)
                self.assertEqual(first[0][0], trunk[-1][0])
                self.assertEqual(second[0][4], trunk[-1][4])
                self.assertEqual(first[0][4], second[0][0])
                self.assertAlmostEqual(first[0][4][0], -.026 + .05*.62)
                # Edits are read from the current cage, not cached input coordinates.
                obj.data.vertices[-1].co.z += .01
                self.assertNotEqual(fork_traces(obj)[2]["rows"][-1], second[-1])
            self.assertTrue(counts[0] < counts[1] < counts[2])

    def test_refuse_mismatched_fork_layout(self):
        fork = fork_from_edges("Fork", *sample())
        fork.data["acc_fork_rows"] = [12, 4, 3, 4]  # same total, wrong split
        with self.assertRaises(ValueError):
            fork_traces(fork)
        with self.assertRaises(ValueError):
            fork_traces(strand_from_edges("Sweep", sample()[0]))

    def test_layers_are_independent_after_tip_edit_and_glb_round_trip(self):
        trunk, left, right = sample()
        main = strand_from_edges("Main", trunk+left)
        thin = strand_from_edges("Thin", [row(.16, -.01, .01, .004, .002, .02)] + [
            ((a[0], .02, a[2]), (b[0], .02, b[2]), front, back) for a, b, front, back in right])
        original = geometry(main)[0]
        for v in thin.data.vertices[-8:]:
            v.co.x += .002
        thin.data.update()
        self.assertEqual(original, geometry(main)[0])
        self.assertFalse(geometry(main)[2].overlap(geometry(thin)[2]))
        fork = fork_from_edges("Fork", trunk, left, right, split=.62)
        fork.location.x = .1
        expected = {o.name: self.assert_surface(o) for o in (main, thin, fork)}
        with tempfile.TemporaryDirectory() as d:
            path = str(Path(d) / "read-back.glb")
            bpy.ops.export_scene.gltf(filepath=path, export_format="GLB", export_apply=True)
            bpy.ops.wm.read_factory_settings(use_empty=True)
            bpy.ops.import_scene.gltf(filepath=path, merge_vertices=True)
            self.assertEqual(expected, {o.name: self.assert_surface(o) for o in bpy.context.scene.objects
                                        if o.type == "MESH"})

    def test_bad_input_leaves_no_new_objects(self):
        trunk, left, right = sample()
        for bad in (trunk[:1], [trunk[0], trunk[0]], [*trunk, row(0, .02, .02)],
                    [*trunk, row(.08, .024, -.026)],
                    [*trunk, row(.05, -.01, .02, .007, -.1)]):
            with self.assertRaises(ValueError):
                strand_from_edges("Bad", bad)
        for options in (dict(split=1.2), dict(form="sheet"), dict(levels=7)):
            with self.assertRaises(ValueError):
                fork_from_edges("Bad", trunk, left, right, **options)
        with self.assertRaises(ValueError):
            fork_from_edges("Bad", trunk, left, right[:1])
        self.assertEqual(len(bpy.context.scene.objects), 0)


if __name__ == "__main__":
    if not unittest.main(argv=[__file__], exit=False).result.wasSuccessful():
        sys.exit(1)
