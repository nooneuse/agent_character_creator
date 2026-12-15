# SPDX-License-Identifier: GPL-3.0-or-later
"""Run inside Blender with --factory-startup --python-exit-code 1."""

from pathlib import Path
import sys
import unittest

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from expressions_vrm import _classify_head_meshes, _measure_face_landmarks, _check_generated_mouth
from face_geometry import audit_mouth, face_mesh, head_meshes
from fix_eye_sclera import _detect_irises, _report_merged_irises
from fix_eyelid_curtain import _find_head_skin_mesh


class FaceGeometryTests(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def mesh(self, name, points, faces):
        mesh = bpy.data.meshes.new(name)
        mesh.from_pydata(points, [], faces)
        mesh.update()
        obj = bpy.data.objects.new(name, mesh)
        bpy.context.scene.collection.objects.link(obj)
        obj["acc_texture_group"] = "head"
        return obj

    def face(self):
        return self.mesh("skin", [(-.08, 0, 0), (.08, 0, 0), (0, .1, .2),
                                  (-.01, 0, .04), (.01, 0, .04), (0, 0, .041)],
                         [(0, 1, 2), (3, 4, 5)])

    def test_frontal_extent_wins_over_dense_liner_and_old_part_name(self):
        face = self.face()
        liner = self.mesh("head__tripo_part_18", [(.02 + i * .004, 0, .1 + (i % 2) * .01)
                                                   for i in range(12)], [(i, i + 1, i + 2) for i in range(10)])
        for obj in (face, liner):
            for name in ("Basis", "blink", "blinkLeft", "blinkRight"):
                obj.shape_key_add(name=name)
        self.face().hide_render = True
        self.assertEqual(_classify_head_meshes()["skin"], [face])
        self.assertEqual(_find_head_skin_mesh(), face)

    def test_competing_shells_require_review(self):
        self.face()
        self.face()
        self.assertIsNone(face_mesh(head_meshes()))
        with self.assertRaises(RuntimeError):
            _classify_head_meshes()
        self.assertIsNone(audit_mouth(None)["stretched_faces"])

    def test_uv_split_irises_are_hints_only(self):
        points = [(-.08, 0, 0), (.08, 0, 0), (0, .1, .2)]
        faces = [(0, 1, 2)]
        for sign in (1, -1):
            for half in (0, 1):
                # Two strips of 24 vertices meet along a UV seam.
                start = len(points)
                points.extend((sign * (.025 + half * .01 + x * .01), 0, .08 + z * .003)
                              for z in range(12) for x in range(2))
                faces.extend((i, i + 1, i + 3, i + 2) for i in range(start, start + 22, 2))
        face = self.mesh("joined", points, faces)
        self.assertEqual(_detect_irises([face]), {})
        results = [{"side": s, "reason": "iris_not_found", "status": "manual_required"}
                   for s in ("left", "right")]
        _report_merged_irises(face, results)
        for result, seed in zip(results, (3, 51)):
            self.assertEqual(result["status"], "manual_required")
            candidate, = result["iris_candidates"]
            self.assertEqual((candidate["seed_vertex"], candidate["vertex_count"]), (seed, 48))
        self.assertEqual(len(face.data.vertices), len(points))
        with self.assertRaises(RuntimeError):
            _measure_face_landmarks(_classify_head_meshes())

    def test_no_samples_is_not_zero_stretch(self):
        obj = self.face()
        self.assertEqual(audit_mouth(obj)["reason"], "missing_aa")
        obj.shape_key_add(name="Basis")
        key = obj.shape_key_add(name="aa")
        key.data[2].co.z += .03
        report = audit_mouth(obj)
        self.assertEqual(report["status"], "not_sampled")
        self.assertEqual(report["sampled_faces"], 0)
        self.assertIsNone(report["stretched_faces"])
        with self.assertRaises(RuntimeError):
            _check_generated_mouth(obj)

    def test_moving_face_uses_world_transform_and_counts_boundary(self):
        obj = self.face()
        obj.location = (.32, .7, 2.1)
        obj.scale = (2, 2, 2)
        bpy.context.view_layer.update()
        obj.shape_key_add(name="Rest")
        key = obj.shape_key_add(name="aa")
        key.value = .375
        key.data[5].co.z += .0005
        report = _check_generated_mouth(obj)
        self.assertEqual((report["sampled_faces"], report["stretched_faces"]), (1, 0))
        self.assertAlmostEqual(report["motion_bounds_m"][0][2], 2.182, places=5)
        key.data[5].co.z += .003
        report = audit_mouth(obj)
        self.assertEqual(report["stretched_face_indices"], [1])
        self.assertEqual(key.value, .375)

    def test_chin_motion_cannot_pass_on_a_few_nearby_samples(self):
        obj = self.face()
        obj.shape_key_add(name="Basis")
        key = obj.shape_key_add(name="aa")
        key.data[5].co.z += .0005
        key.data[0].co.z -= .01
        result = audit_mouth(obj)
        self.assertEqual(result["sampled_faces"], 1)
        self.assertEqual(result["status"], "inconclusive")
        self.assertEqual(result["peak_vertex"], 0)
        with self.assertRaises(RuntimeError):
            _check_generated_mouth(obj)


if __name__ == "__main__":
    tests = unittest.main(argv=[__file__], exit=False)
    if not tests.result.wasSuccessful():
        sys.exit(1)
