# SPDX-License-Identifier: GPL-3.0-or-later
"""Run with Blender --background --factory-startup --python-exit-code 1 --python <this file>."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender.hair_modeling import strand
from blender.hair_traces import trace, write_traces


class HairTraceTests(unittest.TestCase):
    guide = [((0, 0, .2), .04, .02, 0), ((0, 0, .1), .03, .01, 0),
             ((.02, 0, 0), .001, .0005, 0)]

    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def test_evaluated_export_retains_world_space_control_rows_and_original_cage(self):
        lock = strand("Lock", self.guide, levels=1)
        sheet = strand("Sheet", self.guide, form="sheet", levels=2)
        lock.location = (.1, .03, .4)
        with tempfile.TemporaryDirectory() as d:
            glb, out = Path(d) / "split.glb", Path(d) / "flow.json"
            bpy.ops.export_scene.gltf(filepath=str(glb), export_format="GLB", export_apply=True)
            objects = [(lock, "lock"), (sheet, "sheet")]
            write_traces(out, glb, objects)
            data = json.loads(out.read_bytes())
            self.assertEqual(data["sha256"], hashlib.sha256(glb.read_bytes()).hexdigest())
            a, b = data["cages"]
            self.assertEqual(a["node"], "Lock")
            self.assertEqual(len(a["rows"]), 3)
            self.assertEqual(len(a["rows"][0]), 6)
            self.assertEqual(len(b["rows"][0]), 5)
            for actual, value in zip(a["rows"][0][0], (.08, .6, -.03)):
                self.assertAlmostEqual(actual, value)
            self.assertAlmostEqual(a["rows"][0][2][2]-a["rows"][0][-1][2], .02)
            self.assertEqual(len(lock.data.vertices), 24)
            self.assertEqual(len(sheet.modifiers), 1)
            with self.assertRaises(FileExistsError):
                write_traces(out, glb, objects)

    def test_decline_wrong_order_incomplete_or_unrelated_mesh(self):
        lock = strand("Lock", self.guide, levels=0)
        with self.assertRaises(ValueError):
            trace(lock, "sheet")
        with self.assertRaises(ValueError):
            trace(strand("Short", self.guide[:2]), "lock")
        bpy.ops.mesh.primitive_cube_add()
        with self.assertRaises(ValueError):
            trace(bpy.context.object, "lock")
        # Same vertex count as three full rows, unrelated connectivity.
        bpy.ops.mesh.primitive_circle_add(vertices=24)
        with self.assertRaises(ValueError):
            trace(bpy.context.object, "lock")


if __name__ == "__main__":
    if not unittest.main(argv=[__file__], exit=False).result.wasSuccessful():
        sys.exit(1)
