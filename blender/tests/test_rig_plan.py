# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender -b --factory-startup --python-exit-code 1 --python blender/tests/test_rig_plan.py"""
import json
import math
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import bpy
from mathutils import Matrix

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender import rig_plan as plan
from blender import rig_and_weight as rig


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

    def test_waist_chain_report_counts_changed_vertices_once(self):
        self.assertIsNone(rig._waist_chain_deviation(self.a))
        self.edit("bind", seed=0, radius_mm=20, weights={"chest": .5, "spine": .5})
        self.assertEqual(rig._waist_chain_deviation(self.a),
                         {"vertices": 3, "other_bones": ["chest", "spine"]})
        self.edit("bind", weights={"hips": 1})
        self.assertIsNone(rig._waist_chain_deviation(self.a))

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

    def test_inventory_box_round_trips_with_seed(self):
        for v in self.a.data.vertices:
            v.co.x += .00000035
            v.co.y -= .00000035
        components = json.loads(json.dumps(plan.inventory([self.a])))[0]["components"]
        for part in components:
            result = self.edit("bind", seed=part["seed"], box_mm=part["box_mm"], weights={"spine": 1})
            self.assertEqual(result["selected"], part["vertices"])

    def test_smooth_keeps_uv_split_closed_under_rotation(self):
        # Vertices 1 and 3 coincide but each sees only one edge of the surface.
        self.edit("bind", seed=0, radius_mm=1, weights={"chest": 1})
        self.edit("smooth", seed=1, radius_mm=2, strength=.25)
        turn = Matrix.Rotation(math.radians(45), 3, "Z")

        def posed(i):
            p = self.a.data.vertices[i].co
            w = plan._weights(self.a, i)
            return p * w.get("hips", 0) + (turn @ p) * w.get("chest", 0)

        self.assertAlmostEqual(plan._weights(self.a, 1)["chest"], .125)
        self.assertLess((posed(1) - posed(3)).length, 1e-8)
        self.assertEqual(plan._weights(self.a, 0), {"chest": 1})

    def test_smooth_keeps_distinct_layers_independent(self):
        # Same position but different initial bindings, each layer is uniform.
        self.a.vertex_groups["hips"].remove([2, 3])
        self.a.vertex_groups.new(name="spine").add([2, 3], 1, "REPLACE")
        self.edit("smooth", seed=1, radius_mm=2)
        self.assertEqual(plan._weights(self.a, 1), {"hips": 1})
        self.assertEqual(plan._weights(self.a, 3), {"spine": 1})

    def test_sleeve_audit_counts_each_problem_once_per_vertex(self):
        self.arm.data.bones.update(["leftHand", "leftIndexDistal", "leftLowerArm", "rightUpperArm"])
        for weights, counts in [
            ({"hips": .6, "leftHand": .4}, (5, 5)),
            ({"leftIndexDistal": .3, "leftHand": .2, "spine": .3, "chest": .2}, (5, 5)),
            ({"leftHand": 1}, (0, 5)),
            ({"rightUpperArm": 1}, (5, 0)),
            ({"leftLowerArm": 1}, (0, 0)),
        ]:
            self.edit("bind", weights=weights)
            self.assertEqual(rig._sleeve_violations(self.a, "left"), counts)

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
