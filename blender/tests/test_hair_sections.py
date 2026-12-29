# SPDX-License-Identifier: GPL-3.0-or-later
"""Run in Blender with --background --factory-startup --python-exit-code 1."""
from pathlib import Path
import sys
import tempfile
import unittest

import bmesh
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender.hair_modeling import strand
from blender.hair_budget import estimate_strand
from blender.hair_sections import PROFILES, landmarks, profile_points
from blender.hair_traces import trace


class Sections(unittest.TestCase):
    guide = [((0, 0, z), .04, .016, roll) for z, roll in ((.3, 0), (.2, 8), (.1, 17), (0, 25))]
    custom = [(.5, -.2), (.08, .6), (-.5, -.15), (-.24, -.37), (.11, -.4)]

    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def test_library_keeps_authored_offsets_and_outward_faces(self):
        cases = [("fan", 12, 7, 4, (-.07, .53)), ("offset", 10, 6, 3, (.035, .52)),
                 ("dart", 7, 4, 2, (-.08, .57)), ("slim", 4, 2, 1, (.04, .62)),
                 ("fine", 3, 2, 1, (-.08, .66)), (self.custom, 5, 2, 1, (.08, .6))]
        for i, (name, count, left, ridge, peak) in enumerate(cases):
            self.assertEqual(profile_points(name)[ridge], peak)
            for trans in (False, True):
                obj = strand(f"Sample_{i}_{trans}", self.guide, profile=name, transition=trans,
                             smooth_passes=1, levels=0)
                points = profile_points(name, transition=trans)
                n = count * (2 if trans else 1)
                self.assertEqual(len(obj.data.vertices), 4*n)
                self.assertEqual(len(obj.data.polygons), 3*n+2)
                bm = bmesh.new()
                bm.from_mesh(obj.data)
                self.assertTrue(all(e.is_manifold and e.is_contiguous for e in bm.edges))
                self.assertGreater(bm.calc_volume(signed=True), 0)
                bm.free()
                t = trace(obj, "lock")
                self.assertEqual(t["transition"], trans)
                self.assertEqual(t["perimeter"]["count"], n)
                if not trans:
                    self.assertEqual(t["perimeter"]["left"], left)
                    self.assertEqual(t["perimeter"]["ridge"], ridge)
                for (x, y, z), (u, v) in zip(t["rows"][0], points, strict=True):
                    self.assertAlmostEqual(x, .04*u)
                    self.assertAlmostEqual(y, .3)
                    self.assertAlmostEqual(z, .016*v)

    def test_transition_wraps_and_uses_original_neighbors(self):
        ring = profile_points("offset")
        expanded = profile_points("offset", transition=True)
        for i, p in enumerate(ring):
            for j in range(2):
                self.assertAlmostEqual(expanded[2*i][j], .85*p[j]+.15*ring[i-1][j])
                self.assertAlmostEqual(expanded[2*i+1][j], (p[j]+ring[(i+1) % 10][j])/2)
        self.assertLess(max(u for u, v in expanded), .5)
        self.assertEqual(profile_points([ring[0], *ring[:0:-1]]), ring)

    def test_estimates_match_blender_evaluated_triangles(self):
        options = [dict(form="sheet"), dict(profile="bevel"), dict(profile="triangle"), {}]
        for name in [*PROFILES, self.custom]:
            options.extend([dict(profile=name), dict(profile=name, transition=True),
                            dict(profile=name, transition=True, preserve_size=True, mirror=True)])
        for levels in range(4):
            for i, args in enumerate(options):
                obj = strand(f"Count_{i}_{levels}", self.guide, levels=levels, **args)
                mesh = obj.evaluated_get(bpy.context.evaluated_depsgraph_get()).data
                mesh.calc_loop_triangles()
                plan = estimate_strand(len(self.guide), levels=levels, **args)
                self.assertEqual(len(mesh.loop_triangles), plan["triangles"], (levels, args))

    def test_compensated_mesh_trace_survives_reopen_and_legacy_default(self):
        obj = strand("Held", self.guide, profile="fine", transition=True,
                     preserve_size=True, mirror=True, levels=0)
        old = strand("Old", self.guide, profile="fine", transition=True, levels=0)
        del old.data["acc_hair_preserve_size"]
        self.assertFalse(trace(old, "lock")["preserve_size"])
        before = trace(obj, "lock")
        self.assertTrue(before["preserve_size"])
        x, _, z = zip(*before["rows"][0])
        self.assertAlmostEqual(max(x)-min(x), .04)
        self.assertAlmostEqual(max(z)-min(z), .016)
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder)/"held.blend")
            bpy.ops.wm.save_as_mainfile(filepath=path)
            bpy.ops.wm.open_mainfile(filepath=path)
            self.assertEqual(trace(bpy.data.objects["Held"], "lock"), before)

    def test_flat_landmarks_are_independent_of_start_and_winding(self):
        rectangle = [(1, -1), (1, 1), (-1, 1), (-1, -1)]
        for shape in (rectangle, rectangle[::-1]):
            for i in range(4):
                ring = profile_points(shape[i:] + shape[:i])
                ids = landmarks(ring)
                for key, expected in [("left", (-.5, 0)), ("right", (.5, 0)),
                                      ("ridge", (0, .5)), ("back", (0, -.5))]:
                    a, b = ring[ids[key]], ring[ids["ties"][key]]
                    self.assertEqual(tuple((x+y)/2 for x, y in zip(a, b)), expected)

    def test_mirror_reflects_finished_ring_and_preserves_outward_winding(self):
        for i, profile in enumerate([*PROFILES, self.custom]):
            for cut in (False, True):
                original = profile_points(profile, transition=cut)
                reflected = profile_points(profile, transition=cut, mirror=True)
                self.assertEqual(reflected, tuple((-original[-j][0], original[-j][1])
                                                  for j in range(len(original))))
                obj = strand(f"Mirror{i}_{cut}", self.guide, profile=profile,
                             transition=cut, mirror=True, levels=0)
                t = trace(obj, "lock")
                self.assertTrue(t["mirror"])
                self.assertEqual(t["perimeter"], landmarks(reflected))
                for (x, _, z), (u, v) in zip(t["rows"][0], reflected, strict=True):
                    self.assertAlmostEqual(x, .04*u)
                    self.assertAlmostEqual(z, .016*v)
                bm = bmesh.new()
                bm.from_mesh(obj.data)
                self.assertGreater(bm.calc_volume(signed=True), 0)
                bm.free()

    def test_old_sections_without_mirror_flag_keep_their_orientation(self):
        obj = strand("Old", self.guide, profile="offset", transition=True)
        before = trace(obj, "lock")
        del obj.data["acc_hair_mirror"]
        self.assertEqual(trace(obj, "lock"), before)

    def test_custom_survives_save_and_traces_edits(self):
        obj = strand("Accent", self.guide, profile=self.custom, transition=True, mirror=True, levels=0)
        before = trace(obj, "lock")
        with tempfile.TemporaryDirectory() as folder:
            path = str(Path(folder)/"sample.blend")
            bpy.ops.wm.save_as_mainfile(filepath=path)
            bpy.ops.wm.open_mainfile(filepath=path)
            obj = bpy.data.objects["Accent"]
            self.assertEqual(trace(obj, "lock"), before)
            obj.data.vertices[19].co.x += .002
            current = trace(obj, "lock")
            self.assertAlmostEqual(current["rows"][1][9][0]-before["rows"][1][9][0], .002)
            obj.data["acc_hair_transition"] = False
            with self.assertRaises(ValueError):
                trace(obj, "lock")

    def test_invalid_profiles_fail_before_linking(self):
        for invalid in ([], "bad", self.custom*13, [(0, 0), (0, 1), (0, 2)],
                        [(1, -.1), (1, 1), (.1, 1)], [(0, 0), (2, 0), (1, 0), (1, 1)],
                        [(0, 0), (2, 0), (2, 1), (1, 0), (0, 1)],
                        [(0, 0), (1, 1), (0, 1), (1, 0)], [*self.custom, self.custom[0]],
                        [(0, 0), (1, 0), (0, float("nan"))], [(0, 0), (1, 0), (0, True)]):
            with self.assertRaises(ValueError):
                strand("Invalid", self.guide, profile=invalid)
        for args in (dict(profile="fan", form="sheet"), dict(profile="fine", ridge=.1),
                     dict(profile="offset", transition=2), dict(profile="bevel", transition=True),
                     dict(profile="offset", mirror=1), dict(profile="bevel", mirror=True)):
            with self.assertRaises(ValueError):
                strand("Invalid", self.guide, **args)
        self.assertEqual(len(bpy.data.objects), 0)

    def test_recessed_back_preserves_origin_and_traces_as_a_complete_loop(self):
        points = [(5, 0), (1, 7), (-5, 0), (-3, -3), (0, -2.8), (3, -3)]
        ring = profile_points(points)
        self.assertEqual(ring[1], (.1, .7))
        self.assertGreater(ring[4][1], ring[3][1])
        for transition in (True, False):
            obj = strand("Recess"+str(transition), self.guide, profile=points,
                         transition=transition, levels=0)
            self.assertEqual(len(trace(obj, "lock")["rows"][0]), 12 if transition else 6)
            obj.data.calc_loop_triangles()
            self.assertTrue(all(t.area > 0 for t in obj.data.loop_triangles))


if __name__ == "__main__":
    if not unittest.main(argv=[__file__], exit=False).result.wasSuccessful():
        sys.exit(1)
