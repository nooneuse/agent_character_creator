# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender -b --factory-startup --python-exit-code 1 --python blender/tests/test_rig_plan.py"""
import json
import math
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import bpy
from mathutils import Matrix, Vector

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

    def cap(self):
        # A sewn edge, a UV duplicate, a neighbouring row and a detached island.
        self.arm.matrix_world = Matrix.Scale(2, 4)
        self.arm.data.bones = {
            "leftUpperArm": SimpleNamespace(head_local=Vector((0, 0, 0)), tail_local=Vector((.05, 0, 0))),
            "rightUpperArm": SimpleNamespace(head_local=Vector((-.1, 0, 0)), tail_local=Vector((-.15, 0, 0))),
        }
        self.blend = {"leftUpperArm": .6, "upperChest": .4}
        for i in range(5):
            plan._write(self.a, i, {"leftUpperArm": 1})
            plan._write(self.b, i, self.blend)
        self.b.data.vertices[2].co.x += .01
        self.edit("seam", source=self.b.name, distance_mm=.01, seed=0)
        plan._write(self.a, 2, {"leftUpperArm": .9, "upperChest": .1})

    def check_cap(self):
        return plan.shoulder_transition(self.a, "left", self.arm, [self.b])

    def test_cap_blend_is_reported_but_not_counted_as_a_cuff_error(self):
        self.cap()
        accepted, info = self.check_cap()
        self.assertEqual(accepted, {0, 1, 2, 3})
        self.assertEqual(info, dict(vertices=4, seam_vertices=2, sources=[self.b.name], bones=["upperChest"]))
        self.assertEqual(rig._sleeve_violations(self.a, "left", accepted), (0, 0))
        self.assertEqual(plan.shoulder_transition(self.a, "left", self.arm, []), (set(), None))
        self.assertEqual(plan.shoulder_transition(self.a, "right", self.arm, [self.b]), (set(), None))

    def test_separate_layer_and_unsupported_bones_still_block(self):
        self.cap()
        plan._write(self.a, 4, self.blend)
        for bone in ("hips", "spine", "rightUpperArm", "leftHand", "leftIndexDistal", "chest"):
            with self.subTest(bone=bone):
                plan._write(self.a, 2, {**self.blend, bone: .2})
                accepted, _ = self.check_cap()
                self.assertEqual(accepted, {0, 1, 3})
                examples = []
                self.assertEqual(rig._sleeve_violations(self.a, "left", accepted, examples),
                                 (2, int(bone in ("leftHand", "leftIndexDistal"))))
                self.assertEqual([r["vertex"] for r in examples], [2, 4])

    def test_two_coincident_points_need_an_actual_edge_on_both_parts(self):
        self.cap()
        self.b.data.vertices[1].co.x = .05
        # Point 3 is still at point 1's original location but has no edge to 0.
        self.assertFalse(self.check_cap()[0])

    def test_coincident_cuff_and_distant_blend_are_not_a_cap(self):
        self.cap()
        self.a.data.vertices[2].co.x = .045
        self.assertNotIn(2, self.check_cap()[0])
        for obj in (self.a, self.b):
            obj.matrix_world = Matrix.Translation((.18, 0, 0))
        self.assertFalse(self.check_cap()[0])

    def test_one_touch_or_later_weight_drift_cannot_authorize_chest_weights(self):
        self.cap()
        self.b.data.vertices[0].co.z += .001
        self.assertFalse(self.check_cap()[0])
        self.b.data.vertices[0].co.z = 0
        plan._write(self.b, 0, {"upperChest": 1})
        self.assertFalse(self.check_cap()[0])
        for obj in (self.a, self.b):
            for i in range(5):
                plan._write(obj, i, {"upperChest": 1})
        self.assertFalse(self.check_cap()[0])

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
