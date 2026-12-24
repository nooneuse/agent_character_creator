# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender -b --factory-startup --python-exit-code 1 --python blender/tests/test_foot_inspection.py"""

import json
import sys
import unittest
from pathlib import Path

import bpy
from mathutils import Matrix

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender.foot_inspection import inspect_feet


class FootInspectionTests(unittest.TestCase):
    def box(self, low, high, width=.06, x=.05):
        # Deliberately unlabelled, in object space. Both surfaces meet a diagonal at the probe.
        bpy.ops.mesh.primitive_cube_add(size=1)
        obj = bpy.context.object
        obj.matrix_world = (Matrix.Translation((x, -.1, (low + high) / 2)) @
                            Matrix.Diagonal((width, .14, high - low, 1)))
        return obj

    @staticmethod
    def chain(pivot, tip, x=.05):
        joint = [x, -.1, pivot]
        return {"leftFoot": dict(head=[x, 0, .17], tail=joint),
                "leftToes": dict(head=joint, tail=[x, -.15, tip], flags=[], severity="ok")}

    def test_same_mesh_two_versions_and_independent_sides(self):
        report = dict(height_m=1.6, raw=self.chain(.056, -.009), corrected=self.chain(.029, .016))
        feet = inspect_feet([self.box(0, .042), self.box(.01, .09, x=-.05)], report)
        self.assertEqual(feet["raw"]["left"]["sample_hits"], [2] * 5)
        self.assertAlmostEqual(feet["raw"]["left"]["upper_m"], .042)
        self.assertCountEqual(report["raw"]["leftToes"]["flags"], ["tip_below_ground", "pivot_above_upper"])
        self.assertEqual(report["raw"]["leftToes"]["severity"], "review")
        self.assertFalse(feet["corrected"]["left"]["flags"])
        self.assertEqual(feet["raw"]["right"]["limitations"], ["missing_chain"])
        json.dumps(feet, allow_nan=False)

    def test_platform_and_decoration_are_not_a_target_height(self):
        base, trim = self.box(0, .09), self.box(.1, .11)
        report = dict(height_m=1.6, raw=self.chain(.065, .045))
        sample = inspect_feet([base, trim], report)["raw"]["left"]
        self.assertAlmostEqual(sample["upper_m"], .11)
        self.assertCountEqual(sample["limitations"], ["multiple_layers", "tall_section"])
        self.assertFalse(sample["flags"])

    def test_stilt_and_missed_samples(self):
        report = dict(height_m=1.6, raw=self.chain(.1, .09))
        for meshes in ([], [self.box(0, .12, width=.002)], [self.box(0, .12, x=-.1)]):
            sample = inspect_feet(meshes, report)["raw"]["left"]
            self.assertEqual(sample["limitations"], ["insufficient_surface"])
            self.assertNotIn("lower_m", sample)
            self.assertFalse(sample["flags"])

    def test_lower_bound_independent_of_ground_and_tip(self):
        report = dict(height_m=1.6, raw=self.chain(.015, .009))
        sample = inspect_feet([self.box(.03, .08)], report)["raw"]["left"]
        self.assertEqual(sample["flags"], ["pivot_below_sole"])
        self.assertAlmostEqual(sample["lower_m"], .03)

    def test_no_surface_does_not_suppress_ground_warning(self):
        report = dict(height_m=1.6, raw=self.chain(.015, -.03))
        sample = inspect_feet([], report)["raw"]["left"]
        self.assertEqual(sample["flags"], ["tip_below_ground"])
        self.assertNotIn("upper_m", sample)


if __name__ == "__main__":
    if not unittest.main(argv=[__file__], exit=False).result.wasSuccessful():
        sys.exit(1)
