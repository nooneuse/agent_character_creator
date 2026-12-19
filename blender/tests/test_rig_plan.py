# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender -b --factory-startup --python-exit-code 1 --python blender/tests/test_rig_plan.py"""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender import rig_plan as plan


class EditTests(unittest.TestCase):
    def setUp(self):
        self.arm = SimpleNamespace(data=SimpleNamespace(bones={"hips", "spine", "chest"}))
        self.a, self.b = self.mesh("a", "hips"), self.mesh("b", "spine")

    def mesh(self, name, bone):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata([(0, 0, 0), (.01, 0, 0), (.02, 0, 0), (.01, 0, 0), (.011, 0, .002)],
                         [(0, 1), (3, 2)], [])
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(obj)
        obj["acc_texture_group"] = "upper_body"
        obj.vertex_groups.new(name=bone).add(list(range(5)), 1, "REPLACE")
        return obj

    def edit(self, op, **kw):
        return plan.apply([dict(op=op, mesh=self.a.name, why="test", **kw)], [self.a, self.b], self.arm)[0]

    def test_components_and_surface_distance(self):
        parts = plan.inventory([self.a])[0]["components"]
        self.assertEqual([c["vertices"] for c in parts], [4, 1])
        result = self.edit("bind", seed=0, radius_mm=20, weights={"chest": 1})
        self.assertEqual(result["selected"], 3)
        for i in (1, 3):
            self.assertAlmostEqual(plan._weights(self.a, i)["chest"], .5)
        self.assertEqual(plan._weights(self.a, 4), {"hips": 1})
        self.edit("exclude", bones=["chest"], box_mm=[[9, -1, -1], [11, 1, 1]])
        self.assertEqual(plan._weights(self.a, 3), {"hips": 1})

    def test_seam_smooth_and_shift(self):
        self.edit("seam", source=self.b.name, distance_mm=1, seed=0, radius_mm=5)
        self.assertEqual(plan._weights(self.a, 0), {"spine": 1})
        self.edit("smooth", seed=1, radius_mm=1)
        self.assertAlmostEqual(plan._weights(self.a, 1)["spine"], .5)
        self.edit("shift", delta_mm=[0, 0, 2], seed=0, strength=.5)
        self.assertAlmostEqual(self.a.data.vertices[2].co.z, .001)
        self.assertAlmostEqual(self.a.data.vertices[4].co.z, .002)

    def test_boundaries(self):
        for op, kw in [("bind", {"weights": {"unknown": 1}}), ("shift", {"delta_mm": [51, 0, 0]}),
                       ("smooth", {"seed": 100}), ("exclude", {"bones": ["hips"]}),
                       ("smooth", {"box_mm": [[-1, -1, 10], [1, 1, 20]]}), ("smooth", {"extra": 1})]:
            with self.assertRaises(ValueError):
                self.edit(op, **kw)
        self.a["acc_physics_group"] = "swing_wings"
        with self.assertRaises(ValueError):
            self.edit("smooth")
        with self.assertRaises(ValueError):
            plan.apply([dict(op="smooth", mesh=self.b.name)], [self.b], self.arm, [self.b.name])


if __name__ == "__main__":
    if not unittest.main(argv=[__file__], exit=False).result.wasSuccessful():
        raise RuntimeError("Failed binding plan tests")
