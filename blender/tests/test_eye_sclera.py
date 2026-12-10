# SPDX-License-Identifier: GPL-3.0-or-later
"""Run with Blender -b --factory-startup --python-exit-code 1 --python <this file>."""

from pathlib import Path
import sys
import unittest

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from fix_eye_sclera import _inspect_eye, _repair_eye, _surface


def eye_surface(name, half_width_mm, half_height_mm, depth_mm, slope):
    """A front-facing, tilted grid centered on the left eye."""
    vertices = [
        (0.04 + x / 1000, (depth_mm + slope * x) / 1000, z / 1000)
        for z in range(-half_height_mm, half_height_mm + 1, 2)
        for x in range(-half_width_mm, half_width_mm + 1, 2)
    ]
    columns = half_width_mm + 1
    faces = []
    for row in range(half_height_mm):
        for col in range(columns - 1):
            i = row * columns + col
            faces.append((i, i + 1, i + columns + 1, i + columns))
    mesh = bpy.data.meshes.new(name)
    mesh.from_pydata(vertices, [], faces)
    mesh.update()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    return obj


class TestScleraRepair(unittest.TestCase):
    def repair_pair(self, slope):
        iris = eye_surface("iris", 10, 10, 0, slope)
        # Extra height used to disqualify this otherwise separate, editable eye white.
        sclera = eye_surface("sclera", 22, 24, 9, slope)
        self.addCleanup(bpy.data.objects.remove, iris, do_unlink=True)
        self.addCleanup(bpy.data.objects.remove, sclera, do_unlink=True)
        meshes = {obj.name: obj for obj in (iris, sclera)}
        surfaces = {name: _surface(obj) for name, obj in meshes.items()}
        result = _inspect_eye("left", iris, meshes, surfaces, None, 1.5)
        self.assertEqual(result["status"], "auto_candidate", result)
        _repair_eye(result, meshes, surfaces, 0.6, 1.5)
        self.assertEqual(result["after"]["iris_occlusion_samples"], 0)
        self.assertEqual(result["after"]["edge_crossings"], 0)
        self.assertGreater(result["verts_moved"], 0)
        return sclera, result

    def test_curvature_and_center_clearance(self):
        sclera, result = self.repair_pair(0.0)
        self.assertEqual(result["status"], "repaired")
        depths = {
            round(v.co.x * 1000) - 40: v.co.y * 1000
            for v in sclera.data.vertices if abs(v.co.z) < 1e-6
        }
        self.assertAlmostEqual(depths[0], 1.2, places=3)
        for side in (-1, 1):
            self.assertGreater(depths[side * 22], depths[side * 18])
            self.assertGreater(depths[side * 18], depths[side * 10])

        vertical = {
            round(v.co.z * 1000): v.co.y * 1000
            for v in sclera.data.vertices if abs(v.co.x - 0.04) < 1e-6
        }
        self.assertLess(vertical[10], vertical[12])
        self.assertLess(vertical[12], vertical[14])
        self.assertAlmostEqual(vertical[16], 9.0, places=3)

    def test_residual_gap_with_clear_iris_is_a_warning(self):
        _, result = self.repair_pair(0.30)
        self.assertEqual(result["status"], "repaired_with_warning", result)
        self.assertGreater(result["after"]["p90_gap_mm"], 1.5)
        self.assertLess(result["after"]["p90_gap_mm"], result["before"]["p90_gap_mm"])


if __name__ == "__main__":
    tests = unittest.main(argv=[__file__], exit=False)
    if not tests.result.wasSuccessful():
        sys.exit(1)
