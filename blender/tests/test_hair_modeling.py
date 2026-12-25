# SPDX-License-Identifier: GPL-3.0-or-later
"""Run with Blender --background --factory-startup --python-exit-code 1 --python <this file>."""
import math
import sys
import unittest
from pathlib import Path

import bmesh
import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender.hair_modeling import strand, braid


class HairCageTests(unittest.TestCase):
    guide = [((0, 0, .25), .04, .016, 0), ((0, 0, .18), .025, .01, 0),
             ((.022, .01, .09), .048, .02, 25), ((.05, .04, 0), .002, .001, 50)]

    def tearDown(self):
        for obj in list(bpy.data.objects):
            if obj.name.startswith("TestHair"):
                bpy.data.objects.remove(obj, do_unlink=True)

    def test_section_width_and_open_edges(self):
        for form, count in (("lock", 8), ("sheet", 5)):
            obj = strand("TestHair_"+form, self.guide, form=form, ridge=.2)
            self.assertEqual(obj.modifiers[0].type, "SUBSURF")
            self.assertEqual(len(obj.data.vertices), count*len(self.guide))
            self.assertAlmostEqual(obj.data.vertices[0].co.x, -.02)
            self.assertAlmostEqual(obj.data.vertices[4].co.x, .02)
            span = obj.data.vertices[2*count].co - obj.data.vertices[2*count+4].co
            self.assertAlmostEqual(span.length, .048)
            bm = bmesh.new()
            bm.from_mesh(obj.data)
            self.assertTrue(all(f.calc_area() > 0 for f in bm.faces))
            if form == "lock":
                self.assertTrue(all(e.is_manifold and e.is_contiguous for e in bm.edges))
                self.assertGreater(bm.calc_volume(signed=True), 0)
            else:
                self.assertEqual(sum(e.is_boundary for e in bm.edges), 14)
                self.assertLess(obj.data.polygons[0].normal.y, 0)
            bm.free()

    def test_braid_and_draft(self):
        strands = braid("TestHair", self.guide, turns=-2, levels=0)
        self.assertEqual(len(set(obj.name for obj in strands)), 3)
        for obj in strands:
            self.assertFalse(obj.modifiers)
            self.assertTrue(all(math.isfinite(v) for vert in obj.data.vertices for v in vert.co))
            self.assertGreater(len(obj.data.vertices), 16*2*8)
            self.assertFalse(obj.data.validate())

    def test_invalid_guides_leave_no_parts(self):
        for bad in (self.guide[:1], self.guide[:1]*2, self.guide[:2]+self.guide[:1],
                    self.guide+[((1, 0, 0), 0, .1, 0)]):
            with self.assertRaises(ValueError):
                strand("TestHair", bad)
        with self.assertRaises(ValueError):
            strand("TestHair", self.guide, axis=(0, 0, 1))
        self.assertIsNone(bpy.data.objects.get("TestHair"))


if __name__ == "__main__":
    if not unittest.main(argv=[__file__], exit=False).result.wasSuccessful():
        sys.exit(1)
