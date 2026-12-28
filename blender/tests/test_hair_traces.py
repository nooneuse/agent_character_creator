# SPDX-License-Identifier: GPL-3.0-or-later
"""Run with Blender --background --factory-startup --python-exit-code 1 --python <this file>."""
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

import bpy
import bmesh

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

    def test_profile_rails_preserve_end_sections_and_trace_in_world_space(self):
        for profile, stride in [("bevel", 10), ("triangle", 3)]:
            raw, smooth = [strand(profile+str(i), self.guide, ridge=-.2, levels=0,
                                  profile=profile, smooth_passes=i) for i in (0, 1)]
            self.assertEqual(len(raw.data.vertices), 3*stride)
            for obj in (raw, smooth):
                bm = bmesh.new()
                bm.from_mesh(obj.data)
                self.assertGreater(bm.calc_volume(signed=True), 0)
                self.assertTrue(all(e.is_contiguous and e.is_manifold for e in bm.edges))
                bm.free()
            rows, filtered = [trace(o, "lock")["rows"] for o in (raw, smooth)]
            self.assertEqual(len(rows[0]), 6)
            self.assertAlmostEqual(rows[0][2][0], -.004)
            self.assertAlmostEqual(rows[0][2][2]-rows[0][5][2], .02)
            self.assertAlmostEqual(rows[0][4][0]-rows[0][0][0], .04)
            self.assertEqual(rows[::2], filtered[::2])
            for a, b, c, actual in zip(*rows, filtered[1]):
                for x, y, z, value in zip(a, b, c, actual):
                    self.assertAlmostEqual((x+2*y+z)/4, value)
            with self.assertRaises(ValueError):
                trace(raw, "sheet")

    def test_bad_profile_or_filter_creates_no_object(self):
        for args in [dict(profile="unknown"), dict(form="sheet", profile="bevel"),
                     dict(smooth_passes=-1), dict(smooth_passes=.5)]:
            with self.assertRaises(ValueError):
                strand("Fail", self.guide, **args)
        self.assertFalse(len(bpy.data.objects))


if __name__ == "__main__":
    if not unittest.main(argv=[__file__], exit=False).result.wasSuccessful():
        sys.exit(1)
